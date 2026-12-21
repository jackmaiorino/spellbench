"""Summarize player-submitted Eval ZIPs locally. Reads archives in place, without extracting files."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from spellbench.human import history

# Limits apply to each incoming file. Only a game at a time is read into memory.
MAX_BYTES = 512 * 1024 * 1024
MAX_FILES = 10_000


def require(valid, message):
    if not valid:
        raise ValueError(message)


def check_match(row):
    settings = row["settings"]
    timed = settings.get("best_of_three", False)
    require(type(timed) is bool, "invalid match format")
    if row["search_mode"] == "branching":
        require(timed and settings.get("bank_minutes") == history.BRANCH_MINUTES,
                "Branching requires a 25-minute match")
    if not timed:
        require("match" not in row, "unexpected single-game match receipt")
        return
    require(row["model"] == "Basilisk 4" and row["search_mode"] in ("fast", "deep", "branching"),
            "invalid timed match settings")
    classification, reason, winner = row["classification"], row["reason"], row["winner"]
    if classification == "interrupted":
        # Recovery after a stopped launcher has no adjudicated match result.
        history.match_bank_ms(settings)
        require("match" not in row and winner is None and reason in history.INTERRUPTIONS,
                "invalid interrupted match")
        return
    match = history.validate_match(row.get("match"), settings)
    side = None if winner is None else "human" if winner == row["human_seat"] else "bot"
    if match["reason"] == "timeout" or reason == "forfeit:timeout":
        require(classification == "forfeit" and reason == "forfeit:timeout"
                and match["reason"] == "timeout" and match["winner"] == side,
                "inconsistent match timeout")
    elif match["reason"] == "interrupted" or classification in ("halted", "truncated"):
        require(classification in ("halted", "truncated") and match["reason"] == "interrupted" and not winner,
                "inconsistent match interruption")
    else:
        natural = classification == "natural" and reason in ("game_over", "mandatory_loop", "engine_terminal")
        forfeited = classification == "forfeit" and side == "bot" and reason in ("conceded", "connection_lost")
        require((natural or forfeited)
                and (match["reason"] != "wins" or match["winner"] == side)
                and (match[side + "_wins"] if side else match["human_wins"] + match["bot_wins"] < match["game"]),
                "inconsistent match score")


def read_game(row, *, closed):
    require(row["kind"] == ("attempt" if closed else "game") and row["mode"] == "evaluation"
            and "local_game_id" not in row and "started_at" not in row
            and row["settings"]["advisor"] is False and row["settings"]["planned_line"] is False,
            "expected unassisted Eval history")
    require(history.ID.fullmatch(row["id"]) and row["model"] in history.MODELS
            and history.DIGEST.fullmatch(row["model_sha256"])
            and history.DIGEST.fullmatch(row["settings"]["bundle_sha256"])
            and row["play_policy"] in ("sampled", "argmax") and row["search_mode"] in ("none", "fast", "deep", "branching")
            and (row["search_mode"] == "none" or row["play_policy"] == "sampled" and row["model"] in history.MODELS[2:])
            and (row["search_mode"] not in ("deep", "branching") or row["model"] == "Basilisk 4")
            and row["human_deck"] in history.ALL_DECKS and row["opponent_deck"] in history.ALL_DECKS
            and row["human_seat"] in history.SEATS and row["starting_seat"] in history.SEATS,
            "invalid game identity or settings")
    winner = row["winner"]
    require(winner is None or winner in history.SEATS, "invalid winner")
    check_match(row)
    if closed:
        require(row["status"] == "closed" and row["result"] is None
                and row["classification"] in ("forfeit", "halted", "truncated", "interrupted"),
                "invalid closed attempt")
        if row["reason"] == "conceded":
            require(row["classification"] == "forfeit" and winner is not None and winner != row["human_seat"],
                    "invalid concession")
            return "conceded"
        if row.get("match", {}).get("reason") == "timeout":
            return "bot_timeout" if winner == row["human_seat"] else "human_timeout"
        return "other_closed"
    outcome = "draw" if winner is None else "win" if winner == row["human_seat"] else "loss"
    require(row["status"] == "completed" and row["classification"] == "natural" and row["result"] == outcome,
            "inconsistent game result")
    return outcome


def check_frames(row, frames):
    counts = dict.fromkeys(history.ANSWER_SOURCES, 0)
    previous = -1
    for line in frames:
        require(len(line) <= history.MAX_FRAME_SIZE, "decision frame too large")
        frame = json.loads(line)
        require(frame["kind"] == "decision" and frame["board"]["viewer"] == row["human_seat"]
                and type(frame["seat_step"]) is int and frame["seat_step"] > previous
                and type(frame["candidate_id"]) is int
                and any(a["candidate_id"] == frame["candidate_id"] for a in frame["candidates"]),
                "inconsistent decision frame")
        previous = frame["seat_step"]
        counts[frame["how"]] += 1
    require(counts == row["analysis"]["answered_decisions"], "decision counts disagree")


def records(path: Path, *, large_export=False):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        require(len(entries) == len(names), "duplicate entry")
        require(large_export or (len(entries) <= MAX_FILES and sum(e.file_size for e in entries) <= MAX_BYTES),
                "archive exceeds the default read budget. Use --large-export for a known large history")
        require(all(e.filename == "attempts.jsonl" or e.file_size <= history.CAPTURE_LIMIT + 65536 for e in entries),
                "oversized record")
        metadata = json.loads(archive.read("manifest.json"))
        player = metadata["player_id"]
        require(metadata["schema"] == history.SCHEMA and history.ID.fullmatch(player), "unexpected manifest")
        completed = metadata["completed_games"]
        conceded = metadata["conceded_games"]
        for ids in (completed, conceded):
            require(isinstance(ids, list) and len(ids) == len(set(ids)) and all(history.ID.fullmatch(i) for i in ids),
                    "invalid game list")
        expected = {"manifest.json", "attempts.jsonl"}
        expected.update(f"games/{i}.jsonl" for i in completed)
        expected.update(f"concessions/{i}.jsonl" for i in conceded)
        require(expected == names, "unexpected or missing files")
        closed = {}
        with archive.open("attempts.jsonl") as attempts:
            while line := attempts.readline(65537):
                require(len(line) <= 65536, "oversized attempt")
                row = json.loads(line)
                outcome = read_game(row, closed=True)
                require(row["id"] not in closed, "duplicate closed attempt")
                closed[row["id"]] = row
                if outcome != "conceded":
                    yield player, row, outcome, hashlib.sha256(line).digest()
        require(len(closed) == metadata["closed_attempts"] and not set(completed).intersection(closed)
                and set(conceded) == {i for i, row in closed.items() if row["reason"] == "conceded"},
                "inconsistent closed attempts")
        for group, ids in (("games", completed), ("concessions", conceded)):
            for game_id in ids:
                data = archive.read(f"{group}/{game_id}.jsonl")
                header, *frames = data.splitlines()
                row = json.loads(header)
                require(row["kind"] == "game" and row["id"] == game_id, "game ID mismatch")
                if group == "concessions":
                    require({**row, "kind": "attempt"} == closed[game_id], "concession record mismatch")
                    outcome = "conceded"
                else:
                    outcome = read_game(row, closed=False)
                check_frames(row, frames)
                yield player, row, outcome, hashlib.sha256(data).digest()


def summarize(paths, *, by_deck=False, by_seat=False, large_export=False):
    totals, seen = defaultdict(Counter), {}
    duplicates = 0
    for path in paths:
        try:
            for player, row, outcome, digest in records(path, large_export=large_export):
                key = row["id"]
                if key in seen:
                    require(seen[key] == (player, digest), "conflicting records for a previously submitted game")
                    duplicates += 1
                    continue
                seen[key] = (player, digest)
                policy = row["play_policy"] if row["search_mode"] == "none" else row["search_mode"]
                group = (row["model"], policy, row["settings"]["bundle_sha256"], row["model_sha256"])
                if row["settings"].get("best_of_three"):
                    group += (f"Bo3 {row['settings']['bank_minutes']}m",)
                if by_deck:
                    group += (f"{row['human_deck']} vs {row['opponent_deck']}",)
                if by_seat:
                    group += ("play" if row["human_seat"] == row["starting_seat"] else "draw",)
                totals[group][outcome] += 1
        except (BadZipFile, ValueError, KeyError, TypeError, IndexError, RecursionError, RuntimeError, OSError) as exc:
            message = str(exc) if type(exc) is ValueError else "unreadable or invalid export"
            raise ValueError(f"{path.name}: {message}") from exc
    return dict(totals), duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--by-deck", action="store_true", help="separate human and opponent deck pairs")
    parser.add_argument("--by-seat", action="store_true", help="separate games on the play and draw")
    parser.add_argument("--large-export", action="store_true",
                        help="allow large cumulative histories beyond 512 MiB or 10,000 files, retaining per-game limits")
    args = parser.parse_args()
    try:
        totals, duplicates = summarize(args.archives, by_deck=args.by_deck, by_seat=args.by_seat,
                                       large_export=args.large_export)
    except ValueError as exc:
        parser.error(str(exc))
    print("Player-submitted Eval records. Human wins, losses and draws count only games played to the end.")
    print("Model\tPolicy\tBundle\tWeights\tGroup\tWins\tLosses\tDraws\tConceded\tOther closed"
          "\tHuman timeout\tBot timeout")
    for (model, policy, bundle, weights, *group), count in sorted(totals.items()):
        print(model, policy, bundle[:12], weights[:12], ", ".join(group) or "all", count["win"], count["loss"],
              count["draw"], count["conceded"], count["other_closed"], count["human_timeout"], count["bot_timeout"],
              sep="\t")
    print(f"Skipped {duplicates} duplicate records.")


if __name__ == "__main__":
    main()

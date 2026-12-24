"""Spellbench v2 agent: an mtg-kernel policy with a short paired search.

The policy draws every move, exactly as kernel_flat_bot does. Where the engine
attaches this seat's information set (x_kernel_infoset_v1), a search process
(mtg-kernel `regret_census_v1 mode=s4a-paired-serve`) then compares the drawn
move with the policy's next choices in simulated games, and the bot plays an
alternative only when it won that comparison twice: in a few sampled worlds,
then again in fresh ones.

* A simulated game starts from what this seat can see. The hidden cards are
  dealt from the opponent's public deck list, and both seats play this bot's
  own network. Nothing else about the real opponent is used.
* The rule's constants are frozen in the entrant file. One cap covers the
  whole game's simulated transitions; no clock decides a move, so a rerun is
  identical on any host.
* The drawn move stands on every refusal and fault, and once the cap is used.
  A fault that leaves the count unknown uses up the cap.
* A buffered group (attacks, blocks, trigger orders) is walked as in
  kernel_search_bot: the policy draws at each native point of the imported
  state, the search may replace the draw, and the wire answer is the
  candidate whose completion makes those native choices.

The decision log has kernel_search_bot's records, with the search's own receipt
under ``paired``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from spellbench.bot import Decision, serve  # noqa: E402
import kernel_flat_bot as flat  # noqa: E402
from kernel_flat_bot import BotError, KernelFlatBot, ScorerProcess  # noqa: E402
from kernel_g6_digest import (known_hand_digest, known_hand_masked_digest,  # noqa: E402
                              masked_observation_digest, tensor_digest)
from kernel_search_bot import INFOSET, KernelSearchBot, PoolProcess, _OneDraw, point_line  # noqa: E402

ENTRANT_SCHEMA = "spellbench-kernel-paired-entrant/v1"
READY_SCHEMA = "mtg-kernel-paired-search-ready/v1"
SEED_MODEL = "paired-entrant-v1"
RULE_KEYS = frozenset(("cap", "width", "worlds", "probe", "margin", "pairs", "verify", "reject_at", "net", "ratio",
                       "extra"))
# Searches that simulated nothing.
IDLE_STAGES = ("not_searched", "spent")


class PairedProcess(PoolProcess):
    """One search process: a ready line, then one answer line per request line."""

    def __init__(self, command: list[str], source: str, rule: dict[str, int]) -> None:
        if os.path.basename(command[0]) == command[0]:
            command = [shutil.which(command[0]) or command[0], *command[1:]]
        self._proc = subprocess.Popen([*command, f"source={source}", "mode=s4a-paired-serve", "out=-"],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      env={**os.environ, "PAIRED_RULE": json.dumps(rule)})
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            raise BotError(f"search process exited (code {self._proc.wait(timeout=30)})")
        self.ready = json.loads(line)


def load_entrant(path: Path) -> dict[str, Any]:
    entrant = json.loads(path.read_bytes())
    if entrant.get("schema") != ENTRANT_SCHEMA:
        raise BotError(f"{path}: not a {ENTRANT_SCHEMA} file")
    if entrant.get("seed_model") != SEED_MODEL:
        raise BotError(f"{path}: seed_model must be {SEED_MODEL}")
    state = entrant.get("model_state_sha256")
    if not isinstance(state, str) or len(state) != 64:
        raise BotError(f"{path}: model_state_sha256 must name the network")
    rule = entrant.get("rule")
    if not isinstance(rule, dict) or set(rule) != RULE_KEYS or any(type(value) is not int for value in rule.values()):
        raise BotError(f"{path}: rule must hold the integers {', '.join(sorted(RULE_KEYS))}")
    if rule["cap"] <= 0:
        raise BotError(f"{path}: cap must be positive")
    return entrant


def paired_line(root_id: str, raw: int, spent: int, payload_json: str, path: list[int]) -> bytes:
    """The search request, with the payload's bytes embedded verbatim."""
    head = json.dumps({"op": "paired", "path": path, "raw": raw, "root_id": root_id, "spent": spent},
                      separators=(",", ":"))
    return (head[:-1] + ',"payload":' + payload_json + "}").encode("utf-8")


class KernelPairedBot(KernelSearchBot):
    def __init__(self, scorer: ScorerProcess, pool: PairedProcess, entrant: dict[str, Any], **kwargs: Any) -> None:
        cap = entrant["rule"]["cap"]
        # kernel_search_bot's meter: one process, one allowance for the game, no fixed charge or group cap.
        super().__init__(scorer, pool, {**entrant, "workers": 1, "budget": cap, "a_units": 0, "group_cap": cap,
                                        "allowance": cap}, **kwargs)
        if entrant["model_state_sha256"] != self._state:
            raise BotError(f"the entrant file is for network {entrant['model_state_sha256']}, not {self._state}")
        ready = pool.ready
        if ready.get("schema") != READY_SCHEMA or ready.get("seed_model") != SEED_MODEL:
            raise BotError(f"search process did not become ready: {ready!r}")
        if ready.get("rule") != entrant["rule"]:
            raise BotError(f"search process runs another rule: {ready.get('rule')!r}")
        if (ready.get("model") or {}).get("model_state_sha256") != self._state:
            raise BotError(f"search process loaded another network: {ready.get('model')!r}")

    def _ordinary_choose(self, decision: Decision, seed: int) -> int:
        ext, reason = self._extension(decision)
        live = None if reason is not None else ext.get("live_candidate_ids")
        if reason is None and live is None:
            reason = "order_map_missing"
        if reason is None and self._game_remaining <= 0:
            reason = "allowance"
        if reason is not None:
            return self._policy(decision, seed, reason)
        if (not isinstance(live, list) or any(type(c) is not int for c in live)
                or sorted(live) != list(range(len(decision.candidates)))):
            raise self._fail("live_candidate_ids is not a bijection onto the candidates")
        rng, self._rng = self._rng, _OneDraw(seed)
        try:
            drawn = KernelFlatBot.choose(self, decision)
        finally:
            self._rng = rng
        payload_json = ext["payload_json"]
        pick = self._paired(decision, payload_json, json.loads(payload_json), [], live.index(drawn), len(live), None)
        if pick is None:
            return drawn
        self._write_log({"kind": "answer", "step": decision.seat_step, "candidate_id": live[pick],
                         "drawn_candidate_id": drawn})
        return live[pick]

    def _paired(self, decision: Decision, payload_json: str, payload: dict[str, Any], path: list[int], raw: int,
                size: int, group: dict[str, Any] | None) -> int | None:
        """The live row to play instead of or as the drawn row ``raw`` of ``size``; None after a counted fault."""
        root_id = self._root_id(payload, len(path))
        before = self._entrant["allowance"] - self._game_remaining
        started = time.perf_counter_ns()
        try:
            answer = self._pool.request_line(paired_line(root_id, raw, before, payload_json, path))
        except (BotError, OSError, ValueError) as exc:
            answer = {"ok": False, "error": f"transport: {exc}"}
        wall_us = (time.perf_counter_ns() - started) // 1000
        found = answer.get("paired") if answer.get("ok") is True else None
        spent = (found or answer).get("spent")
        if found is None and spent is None:  # a dead process or an unread request: the count is unknown
            spent = self._entrant["allowance"]
        if type(spent) is not int or not before <= spent <= self._entrant["allowance"]:
            raise self._fail(f"search process counted {spent!r} transitions after {before}")
        self._charge(spent - before, group)
        self._write_log({"kind": "search", "step": decision.seat_step, "root_id": root_id, "point": len(path),
                         "charge": spent - before, "allowance_remaining": self._game_remaining,
                         "group_remaining": None, "paired": found, "error": answer.get("error"), "wall_us": wall_us,
                         "pool_wall_seconds": answer.get("wall_seconds")})
        if found is None:
            self._tally["searches_failed"] += 1
            self._fault("pool_error")
            return None
        if (found.get("root_id"), found.get("payload_sha256"), found.get("raw")) != (root_id, payload.get("sha256"),
                                                                                    raw):
            raise self._fail("search process answered another request")
        pick, stage = found.get("pick"), found.get("stage")
        if (type(pick) is not int or not 0 <= pick < size or pick not in found["candidates"]
                or (pick != raw) != (stage == "accepted")):
            raise self._fail(f"search process picked {pick!r} at stage {stage!r}")
        self._tally[f"stage:{stage}"] += 1
        self._tally["changed"] += pick != raw
        if stage not in IDLE_STAGES:
            self._tally["searches"] += 1
            if group is None:
                self._tally["searched"] += 1
            else:
                self._tally["searched_points"] += 1
                if not group.get("searched"):
                    group["searched"] = True
                    self._tally["searched_groups"] += 1
        return pick

    def _open_group(self, decision: Decision, group_id: Any) -> dict[str, Any]:
        g = super()._open_group(decision, group_id)
        if g["mode"] == "walk" and self._game_remaining <= 0:
            g.update(mode="policy", reason="allowance")
        return g

    def _decide_point(self, decision: Decision, g: dict[str, Any]) -> str:
        """kernel_search_bot's step of the walk, with the policy's draw first."""
        try:
            answer = self._pool.request_line(point_line(g["payload_json"], g["path"]))
            point = answer["point"] if answer.get("ok") is True else None
        except (BotError, OSError, ValueError, KeyError) as exc:
            answer, point = {"error": f"transport: {exc}"}, None
        if point is None or (point.get("viewer_decision") and not isinstance(point.get("keys"), list)):
            self._write_log({"kind": "fault", "step": decision.seat_step, "detail": str(answer.get("error"))})
            g.update(mode="policy", reason="pool_error")
            self._fault("pool_error")
            return "failed"
        if not point.get("viewer_decision"):
            return "exhausted"
        keys, seen = point["keys"], point["flat"]
        pick = self._point_policy(decision, seen, len(g["path"]))
        if point["eligible"] and self._game_remaining > 0:
            found = self._paired(decision, g["payload_json"], g["payload"], g["path"], pick, len(keys), g)
            pick = pick if found is None else found
        elif point["eligible"]:
            self._tally["allowance_points"] += 1
            if not g.get("allowance_limited"):
                g["allowance_limited"] = True
                self._tally["allowance_groups"] += 1
        for name, digest in (("tensors", tensor_digest(seen.get("tensor"))),
                             ("masked_tensors", known_hand_masked_digest(seen)),
                             ("known_hands", known_hand_digest(seen)),
                             ("masked_observations", masked_observation_digest(seen))):
            g.setdefault(name, []).append(digest)
        g["plan"].append(keys[pick])
        g["path"].append(pick)
        return "decided"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scorer", required=True, help="spellbench_scorer_v1 executable")
    parser.add_argument("--config", required=True, help="scorer config JSON, also the search process's network")
    parser.add_argument("--pool", required=True, help="regret_census_v1 executable (mode s4a-paired-serve)")
    parser.add_argument("--entrant", required=True, type=Path, help=f"{ENTRANT_SCHEMA} constants file")
    parser.add_argument("--name", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--decision-log", type=Path, default=None)
    parser.add_argument("--expect-model-state", metavar="SHA256", default=None)
    args = parser.parse_args(argv)
    if args.seed < 0:
        parser.error("--seed must be nonnegative")
    started: list[Any] = []
    try:
        entrant = load_entrant(args.entrant)
        started.append(ScorerProcess([args.scorer, "--config", args.config]))
        started.append(PairedProcess([args.pool], args.config, entrant["rule"]))
        bot = KernelPairedBot(*started, entrant, seed=args.seed, decision_log=args.decision_log, name=args.name,
                              version=args.version, expect_model_state=args.expect_model_state)
    except (BotError, OSError, ValueError) as exc:
        print(f"kernel_paired_bot: {exc}", file=sys.stderr)
        for process in started:
            process.close()
        return 1
    try:
        return serve(bot, name=args.name, version=args.version,
                     requires_extensions=(flat.EXTENSION, INFOSET), extensions_accepted=(flat.EXTENSION, INFOSET))
    finally:
        bot.close()


if __name__ == "__main__":
    sys.exit(main())

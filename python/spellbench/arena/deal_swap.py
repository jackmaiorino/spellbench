"""Unrated deal-swap replay diagnostic for published protocol v2 runs (issue #348).

A published protocol v2 run reveals its ``run_secret`` in ``manifest.json``
(spec 11.6), so each scheduled game's secret and initial shuffle can be
reproduced after the fact. This module replays selected games from a published
run in fresh engine and bot processes using the arena runner, launch guard,
worker pool, and clock handling, keeping each game's original ``game_index``,
``game_id``, decks, rules, and time control while swapping the two seated bots
(or keeping the original seats under ``--same-seats`` as a determinism
self-check).

Engine and bot identities are enforced against the published run's
``manifest.json``, ``registry.json``, ``matches.jsonl``, and evaluation file
identities when present, with pinned files verified before and after play.
Runs with hosted-model (paid inference) entrants are refused outright.

Agent seeds follow the seat (``agent_seed_policy = "seat_seed"``): each bot
receives ``run_secret.agent_seed(game_index, seat)`` for the seat it occupies
in the replay, just as ``schedule.game_setup`` derives it.

All output lands strictly under ``--out`` (refused when inside ``benchmarks/``
or overlapping the source run). Published run files are never modified, and no
ratings are computed.
"""

from __future__ import annotations

import dataclasses
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from .. import _schema
from ..errors import ValidationError
from ..file_pins import verify_files
from ..messages import EngineIdentity
from ..run_secret import RunSecret
from . import engine_records, runner, store
from .config import MAX_WORKERS, BotSpec, RulesSpec, TournamentConfig, TournamentError
from .ledger import LedgerDeck, LedgerRow, parse_ledger
from .machine import usable_cpus
from .manifest import isolation_refusals, revealed_secret
from .qualification import resource_bound
from .registry import RegistryEntry
from .schedule import EnginePin, GameContext, preflight, schedule
from .validate import REVEAL_NAME

ROW_SCHEMA = "spellbench-deal-swap-row/v1"
SUMMARY_SCHEMA = "spellbench-deal-swap-summary/v1"
DIAGNOSTIC_NAME = "deal-swap"
AGENT_SEED_POLICY = "seat_seed"

REPLAYS_NAME = "replays.jsonl"
SUMMARY_JSON_NAME = "summary.json"
SUMMARY_MD_NAME = "SUMMARY.md"

_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MULLIGAN_VALUES = frozenset({"london", "none"})


@dataclass(frozen=True)
class PublishedRun:
    """Validated inputs read from a published protocol v2 run directory."""

    run_dir: Path
    manifest: dict[str, Any]
    config: TournamentConfig
    registry: dict[str, RegistryEntry]
    expected_engine: EngineIdentity
    run_secret: RunSecret
    contexts: tuple[GameContext, ...]
    ledger: dict[int, LedgerRow]
    resolved_mulligan: str | None


@dataclass(frozen=True)
class PairedGame:
    """One original game from the published ledger paired with its replay result."""

    original: LedgerRow
    replay: LedgerRow | None
    replay_error: str | None = None
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class DealSwapResult:
    """Artifacts and summary produced by :func:`run_deal_swap`."""

    out_dir: Path
    replays_path: Path
    summary_json_path: Path
    summary_md_path: Path
    summary: dict[str, Any]
    markdown: str
    failed_replays: int


def _is_inside_benchmarks(path: Path) -> bool:
    """True if ``path`` or its resolved target sits at or inside any ``benchmarks`` directory (case-insensitive)."""
    for candidate in (path, path.resolve()):
        for part in candidate.parts:
            if part.casefold() == "benchmarks":
                return True
    return False


def _is_link_or_reparse(path: Path) -> bool:
    """True if ``path`` is a symbolic link, Windows directory junction, or any Windows reparse point.

    Reuses the ``is_symlink`` / ``is_junction`` checks from ``engine_records.plain_path`` and
    ``xmage_release_assets.is_link``, plus ``FILE_ATTRIBUTE_REPARSE_POINT`` via ``os.lstat`` for
    older Python builds and other Windows reparse points.
    """
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        return True
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_flag and (getattr(info, "st_file_attributes", 0) & reparse_flag))


def _check_out_dir(out_dir: Path, run_dir: Path) -> bool:
    """Refuse ``--out`` inside ``benchmarks/``, symlink/junction target, overlapping ``run_dir``, or non-empty dir.

    Returns whether ``out_dir`` already existed (as an empty directory) at check time.
    """
    if _is_link_or_reparse(out_dir):
        raise TournamentError(f"--out must not be a symbolic link or junction: {out_dir}")
    if _is_inside_benchmarks(out_dir):
        raise TournamentError(
            f"--out must not be inside benchmarks/ (unrated deal-swap output must stay separate from "
            f"published benchmark trees): {out_dir}"
        )
    out_resolved = out_dir.resolve()
    run_resolved = run_dir.resolve()
    if out_resolved == run_resolved or run_resolved in out_resolved.parents or out_resolved in run_resolved.parents:
        raise TournamentError(f"--out must not overlap the published run directory: {out_dir}")
    if out_dir.exists():
        if not out_dir.is_dir():
            raise store.StoreError(f"output path is not a directory: {out_dir}")
        if any(out_dir.iterdir()):
            raise store.StoreError(f"output directory is not empty (refusing to overwrite): {out_dir}")
        return True
    return False


def _remove_link_entry(path: Path, errors: list[str]) -> None:
    """Remove a symlink, junction, or reparse-point entry itself without descending into its target."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")
        return
    is_dir_link = getattr(path, "is_junction", lambda: False)() or (
        os.name == "nt" and stat.S_ISDIR(info.st_mode)
    )
    try:
        if is_dir_link:
            path.rmdir()
        else:
            path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")


def _remove_tree(path: Path, errors: list[str]) -> None:
    """Remove ``path`` without ever descending into a symbolic link, junction, or reparse point.

    Records every ``OSError`` in ``errors`` instead of ignoring cleanup failures.
    """
    if _is_link_or_reparse(path):
        _remove_link_entry(path, errors)
        return
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")
        return
    if stat.S_ISDIR(info.st_mode):
        try:
            engine_records.plain_path(path)
        except ValueError:
            _remove_link_entry(path, errors)
            return
        try:
            children = list(path.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            errors.append(f"{path}: {exc}")
            return
        for child in children:
            _remove_tree(child, errors)
        try:
            path.rmdir()
        except FileNotFoundError:
            return
        except OSError as exc:
            errors.append(f"{path}: {exc}")
        return
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")


def _report_cleanup_errors(errors: Sequence[str], *, cause: BaseException | None = None) -> None:
    if not errors:
        return
    detail = f"deal-swap cleanup failed: {'; '.join(errors)}"
    print(f"warning: {detail}", file=sys.stderr)
    if cause is not None:
        cause.add_note(detail)


def _rollback_owned(
    *,
    owned_files: Sequence[Path],
    owned_dirs: Sequence[Path],
    created_dirs: Sequence[Path],
    cause: BaseException | None = None,
) -> list[str]:
    """Roll back only files and directories created by this invocation, reporting any cleanup errors."""
    errors: list[str] = []
    for file_path in reversed(owned_files):
        if _is_link_or_reparse(file_path):
            _remove_link_entry(file_path, errors)
        else:
            try:
                file_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                errors.append(f"{file_path}: {exc}")
    for dir_path in reversed(owned_dirs):
        _remove_tree(dir_path, errors)
    for directory in reversed(created_dirs):
        try:
            directory.rmdir()
        except FileNotFoundError:
            pass
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
    _report_cleanup_errors(errors, cause=cause)
    return errors


def _create_out_dir(out_dir: Path, *, existed_before: bool) -> tuple[Path, list[Path]]:
    """Create ``out_dir`` and any missing parent directories; return ``(resolved_out, created_dirs)``.

    Only directories actually created by this call are returned (oldest-first). If a racing
    invocation creates ``out_dir`` or an intermediate directory concurrently, only directories
    this invocation itself created are rolled back with non-recursive ``rmdir()`` in reverse
    order, leaving the other invocation's files untouched.
    """
    if _is_link_or_reparse(out_dir):
        raise TournamentError(f"--out must not be a symbolic link or junction: {out_dir}")
    resolved = out_dir.resolve()
    if resolved.exists():
        if not existed_before:
            raise store.StoreError(f"output directory already exists (concurrent invocation): {out_dir}")
        if not resolved.is_dir():
            raise store.StoreError(f"output path is not a directory: {out_dir}")
        if any(resolved.iterdir()):
            raise store.StoreError(f"output directory is not empty (refusing to overwrite): {out_dir}")
        return resolved, []
    missing: list[Path] = []
    current = resolved
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    missing.reverse()
    created: list[Path] = []
    try:
        for directory in missing:
            try:
                directory.mkdir()
            except FileExistsError as exc:
                raise store.StoreError(
                    f"output directory already exists (concurrent invocation): {directory}"
                ) from exc
            created.append(directory)
    except BaseException as exc:
        _rollback_owned(owned_files=(), owned_dirs=(), created_dirs=created, cause=exc)
        raise
    return resolved, created


def _recorded_mulligan(manifest: dict[str, Any]) -> str | None:
    """The resolved mulligan rule recorded in ``manifest.information_rules.rules``, when valid."""
    info = manifest.get("information_rules")
    if not isinstance(info, dict):
        return None
    rules = info.get("rules")
    if not isinstance(rules, dict):
        return None
    mulligan = rules.get("mulligan")
    return mulligan if type(mulligan) is str and mulligan in _MULLIGAN_VALUES else None


def _load_registry(run_dir: Path, config: TournamentConfig) -> dict[str, RegistryEntry]:
    """Read and check ``registry.json`` against ``config.bots``."""
    path = run_dir / store.REGISTRY_NAME
    if not path.is_file():
        raise TournamentError(f"{run_dir} is missing {store.REGISTRY_NAME}")
    document = store.read_json(path, schema=store.REGISTRY_SCHEMA)
    store.require_keys(document, ("schema", "bots"), "registry")
    raw_bots = _schema.array(document["bots"], "registry.bots")
    entries = [RegistryEntry.from_json(item, f"registry.bots[{idx}]") for idx, item in enumerate(raw_bots)]
    by_name = {entry.name: entry for entry in entries}
    expected_names = {spec.name for spec in config.bots}
    if len(by_name) != len(entries) or set(by_name) != expected_names:
        raise TournamentError(f"{path} does not hold exactly the bots of {store.CONFIG_NAME}")
    return by_name


def load_published_run(run_dir: Path) -> PublishedRun:
    """Read and check a published protocol v2 run directory without modifying any files."""
    run_dir = Path(run_dir).resolve()
    if not run_dir.is_dir():
        raise TournamentError(f"published run directory does not exist: {run_dir}")
    manifest_path = run_dir / store.MANIFEST_NAME
    if not manifest_path.is_file():
        reveal_path = run_dir / REVEAL_NAME
        if reveal_path.is_file():
            try:
                reveal = store.read_json(reveal_path)
            except store.StoreError:
                reveal = {}
            if reveal.get("run_secret") is None:
                raise TournamentError(
                    f"{run_dir} is a withheld run whose secret was not revealed (spec 11.6)"
                )
            raise TournamentError(
                f"{run_dir} was revealed without a published manifest or match ledger (aborted before completion)"
            )
        if (run_dir / store.COMMITMENT_NAME).is_file():
            raise TournamentError(
                f"{run_dir} has a commitment but no published manifest; its run secret is not revealed"
            )
        raise TournamentError(f"{run_dir} is missing {store.MANIFEST_NAME} (not a published protocol v2 run)")

    manifest = store.read_json(manifest_path)
    schema = manifest.get("schema")
    if schema != store.TOURNAMENT_SCHEMA:
        raise TournamentError(
            f"{run_dir} has manifest schema {schema!r}; deal-swap requires a published protocol v2 run "
            f"({store.TOURNAMENT_SCHEMA!r})"
        )

    secret = revealed_secret(run_dir, manifest, error_type=TournamentError)

    digest_failures = store.verify_file_digests(run_dir, manifest)
    if digest_failures:
        raise TournamentError(
            f"{run_dir} failed manifest file digest verification: {'; '.join(digest_failures)}"
        )

    try:
        expected_engine = EngineIdentity.from_json(manifest.get("engine"), "manifest.engine")
    except ValidationError as exc:
        raise TournamentError(f"{manifest_path}: invalid engine identity: {exc}") from exc

    config_path = run_dir / store.CONFIG_NAME
    if not config_path.is_file():
        raise TournamentError(f"{run_dir} is missing {store.CONFIG_NAME}")
    config = TournamentConfig.from_json(store.read_json(config_path))
    registry = _load_registry(run_dir, config)

    ledger_path = run_dir / store.LEDGER_NAME
    if not ledger_path.is_file():
        raise TournamentError(f"{run_dir} is missing {store.LEDGER_NAME}")
    raw_rows = store.read_jsonl(ledger_path, schema=store.LEDGER_SCHEMA)
    rows = parse_ledger(raw_rows)
    if not rows:
        raise TournamentError(f"{ledger_path} has no recorded games to replay")

    expected_provenance = expected_engine.provenance().to_json()
    contexts = tuple(schedule(config, secret))
    ledger: dict[int, LedgerRow] = {}
    for row in rows:
        if row.game_index in ledger:
            raise TournamentError(f"{ledger_path} has duplicate game_index {row.game_index}")
        if not 0 <= row.game_index < len(contexts):
            raise TournamentError(
                f"{ledger_path} game_index {row.game_index} is outside the run's schedule of {len(contexts)} games"
            )
        ctx = contexts[row.game_index]
        if row.game_id != ctx.game_id:
            raise TournamentError(
                f"{ledger_path} game {row.game_index} has game_id {row.game_id!r}; expected {ctx.game_id!r} "
                "from the revealed run secret"
            )
        expected_seats = tuple(spec.name for _, spec in ctx.seat_specs)
        actual_seats = tuple(seat.name for seat in row.seats)
        if actual_seats != expected_seats:
            raise TournamentError(
                f"{ledger_path} game {row.game_index} has seats {actual_seats}; expected {expected_seats}"
            )
        for seat in row.seats:
            published_entry = registry[seat.name]
            if seat.bot_id != published_entry.bot_id:
                raise TournamentError(
                    f"{ledger_path} game {row.game_index} seat {seat.seat} ({seat.name}) has bot_id "
                    f"{seat.bot_id}; {store.REGISTRY_NAME} records {published_entry.bot_id}"
                )
        if row.engine != expected_provenance:
            raise TournamentError(
                f"{ledger_path} game {row.game_index} engine provenance does not match {store.MANIFEST_NAME}"
            )
        ledger[row.game_index] = row

    return PublishedRun(
        run_dir=run_dir,
        manifest=manifest,
        config=config,
        registry=registry,
        expected_engine=expected_engine,
        run_secret=secret,
        contexts=contexts,
        ledger=ledger,
        resolved_mulligan=_recorded_mulligan(manifest),
    )


def _matchup_key(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first <= second else (second, first)


def select_games(
    published: PublishedRun,
    *,
    matchup: tuple[str, str] | None = None,
    games: Sequence[int] | None = None,
) -> list[int]:
    """Select original ``game_index`` values to replay, in ascending schedule order."""
    known_bots = {spec.name for spec in published.config.bots}
    wanted_matchup: tuple[str, str] | None = None
    if matchup is not None:
        first, second = matchup
        unknown = [name for name in (first, second) if name not in known_bots]
        if unknown:
            raise TournamentError(
                f"--matchup names unknown bot(s) {', '.join(unknown)}; run bots are {', '.join(sorted(known_bots))}"
            )
        wanted_matchup = _matchup_key(first, second)

    if games is not None:
        if not games:
            raise TournamentError("--games must name at least one game index")
        if len(set(games)) != len(games):
            raise TournamentError("--games must list distinct game indices")
        chosen: list[int] = []
        for index in games:
            if type(index) is not int or index not in published.ledger:
                raise TournamentError(f"game {index!r} is not in the ledger of {published.run_dir}")
            if wanted_matchup is not None:
                row = published.ledger[index]
                row_pair = _matchup_key(row.seats[0].name, row.seats[1].name)
                if row_pair != wanted_matchup:
                    raise TournamentError(
                        f"game {index} ({row.seats[0].name} vs {row.seats[1].name}) is not in matchup "
                        f"{matchup[0]} vs {matchup[1]}"
                    )
            chosen.append(index)
        return sorted(chosen)

    if wanted_matchup is not None:
        chosen = [
            index
            for index in sorted(published.ledger)
            if _matchup_key(published.ledger[index].seats[0].name, published.ledger[index].seats[1].name)
            == wanted_matchup
        ]
        if not chosen:
            raise TournamentError(f"matchup {matchup[0]} vs {matchup[1]} has no games in {published.run_dir}")
        return chosen

    return sorted(published.ledger)


_HOSTED_FLAGS = frozenset(
    {
        "--run-budget",
        "--base-url",
        "--api-key-env",
        "--provider",
        "--credentials",
        "--broker-stdio",
    }
)


def _has_spellbench_llm_segment(text: str) -> bool:
    """True when ``text`` contains a ``spellbench/llm`` path segment (POSIX or Windows separators)."""
    segments = [segment.casefold() for segment in Path(text.replace("\\", "/")).parts]
    for index in range(len(segments) - 1):
        if segments[index] == "spellbench" and segments[index + 1] == "llm":
            return True
    return False


def _is_hosted_bot(spec: BotSpec) -> bool:
    """True if ``spec`` matches hosted-model (paid inference) markers in its tags or command."""
    if any("llm" in tag.casefold() for tag in spec.training_style_tags):
        return True
    for part in spec.command:
        if part in _HOSTED_FLAGS or any(part.startswith(flag + "=") for flag in _HOSTED_FLAGS):
            return True
        if part == "spellbench.llm" or part.startswith("spellbench.llm."):
            return True
        if "SPELLBENCH_LLM_" in part:
            return True
        if _has_spellbench_llm_segment(part):
            return True
        name = Path(part.replace("\\", "/")).name.casefold()
        if name.startswith("llm_") and name.endswith(".py"):
            return True
    return False


def _refuse_hosted_entrants(bots: Sequence[BotSpec]) -> None:
    hosted = [spec.name for spec in bots if _is_hosted_bot(spec)]
    if hosted:
        raise TournamentError(
            f"deal-swap refuses hosted-model (paid inference) entrant(s): {', '.join(hosted)}; "
            "unrated replays must not spend against hosted inference budgets"
        )


def _placeholders_in_config(config: TournamentConfig) -> list[str]:
    texts = [*config.engine_command, *config.evaluation_engine_inputs]
    for spec in config.bots:
        texts += [*spec.command, *([spec.checkpoint] if spec.checkpoint is not None else [])]
        texts += list(spec.evaluation_inputs)
    return sorted({name for text in texts for name in _PLACEHOLDER_RE.findall(text)})


def _resolve_active_config(
    config: TournamentConfig,
    run_dir: Path,
    *,
    environ: Mapping[str, str],
) -> TournamentConfig:
    """Resolve ``${NAME}`` placeholders in ``config`` using ``environ`` then ``benchmarks/local.json``."""
    names = _placeholders_in_config(config)
    if not names:
        return config
    # Lazy import keeps arena modules independent of bench at module load time (R3-4).
    from ..bench import definition

    local = definition.load_local_values(run_dir.parent.parent.parent)
    values = definition.placeholder_values(names, local, environ)
    return runner.executed_config(config, lambda text: definition.substitute(text, values))


def _slot0_pair(ctx: GameContext) -> tuple[str, str]:
    """The ordered (p0, p1) bot pair of ``ctx``'s pair_slot 0."""
    first, second = ctx.seat_specs[0][1].name, ctx.seat_specs[1][1].name
    return (first, second) if ctx.pair_slot == 0 else (second, first)


def _active_subconfig(
    config: TournamentConfig,
    active_bots: set[str],
    active_matchups: tuple[tuple[str, str], ...],
    *,
    resolved_mulligan: str | None,
) -> TournamentConfig:
    """Trim ``config`` to participating bots and matchups while keeping all decks so ``card_name_domain`` stays exact."""
    bots = tuple(spec for spec in config.bots if spec.name in active_bots)
    rules = config.rules
    if rules.mulligan == "auto" and resolved_mulligan is not None:
        rules = RulesSpec(
            opponent_decklist=rules.opponent_decklist,
            mulligan=resolved_mulligan,
            starting_player=rules.starting_player,
            starting_seat=rules.starting_seat,
        )
    return dataclasses.replace(config, bots=bots, matchups=active_matchups, rules=rules)


# ---------------------------------------------------------------------------
# Comparison classification and summary
# ---------------------------------------------------------------------------


def _seat_name(row: LedgerRow, seat: str) -> str:
    for entry in row.seats:
        if entry.seat == seat:
            return entry.name
    raise KeyError(seat)


def _deck_label(decks: tuple[LedgerDeck, LedgerDeck]) -> str:
    if decks[0] == decks[1]:
        return decks[0].name
    return f"{decks[0].name} vs {decks[1].name}"


def _side_classification(row: LedgerRow | None) -> str:
    if row is None:
        return "failed"
    if row.classification == "natural":
        return "draw" if row.outcome == "draw" else "natural_win"
    return row.classification


def _check_pair_bot_ids(original: LedgerRow, replay: LedgerRow) -> None:
    """Precondition: every bot name carries the same ``bot_id`` in original and replay."""
    orig_ids = {seat.name: seat.bot_id for seat in original.seats}
    for seat in replay.seats:
        expected = orig_ids.get(seat.name)
        if expected is not None and seat.bot_id != expected:
            raise ValueError(
                f"bot {seat.name!r} identity mismatch between original ({expected}) and replay ({seat.bot_id})"
            )


def classify_pair(
    original: LedgerRow,
    replay: LedgerRow | None,
    *,
    same_seats: bool,
    replay_error: str | None = None,
) -> dict[str, Any]:
    """Compare one original ledger row against its replay row with plain, non-interpretive categories."""
    if replay is not None:
        _check_pair_bot_ids(original, replay)

    orig_winner_seat = original.winner
    orig_winner_bot = None if orig_winner_seat is None else _seat_name(original, orig_winner_seat)
    repl_winner_seat = None if replay is None else replay.winner
    repl_winner_bot = (
        None if replay is None or repl_winner_seat is None else _seat_name(replay, repl_winner_seat)
    )
    same_digest = replay is not None and original.game_digest == replay.game_digest
    self_play = original.seats[0].bot_id == original.seats[1].bot_id

    both_won_by_seat: str | None = None
    both_won_by_bot: str | None = None

    if replay is None:
        category = "failed_replay"
    elif original.classification == "halted" or replay.classification == "halted":
        category = "halted"
    elif original.classification == "truncated" or replay.classification == "truncated":
        category = "truncated"
    elif original.classification == "forfeit" or replay.classification == "forfeit":
        category = "forfeit"
    elif original.outcome == "draw" or replay.outcome == "draw":
        category = "draw"
    else:
        assert orig_winner_seat is not None and repl_winner_seat is not None
        assert orig_winner_bot is not None and repl_winner_bot is not None
        if same_seats:
            if orig_winner_seat == repl_winner_seat:
                category = "same_winner"
                both_won_by_seat = orig_winner_seat
                both_won_by_bot = None if self_play else orig_winner_bot
            else:
                category = "split"
        elif self_play:
            if orig_winner_seat == repl_winner_seat:
                category = "both_p0" if orig_winner_seat == "p0" else "both_p1"
                both_won_by_seat = orig_winner_seat
            else:
                category = "split"
        else:
            if orig_winner_seat == repl_winner_seat:
                category = "both_p0" if orig_winner_seat == "p0" else "both_p1"
                both_won_by_seat = orig_winner_seat
            elif orig_winner_bot == repl_winner_bot:
                category = "both_bot"
                both_won_by_bot = orig_winner_bot
            else:
                category = "split"

    result: dict[str, Any] = {
        "category": category,
        "both_won_by_seat": both_won_by_seat,
        "both_won_by_bot": both_won_by_bot,
        "same_digest": same_digest,
        "original_winner_seat": orig_winner_seat,
        "original_winner_bot": orig_winner_bot,
        "replay_winner_seat": repl_winner_seat,
        "replay_winner_bot": repl_winner_bot,
    }
    if replay_error is not None:
        result["replay_error"] = replay_error
    return result


def _empty_bucket(*, bot_names: tuple[str, str] | None = None) -> dict[str, Any]:
    bucket: dict[str, Any] = {
        "games": 0,
        "both_p0": 0,
        "both_p1": 0,
        "both_same_bot": 0,
        "split": 0,
        "draws": 0,
        "forfeits": 0,
        "halts": 0,
        "truncations": 0,
        "failed_replays": 0,
        "digest_matches": 0,
        "digest_mismatches": 0,
    }
    if bot_names is not None:
        first, second = bot_names
        bucket["both_by_bot"] = {} if first == second else {first: 0, second: 0}
    return bucket


def _record_bucket(bucket: dict[str, Any], comparison: dict[str, Any]) -> None:
    bucket["games"] += 1
    category = comparison["category"]
    if category != "failed_replay":
        if comparison["same_digest"]:
            bucket["digest_matches"] += 1
        else:
            bucket["digest_mismatches"] += 1
    if category == "failed_replay":
        bucket["failed_replays"] += 1
    elif category == "halted":
        bucket["halts"] += 1
    elif category == "truncated":
        bucket["truncations"] += 1
    elif category == "forfeit":
        bucket["forfeits"] += 1
    elif category == "draw":
        bucket["draws"] += 1
    elif category == "split":
        bucket["split"] += 1
    else:
        seat = comparison["both_won_by_seat"]
        if seat == "p0":
            bucket["both_p0"] += 1
        elif seat == "p1":
            bucket["both_p1"] += 1
        bot = comparison["both_won_by_bot"]
        if bot is not None:
            bucket["both_same_bot"] += 1
            if "both_by_bot" in bucket and bot in bucket["both_by_bot"]:
                bucket["both_by_bot"][bot] += 1


def _canonical_bot_pair(
    row: LedgerRow,
    bot_order: Mapping[str, int],
) -> tuple[str, str]:
    first, second = row.seats[0].name, row.seats[1].name
    if bot_order.get(first, len(bot_order)) <= bot_order.get(second, len(bot_order)):
        return (first, second)
    return (second, first)


def build_replay_row(
    pair: PairedGame,
    *,
    same_seats: bool,
) -> dict[str, Any]:
    """One canonical JSONL row for ``replays.jsonl``, explicitly marked as an unrated diagnostic."""
    comparison = classify_pair(
        pair.original,
        pair.replay,
        same_seats=same_seats,
        replay_error=pair.replay_error,
    )
    orig_seats = {seat.seat: seat.name for seat in pair.original.seats}
    if pair.replay is not None:
        repl_seats = {seat.seat: seat.name for seat in pair.replay.seats}
    elif same_seats:
        repl_seats = dict(orig_seats)
    else:
        repl_seats = {"p0": orig_seats["p1"], "p1": orig_seats["p0"]}

    return {
        "schema": ROW_SCHEMA,
        "diagnostic": DIAGNOSTIC_NAME,
        "rated": False,
        "mode": "same_seats" if same_seats else "swapped_seats",
        "agent_seed_policy": AGENT_SEED_POLICY,
        "game_index": pair.original.game_index,
        "game_id": pair.original.game_id,
        "matchup_index": pair.original.matchup_index,
        "pair_index": pair.original.pair_index,
        "pair_slot": pair.original.pair_slot,
        "deck": _deck_label(pair.original.decks),
        "decks": [deck.to_json() for deck in pair.original.decks],
        "original_seats": orig_seats,
        "replay_seats": repl_seats,
        "original": pair.original.to_json(),
        "replay": None if pair.replay is None else pair.replay.to_json(),
        "comparison": comparison,
    }


def summarize_pairs(
    pairs: Sequence[PairedGame],
    *,
    same_seats: bool,
    bot_order: Mapping[str, int] | None = None,
    source: dict[str, Any] | None = None,
    replay_engine: dict[str, Any] | None = None,
    selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate plain per-comparison, per-deck, and overall counts across ``pairs``."""
    order = {} if bot_order is None else dict(bot_order)
    totals = _empty_bucket()
    original_classes = {"natural_win": 0, "draw": 0, "forfeit": 0, "halted": 0, "truncated": 0}
    replay_classes = {"natural_win": 0, "draw": 0, "forfeit": 0, "halted": 0, "truncated": 0, "failed": 0}

    overall_decks: dict[tuple[LedgerDeck, LedgerDeck], dict[str, Any]] = {}
    comp_totals: dict[tuple[str, str], dict[str, Any]] = {}
    comp_decks: dict[tuple[str, str], dict[tuple[LedgerDeck, LedgerDeck], dict[str, Any]]] = {}

    for pair in pairs:
        comparison = classify_pair(
            pair.original,
            pair.replay,
            same_seats=same_seats,
            replay_error=pair.replay_error,
        )
        _record_bucket(totals, comparison)
        original_classes[_side_classification(pair.original)] += 1
        replay_classes[_side_classification(pair.replay)] += 1

        deck_key = pair.original.decks
        if deck_key not in overall_decks:
            overall_decks[deck_key] = {
                "deck": _deck_label(pair.original.decks),
                "decks": [deck.to_json() for deck in pair.original.decks],
                **_empty_bucket(),
            }
        _record_bucket(overall_decks[deck_key], comparison)

        comp_key = _canonical_bot_pair(pair.original, order)
        if comp_key not in comp_totals:
            comp_totals[comp_key] = _empty_bucket(bot_names=comp_key)
            comp_decks[comp_key] = {}
        _record_bucket(comp_totals[comp_key], comparison)

        if deck_key not in comp_decks[comp_key]:
            comp_decks[comp_key][deck_key] = {
                "deck": _deck_label(pair.original.decks),
                "decks": [deck.to_json() for deck in pair.original.decks],
                **_empty_bucket(bot_names=comp_key),
            }
        _record_bucket(comp_decks[comp_key][deck_key], comparison)

    sorted_comps = sorted(
        comp_totals,
        key=lambda pair_key: (
            order.get(pair_key[0], len(order)),
            order.get(pair_key[1], len(order)),
            pair_key[0],
            pair_key[1],
        ),
    )

    comparisons = [
        {
            "bots": [comp_key[0], comp_key[1]],
            "self_play": comp_key[0] == comp_key[1],
            "totals": comp_totals[comp_key],
            "by_deck": list(comp_decks[comp_key].values()),
        }
        for comp_key in sorted_comps
    ]

    totals_block = {
        **totals,
        "original_classifications": original_classes,
        "replay_classifications": replay_classes,
    }

    return {
        "schema": SUMMARY_SCHEMA,
        "diagnostic": DIAGNOSTIC_NAME,
        "rated": False,
        "mode": "same_seats" if same_seats else "swapped_seats",
        "agent_seed_policy": AGENT_SEED_POLICY,
        "source": {} if source is None else source,
        "replay_engine": replay_engine,
        "selection": {} if selection is None else selection,
        "totals": totals_block,
        "comparisons": comparisons,
        "by_deck": list(overall_decks.values()),
    }


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|")


def _comparison_table(comp: dict[str, Any]) -> list[str]:
    bot_a, bot_b = comp["bots"]
    self_play = comp["self_play"]
    if self_play:
        headers = [
            "Deck", "Games", "Both p0", "Both p1", "Split",
            "Draws", "Forfeits", "Halts", "Truncations", "Failed",
        ]
    else:
        headers = [
            "Deck", "Games", "Both p0", "Both p1",
            f"Both {_md_escape(bot_a)}", f"Both {_md_escape(bot_b)}",
            "Split", "Draws", "Forfeits", "Halts", "Truncations", "Failed",
        ]
    align = ["---", *(["---:"] * (len(headers) - 1))]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
    ]

    def row_cells(label: str, bucket: dict[str, Any], *, bold: bool = False) -> list[str]:
        if self_play:
            values = [
                label,
                str(bucket["games"]),
                str(bucket["both_p0"]),
                str(bucket["both_p1"]),
                str(bucket["split"]),
                str(bucket["draws"]),
                str(bucket["forfeits"]),
                str(bucket["halts"]),
                str(bucket["truncations"]),
                str(bucket["failed_replays"]),
            ]
        else:
            by_bot = bucket["both_by_bot"]
            values = [
                label,
                str(bucket["games"]),
                str(bucket["both_p0"]),
                str(bucket["both_p1"]),
                str(by_bot[bot_a]),
                str(by_bot[bot_b]),
                str(bucket["split"]),
                str(bucket["draws"]),
                str(bucket["forfeits"]),
                str(bucket["halts"]),
                str(bucket["truncations"]),
                str(bucket["failed_replays"]),
            ]
        if bold:
            return [f"**{value}**" for value in values]
        return values

    for deck_row in comp["by_deck"]:
        lines.append("| " + " | ".join(row_cells(_md_escape(deck_row["deck"]), deck_row)) + " |")
    lines.append("| " + " | ".join(row_cells("Total", comp["totals"], bold=True)) + " |")
    return lines


def _overall_table(summary: dict[str, Any]) -> list[str]:
    headers = [
        "Deck", "Games", "Both p0", "Both p1", "Both same bot",
        "Split", "Draws", "Forfeits", "Halts", "Truncations", "Failed",
    ]
    align = ["---", *(["---:"] * (len(headers) - 1))]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
    ]

    def row_cells(label: str, bucket: dict[str, Any], *, bold: bool = False) -> list[str]:
        values = [
            label,
            str(bucket["games"]),
            str(bucket["both_p0"]),
            str(bucket["both_p1"]),
            str(bucket["both_same_bot"]),
            str(bucket["split"]),
            str(bucket["draws"]),
            str(bucket["forfeits"]),
            str(bucket["halts"]),
            str(bucket["truncations"]),
            str(bucket["failed_replays"]),
        ]
        if bold:
            return [f"**{value}**" for value in values]
        return values

    for deck_row in summary["by_deck"]:
        lines.append("| " + " | ".join(row_cells(_md_escape(deck_row["deck"]), deck_row)) + " |")
    lines.append("| " + " | ".join(row_cells("Total", summary["totals"], bold=True)) + " |")
    return lines


def render_markdown(summary: dict[str, Any]) -> str:
    """Render a concise Markdown report with totals and per-deck tables."""
    mode = summary["mode"]
    mode_text = "same seats (determinism self-check)" if mode == "same_seats" else "swapped seats"
    totals = summary["totals"]
    source = summary.get("source") or {}
    lines = [
        "# Deal-Swap Replay Summary (Unrated Diagnostic)",
        "",
        f"- Mode: {mode_text}",
        "- Agent seeds: seat seed (each bot receives the original game's seed for the seat it plays in the replay)",
    ]
    if source.get("run_dir"):
        fmt = source.get("format", "unknown")
        commitment = source.get("commitment", "")
        prefix = commitment[:12] if commitment else "unknown"
        lines.append(f"- Source run: `{source['run_dir']}` (format `{fmt}`, commitment `{prefix}`)")
    lines.append(f"- Selected games: {totals['games']}")
    lines.append("- Ratings: none (unrated diagnostic; published run files are unchanged)")
    if mode == "same_seats":
        lines.append(
            f"- Digest check: {totals['digest_matches']}/{totals['games']} matched "
            f"({totals['digest_mismatches']} mismatched, {totals['failed_replays']} failed); "
            "under --same-seats one decisive game counts in both a seat column and a bot column, "
            "so those columns overlap and do not sum to the game count"
        )
    lines.append("")

    comparisons = summary["comparisons"]
    if len(comparisons) > 1:
        lines.append("## All selected games")
        lines.append("")
        lines.extend(_overall_table(summary))
        lines.append("")

    for comp in comparisons:
        bot_a, bot_b = comp["bots"]
        lines.append(f"## {_md_escape(bot_a)} vs {_md_escape(bot_b)}")
        lines.append("")
        lines.extend(_comparison_table(comp))
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Runner entry point
# ---------------------------------------------------------------------------


def run_deal_swap(
    run_dir: Path,
    *,
    out_dir: Path,
    matchup: tuple[str, str] | None = None,
    games: Sequence[int] | None = None,
    workers: int | None = None,
    same_seats: bool = False,
    placement: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> DealSwapResult:
    """Replay selected games from ``run_dir`` into ``out_dir`` with seats swapped (or unchanged under ``same_seats``)."""
    run_path = Path(run_dir)
    out_path = Path(out_dir)
    out_existed_before = _check_out_dir(out_path, run_path)

    published = load_published_run(run_path)
    chosen = select_games(published, matchup=matchup, games=games)

    if workers is not None and (type(workers) is not int or not 1 <= workers <= MAX_WORKERS):
        raise ValueError(f"--workers must be an integer from 1 through {MAX_WORKERS}")

    active_bot_names = {
        spec.name
        for index in chosen
        for _, spec in published.contexts[index].seat_specs
    }
    active_matchups = tuple(dict.fromkeys(_slot0_pair(published.contexts[index]) for index in chosen))
    raw_active = _active_subconfig(
        published.config,
        active_bot_names,
        active_matchups,
        resolved_mulligan=published.resolved_mulligan,
    )
    _refuse_hosted_entrants(raw_active.bots)

    refusals = isolation_refusals(raw_active)
    if refusals:
        raise TournamentError("; ".join(refusals))

    env = os.environ if environ is None else environ
    active_config = _resolve_active_config(raw_active, published.run_dir, environ=env)
    _refuse_hosted_entrants(active_config.bots)

    # Verify every active bot's current bot_id (including checkpoint sha256) matches the published run.
    entries_list = runner.registry_entries(raw_active, active_config)
    entries = {entry.name: entry for entry in entries_list}
    for name, entry in entries.items():
        expected_entry = published.registry[name]
        if entry.bot_id != expected_entry.bot_id:
            raise TournamentError(
                f"bot {name!r} identity mismatch: current bot_id {entry.bot_id} does not match "
                f"published bot_id {expected_entry.bot_id} in {store.REGISTRY_NAME}"
            )

    # Lazy import keeps arena modules independent of bench at module load time (R3-4).
    from ..bench import run as bench_run

    # Verify evaluation_engine_identity / bot evaluation_identity and pin all launch files.
    _, launch_files = bench_run._launch_files(active_config)
    verify_files(launch_files)

    # Seed EnginePin with the published manifest's engine identity so any mismatch stops preflight up front.
    pin = EnginePin()
    pin.check(published.expected_engine)
    setup = preflight(active_config, published.run_secret, pin=pin)

    active_by_name = {spec.name: spec for spec in active_config.bots}
    replay_contexts: list[GameContext] = []
    for index in chosen:
        orig_ctx = published.contexts[index]
        p0_spec = active_by_name[orig_ctx.seat_specs[0][1].name]
        p1_spec = active_by_name[orig_ctx.seat_specs[1][1].name]
        seat_specs = (
            (("p0", p0_spec), ("p1", p1_spec))
            if same_seats
            else (("p0", p1_spec), ("p1", p0_spec))
        )
        replay_contexts.append(dataclasses.replace(orig_ctx, seat_specs=seat_specs))

    requested_workers = published.config.workers if workers is None else workers
    plan_config = dataclasses.replace(active_config, workers=requested_workers)
    active_positions = [
        active_matchups.index(_slot0_pair(published.contexts[index])) * (2 * plan_config.pairs_per_matchup)
        + 2 * published.contexts[index].pair_index
        + published.contexts[index].pair_slot
        for index in chosen
    ]
    note = (
        bench_run._recorded_placement(published.run_dir, published.manifest, env)
        if placement is None
        else placement
    )

    # Strip operator engine-recording env vars during planning so qualification never writes outside --out.
    plan_env = {
        key: value
        for key, value in env.items()
        if key not in (engine_records.CONFIG_ENV, engine_records.HASH_ENV)
    }

    resolved_out, created_dirs = _create_out_dir(out_path, existed_before=out_existed_before)
    owned_dirs: list[Path] = []
    owned_files: list[Path] = []
    try:
        plan_root = Path(tempfile.mkdtemp(prefix=".deal-swap-plan-", dir=resolved_out))
        owned_dirs.append(plan_root)
        allocation = bench_run.plan_for(
            plan_config,
            placement=note,
            evidence=plan_root / bench_run.EVIDENCE_NAME,
            volumes={"run_dir": plan_root},
            files=launch_files,
            games=active_positions,
            environ=plan_env,
        )
        plan_cleanup_errors: list[str] = []
        _remove_tree(plan_root, plan_cleanup_errors)
        if plan_cleanup_errors:
            raise store.StoreError(
                f"failed to remove temporary planning directory {plan_root}: {'; '.join(plan_cleanup_errors)}"
            )
        owned_dirs.remove(plan_root)

        verify_files(launch_files)
        effective_workers = min(
            allocation.workers,
            resource_bound(usable_cpus(), active_config.per_game_cores()),
            max(1, len(chosen)),
        )

        result = runner.play_games(
            active_config,
            setup,
            replay_contexts,
            run_secret=published.run_secret,
            entries=entries,
            workers=effective_workers,
            stop_on_violation=False,
            launch_files=launch_files,
            recording=None,
        )
        verify_files(launch_files)
        if isinstance(result.error, KeyboardInterrupt):
            raise result.error

        outcomes_by_index: dict[int, runner.GameOutcome] = {}
        errors_by_index: dict[int, str] = {}
        for outcome in result.outcomes:
            index = outcome.row.game_index
            identity = EngineIdentity.from_json(outcome.engine)
            try:
                pin.check(identity)
            except TournamentError as exc:
                errors_by_index[index] = str(exc)
                continue
            orig_row = published.ledger[index]
            if outcome.row.engine != orig_row.engine:
                errors_by_index[index] = (
                    f"game {index} replay engine provenance {outcome.row.engine} differs from "
                    f"original {orig_row.engine}"
                )
                continue
            outcomes_by_index[index] = outcome

        if result.error is not None:
            detail = f"{type(result.error).__name__}: {result.error}"
            for index in chosen:
                if index not in outcomes_by_index and index not in errors_by_index:
                    errors_by_index[index] = detail

        pairs: list[PairedGame] = []
        for index in chosen:
            orig_row = published.ledger[index]
            outcome = outcomes_by_index.get(index)
            if outcome is not None:
                pairs.append(
                    PairedGame(
                        original=orig_row,
                        replay=outcome.row,
                        diagnostics=outcome.diagnostics,
                    )
                )
            else:
                pairs.append(
                    PairedGame(
                        original=orig_row,
                        replay=None,
                        replay_error=errors_by_index.get(index, "replay did not produce a result"),
                    )
                )

        bot_order = {spec.name: position for position, spec in enumerate(published.config.bots)}
        run_meta = published.manifest.get("run") if isinstance(published.manifest.get("run"), dict) else {}
        secrets_meta = published.manifest.get("secrets") if isinstance(published.manifest.get("secrets"), dict) else {}
        source = {
            "run_dir": str(published.run_dir),
            "format": published.config.format,
            "benchmark_id": run_meta.get("benchmark_id"),
            "run_label": run_meta.get("label"),
            "run_status": run_meta.get("status"),
            "run_rated": run_meta.get("rated"),
            "commitment": secrets_meta.get("commitment"),
            "engine": published.manifest.get("engine"),
        }
        selection = {
            "matchup": None if matchup is None else [matchup[0], matchup[1]],
            "games_selected": len(chosen),
            "game_indices": chosen,
            "workers": effective_workers,
        }
        summary = summarize_pairs(
            pairs,
            same_seats=same_seats,
            bot_order=bot_order,
            source=source,
            replay_engine=setup.engine.to_json(),
            selection=selection,
        )
        markdown = render_markdown(summary)

        replays_path = resolved_out / REPLAYS_NAME
        try:
            with replays_path.open("xb"):
                pass
        except FileExistsError as exc:
            raise store.StoreError(
                f"output file already exists (concurrent invocation): {replays_path}"
            ) from exc
        owned_files.append(replays_path)

        diagnostics_path = resolved_out / store.DIAGNOSTICS_NAME
        diagnostics_owned = False
        for pair in pairs:
            store.append_ledger_row(replays_path, build_replay_row(pair, same_seats=same_seats))
            if pair.diagnostics:
                if not diagnostics_owned:
                    try:
                        with diagnostics_path.open("x", encoding="ascii", newline="\n"):
                            pass
                    except FileExistsError as exc:
                        raise store.StoreError(
                            f"output file already exists (concurrent invocation): {diagnostics_path}"
                        ) from exc
                    owned_files.append(diagnostics_path)
                    diagnostics_owned = True
                store.append_diagnostics(diagnostics_path, pair.original.game_id, pair.diagnostics)

        summary_json_path = resolved_out / SUMMARY_JSON_NAME
        summary_md_path = resolved_out / SUMMARY_MD_NAME
        for target in (summary_json_path, summary_md_path):
            if target.exists() or _is_link_or_reparse(target):
                raise store.StoreError(f"output file already exists (concurrent invocation): {target}")
            owned_files.append(target.with_name(target.name + ".tmp"))
            owned_files.append(target)
        store.write_json_atomic(summary_json_path, summary)
        store.write_bytes_atomic(summary_md_path, markdown.encode("utf-8"))
    except BaseException as exc:
        _rollback_owned(
            owned_files=owned_files,
            owned_dirs=owned_dirs,
            created_dirs=created_dirs,
            cause=exc,
        )
        raise

    return DealSwapResult(
        out_dir=out_path,
        replays_path=out_path / REPLAYS_NAME,
        summary_json_path=out_path / SUMMARY_JSON_NAME,
        summary_md_path=out_path / SUMMARY_MD_NAME,
        summary=summary,
        markdown=markdown,
        failed_replays=summary["totals"]["failed_replays"],
    )

"""Benchmark definitions: ``benchmarks/<id>/benchmark.json`` and its runs.

A benchmark is a folder. Its ``benchmark.json`` (schema
``spellbench-benchmark/v2``) names the engine, the deck pool that every
matchup rotates through, the clocks, caps and declared resources (spec
11.4), and the bot roster with how the site shows each bot. Each run is a
published tournament directory ``runs/<YYYY-MM-DD>[-N]/``: the first run of
a day has no suffix, later ones ``-2``, ``-3``, and so on. The site shows the
latest published run.

Benchmarks fix their information rules (spec 12.2): the opponent's decklist
is visible, since both seats of a rotating pool play the same list (an
``all_pairs`` benchmark, which plays every pool deck pairing, shows it too
unless it declares ``opponent_decklist: "hidden"``, the one rule a
definition may change, and only with ``all_pairs``); the
mulligan is ``auto``, London where the engine supports it and none
otherwise; and the host assigns the start to seat ``p0``, since
seat-swapped pairs already balance play and draw. The probe stays off (spec
9.7, 12.2). Every benchmark rotates a deck pool: fixed-deck benchmarks (spec
15) are reserved in protocol v2.0.

Machine-specific paths stay out of the repo: engine command parts, bot
command parts and checkpoint strings may hold ``${NAME}`` placeholders,
resolved at run time from the environment or the git-ignored
``benchmarks/local.json`` (the environment wins).

Every input is strict: unknown fields are errors, and each error names the
offending field. A protocol v1 definition, or a v1 field, is refused with
the name of its v2 replacement. A definition that parses gives an arena
config (:meth:`Benchmark.tournament_config`) that the arena accepts.

A reference-panel benchmark may add ``ladder``: its ``opponent_panel`` is
then the rungs in rating order, each rung plays the rungs within ``band``
places, and every other roster bot plays only the rungs listed for it in
``entrants``. On a ladder, every engine or bot command part holding a
placeholder must resolve to a regular file, so its bytes are fingerprinted:
a setting that changes play goes in the definition or in a file.

``excluded_runs`` lists published runs, each with a reason, that a failed
validity rule keeps out of preparation, snapshots and the board. Their files
stay published.

``validity`` names the board's validity unit (``arena/validity.py``): the
share of each block's scheduled games that must end natural and sit in
complete seat-swapped pairs, and the share per bot and per ordered deck
pairing. It is part of every run's config, so changing it is a new
evaluation. A run of such a board publishes the verdict and its tables in
its manifest; a failing run stays published, is not rated, and is excluded
by its own record (:func:`excluded_runs`), with no hand-typed entry.

``deck_slices: false`` publishes no per-deck bot ratings (the leaderboard's
``slices.deck``). The default publishes them. ``scoped_deck_notes: true``
distinguishes the deck grid from bot ratings in leaderboard notes. Omission
keeps published runs and snapshots byte-for-byte reproducible.

``bootstrap_unit: "deck"`` (a rotating_pool board only) makes the
leaderboard's rating and matchup score intervals resample pool decks, each
with all its pairs, instead of seat-swapped pairs (the default, "pair").

``deferred_entrants`` lists ladder entrants that stay in the roster while
``bench prepare`` schedules none of their blocks: the board shows each as
pending until a later definition takes it off the list. The file that
``bench prepare`` writes is then the committed file, with no hand edit.

``export_blocks`` gives a ladder a second set of evaluation conditions for
the blocks of the bots it lists: its own ``evaluation_version``, engine
command, ``extensions`` and engine inputs (``bench prepare`` writes its
``evaluation_engine_identity``). Every other block keeps the board's own
conditions and version, so its published blocks stay selected. A run plays
one form: ``tournament_config`` writes a schedule of export blocks with the
export conditions at the top level, a schedule of other blocks with the
board's own, and refuses a schedule that mixes them.
"""

from __future__ import annotations

import copy
import datetime
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .._schema import EXTENSION_KEY_RE
from ..arena import store
from ..arena.config import (
    CONFIG_SCHEMA,
    CORE_ACCOUNTING,
    DEFAULT_BOOTSTRAP_REPLICATES,
    DEFAULT_LIMITS,
    DEFAULT_RESOURCES,
    DEFAULT_TIME_CONTROL,
    DEFAULT_WORKERS,
    BASE_FORM,
    EXPORT_FORM,
    MAX_WORKERS,
    DeckSpec,
    ExportBlocks,
    Ladder,
    TournamentConfig,
    TournamentError,
    ValidityUnit,
    ladder_pairs,
    parse_export_blocks,
    parse_ladder,
)
from ..errors import MalformedJsonError, ValidationError
from ..messages import Limits, Resources, TimeControl
from ..wire import MAX_JSON_INT, strict_json_loads

BENCHMARK_SCHEMA = "spellbench-benchmark/v2"
PROPOSED_SCHEMA = "spellbench-proposed-benchmarks/v1"
ANCHOR_BOT = "uniform"
BENCHMARK_FILE = "benchmark.json"
PROPOSED_FILE = "proposed.json"
LOCAL_VALUES_FILE = "local.json"
RUNS_DIR = "runs"
PLACEHOLDER_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Use with fullmatch: a date, then no suffix (a day's first run) or a suffix of 2 or more.
RUN_NAME_PATTERN = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:-([2-9]|[1-9][0-9]+))?")

_V1_SCHEMA = "spellbench-benchmark/v1"
_ROTATING_POOL = "rotating_pool"
_FIXED_DECK = "fixed_deck"
_ALL_PAIRS = "all_pairs"  # every pool deck pairing, not only mirrors
_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REQUIRED_FIELDS = (
    "schema",
    "id",
    "title",
    "summary",
    "format",
    "engine",
    "deck_pool",
    "pairs_per_deck",
    "stats_seed",
    "bots",
)
_OPTIONAL_FIELDS = (
    "opponent_panel",
    "evaluation_version",
    "evaluation_targets",
    "evaluation_matchups",
    "evaluation_engine_identity",
    "evaluation_engine_inputs",
    "excluded_runs",
    "ladder",
    "pairing",
    "opponent_decklist",
    "validity",
    "deck_slices",
    "scoped_deck_notes",
    "publish_deck_pool",
    "bootstrap_unit",
    "deferred_entrants",
    "export_blocks",
    "extensions",
    "native_id_audits",
    "time_control",
    "limits",
    "resources",
    "bootstrap_replicates",
    "workers",
    "core_accounting",
    "qualification_budget_percent",
    "qualification_worker_selection",
    "qualification_sample",
    "job_storage_budget",
)
# Protocol v1 fields and the v2 field that replaces each (spec 11.4: the clocks are time_control).
_V1_FIELDS = {
    "base_seed": "stats_seed",
    "choose_timeout_ms": "time_control.max_decision_ms",
    "startup_timeout_ms": "time_control.startup_ms",
}
# The information rules every benchmark plays (spec 12.2; the rules object of the arena config).
_RULES = {
    "opponent_decklist": "visible",
    "mulligan": "auto",
    "starting_player": "host_assigned",
    "starting_seat": "p0",
}
# The tournament directory of the config a definition is checked with; any run name would do.
_CHECK_DIR = f"{RUNS_DIR}/check"


class BenchmarkError(ValueError):
    """A benchmark definition, a local value, or a run name is invalid."""


@dataclass(frozen=True)
class BotDisplay:
    label: str
    author: str
    description: str
    url: str | None


@dataclass(frozen=True)
class BenchmarkBot:
    name: str
    entry: dict[str, Any]  # the arena bot entry as written, without "display"
    display: BotDisplay


@dataclass(frozen=True)
class Benchmark:
    """A parsed ``benchmark.json``; the optional fields hold the arena's defaults when absent.

    ``workers`` is the most workers a run may use: the throughput guard
    chooses the count up to it.
    """

    id: str
    title: str
    summary: str
    format: str
    engine_name: str
    engine_command: tuple[str, ...]
    deck_pool: tuple[DeckSpec, ...]
    pairs_per_deck: int
    stats_seed: int
    extensions: tuple[str, ...]
    native_id_audits: dict[str, str]
    time_control: TimeControl
    limits: Limits
    resources: Resources
    bootstrap_replicates: int
    workers: int
    bots: tuple[BenchmarkBot, ...]
    qualification_budget_percent: int | None = None
    qualification_worker_selection: str = "busy"
    qualification_sample: tuple[int, ...] = ()
    job_storage_budget: dict[str, int] | None = None
    opponent_panel: tuple[str, ...] = ()
    evaluation_version: str | None = None
    evaluation_targets: tuple[str, ...] | None = None
    evaluation_matchups: tuple[tuple[str, str], ...] | None = None
    evaluation_engine_identity: str | None = None
    evaluation_engine_inputs: tuple[str, ...] = ()
    core_accounting: str = "concurrent"
    ladder: Ladder | None = None
    excluded_runs: tuple[tuple[str, str], ...] = ()  # (run name, reason)
    pairing: str = _ROTATING_POOL  # rotating_pool plays pool mirrors; all_pairs plays every pool deck pairing
    opponent_decklist: str = "visible"  # "hidden" only with all_pairs (spec 12.2): game_start.opponent_deck is null
    validity: ValidityUnit | None = None  # the board's validity unit (arena/validity.py); None names none
    deck_slices: bool = True  # False publishes no per-deck bot ratings
    bootstrap_unit: str = "pair"  # "deck": the leaderboard intervals resample pool decks (rotating_pool only)
    deferred_entrants: tuple[str, ...] = ()  # ladder entrants bench prepare does not schedule yet
    export_blocks: ExportBlocks | None = None  # the second set of conditions, for the blocks of the bots it lists
    scoped_deck_notes: bool = False
    publish_deck_pool: bool = False  # Offer the inline pool for download while the board awaits a run.

    def check_qualification_sample(self) -> None:
        """Validate only when preparing or launching a schedule. A stale definition
        must still load for recovery, including the reveal of an old commitment.
        """
        if not self.qualification_sample:
            return
        config = TournamentConfig.from_json(self.tournament_config(_CHECK_DIR))
        # The schedule numbers games from zero and plays both seats for every pair.
        games = 2 * config.pairs_per_matchup * len(config.scheduled_pairs())
        for index in self.qualification_sample:
            if index >= games:
                raise BenchmarkError(
                    f"benchmark.qualification_sample: index {index} is outside the {games} scheduled games. "
                    "Remove the sample or choose zero-based indices for this schedule."
                )

    def qualification_rules(self):
        from ..arena.qualification import current_rules
        rules = current_rules()
        return replace(rules, budget_percent=self.qualification_budget_percent or rules.budget_percent,
                       worker_selection=self.qualification_worker_selection)

    def bot(self, name: str) -> BenchmarkBot | None:
        """The roster bot named ``name``, or None."""
        for bot in self.bots:
            if bot.name == name:
                return bot
        return None

    def tournament_config(self, tournament_dir: str) -> dict[str, Any]:
        """A fresh arena config (v2) for one run: every matchup rotates the pool, no self-play.

        Every field is written out, so the arena plays the benchmark's
        values, never its own defaults; the rules are the fixed benchmark
        rules (spec 12.2).
        """
        document = {
            "schema": CONFIG_SCHEMA,
            "tournament_dir": tournament_dir,
            "format": self.format,
            "deck_pool": [deck.to_json() for deck in self.deck_pool],
            "engine": {"command": list(self.engine_command)},
            "bots": [copy.deepcopy(bot.entry) for bot in self.bots],
            "pairs_per_matchup": self.pairs_per_deck * len(self.deck_pool),
            "stats_seed": self.stats_seed,
            "rules": {**_RULES, "opponent_decklist": self.opponent_decklist},
            "extensions": list(self.extensions),
            "native_id_audits": dict(self.native_id_audits),
            "time_control": self.time_control.to_json(),
            "limits": self.limits.to_json(),
            "resources": self.resources.to_json(),
            "bootstrap_replicates": self.bootstrap_replicates,
            "workers": self.workers,
            "rating_anchor": ANCHOR_BOT,
            "include_self_play": False,
        }
        if self.core_accounting != "concurrent":
            document["core_accounting"] = self.core_accounting
        if self.pairing == _ALL_PAIRS:
            document["deck_pairing"] = _ALL_PAIRS
        if self.validity is not None:
            document["validity"] = self.validity.to_json()
        if not self.deck_slices:
            document["deck_slices"] = False
        if self.scoped_deck_notes:
            document["scoped_deck_notes"] = True
        if self.bootstrap_unit != "pair":
            document["bootstrap_unit"] = self.bootstrap_unit
        if self.opponent_panel:
            targets = {bot.name for bot in self.bots} if self.evaluation_targets is None else set(self.evaluation_targets)
            active = set(self.opponent_panel) | targets | {ANCHOR_BOT}
            document["bots"] = [bot for bot in document["bots"] if bot["name"] in active]
            names = [bot["name"] for bot in document["bots"]]
            # Targets outside the panel play every reference. Reference calibration is cheap and is only
            # repeated when preparation selects a reference, or on the initial full-panel evaluation.
            # A ladder plays only its scheduled matchups: rungs within the band, entrants their listed rungs.
            scheduled = None if self.ladder is None else ladder_pairs(self.opponent_panel, self.ladder)
            document["matchups"] = [[a, b] for i, a in enumerate(names) for b in names[i + 1:]
                if (a in self.opponent_panel or b in self.opponent_panel)
                and (a in targets or b in targets)
                and (scheduled is None or frozenset((a, b)) in scheduled)]
            if self.evaluation_matchups is not None:
                # One shard of the evaluation: a committed run plays these blocks only, and compose joins the
                # shards' blocks like any other sources.
                wanted = {frozenset(pair) for pair in self.evaluation_matchups}
                outside = wanted - {frozenset(pair) for pair in document["matchups"]}
                if outside:
                    raise BenchmarkError("benchmark.evaluation_matchups: " + ", ".join(
                        " vs ".join(sorted(pair)) for pair in sorted(outside, key=sorted))
                        + " is not a missing panel matchup of the evaluation targets")
                document["matchups"] = [pair for pair in document["matchups"] if frozenset(pair) in wanted]
                playing = {name for pair in document["matchups"] for name in pair}
                document["bots"] = [bot for bot in document["bots"]
                                    if bot["name"] in playing | set(self.opponent_panel) | {ANCHOR_BOT}]
            document["opponent_panel"] = list(self.opponent_panel)
            if self.ladder is not None:
                active = {bot["name"] for bot in document["bots"]}
                document["ladder"] = Ladder(self.ladder.band, {name: rungs for name, rungs in self.ladder.entrants.items()
                                                               if name in active}).to_json()
            document["evaluation_version"] = self.evaluation_version
            if self.evaluation_engine_identity is not None:
                document["evaluation_engine_identity"] = self.evaluation_engine_identity
            if self.evaluation_engine_inputs:
                document["evaluation_engine_inputs"] = list(self.evaluation_engine_inputs)
            if self.export_blocks is not None:
                self._write_form(document)
        return document

    def _write_form(self, document: dict[str, Any]) -> None:
        """Give ``document`` its form. The whole board (no ``evaluation_matchups``: a snapshot's config) keeps the
        board's own conditions and carries ``export_blocks`` for the listed bots it holds. A schedule
        (``evaluation_matchups``: the config of a run) is one form: export blocks alone get the export conditions
        at the top level, other blocks alone keep the board's, and a mix is refused here, which is before
        ``bench commit`` makes a commitment."""
        export = self.export_blocks
        assert export is not None
        if self.evaluation_matchups is None:
            held = {bot["name"] for bot in document["bots"]}
            kept = tuple(name for name in export.bots if name in held)
            if kept:
                document["export_blocks"] = replace(export, bots=kept).to_json()
            return
        forms = {EXPORT_FORM if set(pair) & set(export.bots) else BASE_FORM for pair in document["matchups"]}
        if len(forms) > 1:
            raise BenchmarkError(
                "benchmark.evaluation_matchups: mixes blocks of the export form (with "
                + ", ".join(export.bots) + ") and of the base form; a run plays one form. Defer the entrants of "
                "one form (deferred_entrants), run the other, then prepare again")
        if forms == {EXPORT_FORM}:
            document["engine"] = {"command": list(export.engine_command)}
            document["extensions"] = list(export.extensions)
            document["evaluation_version"] = export.evaluation_version
            for key, value in (("evaluation_engine_identity", export.evaluation_engine_identity),
                               ("evaluation_engine_inputs", list(export.evaluation_engine_inputs))):
                if value:
                    document[key] = value
                else:
                    document.pop(key, None)


@dataclass(frozen=True)
class ProposedBenchmark:
    title: str
    summary: str
    needs: str


# ---------------------------------------------------------------------------
# Field checks
# ---------------------------------------------------------------------------


def _object(value: Any, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BenchmarkError(f"{context}: must be an object")
    return value


def _check_fields(value: dict[str, Any], context: str, required: Iterable[str], optional: Iterable[str] = ()) -> None:
    missing = set(required) - set(value)
    extra = set(value) - set(required) - set(optional)
    if missing or extra:
        raise BenchmarkError(f"{context}: fields mismatch: missing={sorted(missing)} extra={sorted(extra)}")


def _string(value: Any, context: str) -> str:
    if type(value) is not str or not value:
        raise BenchmarkError(f"{context}: must be a nonempty string")
    return value


def _strings(value: Any, context: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or any(type(item) is not str or not item for item in value):
        raise BenchmarkError(f"{context}: must be a nonempty list of nonempty strings")
    return tuple(value)


def _integer(value: Any, context: str, *, minimum: int, maximum: int = MAX_JSON_INT) -> int:
    # type() rather than isinstance(): a boolean is not an integer here.
    if type(value) is not int or not minimum <= value <= maximum:
        bound = "2^53 - 1" if maximum == MAX_JSON_INT else str(maximum)
        raise BenchmarkError(f"{context}: must be an integer in [{minimum}, {bound}]")
    return value


def _has_control_character(text: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in text)


def _display_text(value: Any, context: str) -> str:
    """A nonempty string without control or format characters (Cc, Cf).

    Format characters include the zero-width and bidi controls, which can
    make one bot's text read like another's.
    """
    text = _string(value, context)
    for char in text:
        if unicodedata.category(char) in ("Cc", "Cf"):
            raise BenchmarkError(f"{context}: must not contain control or format characters, found U+{ord(char):04X}")
    return text


def _label_key(label: str) -> str:
    """A label as a reader compares it: compatibility forms and case folded, spacing collapsed."""
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


def _is_link(value: Any) -> bool:
    """An ``https://`` or ``http://`` URL without whitespace or control characters."""
    return (
        type(value) is str
        and value.startswith(("https://", "http://"))
        and not any(char.isspace() for char in value)
        and not _has_control_character(value)
    )


# ---------------------------------------------------------------------------
# benchmark.json
# ---------------------------------------------------------------------------


def _refuse_fixed_deck(document: dict[str, Any], context: str) -> None:
    """Refuse the fixed-deck shape (spec 15), reserved in protocol v2.0, and any pairing but the rotating pool.

    This runs before every other check, so a definition in spec 15's shape
    (``pairing: "fixed_deck"`` and ``entries`` in place of a deck pool)
    gets this message rather than a missing ``deck_pool`` (R3-19).
    """
    reserved = "fixed-deck benchmarks are reserved in protocol v2.0 (spec 15)"
    pairing = document.get("pairing", _ROTATING_POOL)
    if pairing == _FIXED_DECK:
        raise BenchmarkError(f"{context}.pairing: {reserved}")
    if "entries" in document:
        raise BenchmarkError(f"{context}.entries: {reserved}; a benchmark rotates its deck_pool")
    if pairing not in (_ROTATING_POOL, _ALL_PAIRS):
        raise BenchmarkError(f'{context}.pairing: must be "{_ROTATING_POOL}" or "{_ALL_PAIRS}"; {reserved}')


def _opponent_decklist(document: dict[str, Any], context: str) -> str:
    """``opponent_decklist`` (spec 12.2): ``visible`` by default; ``hidden`` only on an ``all_pairs`` board.

    A rotating pool plays mirrors, so hiding the list there would hide nothing
    a seat does not already hold.
    """
    value = document.get("opponent_decklist", "visible")
    if value not in ("visible", "hidden"):
        raise BenchmarkError(f'{context}.opponent_decklist: must be "visible" or "hidden"')
    if value == "hidden" and document.get("pairing", _ROTATING_POOL) != _ALL_PAIRS:
        raise BenchmarkError(f'{context}.opponent_decklist: "hidden" needs pairing "{_ALL_PAIRS}" (a rotating pool plays mirrors)')
    return value


def _refuse_v1(document: dict[str, Any], context: str) -> None:
    """Refuse a protocol v1 definition, or a v1 field, naming what replaces it."""
    if document.get("schema") == _V1_SCHEMA:
        raise BenchmarkError(
            f'{context}.schema: "{_V1_SCHEMA}" is a protocol v1 definition; write "{BENCHMARK_SCHEMA}": '
            "stats_seed replaces base_seed, time_control replaces the timeouts, and the builtin bots are 2.0.0"
        )
    for field, replacement in _V1_FIELDS.items():
        if field in document:
            raise BenchmarkError(f"{context}.{field}: a protocol v1 field; use {replacement}")


def _parse_engine(value: Any, context: str) -> tuple[str, tuple[str, ...]]:
    """The engine's name and command; its step bound is ``time_control.engine_step_ms`` (spec 11.4)."""
    engine = _object(value, context)
    if "timeout_ms" in engine:
        raise BenchmarkError(f"{context}.timeout_ms: a protocol v1 field; use time_control.engine_step_ms")
    _check_fields(engine, context, ("name", "command"))
    return _string(engine["name"], f"{context}.name"), _strings(engine["command"], f"{context}.command")


def _parse_deck(value: Any, context: str) -> tuple[DeckSpec, str]:
    """One pool deck (spec 12.1) and its label: a catalog id string, or a ``{name, decklist}`` object."""
    if type(value) is str:
        return DeckSpec(catalog_id=_string(value, context)), value
    if not isinstance(value, dict) or set(value) != {"name", "decklist"}:
        shape = f"fields {sorted(value)}" if isinstance(value, dict) else type(value).__name__
        raise BenchmarkError(
            f"{context}: a pool deck is a catalog id string or a {{name, decklist}} object, got {shape}"
        )
    # The name labels the deck on pages, like a bot's display text.
    name = _display_text(value["name"], f"{context}.name")
    try:
        return DeckSpec.from_json(value, context), name
    except TournamentError as exc:
        raise BenchmarkError(str(exc)) from exc


def _parse_pool(value: Any, context: str) -> tuple[DeckSpec, ...]:
    """The rotating pool; no two decks share a label (a catalog id or a deck name)."""
    if not isinstance(value, list) or not value:
        raise BenchmarkError(f"{context}: must be a nonempty list of decks")
    pool: list[DeckSpec] = []
    first_with_label: dict[str, int] = {}
    for index, item in enumerate(value):
        deck, label = _parse_deck(item, f"{context}[{index}]")
        other = first_with_label.setdefault(label, index)
        if other != index:
            raise BenchmarkError(
                f"{context}[{index}]: {label!r} is also {context}[{other}]; the decks must be distinct"
            )
        pool.append(deck)
    return tuple(pool)


def _parse_extensions(value: Any, context: str) -> tuple[str, ...]:
    """The extensions the benchmark enables (spec 14): distinct names matching ``x_[a-z0-9_]+``."""
    if not isinstance(value, list) or any(
        type(item) is not str or not EXTENSION_KEY_RE.fullmatch(item) for item in value
    ):
        raise BenchmarkError(f"{context}: must be a list of extension names matching x_[a-z0-9_]+ (spec 14)")
    if len(set(value)) != len(value):
        raise BenchmarkError(f"{context}: names must be distinct, got {value}")
    return tuple(value)


def _parse_audits(value: Any, extensions: tuple[str, ...], context: str) -> dict[str, str]:
    """Each audited native-id extension and a reference to its published audit (spec 14)."""
    audits = _object(value, context)
    for name, reference in audits.items():
        if name not in extensions:
            raise BenchmarkError(f"{context}: {name!r} is not an extension this benchmark enables")
        _string(reference, f"{context}.{name}")
    return dict(audits)


def _parse_block(block_type: Any, document: dict[str, Any], field: str, default: Any, context: str) -> Any:
    """``document[field]`` as a complete ``messages`` block (spec 11.4), or ``default`` when absent."""
    if field not in document:
        return default
    try:
        return block_type.from_json(document[field], f"{context}.{field}")
    except ValidationError as exc:
        raise BenchmarkError(str(exc)) from exc


def _parse_display(value: Any, context: str) -> BotDisplay:
    display = _object(value, context)
    _check_fields(display, context, ("label", "author", "description", "url"))
    url = display["url"]
    if url is not None and not _is_link(url):
        raise BenchmarkError(
            f"{context}.url: must be null or an https:// or http:// URL without whitespace or control characters"
        )
    return BotDisplay(
        label=_display_text(display["label"], f"{context}.label"),
        author=_display_text(display["author"], f"{context}.author"),
        description=_display_text(display["description"], f"{context}.description"),
        url=url,
    )


def _parse_bot(value: Any, context: str) -> BenchmarkBot:
    raw = _object(value, context)
    return BenchmarkBot(
        name=_string(raw.get("name"), f"{context}.name"),
        # The arena checks the other fields: see _check_arena_config.
        entry={key: copy.deepcopy(item) for key, item in raw.items() if key != "display"},
        display=_parse_display(raw.get("display"), f"{context}.display"),
    )


def _parse_bots(value: Any, context: str) -> tuple[BenchmarkBot, ...]:
    if not isinstance(value, list) or not value:
        raise BenchmarkError(f"{context}: must be a nonempty list")
    bots = tuple(_parse_bot(item, f"{context}[{index}]") for index, item in enumerate(value))
    names = [bot.name for bot in bots]
    if len(set(names)) != len(names):
        raise BenchmarkError(f"{context}: names must be unique, got {names}")
    first_with_label: dict[str, int] = {}
    for index, bot in enumerate(bots):
        other = first_with_label.setdefault(_label_key(bot.display.label), index)
        if other != index:
            raise BenchmarkError(
                f"{context}[{index}].display.label: {bot.display.label!r} reads as the label of {context}[{other}]; "
                "labels must be unique, ignoring case, spacing and compatibility forms"
            )
    if not any(bot.name == ANCHOR_BOT and bot.entry.get("type") == "builtin" for bot in bots):
        raise BenchmarkError(f'{context}: the roster must include the builtin "{ANCHOR_BOT}" bot (the rating anchor)')
    if len(bots) < 2:
        raise BenchmarkError(
            f"{context}: needs at least two bots; bots never play themselves, so one bot has no games"
        )
    return bots


def _check_placeholders(benchmark: Benchmark, context: str) -> None:
    for field, text in _placeholder_fields(replace(benchmark, evaluation_targets=None, evaluation_matchups=None)):
        if "${" in PLACEHOLDER_PATTERN.sub("", text):
            raise BenchmarkError(
                f"{context}.{field}: malformed placeholder in {text!r}; "
                "write ${NAME} with NAME of letters, digits and '_', not starting with a digit"
            )


def _check_arena_config(benchmark: Benchmark, context: str) -> None:
    """The arena accepts the benchmark's config, so a run never stops on it (spec 11.1).

    This covers what the definition leaves to the arena: each bot's arena
    fields (a builtin must be the current version), the bootstrap range and
    the bootstrap's draw limit. The arena names fields from ``config``; the
    bot and pool indices are the definition's.
    """
    try:
        TournamentConfig.from_json(replace(benchmark, evaluation_targets=None, evaluation_matchups=None)
                                   .tournament_config(_CHECK_DIR))
        if benchmark.evaluation_matchups is not None:
            TournamentConfig.from_json(benchmark.tournament_config(_CHECK_DIR))  # the shard lies in the schedule
    except TournamentError as exc:
        raise BenchmarkError(f"{context}: the arena refuses its config: {exc}") from exc


def parse_benchmark(value: Any) -> Benchmark:
    """Validate one parsed ``benchmark.json`` document."""
    context = "benchmark"
    document = _object(value, context)
    _refuse_fixed_deck(document, context)
    _refuse_v1(document, context)
    _check_fields(document, context, _REQUIRED_FIELDS, _OPTIONAL_FIELDS)
    if document["schema"] != BENCHMARK_SCHEMA:
        raise BenchmarkError(f'{context}.schema: must be "{BENCHMARK_SCHEMA}"')
    bench_id = document["id"]
    if type(bench_id) is not str or not _ID_PATTERN.fullmatch(bench_id):
        raise BenchmarkError(
            f"{context}.id: must be 1 to 64 characters from a-z, 0-9 and '-', not starting with '-'; got {bench_id!r}"
        )
    engine_name, engine_command = _parse_engine(document["engine"], f"{context}.engine")
    extensions = _parse_extensions(document.get("extensions", []), f"{context}.extensions")
    selection = document.get("qualification_worker_selection", "busy")
    if selection not in ("busy", "wall"):
        raise BenchmarkError("benchmark.qualification_worker_selection: must be busy or wall")
    overhead = document.get("qualification_budget_percent")
    if "qualification_budget_percent" in document:
        overhead = _integer(overhead, "benchmark.qualification_budget_percent", minimum=1, maximum=100)
    accounting = document.get("core_accounting", "concurrent")
    if accounting not in CORE_ACCOUNTING:
        raise BenchmarkError(f"{context}.core_accounting: must be one of {', '.join(CORE_ACCOUNTING)}")
    sample = document.get("qualification_sample", [])
    if (not isinstance(sample, list) or any(type(index) is not int or index < 0 for index in sample)
            or len(set(sample)) != len(sample)):
        raise BenchmarkError("benchmark.qualification_sample: must be distinct nonnegative game indices")
    from ..arena.job_storage import validate_settings
    try:
        storage = validate_settings(document.get("job_storage_budget"))
    except ValueError as exc:
        raise BenchmarkError(f"benchmark.{exc}") from exc
    bots = _parse_bots(document["bots"], f"{context}.bots")
    names = {bot.name for bot in bots}
    panel = document.get("opponent_panel", [])
    if not isinstance(panel, list) or any(type(name) is not str or name not in names for name in panel) or len(set(panel)) != len(panel):
        raise BenchmarkError("benchmark.opponent_panel: must name distinct roster bots")
    targets = document.get("evaluation_targets")
    version = document.get("evaluation_version")
    if "opponent_panel" in document:
        if len(panel) < 2:
            raise BenchmarkError("benchmark.opponent_panel: needs at least two references")
        _string(version, "benchmark.evaluation_version")
        if "evaluation_targets" in document and (
            not isinstance(targets, list)
            or any(type(name) is not str or name not in names for name in targets)
            or len(set(targets)) != len(targets)
        ):
            raise BenchmarkError("benchmark.evaluation_targets: must name distinct roster bots")
        shard = document.get("evaluation_matchups")
        if "evaluation_matchups" in document and (
            not isinstance(shard, list) or not shard
            or any(not isinstance(pair, list) or len(pair) != 2 or any(type(name) is not str or name not in names
                                                                       for name in pair) or pair[0] == pair[1]
                   for pair in shard)
            or len({frozenset(pair) for pair in shard}) != len(shard)
        ):
            raise BenchmarkError("benchmark.evaluation_matchups: must list distinct pairs of distinct roster bots")
    elif any(key in document for key in ("evaluation_version", "evaluation_targets", "evaluation_matchups", "evaluation_engine_identity", "evaluation_engine_inputs", "ladder")):
        raise BenchmarkError("benchmark.evaluation_version, evaluation_targets, evaluation_matchups and ladder "
                             "require opponent_panel")
    ladder = None
    if "ladder" in document:
        try:
            ladder = parse_ladder(document["ladder"], tuple(panel), names, "benchmark.ladder")
        except TournamentError as exc:
            raise BenchmarkError(str(exc)) from exc
        unlisted = sorted(names - set(panel) - set(ladder.entrants))
        if unlisted:
            raise BenchmarkError("benchmark.ladder.entrants: every bot outside the panel needs its rungs; missing "
                                 + ", ".join(unlisted))
    export = None
    if "export_blocks" in document:
        if ladder is None:
            raise BenchmarkError("benchmark.export_blocks: needs a ladder")
        try:
            export = parse_export_blocks(document["export_blocks"], names, "benchmark.export_blocks")
        except TournamentError as exc:
            raise BenchmarkError(str(exc)) from exc
        if export.evaluation_version == document.get("evaluation_version"):
            raise BenchmarkError("benchmark.export_blocks.evaluation_version: must differ from evaluation_version, "
                                 "which labels the blocks without the export")
        if ANCHOR_BOT in export.bots:
            raise BenchmarkError("benchmark.export_blocks.bots: the rating anchor plays the base form")
    excluded = document.get("excluded_runs", [])
    if (not isinstance(excluded, list)
            or any(not isinstance(item, dict) or set(item) != {"run", "reason"} or type(item["run"]) is not str
                   or not RUN_NAME_PATTERN.fullmatch(item["run"]) or type(item["reason"]) is not str
                   or not item["reason"].strip() for item in excluded)
            or len({item["run"] for item in excluded}) != len(excluded)):
        raise BenchmarkError("benchmark.excluded_runs: must list distinct {run, reason} objects with dated run names")
    unit = None
    if "validity" in document:
        try:
            unit = ValidityUnit.from_json(document["validity"], "benchmark.validity")
        except TournamentError as exc:
            raise BenchmarkError(str(exc)) from exc
    if type(document.get("deck_slices", True)) is not bool:
        raise BenchmarkError("benchmark.deck_slices: must be true or false")
    if type(document.get("scoped_deck_notes", False)) is not bool:
        raise BenchmarkError("benchmark.scoped_deck_notes: must be true or false")
    bootstrap_unit = document.get("bootstrap_unit", "pair")
    if bootstrap_unit not in ("pair", "deck"):
        raise BenchmarkError('benchmark.bootstrap_unit: must be "pair" or "deck"')
    if bootstrap_unit == "deck" and document.get("pairing", _ROTATING_POOL) != _ROTATING_POOL:
        raise BenchmarkError(f'benchmark.bootstrap_unit: "deck" resamples the pool decks of a {_ROTATING_POOL} '
                             f'board; this board pairs {document.get("pairing")}')
    deferred = document.get("deferred_entrants", [])
    if "deferred_entrants" in document and (
        ladder is None or not isinstance(deferred, list) or not deferred
        or any(type(name) is not str or name not in ladder.entrants for name in deferred)
        or len(set(deferred)) != len(deferred)
    ):
        raise BenchmarkError("benchmark.deferred_entrants: must list distinct entrants of the ladder")
    identity = document.get("evaluation_engine_identity")
    if "evaluation_engine_identity" in document and (
        type(identity) is not str or not re.fullmatch(r"[0-9a-f]{64}", identity)
    ):
        raise BenchmarkError("benchmark.evaluation_engine_identity: must be 64 lowercase hex characters")
    pool = _parse_pool(document["deck_pool"], f"{context}.deck_pool")
    publish_pool = document.get("publish_deck_pool", False)
    if type(publish_pool) is not bool:
        raise BenchmarkError("benchmark.publish_deck_pool: must be true or false")
    if publish_pool and any(deck.decklist is None for deck in pool):
        raise BenchmarkError("benchmark.publish_deck_pool: every deck must be inline")
    benchmark = Benchmark(
        id=bench_id,
        title=_string(document["title"], f"{context}.title"),
        summary=_string(document["summary"], f"{context}.summary"),
        format=_string(document["format"], f"{context}.format"),
        engine_name=engine_name,
        engine_command=engine_command,
        deck_pool=pool,
        publish_deck_pool=publish_pool,
        pairs_per_deck=_integer(document["pairs_per_deck"], f"{context}.pairs_per_deck", minimum=1),
        stats_seed=_integer(document["stats_seed"], f"{context}.stats_seed", minimum=0),
        extensions=extensions,
        native_id_audits=_parse_audits(
            document.get("native_id_audits", {}), extensions, f"{context}.native_id_audits"
        ),
        time_control=_parse_block(TimeControl, document, "time_control", DEFAULT_TIME_CONTROL, context),
        limits=_parse_block(Limits, document, "limits", DEFAULT_LIMITS, context),
        resources=_parse_block(Resources, document, "resources", DEFAULT_RESOURCES, context),
        # The arena's range for replicates, [1000, 100000], is checked with its config below.
        bootstrap_replicates=_integer(
            document.get("bootstrap_replicates", DEFAULT_BOOTSTRAP_REPLICATES),
            f"{context}.bootstrap_replicates",
            minimum=1,
        ),
        workers=_integer(
            document.get("workers", DEFAULT_WORKERS), f"{context}.workers", minimum=1, maximum=MAX_WORKERS
        ),
        core_accounting=accounting,
        bots=bots,
        qualification_budget_percent=overhead,
        qualification_worker_selection=selection,
        qualification_sample=tuple(sample),
        job_storage_budget=storage,
        opponent_panel=tuple(panel),
        evaluation_version=version,
        evaluation_targets=None if targets is None else tuple(targets),
        evaluation_matchups=None if "evaluation_matchups" not in document else tuple(
            (a, b) for a, b in document["evaluation_matchups"]),
        evaluation_engine_identity=identity,
        evaluation_engine_inputs=tuple(_strings(document["evaluation_engine_inputs"], "benchmark.evaluation_engine_inputs")) if "evaluation_engine_inputs" in document else (),
        ladder=ladder,
        excluded_runs=tuple((item["run"], item["reason"]) for item in excluded),
        pairing=document.get("pairing", _ROTATING_POOL),
        opponent_decklist=_opponent_decklist(document, context),
        validity=unit,
        deck_slices=document.get("deck_slices", True),
        scoped_deck_notes=document.get("scoped_deck_notes", False),
        bootstrap_unit=bootstrap_unit,
        deferred_entrants=tuple(deferred),
        export_blocks=export,
    )
    if bootstrap_unit == "deck" and len(benchmark.deck_pool) < 2:
        raise BenchmarkError('benchmark.bootstrap_unit: "deck" requires at least two pool decks')
    if benchmark.pairing == _ALL_PAIRS and benchmark.pairs_per_deck % len(benchmark.deck_pool):
        raise BenchmarkError(
            f"{context}.pairs_per_deck: all_pairs plays every one of the {len(benchmark.deck_pool) ** 2} ordered deck "
            f"pairings equally, so pairs_per_deck must be a multiple of the {len(benchmark.deck_pool)} pool decks")
    _check_placeholders(benchmark, context)
    _check_arena_config(benchmark, context)
    return benchmark


def _read_json(path: Path) -> dict[str, Any]:
    """The strict JSON object stored in ``path``."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BenchmarkError(f"cannot read {path}: {exc}") from exc
    try:
        return strict_json_loads(data)
    except MalformedJsonError as exc:
        raise BenchmarkError(f"{path} is not strict JSON: {exc}") from exc


def load_benchmark(directory: Path) -> Benchmark:
    """Read ``directory/benchmark.json``; the benchmark id must be the folder name."""
    path = directory / BENCHMARK_FILE
    document = _read_json(path)
    try:
        benchmark = parse_benchmark(document)
    except BenchmarkError as exc:
        raise BenchmarkError(f"{path}: {exc}") from exc
    if benchmark.id != directory.name:
        raise BenchmarkError(f"{directory}: id {benchmark.id!r} does not match the folder name {directory.name!r}")
    return benchmark


def find_benchmarks(benchmarks_dir: Path) -> list[Path]:
    """The folders of ``benchmarks_dir`` that hold a ``benchmark.json``, sorted."""
    if not benchmarks_dir.is_dir():
        return []
    return sorted(child for child in benchmarks_dir.iterdir() if (child / BENCHMARK_FILE).is_file())


# ---------------------------------------------------------------------------
# proposed.json
# ---------------------------------------------------------------------------


def _parse_proposed(value: Any, context: str) -> ProposedBenchmark:
    item = _object(value, context)
    _check_fields(item, context, ("title", "summary", "needs"))
    return ProposedBenchmark(
        title=_string(item["title"], f"{context}.title"),
        summary=_string(item["summary"], f"{context}.summary"),
        needs=_string(item["needs"], f"{context}.needs"),
    )


def load_proposed(benchmarks_dir: Path) -> tuple[ProposedBenchmark, ...]:
    """The benchmarks listed in ``proposed.json``, in file order; () without the file."""
    path = benchmarks_dir / PROPOSED_FILE
    if not path.exists():
        return ()
    document = _read_json(path)
    _check_fields(document, str(path), ("schema", "proposed"))
    if document["schema"] != PROPOSED_SCHEMA:
        raise BenchmarkError(f'{path}: schema: must be "{PROPOSED_SCHEMA}"')
    items = document["proposed"]
    if not isinstance(items, list):
        raise BenchmarkError(f"{path}: proposed: must be a list")
    return tuple(_parse_proposed(item, f"{path}: proposed[{index}]") for index, item in enumerate(items))


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------


def _placeholder_fields(benchmark: Benchmark) -> Iterator[tuple[str, str]]:
    """(field, text) for each string that may hold placeholders: command parts and checkpoints."""
    for index, part in enumerate(benchmark.engine_command):
        yield f"engine.command[{index}]", part
    for index, path in enumerate(benchmark.evaluation_engine_inputs):
        yield f"evaluation_engine_inputs[{index}]", path
    export = benchmark.export_blocks
    if export is not None and (benchmark.evaluation_matchups is None
                               or any(set(pair) & set(export.bots) for pair in benchmark.evaluation_matchups)):
        # The export form's files: needed for the whole board and for a schedule of export blocks.
        for index, part in enumerate(export.engine_command):
            yield f"export_blocks.engine.command[{index}]", part
        for index, path in enumerate(export.evaluation_engine_inputs):
            yield f"export_blocks.evaluation_engine_inputs[{index}]", path
    for bot_index, bot in enumerate(benchmark.bots):
        if benchmark.opponent_panel and benchmark.evaluation_targets is not None and bot.name not in set(benchmark.opponent_panel) | set(benchmark.evaluation_targets):
            continue
        if benchmark.evaluation_matchups is not None and bot.name not in set(benchmark.opponent_panel) | {
                name for pair in benchmark.evaluation_matchups for name in pair}:
            continue
        command = bot.entry.get("command")
        if isinstance(command, list):
            for index, part in enumerate(command):
                if isinstance(part, str):
                    yield f"bots[{bot_index}].command[{index}]", part
        checkpoint = bot.entry.get("checkpoint")
        if isinstance(checkpoint, str):
            yield f"bots[{bot_index}].checkpoint", checkpoint
        for index, path in enumerate(bot.entry.get("evaluation_inputs", [])):
            yield f"bots[{bot_index}].evaluation_inputs[{index}]", path


def check_ladder_arguments(benchmark: Benchmark, values: Mapping[str, str]) -> None:
    """On a ladder, refuse a command part whose placeholder resolves to anything but a regular file.

    Evaluation identities hash files only, so a resolved setting (a search
    budget, say) could change play while every identity stays the same.
    """
    if benchmark.ladder is None:
        return
    for field, text in _placeholder_fields(benchmark):
        if ".command[" not in field or not PLACEHOLDER_PATTERN.search(text):
            continue
        if not Path(substitute(text, values)).is_file():
            raise BenchmarkError(f"benchmark.{field}: on a ladder a placeholder must name a regular file, so its "
                                 "bytes are fingerprinted; write other settings into the definition or a file")


def excluded_runs(benchmark_dir: Path, benchmark: Benchmark | None = None) -> tuple[tuple[str, str], ...]:
    """Every excluded run of the benchmark in ``benchmark_dir``, each with its reason.

    First the definition's ``excluded_runs`` (``benchmark``, read from the folder when not given; none when it
    does not parse), then each published run whose own manifest records a failed validity unit
    (``validity.run_exclusion``), oldest first, then each committed run that plays a failed matchup again
    (``snapshot.replaying_runs``). A run named in the definition keeps the definition's reason.
    """
    from ..arena import snapshot, validity
    if benchmark is None:
        try:
            benchmark = load_benchmark(benchmark_dir)
        except BenchmarkError:
            benchmark = None
    listed = () if benchmark is None else benchmark.excluded_runs
    named = {run for run, _ in listed}
    published = published_runs(benchmark_dir)
    generated = [found for found in map(validity.run_exclusion, published)
                 if found is not None and found[0] not in named]
    named |= {run for run, _ in generated}
    generated += [(run, reason) for run, reason in snapshot.replaying_runs(published).items() if run not in named]
    return (*listed, *generated)


def excluded_run_names(benchmark_dir: Path, benchmark: Benchmark | None = None) -> frozenset[str]:
    """The runs excluded from measurement (:func:`excluded_runs`)."""
    return frozenset(run for run, _ in excluded_runs(benchmark_dir, benchmark))


def placeholder_names(benchmark: Benchmark) -> tuple[str, ...]:
    """The sorted unique placeholders in the engine command, bot commands and checkpoints."""
    return tuple(
        sorted({name for _, text in _placeholder_fields(benchmark) for name in PLACEHOLDER_PATTERN.findall(text)})
    )


def load_local_values(benchmarks_dir: Path) -> dict[str, str]:
    """Placeholder values from ``local.json`` in ``benchmarks_dir``; {} without the file."""
    path = benchmarks_dir / LOCAL_VALUES_FILE
    if not path.exists():
        return {}
    values = _read_json(path)
    for name, value in values.items():
        if not _NAME_PATTERN.fullmatch(name):
            raise BenchmarkError(
                f"{path}: {name!r} is not a placeholder name (letters, digits and '_', not starting with a digit)"
            )
        if type(value) is not str:
            raise BenchmarkError(f"{path}: {name}: must be a string")
        if _has_control_character(value):
            raise BenchmarkError(
                f"{path}: {name}: contains a control character; write paths with forward slashes "
                "or doubled backslashes (in JSON a single backslash starts an escape such as a tab)"
            )
    return values


def placeholder_values(
    names: Iterable[str], local: Mapping[str, str], environ: Mapping[str, str]
) -> dict[str, str]:
    """Resolve each name from the environment first, then local.json; no value may hold a control character."""
    values: dict[str, str] = {}
    missing: list[str] = []
    for name in sorted(set(names)):
        value = environ.get(name) or local.get(name)
        if value:
            values[name] = value
        else:
            missing.append(name)
    if missing:
        raise BenchmarkError(
            f"unresolved placeholders {missing}: set them in the environment or in benchmarks/{LOCAL_VALUES_FILE}"
        )
    garbled = [name for name, value in values.items() if _has_control_character(value)]
    if garbled:
        raise BenchmarkError(
            f"placeholder values {garbled} contain control characters (a stray tab, newline or carriage return?)"
        )
    return values


def substitute(text: str, values: Mapping[str, str]) -> str:
    """``text`` with each ``${NAME}`` replaced by ``values[NAME]`` verbatim."""

    def value_of(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise BenchmarkError(f"no value for placeholder ${{{name}}}")
        return values[name]

    return PLACEHOLDER_PATTERN.sub(value_of, text)


# ---------------------------------------------------------------------------
# Run directories
# ---------------------------------------------------------------------------


def run_sort_key(name: str) -> tuple[str, int]:
    """(date, suffix) of a run name; the first run of a day has suffix 1."""
    match = RUN_NAME_PATTERN.fullmatch(name)
    if match is None:
        raise BenchmarkError(f"not a run name (YYYY-MM-DD or YYYY-MM-DD-N with N >= 2): {name!r}")
    return match.group(1), int(match.group(2) or 1)


def _runs(benchmark_dir: Path) -> list[Path]:
    """The children of ``runs/`` named like runs, oldest first."""
    runs_dir = benchmark_dir / RUNS_DIR
    if not runs_dir.is_dir():
        return []
    return sorted(
        (child for child in runs_dir.iterdir() if RUN_NAME_PATTERN.fullmatch(child.name)),
        key=lambda child: run_sort_key(child.name),
    )


def published_runs(benchmark_dir: Path) -> list[Path]:
    """The runs with a ``manifest.json``, oldest first."""
    return [run for run in _runs(benchmark_dir) if store.is_published(run)]


def unpublished_runs(benchmark_dir: Path) -> list[Path]:
    """The runs without a ``manifest.json`` (unfinished or crashed), oldest first."""
    return [run for run in _runs(benchmark_dir) if not store.is_published(run)]


def latest_run_dir(benchmark_dir: Path) -> Path | None:
    """The latest published run (the latest date, then the highest suffix), or None."""
    runs = published_runs(benchmark_dir)
    return runs[-1] if runs else None


def next_run_name(benchmark_dir: Path, date: str) -> str:
    """The first free name of ``date``, ``date-2``, ``date-3``, ... under ``runs/``.

    A name is taken by anything already there, published or not.
    """
    match = RUN_NAME_PATTERN.fullmatch(date)
    if match is None or match.group(2) is not None:
        raise BenchmarkError(f"run date must be YYYY-MM-DD, got {date!r}")
    try:
        datetime.date.fromisoformat(date)
    except ValueError as exc:
        raise BenchmarkError(f"run date {date!r} is not a calendar date: {exc}") from exc
    runs_dir = benchmark_dir / RUNS_DIR
    name, suffix = date, 1
    while (runs_dir / name).exists():
        suffix += 1
        name = f"{date}-{suffix}"
    return name

"""Build the static benchmark site from committed, validated runs.

``build_site(benchmarks_dir, out_dir)`` loads every ``<benchmarks_dir>/<id>/``
definition and finds each benchmark's board run (:func:`board_run_dir`): its
latest published run that is a rated protocol v2 run or a protocol v1 run
(Decisions 1 and 3). It re-validates the board run, every run published
after it, and every run revealed without a manifest with the checks of
``spellbench validate``, and refuses to build if any fails. It then computes
the Hero table (over every benchmark, or over the one that ``headline.json``
names), builds the view-model dicts that ``render`` turns into pages
(the contract in ``render``'s docstring), and writes ``index.html``,
``models.html``, ``join.html``, ``method.html``, ``b/<id>/index.html``, and
byte copies of the board run's published files under ``b/<id>/run/`` for
download. Before the first run, a benchmark can opt into a home page
download of its public inline lists in the kit's deck format.

- Every page and file is planned in memory before anything is written, so a
  refused build leaves ``out_dir`` as it was. The build replaces ``out_dir``
  only when it is absent, empty, or an earlier build (it holds
  ``SITE_MARKER``).
- A benchmark page and its Hero chips show the board run: bots, numbers,
  decks, format and engine come from the run's files. Titles and bot display
  text come from the current ``benchmark.json``. Display text itself is not
  recorded in runs, so every leaderboard row also shows the rated registry
  name and version.
- Runs published after the board run are unrated protocol v2 runs (aborted,
  invalid, or complete without everything Decision 3 asks): the page lists
  them with their status, and the build warns. When the page shows a snapshot,
  the newest run it was composed from counts as the board run, so a rated run
  that no snapshot holds yet is listed too. Every committed run is
  published (spec 11.6), so the page lists two more kinds of run directory,
  unrated, when newer than the board run: a run revealed without a manifest
  (``REVEAL.json``, validated like a published run; status ``aborted``) and a
  pending commitment (``COMMITMENT.json`` alone, whose contents are left to
  its run's validation and to CI's run-history check; status ``pending``).
  A withheld run (a ``REVEAL.json`` without its secret, which was lost) is
  listed whatever its age, in a note of its own, since none of its games can
  be checked. Anything else without a manifest is an unfinished run: the
  build warns, and the page leaves it out.
- A protocol v2 board run carries its protocol, fairness verdict (with the
  isolation record's ``self_reported`` flag), information rules, the halts
  and truncations attributed to each bot, and its commitment and revealed
  secret. The build compares the arena config that ``benchmark.json`` gives
  now with the one the run recorded and warns on any difference; a bot whose
  arena entry changed (or that the definition no longer lists) shows its
  registry name and owner instead of display text.
- A protocol v1 board run is read with ``legacy_v1.read_v1_run`` and labelled
  protocol v1 on its page, in its Hero chips and on the Models page. Its
  config cannot be compared with a v2 definition, so there is no drift check:
  the build warns that the benchmark should rerun on protocol v2, and a bot
  shows its display text when the definition lists its name, its registry
  name and owner otherwise.
- Output is deterministic: benchmarks and tags in sorted order, no
  timestamps, no local paths in any page, Unix line endings on every OS.
"""

from __future__ import annotations

import html
import multiprocessing
import shutil
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .. import digests, wire
from .._schema import OBSERVATION_FLAGS
from ..arena import legacy_v1, registry, store
from ..arena import snapshot
from ..arena.config import TournamentConfig
from ..arena.ledger import LedgerRow, parse_ledger
from ..arena.validate import validate_tournament_dir
from ..bench import definition, panel
from ..errors import MalformedJsonError
from ..messages import ENGINE_DEFAULT_KEYS, EngineIdentity
from . import charts, forfeits as forfeit_split, hero, render

REPO_URL = "https://github.com/jackmaiorino/spellbench"
SITE_URL = "https://jackmaiorino.github.io/spellbench/"
# The link-preview image (1200x630) that social cards show, copied to the site root.
SOCIAL_IMAGE = Path(__file__).with_name(render.SOCIAL_IMAGE_NAME)
SITE_MARKER = ".spellbench-site"
# The published files of a board run, copied for download: a v2 run's manifest hashes its commitment too.
RUN_FILES = (store.MANIFEST_NAME, store.COMMITMENT_NAME, *store.DATA_FILE_NAMES)
LEGACY_RUN_FILES = (store.MANIFEST_NAME, *store.DATA_FILE_NAMES)

# Google Search Console's HTML-tag verification token for SITE_URL; the home page carries it when set.
GOOGLE_SITE_VERIFICATION = "5wL3gDNsNyUgAz1OYKCC3NiRPKSH6B-ODo-YNfkAIZY"
SITEMAP_NAME = "sitemap.xml"
_SITE = {"title": "Spellbench", "tagline": "cross-engine Magic bot benchmark", "repo_url": REPO_URL,
         "site_url": SITE_URL, "google_site_verification": GOOGLE_SITE_VERIFICATION}
_MARKER_TEXT = "spellbench site output; rebuilt by spellbench site\n"
# The home page's top table shows one benchmark, the current rated board, when this file names it.
HEADLINE_FILE = "headline.json"
HEADLINE_SCHEMA = "spellbench-headline/v1"
_GAME_COUNTS = ("total", "rated", "forfeit", "truncated", "halted")
_ANCHOR_WITHOUT_PAIRS = "reference_id has no games"  # the fit's error when the anchor has no complete pair
_ANCHOR_ELO_MILLI = 1_000_000  # the anchor's fixed Elo in milli-Elo (hero.py)
_V1_PROTOCOL = "spellbench/v1"
# A committed run that failed before its manifest publishes this file (Decision 9); validate before listing it.
_REVEAL_NAME = "REVEAL.json"
# Each engine default (spec 7.6) by its Setup term; a null default means the bots are asked.
_ENGINE_DEFAULT_TERMS = {
    "trigger_order": "Trigger order",
    "replacement_order": "Replacement order",
    "combat_damage_assignment": "Combat damage assignment",
    "mana_payment": "Mana payment",
}
assert tuple(_ENGINE_DEFAULT_TERMS) == ENGINE_DEFAULT_KEYS


class SiteError(ValueError):
    """The site cannot be built; nothing was written."""


@dataclass(frozen=True)
class _Entry:
    """A bot's arena entry as its run recorded it, for a Models section the definition does not describe."""

    type: str
    engine: str
    tags: tuple[str, ...]
    version: str


@dataclass(frozen=True)
class _Listing:
    """A benchmark's run directories: the board run, the published runs after it, and the unpublished runs."""

    board: Path | None
    newer: tuple[Path, ...]
    unpublished: tuple[Path, ...]

    def checked(self) -> tuple[Path, ...]:
        """The board run, newer manifests and every revealed or withheld publication."""
        reveals = tuple(path for path in self.unpublished if (path / _REVEAL_NAME).is_file())
        return ((self.board,) if self.board is not None else ()) + self.newer + reveals


@dataclass(frozen=True)
class _Run:
    """A benchmark's board run, read after it passed validation."""

    name: str
    legacy: bool  # a protocol v1 run (Decision 1)
    files: dict[str, bytes]  # RUN_FILES (LEGACY_RUN_FILES for a v1 run) by name, copied for download
    format: str
    decks: tuple[str, ...]  # the pool in order, or the one fixed pairing ("<p0>" or "<p0> vs <p1>")
    pairs_per_deck: int
    entries: dict[str, _Entry]  # each configured bot's recorded entry by name, in config order
    engine: dict[str, Any]  # the engine identity from manifest.json
    owners: dict[str, str]  # registry owner by bot name
    board: dict[str, Any]  # leaderboard.json
    config: TournamentConfig | None  # the recorded v2 config, for the drift check; None for a v1 run
    manifest: dict[str, Any] | None  # the v2 manifest; None for a v1 run
    newer_runs: tuple[dict[str, Any], ...]  # the runs published after this one: name, status, rated
    withheld_runs: tuple[dict[str, Any], ...] = ()
    snapshot: bool = False
    forfeits: forfeit_split.Forfeits = forfeit_split.Forfeits()  # the board's forfeited games, from its ledger


def build_site(benchmarks_dir: Path, out_dir: Path, *, workers: int = 1) -> list[str]:
    """Validate every benchmark's board run and the runs after it, then write the site into ``out_dir``.

    ``workers`` directories are validated at once, each in its own process. The site, the warnings and the errors do
    not depend on it.

    Returns the warnings: unfinished runs, runs revealed after an abort, runs
    published after the board run (unrated), benchmarks without a published
    run, protocol v1 board runs, definitions changed since their v2 board
    run, benchmarks left out of the Hero chart, and Hero rows that average
    different registry bots under one name. With ``headline.json`` the Hero
    chart shows that one benchmark only. Raises SiteError before anything
    is written when a definition is invalid, a board run or a run after it
    fails validation, or ``out_dir`` is not a site build (or is or contains
    ``benchmarks_dir``).
    """
    if not benchmarks_dir.is_dir():
        raise SiteError(f"no benchmarks directory at {benchmarks_dir}")
    target, source = out_dir.resolve(), benchmarks_dir.resolve()
    if target == source or target in source.parents:
        raise SiteError(f"refusing to overwrite {out_dir}: it is or contains the benchmarks directory")
    benchmarks, listings = _load_benchmarks(benchmarks_dir)
    proposed = _load_proposed(benchmarks_dir)
    validate = validate_tournament_dir
    if workers > 1:
        validate = _validated(benchmarks_dir, benchmarks, listings, workers).__getitem__
    failures = [
        f"{bench_id} runs/{run_dir.name}: {failure}"
        for bench_id, listing in listings.items()
        for run_dir in listing.checked()
        for failure in validate(run_dir)
    ]
    if failures:
        raise SiteError(
            "refusing to build: every board run, and every run published after it, must pass validation\n"
            + "\n".join(f"  {failure}" for failure in failures)
        )
    newer = {bench_id: _other_runs(listing) for bench_id, listing in listings.items()}
    withheld = {bench_id: tuple(_newer_run(path) for path in listing.unpublished
                if (path / _REVEAL_NAME).is_file() and _newer_run(path)["status"] == "withheld")
                for bench_id, listing in listings.items()}
    runs = {
        bench_id: replace(_read_run(listing.board, newer[bench_id]), withheld_runs=withheld[bench_id])
        for bench_id, listing in listings.items()
        if listing.board is not None
    }
    # Snapshots are separate publications, each retaining validated source runs. Unrated previews cannot
    # replace a rated board, even when they were composed more recently.
    for benchmark in benchmarks:
        snapshots = panel.published_snapshots(benchmarks_dir / benchmark.id)
        for directory in snapshots:
            failures = validate(directory)
            if failures:
                raise SiteError(f"{benchmark.id} snapshots/{directory.name}: " + "; ".join(failures))
        excluded = definition.excluded_run_names(benchmarks_dir / benchmark.id)
        rated = [directory for directory in snapshots
                 if store.read_json(directory / store.MANIFEST_NAME)["run"]["rated"]
                 and not _cites(directory, excluded)]
        if rated:
            runs[benchmark.id] = replace(_read_snapshot(rated[-1], newer[benchmark.id]),
                                         withheld_runs=withheld[benchmark.id])
    warnings: list[str] = []
    stale: dict[str, frozenset[str]] = {}  # per benchmark: bots shown by registry identity
    for benchmark in benchmarks:
        run = runs.get(benchmark.id)
        warnings.extend(_listing_warnings(benchmark.id, listings[benchmark.id], newer[benchmark.id], run))
        if run is not None:
            board_warnings, stale[benchmark.id] = _board_run_check(benchmark, run)
            warnings.extend(board_warnings)
    for benchmark in benchmarks:
        warnings.extend(f"{benchmark.id} runs/{run}: excluded from measurement: {reason}"
                        for run, reason in definition.excluded_runs(benchmarks_dir / benchmark.id, benchmark))
    headline = _load_headline(benchmarks_dir, benchmarks)
    table = _top_table(runs, headline)
    warnings.extend(table.warnings)
    warnings.extend(_mixed_hero_bots(runs, table.benchmark_ids))

    boards = {bench_id: (next(b.title for b in benchmarks if b.id == bench_id),
                         f"{'snapshots' if run.snapshot else 'runs'}/{run.name}", run.board,
                         tuple(run.config.opponent_panel) if run.config else ())
              for bench_id, run in runs.items()}
    try:
        chart_files, chart_warnings = charts.site_charts(benchmarks_dir, boards)
    except charts.ChartError as exc:
        raise SiteError(str(exc)) from exc
    warnings.extend(chart_warnings)
    tracks = [{"title": track["title"], "chart": f"charts/tracks/{track['id']}.svg"}
              for track in charts.load_tracks(benchmarks_dir)]

    info = {"site": _SITE}
    files = {
        SITE_MARKER: _MARKER_TEXT.encode("utf-8"),  # first: a partial write can still be replaced
        "index.html": render.render_home({**_home_view(benchmarks, runs, stale, table, proposed,
            publications={name: newer[name] + withheld[name] for name in listings}, headline=headline),
            "tracks": tracks}).encode("utf-8"),
        "models.html": render.render_models(_models_view(benchmarks, runs, stale)).encode("utf-8"),
        "play/index.html": render.render_play(info).encode("utf-8"),
        "join.html": render.render_join(info).encode("utf-8"),
        "method.html": render.render_method(info).encode("utf-8"),
        render.SOCIAL_IMAGE_NAME: SOCIAL_IMAGE.read_bytes(),
    }
    for benchmark in benchmarks:
        run = runs.get(benchmark.id)
        if run is None:
            path = _inline_pool_path(benchmark)
            if path is not None:
                decks = []
                for spec in benchmark.deck_pool:
                    rows = digests.deck_rows(spec.to_json()["decklist"])
                    decks.append({"deck_id": digests.deck_id(rows), "name": spec.name, "decklist": rows})
                pool = {"schema": "spellbench-kit-deck-pool/v1", "decks": decks}
                files[path] = wire.canonical_json_line(pool)
            continue
        page = render.render_benchmark({**_benchmark_view(benchmark, run, stale[benchmark.id]),
                                        "chart": f"../../charts/{benchmark.id}.svg"})
        files[f"b/{benchmark.id}/index.html"] = page.encode("utf-8")
        for name, data in run.files.items():
            files[f"b/{benchmark.id}/run/{name}"] = data
    files.update(chart_files)
    files[SITEMAP_NAME] = _sitemap(SITE_URL, [name for name in files if name.endswith(".html")])
    _write_site(out_dir, files)
    return warnings


def _validated(benchmarks_dir: Path, benchmarks: Sequence[definition.Benchmark], listings: Mapping[str, _Listing],
               workers: int) -> dict[Path, list[str]]:
    """What validation finds in every directory the build checks, ``workers`` at once and each directory once.

    Snapshots go first: each one re-validates every run it cites, so they take longest.
    """
    snapshots = [path for benchmark in benchmarks for path in panel.published_snapshots(benchmarks_dir / benchmark.id)]
    directories = list(dict.fromkeys([*snapshots, *(path for listing in listings.values() for path in listing.checked())]))
    with ProcessPoolExecutor(workers, multiprocessing.get_context("spawn")) as pool:
        return dict(zip(directories, pool.map(validate_tournament_dir, directories)))


def board_run_dir(benchmark_dir: Path) -> Path | None:
    """The run a benchmark's page and Hero chips show: its latest published run that is a rated protocol v2
    run or a protocol v1 run, or None (Decisions 1 and 3).

    An unrated v2 run never replaces the board run, so until a benchmark has a
    rated v2 run its latest v1 run stays on the board. The choice reads each
    manifest's ``schema`` and ``run.rated`` without validating the run:
    ``build_site`` then validates the board run and every run after it, so a
    manifest claiming what its files do not show refuses the build.
    """
    excluded = definition.excluded_run_names(benchmark_dir)
    snapshots = [path for path in panel.published_snapshots(benchmark_dir)
                 if store.read_json(path / store.MANIFEST_NAME).get("run", {}).get("rated") is True
                 and not _cites(path, excluded)]
    return snapshots[-1] if snapshots else _board_of([path for path in definition.published_runs(benchmark_dir)
                                                      if path.name not in excluded])


def _cites(snapshot_dir: Path, runs: Iterable[str]) -> bool:
    """Whether a snapshot's sources include any of ``runs`` (excluded runs keep their snapshots off the board)."""
    sources = store.read_json(snapshot_dir / store.MANIFEST_NAME).get("sources", [])
    return bool({source.get("run") for source in sources if isinstance(source, dict)} & set(runs))


def _board_of(published: Sequence[Path]) -> Path | None:
    """The latest of ``published`` (oldest first) that is a rated v2 run or a v1 run."""
    for run_dir in reversed(published):
        try:
            manifest = store.read_json(run_dir / store.MANIFEST_NAME)
        except store.StoreError:
            continue  # unreadable: never the board run; validation names it when it is newer than the board run
        if not isinstance(manifest, dict):
            continue
        schema, run = manifest.get("schema"), manifest.get("run")
        if schema == legacy_v1.TOURNAMENT_SCHEMA_V1:
            return run_dir
        if schema == store.TOURNAMENT_SCHEMA and isinstance(run, dict) and run.get("rated") is True:
            return run_dir
    return None


# ---------------- reading the benchmarks ----------------


def _load_benchmarks(benchmarks_dir: Path) -> tuple[list[definition.Benchmark], dict[str, _Listing]]:
    """Every definition in id order, and each benchmark's run directories (``_Listing``)."""
    benchmarks: list[definition.Benchmark] = []
    listings: dict[str, _Listing] = {}
    for folder in definition.find_benchmarks(benchmarks_dir):
        try:
            benchmark = definition.load_benchmark(folder)  # the arena accepts its config (Task 37)
        except definition.BenchmarkError as exc:
            raise SiteError(str(exc)) from exc
        benchmarks.append(benchmark)
        excluded = {run for run, _ in definition.excluded_runs(folder, benchmark)}
        published = definition.published_runs(folder)
        board = board_run_dir(folder)
        if board is not None and board.parent.name == panel.SNAPSHOTS_DIR:
            board = next((path for path in reversed(published) if _cites(board, [path.name])), None)
        newer = published if board is None else published[published.index(board) + 1 :]
        newer = [path for path in newer if path.name not in excluded]  # listed apart, with their reasons
        listings[benchmark.id] = _Listing(board, tuple(newer), tuple(definition.unpublished_runs(folder)))
    return benchmarks, listings


def _listing_warnings(
    bench_id: str, listing: _Listing, newer_runs: Sequence[Mapping[str, Any]], run: _Run | None
) -> list[str]:
    """A warning for each run directory that is not the board run, and one when nothing is published.

    A directory without a manifest was revealed after an abort (it holds
    ``REVEAL.json``, by name alone) or is unfinished; a run published after
    the board run is unrated, or rated and not in the shown snapshot.
    """
    showing = "no run" if run is None else f"{'snapshots' if run.snapshot else 'runs'}/{run.name}"
    warnings = []
    for run_dir in listing.unpublished:
        if (run_dir / _REVEAL_NAME).is_file():
            if _newer_run(run_dir)["status"] == "withheld":
                detail = f"was withheld after its secret was lost ({_REVEAL_NAME}); no games can be verified"
            else:
                detail = f"was revealed after an abort ({_REVEAL_NAME}, no {store.MANIFEST_NAME})"
        else:
            detail = f"has no {store.MANIFEST_NAME} (an unfinished run)"
        warnings.append(f"{bench_id}: runs/{run_dir.name} {detail}; showing {showing}")
    for item in newer_runs:
        state = ("rated but not in the snapshot (is a bench compose missing?)" if item["rated"]
                 else f"{item['status']} and not rated")
        warnings.append(f"{bench_id}: runs/{item['name']} is {state}; showing {showing}")
    if listing.board is None and not listing.newer:
        warnings.append(f"{bench_id}: no published run yet")
    return warnings


def _board_run_check(benchmark: definition.Benchmark, run: _Run) -> tuple[list[str], frozenset[str]]:
    """What to warn about the board run, and its bots the pages show by registry name and owner.

    A v2 run gets the drift check (``_drift``). A v1 config cannot be compared
    with a v2 definition, so a v1 run's bots match the definition by name
    alone, and the warning asks for a rerun on protocol v2 (Decision 1).
    """
    if run.legacy:
        warning = (
            f"{benchmark.id}: the board run is protocol v1; rerun on protocol v2 to publish the current definition"
        )
        return [warning], frozenset(name for name in run.owners if benchmark.bot(name) is None)
    differences, stale = _drift(benchmark, run)
    if not differences:
        return [], stale
    warning = (
        f"{benchmark.id}: benchmark.json changed since run {run.name} (differs in {', '.join(differences)}); "
        "rerun to publish the change"
    )
    return [warning], stale


def _load_headline(benchmarks_dir: Path, benchmarks: Sequence[definition.Benchmark]) -> str | None:
    """The id of the benchmark the home page's top table shows: ``headline.json``, ``{schema, benchmark}``.

    None without the file: the table then charts every anchored benchmark. The named benchmark needs a
    definition; it does not need a rated run yet (the table then says so)."""
    path = benchmarks_dir / HEADLINE_FILE
    if not path.is_file():
        return None
    try:
        data = charts.strict_json_loads(path.read_bytes())
    except (MalformedJsonError, OSError) as exc:
        raise SiteError(f"{path}: {exc}") from exc
    if (not isinstance(data, dict) or set(data) != {"schema", "benchmark"} or data["schema"] != HEADLINE_SCHEMA
            or not isinstance(data["benchmark"], str)):
        raise SiteError(f"{path}: must be {{schema: {HEADLINE_SCHEMA}, benchmark: <id>}}")
    if data["benchmark"] not in {benchmark.id for benchmark in benchmarks}:
        raise SiteError(f"{path}: benchmark {data['benchmark']!r} has no definition")
    return data["benchmark"]


def _top_table(runs: Mapping[str, _Run], headline: str | None) -> hero.HeroTable:
    """The Hero table: over every board run or, with a headline, over that benchmark's board run alone.

    A headline table keeps the leaderboard's own order: the Hero sort compares displayed Elo and then names, so
    two bots level at that precision could swap against the board's ranks."""
    table = hero.hero_table([(bench_id, run.board) for bench_id, run in runs.items()
                             if headline is None or bench_id == headline])
    if headline is None or not table.rows:
        return table
    rank = {row["name"]: index for index, row in enumerate(runs[headline].board["rows"])}
    return replace(table, rows=tuple(sorted(table.rows, key=lambda row: rank[row.name])))


def _rating_facts(run: _Run) -> dict[str, Any]:
    """Count each matchup once. A rated game can have an unrated partner, and self-play is outside the fit."""
    return {
        "complete_pairs": sum(m["complete_pairs"] for m in run.board["matchups"] if m["a_bot_id"] != m["b_bot_id"]),
        "interval_kind": hero.bootstrap_unit(run.board),
        "starting_player": run.manifest["information_rules"]["rules"]["starting_player"] if run.manifest else None,
    }


def _headline_view(headline: str, benchmarks: Sequence[definition.Benchmark], runs: Mapping[str, _Run],
                   charted: bool) -> dict[str, Any]:
    """What the top table says about its one benchmark: its title, its page when it has a board run, whether
    that run is in the table (``charted``: the Hero table leaves out a leaderboard with another anchor or a
    status other than ok), and the bots its snapshot lists as pending (no results yet)."""
    run = runs.get(headline)
    manifest = (run.manifest or {}) if run is not None else {}
    return {
        "id": headline,
        "title": next(benchmark.title for benchmark in benchmarks if benchmark.id == headline),
        "href": None if run is None else f"b/{headline}/index.html",
        "charted": charted,
        "pending": list(manifest.get("pending", ())),
        **({"legacy": run.legacy, **_rating_facts(run)} if charted and run is not None else {}),
    }


def _load_proposed(benchmarks_dir: Path) -> tuple[definition.ProposedBenchmark, ...]:
    try:
        return definition.load_proposed(benchmarks_dir)
    except definition.BenchmarkError as exc:
        raise SiteError(str(exc)) from exc


def _other_runs(listing: _Listing) -> tuple[dict[str, Any], ...]:
    """Newer unrated publications and pending commitments; lost secrets have their own note at every age."""
    records = [_newer_run(path) for path in listing.newer]
    for path in listing.unpublished:
        if not ((path / _REVEAL_NAME).is_file() or (path / store.COMMITMENT_NAME).is_file()):
            continue
        record = _newer_run(path)
        if record["status"] != "withheld" and (listing.board is None or
                definition.run_sort_key(path.name) > definition.run_sort_key(listing.board.name)):
            records.append(record)
    return tuple(sorted(records, key=lambda record: definition.run_sort_key(record["name"])))


def _newer_run(run_dir: Path) -> dict[str, Any]:
    """A non-board run's public status; revealed records passed validation first."""
    if not (run_dir / store.MANIFEST_NAME).is_file():
        if (run_dir / _REVEAL_NAME).is_file():
            record = store.read_json(run_dir / _REVEAL_NAME)
            status = "withheld" if record["run_secret"] is None else "aborted"
        else:
            status = "pending"
        return {"name": run_dir.name, "status": status, "rated": False}
    manifest = store.read_json(run_dir / store.MANIFEST_NAME, schema=store.TOURNAMENT_SCHEMA)
    return {"name": run_dir.name, "status": manifest["run"]["status"], "rated": manifest["run"]["rated"]}


def _read_run(run_dir: Path, newer_runs: tuple[dict[str, Any], ...]) -> _Run:
    """The files and documents of a board run that passed validation, v1 or v2 by its manifest's schema."""
    manifest = store.read_json(run_dir / store.MANIFEST_NAME)
    if manifest["schema"] == legacy_v1.TOURNAMENT_SCHEMA_V1:
        return _read_legacy_run(run_dir, newer_runs)
    config = TournamentConfig.from_json(store.read_json(run_dir / store.CONFIG_NAME, schema=store.CONFIG_SCHEMA))
    rows = parse_ledger(store.read_jsonl(run_dir / store.LEDGER_NAME, schema=store.LEDGER_SCHEMA))
    return _Run(
        name=run_dir.name,
        legacy=False,
        files={name: (run_dir / name).read_bytes() for name in RUN_FILES},
        format=config.format,
        decks=_deck_labels(config, rows),
        pairs_per_deck=config.pairs_per_matchup // (1 if config.deck_pool is None else len(config.deck_pool)),
        entries={spec.name: _entry(spec) for spec in config.bots},
        engine=EngineIdentity.from_json(manifest["engine"], "manifest.engine").to_json(),
        owners={entry.name: entry.owner for entry in registry.read_registry(run_dir / store.REGISTRY_NAME)},
        board=store.read_json(run_dir / store.LEADERBOARD_JSON_NAME, schema=store.LEADERBOARD_SCHEMA),
        config=config,
        manifest=manifest,
        newer_runs=newer_runs,
        forfeits=forfeit_split.collect(rows),
    )


def _read_snapshot(directory: Path, newer_runs: tuple[dict[str, Any], ...]) -> _Run:
    manifest = store.read_json(directory / store.MANIFEST_NAME)
    config = TournamentConfig.from_json(store.read_json(directory / store.CONFIG_NAME))
    files = {name: (directory / name).read_bytes() for name in (store.MANIFEST_NAME, *snapshot.FILES)}
    rows = []
    board_rows = []  # the games the board was fitted from: each receipt's matchup blocks, whole
    for receipt in manifest["sources"]:
        source = snapshot.source_directory(directory, receipt["run"])
        for name in RUN_FILES:
            files[f"sources/{receipt['run']}/{name}"] = (source / name).read_bytes()
        source_rows = parse_ledger(store.read_jsonl(source / store.LEDGER_NAME))
        rows.extend(source_rows)
        chosen = {tuple(sorted(pair)) for pair in receipt["matchups"]}
        board_rows.extend(row for row in source_rows if tuple(sorted(seat.name for seat in row.seats)) in chosen)
    return _Run(name=directory.name, legacy=False, files=files, format=config.format,
        decks=_deck_labels(config, rows), pairs_per_deck=config.pairs_per_matchup // len(config.deck_pool or (1,)),
        entries={spec.name: _entry(spec) for spec in config.bots}, engine=manifest["engine"],
        owners={entry.name: entry.owner for entry in registry.read_registry(directory / store.REGISTRY_NAME)},
        board=store.read_json(directory / store.LEADERBOARD_JSON_NAME), config=config, manifest=manifest,
        newer_runs=newer_runs, snapshot=True, forfeits=forfeit_split.collect(board_rows))


def _read_legacy_run(run_dir: Path, newer_runs: tuple[dict[str, Any], ...]) -> _Run:
    """A protocol v1 board run, read with the frozen reader (Decision 1)."""
    legacy = legacy_v1.read_v1_run(run_dir)
    return _Run(
        name=legacy.name,
        legacy=True,
        files={name: (run_dir / name).read_bytes() for name in LEGACY_RUN_FILES},
        format=legacy.format,
        decks=legacy.deck_labels,
        pairs_per_deck=legacy.pairs_per_deck,
        entries={spec.name: _entry(spec) for spec in legacy_v1.LegacyConfig.from_json(legacy.config).bots},
        engine=dict(legacy.engine),
        owners=dict(legacy.owners),
        board=legacy.board,
        config=None,
        manifest=None,
        newer_runs=newer_runs,
        forfeits=forfeit_split.collect(
            legacy_v1.parse_ledger(store.read_jsonl(run_dir / store.LEDGER_NAME, schema=legacy_v1.LEDGER_SCHEMA_V1))),
    )


def _entry(spec: Any) -> _Entry:
    """A recorded bot entry: an arena ``BotSpec``, or ``legacy_v1``'s for a v1 run."""
    return _Entry(type=spec.type, engine=spec.engine, tags=tuple(spec.training_style_tags), version=spec.version)


def _deck_labels(config: TournamentConfig, rows: Sequence[LedgerRow]) -> tuple[str, ...]:
    """The run's decks by the ledger's deck names (R3-25): the pool in order, or its one fixed pairing ("<p0>" or
    "<p0> vs <p1>"), as the leaderboard's deck tables label them.

    A catalog deck's name is the one the engine publishes, which the ledger
    records; an inline deck's is its configured name, which the ledger repeats.
    """
    names = {deck.catalog_id: deck.name for row in rows for deck in row.decks if deck.catalog_id is not None}

    def label(spec: Any) -> str:
        return spec.name if spec.catalog_id is None else names.get(spec.catalog_id, spec.catalog_id)

    if config.deck_pool is not None:
        return tuple(label(deck) for deck in config.deck_pool)
    assert config.decks is not None
    first, second = config.decks
    return (label(first) if first == second else f"{label(first)} vs {label(second)}",)


def _drift(benchmark: definition.Benchmark, run: _Run) -> tuple[list[str], frozenset[str]]:
    """How the arena config ``benchmark.json`` gives now differs from the one v2 ``run`` recorded.

    Both sides are canonical ``TournamentConfig`` JSON for the run's
    directory. Returns what differs, for the warning ("bot names", then
    "bot '<name>'" for each changed entry or "bot order", then the other
    top-level fields), and the bots whose entry differs or that the
    definition no longer lists: their display text may describe another
    bot, so the site shows them by registry name and owner.
    """
    assert run.config is not None
    recorded = run.config.to_json()
    if run.snapshot:
        benchmark = replace(benchmark, evaluation_targets=None, evaluation_matchups=None)
    current = TournamentConfig.from_json(benchmark.tournament_config(f"runs/{run.name}"))
    if run.snapshot:
        # Pending entrants are listed beside the snapshot, not fitted, so they are not drift.
        current = snapshot.without_entrants(current, tuple(run.board.get("evaluation", {}).get("pending", ())))
    current = current.to_json()
    if run.snapshot:
        recorded.pop("tournament_dir")
        current.pop("tournament_dir")
    if _same(recorded, current):
        return [], frozenset()
    was = {bot["name"]: bot for bot in recorded["bots"]}
    now = {bot["name"]: bot for bot in current["bots"]}
    stale = frozenset(name for name, entry in was.items() if name not in now or not _same(entry, now[name]))
    differences = ["bot names"] if was.keys() != now.keys() else []
    differences += [f"bot {name!r}" for name in sorted(stale) if name in now]
    if not differences and not _same(recorded["bots"], current["bots"]):
        differences.append("bot order")
    differences += sorted(
        field
        for field in recorded.keys() | current.keys()
        if field != "bots" and not _same(recorded.get(field), current.get(field))
    )
    return differences, stale


def _same(first: Any, second: Any) -> bool:
    """Whether two JSON values are the same canonical JSON (so ``1`` and ``true`` differ)."""
    return store.canonical_bytes(first) == store.canonical_bytes(second)


def _mixed_hero_bots(runs: Mapping[str, _Run], benchmark_ids: Sequence[str]) -> list[str]:
    """A warning for each Hero row that averages different registry bots (bot ids) under one name."""
    by_name: dict[str, dict[str, list[str]]] = {}  # name -> bot id -> benchmarks
    for bench_id in benchmark_ids:
        board = runs[bench_id].board
        for row in board["rows"]:
            if row["rated"] and row["bot_id"] != board["anchor"]["bot_id"]:
                by_name.setdefault(row["name"], {}).setdefault(row["bot_id"], []).append(bench_id)
    return [
        f"Hero chart: {name!r} averages different registry bots (different bot ids) across benchmarks "
        + ", ".join(sorted(bench_id for bench_ids in by_id.values() for bench_id in bench_ids))
        for name, by_id in sorted(by_name.items())
        if len(by_id) > 1
    ]


# ---------------- view models ----------------


def _home_view(
    benchmarks: Sequence[definition.Benchmark],
    runs: Mapping[str, _Run],
    stale: Mapping[str, frozenset[str]],
    table: hero.HeroTable,
    proposed: Sequence[definition.ProposedBenchmark],
    *, publications: Mapping[str, Sequence[dict[str, Any]]] | None = None, headline: str | None = None,
) -> dict[str, Any]:
    """The view of ``index.html``: the Hero chart, a card per benchmark, the proposed cards.

    With a ``headline`` a row's label, author and description come from that benchmark's definition first."""
    labelled = sorted(benchmarks, key=lambda benchmark: benchmark.id != headline)  # stable: id order otherwise
    return {
        "site": _SITE,
        "hero": {
            "rows": [_hero_row(row, labelled, runs, stale) for row in table.rows],
            "benchmark_count": len(table.benchmark_ids),
            "approximate": any(row.approximate for row in table.rows),
            "deck_pairings": {bench_id: _deck_pairing(runs[bench_id]) for bench_id in table.benchmark_ids},
            "headline": None if headline is None else _headline_view(
                headline, benchmarks, runs, headline in table.benchmark_ids),
        },
        "benchmarks": [{**_card(benchmark, runs.get(benchmark.id), stale.get(benchmark.id, frozenset())),
                        "other_runs": list((publications or {}).get(benchmark.id, ()))} for benchmark in benchmarks],
        "proposed": [{"title": item.title, "summary": item.summary, "needs": item.needs} for item in proposed],
    }


def _deck_pairing(run: _Run) -> str | None:
    """How the run's schedule pairs the decks of its pool (``mirror`` or ``all_pairs``); None for a protocol v1
    run and for a run without a deck pool."""
    config = run.config
    return None if config is None or config.deck_pool is None else config.deck_pairing


def _published_bot(
    benchmark: definition.Benchmark, run: _Run, name: str, stale: Mapping[str, frozenset[str]]
) -> definition.BenchmarkBot | None:
    """Display text for a recorded entrant, including the version check missing from name-only v1 matching."""
    bot = benchmark.bot(name)
    if bot is None or name in stale.get(benchmark.id, ()) or bot.entry["version"] != run.entries[name].version:
        return None
    return bot


def _hero_row(
    row: hero.HeroRow,
    benchmarks: Sequence[definition.Benchmark],
    runs: Mapping[str, _Run],
    stale: Mapping[str, frozenset[str]],
) -> dict[str, Any]:
    """A Hero row, labelled by the first contributing benchmark in the caller's order.

    As on that benchmark's page, a bot whose arena entry changed since its run
    (in ``stale``) shows its registry name and owner instead. Each chip says
    whether its benchmark's board run is protocol v1 (Decision 1, R3-20).
    """
    label, author, description = row.name, "", ""
    contributors = {chip.benchmark_id for chip in row.chips}
    for benchmark in benchmarks:
        if benchmark.id not in contributors:
            continue
        run = runs[benchmark.id]
        display = _display_of(_published_bot(benchmark, run, row.name, stale), row.name, run.owners[row.name])
        label, author, description = display["label"], display["author"], display["description"]
        break
    return {
        "name": row.name,
        "label": label,
        "author": author,
        "description": description,
        "score": row.score,
        "lower": row.lower,
        "upper": row.upper,
        "approximate": row.approximate,
        "interval_kind": hero.bootstrap_unit(runs[row.chips[0].benchmark_id].board) if len(row.chips) == 1 else None,
        "reference": row.reference,
        "bound": row.bound,
        "chips": [
            {
                "benchmark_id": chip.benchmark_id,
                "margin": chip.margin,
                "bound": chip.bound,
                "legacy": runs[chip.benchmark_id].legacy,
                "reference_panel": bool(runs[chip.benchmark_id].config and runs[chip.benchmark_id].config.opponent_panel),
            }
            for chip in row.chips
        ],
    }


def _models_view(
    benchmarks: Sequence[definition.Benchmark],
    runs: Mapping[str, _Run],
    stale: Mapping[str, frozenset[str]],
) -> dict[str, Any]:
    """The view of ``models.html``: one section per bot, linked from every bot name on the site.

    A bot's profile comes from the first published board listing it in
    benchmark id order. A stale or removed entry uses its registry facts.
    Definitions without a board row supply profiles only for new names.
    Ratings come from each benchmark's board run leaderboard, each saying
    whether that run is protocol v1. Sections order submitted models by best
    rating first, the anchor and builtins after them, ties by name.
    """
    sections: dict[str, dict[str, Any]] = {}
    for benchmark in benchmarks:
        run = runs.get(benchmark.id)
        if run is None:
            continue
        anchor_id = run.board["anchor"]["bot_id"]
        for row in run.board["rows"]:
            name = row["name"]
            if name not in sections:
                bot = _published_bot(benchmark, run, name, stale)
                sections[name] = _recorded_section(name, run) if bot is None else _definition_section(bot)
            rating = _model_rating(benchmark.id, row, anchor_id, run.legacy)
            rating["interval_kind"] = hero.bootstrap_unit(run.board)
            rating["reference_panel"] = bool(run.config and run.config.opponent_panel)
            sections[name]["benchmarks"].append(rating)
    for benchmark in benchmarks:
        for bot in benchmark.bots:
            if bot.name not in sections:
                sections[bot.name] = _definition_section(bot)
    return {"site": _SITE, "models": sorted(sections.values(), key=_model_order)}


def _definition_section(bot: definition.BenchmarkBot) -> dict[str, Any]:
    """A models section from the definition: the display text and the arena entry's facts."""
    display, entry = bot.display, bot.entry
    return {
        "name": bot.name,
        "label": display.label,
        "author": display.author,
        "description": display.description,
        "url": display.url,
        "kind": _model_kind(entry["type"]),
        "engine": entry.get("engine"),
        "tags": list(entry.get("training_style_tags", ())),
        "version": entry["version"],
        "benchmarks": [],
    }


def _recorded_section(name: str, run: _Run) -> dict[str, Any]:
    """A models section from a run's records, for a bot the definition no longer describes."""
    entry = run.entries[name]
    return {
        "name": name,
        "label": name,
        "author": run.owners[name],
        "description": "",
        "url": None,
        "kind": _model_kind(entry.type),
        "engine": None if entry.engine == "any" else entry.engine,
        "tags": list(entry.tags),
        "version": entry.version,
        "benchmarks": [],
    }


def _model_kind(bot_type: str) -> str:
    """The facts line's first item: builtins are the reference bots, everything else a submitted model."""
    return "builtin reference bot" if bot_type == "builtin" else "submitted model"


def _model_rating(bench_id: str, row: Mapping[str, Any], anchor_id: str, legacy: bool) -> dict[str, Any]:
    """One benchmark line of a models section: Elo above random and its interval, or "reference" for the anchor.

    ``legacy`` says the rating comes from a protocol v1 board run (Decision 1).
    """
    anchor = row["bot_id"] == anchor_id
    elo, interval = row["elo_milli"], row["ci95_elo_milli"]
    return {
        "id": bench_id,
        "href": f"b/{bench_id}/index.html",
        "version": row["version"],
        "bot_id": row["bot_id"],
        "reference": anchor,
        "margin": None if elo is None else (elo - _ANCHOR_ELO_MILLI) / 1000,
        "lower": None if interval is None else (interval[0] - _ANCHOR_ELO_MILLI) / 1000,
        "upper": None if interval is None else (interval[1] - _ANCHOR_ELO_MILLI) / 1000,
        "bound": None if anchor else hero.rating_bound(row),
        "legacy": legacy,
    }


def _model_order(section: Mapping[str, Any]) -> tuple[bool, float, str]:
    """Submitted models by best rating first, then the anchor and builtins; ties by name."""
    margins = [row["margin"] for row in section["benchmarks"] if row["margin"] is not None]
    best = max(margins, default=float("-inf"))
    return (section["kind"] == "builtin reference bot", -best, section["name"])


def _inline_pool_path(benchmark: definition.Benchmark) -> str | None:
    """Only a board explicitly offering its complete inline pool gets a download."""
    if benchmark.publish_deck_pool:
        return f"pools/{benchmark.id}.json"
    return None


def _card(benchmark: definition.Benchmark, run: _Run | None, stale: frozenset[str] = frozenset()) -> dict[str, Any]:
    """A benchmark card: the board run's counts and its top-rated bots when there is one, the definition's
    counts otherwise. ``stale`` names the bots shown by registry identity, as on the benchmark page."""
    card = {
        "id": benchmark.id,
        "title": benchmark.title,
        "summary": benchmark.summary,
        "engine_name": benchmark.engine_name,
    }
    if run is None:
        card.update(
            deck_count=len(benchmark.deck_pool), bot_count=len(benchmark.bots), games=None, run_name=None, href=None,
            pool_href=_inline_pool_path(benchmark),
        )
    else:
        card.update(
            deck_count=len(run.decks),
            bot_count=len(run.entries),
            games=run.board["games"]["total"],
            run_name=run.name,
            href=f"b/{benchmark.id}/index.html",
            leaders=_card_leaders(benchmark, run, stale),
        )
    return card


def _card_leaders(
    benchmark: definition.Benchmark, run: _Run, stale: frozenset[str], count: int = 3
) -> list[dict[str, Any]]:
    """The board's top ``count`` rated bots other than the anchor, in leaderboard order."""
    anchor_id = run.board["anchor"]["bot_id"]
    leaders = []
    for row in run.board["rows"]:
        if row["bot_id"] == anchor_id or row["elo_milli"] is None:
            continue
        bot = None if row["name"] in stale else benchmark.bot(row["name"])
        label = _display_of(bot, row["name"], run.owners.get(row["name"], ""))["label"]
        leaders.append({"label": label, "elo_milli": row["elo_milli"], "bound": hero.rating_bound(row)})
        if len(leaders) == count:
            break
    return leaders


def _benchmark_view(benchmark: definition.Benchmark, run: _Run, stale: frozenset[str]) -> dict[str, Any]:
    """The view of ``b/<id>/index.html``: the board run's numbers with the definition's text.

    The bots in ``stale`` (a v2 run's bots whose arena entry changed since the
    run, see ``_drift``, or a v1 run's bots the definition does not name) are
    shown by registry name and owner. Every protocol key of the renderer's
    contract is set, for a v1 run too (``_protocol_view``).
    """
    board = run.board
    display = {
        name: _display_of(None if name in stale else benchmark.bot(name), name, owner)
        for name, owner in run.owners.items()
    }
    anchor_id = board["anchor"]["bot_id"]
    overall = _leader_rows(board["rows"], anchor_id, display, run.forfeits.by_bot())
    tags = sorted({tag for row in overall for tag in row["tags"]})
    return {
        "site": _SITE,
        "id": benchmark.id,
        "title": benchmark.title,
        "summary": benchmark.summary,
        "format": run.format,
        "engine": run.engine,
        "decks": list(run.decks),
        "pairs_per_deck": run.pairs_per_deck,
        **_rating_facts(run),
        "evaluation": board.get("evaluation") or (
            {"opponents": list(run.config.opponent_panel), "caveat": snapshot.CAVEAT, "sources": [run.name]}
            if run.config and run.config.opponent_panel else None),
        **_protocol_view(run, display),
        "run": {
            "name": run.name,
            "games": {key: board["games"][key] for key in _GAME_COUNTS},
            "manifest_sha256": store.sha256_hex(run.files[store.MANIFEST_NAME]),
            "files": [{"name": name, "href": f"run/{name}", "bytes": len(data)} for name, data in run.files.items()],
            # uv run: a fresh clone has no spellbench on PATH until uv installs the project
            "validate_command": f"uv run spellbench validate benchmarks/{benchmark.id}/{'snapshots' if run.snapshot else 'runs'}/{run.name}",
            **_run_secrets(run),
        },
        "overall": overall,
        "deck_tables": [_deck_table(deck_slice, anchor_id, display, run.forfeits) for deck_slice in board["slices"]["deck"]],
        "style_tables": [{"tag": tag, "rows": [row for row in overall if tag in row["tags"]]} for tag in tags],
        "grid": _grid(board["rows"], board["matchups"], display, run.forfeits),
        "deck_pairing": run.config.deck_pairing if run.config is not None else "mirror",
        "deck_slices": run.config.deck_slices if run.config is not None else True,
        "deck_grid": _deck_grid(board.get("deck_grid"), display, run.forfeits),
    }


def _protocol_view(run: _Run, display: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The page's protocol keys: a v2 run's protocol, fairness verdict, information rules and attribution, or a v1
    run's legacy values; and the runs published after it, for both."""
    newer_runs = [dict(item) for item in run.newer_runs]
    if run.legacy:
        return {
            "protocol": {"name": _V1_PROTOCOL, "minor": None},
            "legacy": True,
            "fairness": None,
            "setup_rules": [],
            "attribution": [],
            "newer_runs": newer_runs,
            "withheld_runs": [dict(item) for item in run.withheld_runs],
        }
    manifest, config = run.manifest, run.config
    assert manifest is not None and config is not None
    validator = manifest["validator"]
    return {
        "protocol": {"name": manifest["protocol"]["name"], "minor": manifest["protocol"]["minor"]},
        "legacy": False,
        "fairness": {
            "label": manifest["information_rules"]["fairness_label"],
            "verdict": validator["verdict"],
            "decisions_checked": validator["decisions_checked"],
            "violations": len(validator["violations"]),
            "self_reported": manifest["isolation"]["self_reported"],  # spec 11.7, R3-9
        },
        "setup_rules": _setup_rules(manifest["information_rules"], config),
        "attribution": [
            {
                "name": row["name"],
                "label": display[row["name"]]["label"],
                "games": row["games_played"],
                "halts": row["halts_attributed"],
                "truncations": row["truncations_attributed"],
            }
            for row in run.board["rows"]
        ],
        "newer_runs": newer_runs,
        "withheld_runs": [dict(item) for item in run.withheld_runs],
    }


def _run_secrets(run: _Run) -> dict[str, Any]:
    """The run box's status, rated flag, commitment and revealed secret (spec 11.6).

    A v1 run predates the commitment: it stays on the board as it was
    published, a complete run without a secret to show (Decision 1).
    """
    if run.legacy:
        return {"status": "complete", "rated": True, "commitment": None, "run_secret": None}
    if run.snapshot:
        assert run.manifest is not None
        return {"status": "complete", "rated": run.manifest["run"]["rated"], "commitment": None, "run_secret": None}
    assert run.manifest is not None
    state, secrets = run.manifest["run"], run.manifest["secrets"]
    return {
        "status": state["status"],
        "rated": state["rated"],
        "commitment": secrets["commitment"],
        "run_secret": secrets["run_secret"],
    }


def _setup_rules(info: Mapping[str, Any], config: TournamentConfig) -> list[dict[str, str]]:
    """The information rules and the engine facts that change play, as the manifest records them (spec 12.2).

    The mulligan says when ``auto`` resolved to ``none`` because the engine
    has no London mulligan; every engine default is shown (spec 7.6), a null
    one as offered to the bots; the observation fields are the optional ones
    the engine provides (spec 6.9), in the spec's order.
    """
    rules = info["rules"]
    mulligan = rules["mulligan"]
    if mulligan == "none" and config.rules.mulligan == "auto":
        mulligan = "none (the engine offers no mulligans)"
    starting = rules["starting_player"]
    if rules["starting_seat"] is not None:
        starting += f" ({rules['starting_seat']} takes the first turn)"
    names = len(rules["card_name_domain"]["names"])
    audits = {item["name"]: item["audit"] for item in info["native_id_extensions"]}
    extensions = [
        name + (f" (native ids, audit {audits[name]})" if name in audits else "") for name in rules["extensions"]
    ]
    provided = [flag for flag in OBSERVATION_FLAGS if info["observation"][flag]]
    return [
        {"term": "Opponent decklist", "value": rules["opponent_decklist"]},
        {"term": "Mulligan", "value": mulligan},
        {"term": "Starting player", "value": starting},
        {"term": "Card-name domain", "value": f"{names} card name{'' if names == 1 else 's'}"},
        *(
            {"term": term, "value": info["engine_defaults"][key] or "offered to the bots"}
            for key, term in _ENGINE_DEFAULT_TERMS.items()
        ),
        {"term": "Optional observation fields", "value": ", ".join(provided) or "none"},
        {"term": "Extensions", "value": ", ".join(extensions) or "none"},
    ]


def _display_of(bot: definition.BenchmarkBot | None, name: str, owner: str) -> dict[str, Any]:
    """How the site shows bot ``name``: ``bot``'s display, else the registry name and owner."""
    if bot is None:
        return {"label": name, "author": owner, "description": "", "url": None}
    display = bot.display
    return {"label": display.label, "author": display.author, "description": display.description, "url": display.url}


def _leader_rows(
    rows: Sequence[Mapping[str, Any]],
    anchor_id: str,
    display: Mapping[str, Mapping[str, Any]],
    forfeits: Mapping[str, tuple[int, int]] = {},
) -> list[dict[str, Any]]:
    """Leaderboard rows (overall or one deck's), in leaderboard order.

    ``version`` is the rated bot's registry version. ``bound`` marks a rating
    that is only a bound (``hero.rating_bound``); the anchor's rating is
    fixed, so it never is. ``forfeits`` is the ledger's (forfeits lost, games
    won by an opponent's forfeit) by bot id for these rows' games; each row
    adds ``finished``, its record over finished games, and ``forfeits_won``.
    The rated ``wins``, ``draws``, ``losses`` and ``games`` are unchanged.
    """
    views = []
    for row in rows:
        anchor = row["bot_id"] == anchor_id
        lost, won = forfeits.get(row["bot_id"], (0, 0))
        if lost != row["forfeit_losses"]:
            raise SiteError(
                f"{row['name']}: the ledger has {lost} forfeit losses but the leaderboard counts {row['forfeit_losses']}"
            )
        views.append(
            {
                "rank": row["rank"],
                "name": row["name"],
                "version": row["version"],
                **display[row["name"]],  # label, author, description, url
                "tags": list(row["training_style_tags"]),
                "anchor": anchor,
                "elo_milli": row["elo_milli"],
                "ci_elo_milli": row["ci95_elo_milli"],
                "bound": None if anchor else hero.rating_bound(row),
                "wins": row["wins"],
                "draws": row["draws"],
                "losses": row["losses"],
                "games": row["games"],
                "forfeits": row["forfeit_losses"],
                "forfeits_won": won,
                "finished": forfeit_split.finished_record(
                    row["wins"], row["draws"], row["losses"], row["games"], lost, won),
            }
        )
    return views


def _deck_table(
    deck_slice: Mapping[str, Any],
    anchor_id: str,
    display: Mapping[str, Mapping[str, Any]],
    forfeits: forfeit_split.Forfeits = forfeit_split.Forfeits(),
) -> dict[str, Any]:
    """One deck's table from ``slices.deck``, with a reason for readers when it is not rated.

    The fit's own error text stays in ``fit_error``; the page shows it on hover.
    """
    status, fit_error = deck_slice["status"], deck_slice["fit_error"]
    if status == "ok":
        reason = None
    elif status == "no_rated_games":
        reason = "no rated games"
    elif fit_error == _ANCHOR_WITHOUT_PAIRS:
        reason = "the random bot has no complete pair on this deck"
    else:
        reason = "the ratings could not be fitted"
    return {
        "label": deck_slice["label"],
        "status": status,
        "reason": reason,
        "fit_error": fit_error,
        "rows": _leader_rows(deck_slice["rows"], anchor_id, display,
                             forfeits.by_bot(forfeit_split.pairing_key(deck_slice["decks"])) if "decks" in deck_slice else {}),
    }


def _grid(
    rows: Sequence[Mapping[str, Any]],
    matchups: Sequence[Mapping[str, Any]],
    display: Mapping[str, Mapping[str, Any]],
    forfeits: forfeit_split.Forfeits = forfeit_split.Forfeits(),
) -> dict[str, Any]:
    """Each overall bot's share of the points against each other, over complete pairs.

    A matchup stores bot ``a``'s share as ``a_score``; bot ``b``'s is its
    complement. A cell carries the matchup's rated ``games`` and the
    ``complete_pairs`` the share is computed over. The diagonal, a pair of
    bots without a matchup, and a matchup without complete pairs
    (``a_score`` null) have no cell. A matchup with forfeits (from the ledger,
    ``forfeits``) adds ``finished`` to its cells: the row bot's record and
    score over the matchup's finished games, with each side's forfeits.
    """
    by_bots = {frozenset((matchup["a_bot_id"], matchup["b_bot_id"])): matchup for matchup in matchups}
    lost_by_matchup = forfeits.by_matchup()
    cells: list[list[dict[str, Any] | None]] = []
    for i, row in enumerate(rows):
        line: list[dict[str, Any] | None] = []
        for j, other in enumerate(rows):
            matchup = by_bots.get(frozenset((row["bot_id"], other["bot_id"]))) if i != j else None
            if matchup is None or matchup["a_score"] is None:
                line.append(None)
                continue
            num, den = matchup["a_score"]["num"], matchup["a_score"]["den"]
            share = num / den if matchup["a_bot_id"] == row["bot_id"] else (den - num) / den
            cell = {"score": share, "games": matchup["games"], "complete_pairs": matchup["complete_pairs"]}
            lost_a, lost_b = lost_by_matchup.get((matchup["a_bot_id"], matchup["b_bot_id"]), (0, 0))
            if lost_a or lost_b:
                mine, theirs = (lost_a, lost_b) if matchup["a_bot_id"] == row["bot_id"] else (lost_b, lost_a)
                wins, losses = ((matchup["a_wins"], matchup["b_wins"]) if matchup["a_bot_id"] == row["bot_id"]
                                else (matchup["b_wins"], matchup["a_wins"]))
                record = forfeit_split.finished_record(wins, matchup["draws"], losses, matchup["games"], mine, theirs)
                cell["finished"] = {**record, "score": forfeit_split.finished_score(record),
                                    "forfeits": mine, "opponent_forfeits": theirs,
                                    "rated": {"wins": wins, "draws": matchup["draws"], "losses": losses,
                                              "games": matchup["games"]}}
            line.append(cell)
        cells.append(line)
    return {
        "names": [row["name"] for row in rows],
        "labels": [display[row["name"]]["label"] for row in rows],
        "descriptions": [display[row["name"]]["description"] for row in rows],
        "cells": cells,
    }


def _share(value: Mapping[str, int] | None) -> float | None:
    return None if value is None else value["num"] / value["den"]


def _deck_grid(
    grid: Mapping[str, Any] | None,
    display: Mapping[str, Mapping[str, Any]],
    forfeits: forfeit_split.Forfeits = forfeit_split.Forfeits(),
) -> dict[str, Any] | None:
    """The leaderboard's ``deck_grid`` for the page: full matrices, deck Elo rows and robustness scores.

    A stored cell holds the earlier deck's score; the page shows both halves, the later deck's as the complement
    (its interval mirrored). None when the board has no grid or the grid was skipped. A cell whose games hold
    forfeits (from the ledger, ``forfeits``; the strong-pilot report counts the games between its pilots) adds
    ``finished``, each half's score over finished games.
    """
    if grid is None or grid["status"] != "ok":
        return None
    decks = grid["decks"]
    position = {deck: index for index, deck in enumerate(decks)}
    reports = []
    for report in grid["reports"]:
        if report["status"] != "ok":
            continue
        cells: list[list[dict[str, Any] | None]] = [[None] * len(decks) for _ in decks]
        lost_by_cell = forfeits.by_decks(decks, report["bot_ids"] if report["pilots"] != "all" else None)
        for cell in report["cells"]:
            if cell["score"] is None:
                continue
            i, j = position[cell["deck"]], position[cell["opponent"]]
            score = _share(cell["score"])
            ci = cell["score_ci95"]
            low, high = (None, None) if ci is None else (_share(ci["lower"]), _share(ci["upper"]))
            base = {"games": cell["games"], "complete_pairs": cell["complete_pairs"]}
            cells[i][j] = {**base, "score": score, "low": low, "high": high}
            cells[j][i] = {**base, "score": 1 - score, "low": None if high is None else 1 - high,
                           "high": None if low is None else 1 - low}
            lost_first, lost_second = lost_by_cell.get((i, j), (0, 0))  # the stored cell's i is the earlier deck
            if lost_first or lost_second:
                record = forfeit_split.finished_record(
                    cell["wins"], cell["draws"], cell["losses"], cell["games"], lost_first, lost_second)
                share = forfeit_split.finished_score(record)
                rated = {key: cell[key] for key in ("wins", "draws", "losses", "games")}
                cells[i][j]["finished"] = {**record, "score": share, "forfeits": lost_first,
                                           "opponent_forfeits": lost_second, "rated": rated}
                cells[j][i]["finished"] = {**record, "wins": record["losses"], "losses": record["wins"],
                                           "score": None if share is None else 1 - share,
                                           "forfeits": lost_second, "opponent_forfeits": lost_first,
                                           "rated": {**rated, "wins": rated["losses"], "losses": rated["wins"]}}
        deck_ratings = report["deck_ratings"]
        rated = deck_ratings is not None and deck_ratings["status"] == "ok"
        reports.append({
            "pilots": report["pilots"],
            "cells": cells,
            "ratings": [{"deck": row["deck"], "elo_milli": row["elo_milli"], "ci95_elo_milli": row["ci95_elo_milli"]}
                        for row in deck_ratings["rows"]] if rated else [],
            "residual": None if not rated or deck_ratings["residual_rms_e6"] is None
            else deck_ratings["residual_rms_e6"] / 1_000_000,
        })
    robustness = []
    for bot in grid["robustness"]:
        shown = display.get(bot["name"], {"label": bot["name"], "description": ""})
        robustness.append({
            "name": bot["name"], "label": shown["label"], "description": shown["description"],
            **{field: [None if record["games"] == 0 else (2 * record["wins"] + record["draws"]) / (2 * record["games"])
                       for record in bot[field]] for field in ("by_own_deck", "by_opponent_deck")},
        })
    return {"decks": decks, "reports": reports, "robustness": robustness}


# ---------------- writing ----------------


def _sitemap(site_url: str, pages: Iterable[str]) -> bytes:
    """A sitemap listing every page by its canonical URL (``index.html`` as its directory), for search engines."""
    urls = sorted(site_url + (page[: -len("index.html")] if page.endswith("index.html") else page) for page in pages)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
             *(f"<url><loc>{html.escape(url)}</loc></url>" for url in urls),
             "</urlset>"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _write_site(out_dir: Path, files: Mapping[str, bytes]) -> None:
    """Replace ``out_dir`` with ``files``, unless it is something other than a site build."""
    if out_dir.exists():
        if not out_dir.is_dir() or (any(out_dir.iterdir()) and not (out_dir / SITE_MARKER).is_file()):
            raise SiteError(f"refusing to overwrite {out_dir}: it is not a spellbench site build")
        shutil.rmtree(out_dir)
    for name, data in files.items():
        path = out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

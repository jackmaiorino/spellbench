"""The ``spellbench`` command line: run / validate / leaderboard / bench / deal-swap / site / bot / practice.

- ``spellbench practice [OPTIONS] -- BOT [ARGS...]`` starts a private session.
  Use ``practice list`` for the catalog and ``practice show FILE`` to view results locally.
  Use ``practice post FILE`` to share or ``practice official`` to request a separate rated run.

- ``spellbench run CONFIG.json [--placement TEXT]``: run a protocol v2
  tournament under a fresh run secret and publish its artifacts into the
  config's ``tournament_dir``, then print its status, whether it is rated
  (never: it has no commitment proof, Decision 3) and its allocation. The
  launch guard plans it first (Decision 10): a substantial run needs the
  placement note, the evidence file sits beside the run directory, and a
  run that would breach the 60 GiB disk reserve is refused. Unrated runs may
  keep less: ``SPELLBENCH_DISK_RESERVE_GIB`` is the reserve in whole GiB.
- ``spellbench validate TOURNAMENT_DIR``: verify every manifest digest and
  re-derive the leaderboard (every rating) from the match ledger, comparing
  bytes.
- ``spellbench leaderboard TOURNAMENT_DIR``: print the leaderboard table.
- ``spellbench deal-swap RUN_DIR --out OUT_DIR [--matchup BOT_A,BOT_B]
  [--games i,j,...] [--workers N] [--same-seats] [--placement TEXT]``: unrated
  diagnostic that replays selected games of a published protocol v2 run from
  its revealed secret with the two bots' seats swapped (or unchanged under
  ``--same-seats`` as a determinism self-check) into OUT_DIR outside
  ``benchmarks/``.
- ``spellbench bench commit BENCHMARK_DIR --placement TEXT [--date
  YYYY-MM-DD] [--review-branch BRANCH]``: check the rated run's local values, then commit and push
  the next run's ``COMMITMENT.json`` and only then keep its secret, outside
  the repository (spec 11.6, Decision 9). A review branch stages it for a PR and cannot play before merge;
  record a third-party timestamp
  for that commit next.
- ``spellbench bench run BENCHMARK_DIR (--run NAME --proof REF | --unrated
  [--date YYYY-MM-DD] [--placement TEXT])``: play the committed run NAME
  under its pushed commitment, with REF the commitment's third-party
  timestamp, or an unrated run under a fresh secret, into
  ``BENCHMARK_DIR/runs/<name>/``, guarded (Decision 10), then validate it
  and print its allocation.
- ``spellbench bench reveal BENCHMARK_DIR --run NAME [--reason REASON |
  --withheld]``: publish the secret of a committed run that stopped before
  its manifest (killed, or never started) as ``REVEAL.json``, with a reason
  from ``REVEAL_REASONS`` (default ``interrupted``), after moving the
  attempt's unpublished files beside the secret, then validate it. With
  ``--withheld``, publish a run whose secret was lost after its push as
  withheld (spec 11.6).
- ``spellbench bench rerun RUN_DIR [--game N]... [--placement TEXT]``:
  replay a published run's games (all by default) from its revealed secret,
  planned like any launch, and report each one whose ledger row differs from
  the ledger's.
- ``spellbench site BENCHMARKS_DIR OUT_DIR [--jobs N]``: validate every
  benchmark's latest run (N at once), then build the static site into
  OUT_DIR.
- ``spellbench charts BENCHMARKS_DIR OUT_DIR [--preview RUN_DIR]...``: write
  the site's hero charts (one SVG per benchmark and per track) into OUT_DIR;
  each ``--preview`` adds a chart of that run or snapshot, labelled unrated
  when it is not rated.
- ``spellbench bot NAME [--seed N]``: serve a builtin bot (protocol v2) as an
  agent-role subprocess (so configs can reference builtins over stdio too).
- ``spellbench conformance engine --format FORMAT --deck CATALOG_ID [--deck ...]
  [--games N] [--timeout-s SECONDS] -- ENGINE ARGV...``: hold an engine to the
  conformance checks (``spellbench.conformance``), one line per check; exit 0
  only when every check passes.

Exit codes: 0 success, 1 validation/run failure (a launch guard's refusal
included), 2 usage.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Sequence

from .. import bot
from ..builtins import BUILTIN_VERSIONS, create_builtin_bot
from ..errors import ValidationError
from ..run_secret import RunSecret
from ..wire import strict_json_loads
from . import runner, store
from .machine import unrated_reserve_bytes
from .throughput import ThroughputError
from .validate import REVEAL_REASONS, validate_tournament_dir

_USAGE = (
    "usage:\n"
    "  spellbench practice [OPTIONS] -- BOT [ARGS...] | list | show FILE | post FILE | official\n"
    "  spellbench run CONFIG.json [--placement TEXT]\n"
    "  spellbench validate TOURNAMENT_DIR\n"
    "  spellbench leaderboard TOURNAMENT_DIR\n"
    "  spellbench deal-swap RUN_DIR --out OUT_DIR [--matchup BOT_A,BOT_B] [--games i,j,...]"
    " [--workers N] [--same-seats] [--placement TEXT]\n"
    "  spellbench bench commit BENCHMARK_DIR --placement TEXT [--date YYYY-MM-DD] [--review-branch BRANCH]\n"
    "  spellbench bench run BENCHMARK_DIR (--run NAME --proof REF | --unrated [--date YYYY-MM-DD]"
    " [--placement TEXT])\n"
    f"  spellbench bench reveal BENCHMARK_DIR --run NAME [--reason {'|'.join(REVEAL_REASONS)} | --withheld]\n"
    "  spellbench bench rerun RUN_DIR [--game N]... [--placement TEXT]\n"
    "  spellbench site BENCHMARKS_DIR OUT_DIR [--jobs N]\n"
    "  spellbench charts BENCHMARKS_DIR OUT_DIR [--preview RUN_DIR]...\n"
    "  spellbench bot NAME [--seed N]\n"
    "  spellbench conformance engine --format FORMAT --deck CATALOG_ID [--deck CATALOG_ID ...] [--games N]"
    " [--timeout-s SECONDS] -- ENGINE [ARG ...]"
)
_DEAL_SWAP_USAGE = (
    "usage: spellbench deal-swap RUN_DIR --out OUT_DIR [--matchup BOT_A,BOT_B] [--games i,j,...]"
    " [--workers N] [--same-seats] [--placement TEXT]"
)
_BENCH_USAGE = (
    "usage:\n"
    "  spellbench bench prepare BENCHMARK_DIR [--unrated] [--check]\n"
    "  spellbench bench compose BENCHMARK_DIR [--unrated] [--date YYYY-MM-DD]\n"
    "  spellbench bench commit BENCHMARK_DIR --placement TEXT [--date YYYY-MM-DD]\n"
    "  spellbench bench run BENCHMARK_DIR (--run NAME --proof REF | --unrated [--date YYYY-MM-DD]"
    " [--placement TEXT])\n"
    f"  spellbench bench reveal BENCHMARK_DIR --run NAME [--reason {'|'.join(REVEAL_REASONS)} | --withheld]\n"
    "  spellbench bench rerun RUN_DIR [--game N]... [--placement TEXT]"
)
_CONFORMANCE_USAGE = (
    "usage: spellbench conformance engine --format FORMAT --deck CATALOG_ID [--deck CATALOG_ID ...] [--games N]"
    " [--timeout-s SECONDS] -- ENGINE [ARG ...]"
)


def _load_config(path: Path) -> runner.TournamentConfig:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise runner.TournamentError(f"cannot read config {path}: {exc}") from exc
    try:
        value = strict_json_loads(raw)
    except Exception as exc:
        raise runner.TournamentError(f"config is not strict canonical JSON: {exc}") from exc
    return runner.TournamentConfig.from_json(value)


def _print_games(summary: runner.TournamentSummary) -> None:
    """The games and leaderboard-status lines of ``run`` and ``bench run``."""
    print(
        f"games: {summary.games_total} total, {summary.games_rated} rated, "
        f"{summary.games_truncated} truncated, {summary.games_halted} halted, "
        f"{summary.games_forfeit} forfeit"
    )
    print(f"leaderboard status: {summary.leaderboard_status}")


def _print_allocation(summary: runner.TournamentSummary) -> None:
    """The last line of ``run`` and ``bench run``: the allocation the launch guard planned (Decision 10)."""
    allocation = summary.manifest["allocation"]
    print(f"allocation: {allocation['kind']} ({allocation['workers']} workers)")


def _cmd_run(argv: Sequence[str]) -> int:
    if len(argv) not in (1, 3) or (len(argv) == 3 and argv[1] != "--placement"):
        print("usage: spellbench run CONFIG.json [--placement TEXT]", file=sys.stderr)
        return 2
    from ..bench import definition  # arena never imports bench at module level (R3-4)
    from ..bench.run import EVIDENCE_NAME, _placeholders, plan_for, run_files

    config = _load_config(Path(argv[0]))
    # ${NAME} resolves as on a board: from the environment, then from benchmarks/local.json.
    values = definition.placeholder_values(_placeholders(config), definition.load_local_values(Path("benchmarks")),
                                           os.environ)

    def resolve(text: str) -> str:
        return definition.substitute(text, values)

    executed = runner.executed_config(config, resolve)
    directory = Path(config.tournament_dir)
    if directory.exists():  # a published run is refused before the guard plays a qualification game
        store.prepare_tournament_dir(directory, allowed=(store.COMMITMENT_NAME,))
    # The launch guard plans the run (Decision 10), its evidence beside the run directory; nothing is pinned. A
    # fresh secret per run (spec 11.6), and no commitment proof, so the run is unrated (Decision 3).
    allocation = plan_for(executed, placement=argv[2] if len(argv) == 3 else None,
                          evidence=directory.parent / EVIDENCE_NAME, volumes={"run_dir": directory.parent},
                          files=run_files(executed), reserve_bytes=unrated_reserve_bytes(os.environ), written=config)
    summary = runner.run_tournament(config, run_secret=RunSecret.generate(), allocation=allocation, resolve=resolve)
    print(f"tournament published: {summary.tournament_dir}")
    _print_games(summary)
    print(f"status: {summary.status} ({'rated' if summary.rated else 'unrated'})")
    _print_allocation(summary)
    return 0


def _cmd_validate(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        print("usage: spellbench validate TOURNAMENT_DIR", file=sys.stderr)
        return 2
    failures = validate_tournament_dir(Path(argv[0]))
    if failures:
        for failure in failures:
            print(f"FAIL {failure}", file=sys.stderr)
        return 1
    print(f"OK {argv[0]}: digests verified, ratings re-derived from the ledger")
    return 0


def _cmd_leaderboard(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        print("usage: spellbench leaderboard TOURNAMENT_DIR", file=sys.stderr)
        return 2
    path = Path(argv[0]) / store.LEADERBOARD_MD_NAME
    if not path.is_file():
        print(f"no leaderboard at {path} (run a tournament first)", file=sys.stderr)
        return 1
    sys.stdout.write(path.read_text(encoding="utf-8"))
    return 0


def _bench_options(
    args: Sequence[str], *, values: Sequence[str] = (), flags: Sequence[str] = (), repeated: Sequence[str] = ()
) -> dict[str, Any] | None:
    """The options of a ``bench`` command, or None for a usage error: each of ``values`` takes one value and may
    appear once, each of ``repeated`` takes one value each time (a list), each of ``flags`` stands alone."""
    options: dict[str, Any] = {name: [] for name in repeated}
    index = 0
    while index < len(args):
        name = args[index]
        if name in flags and name not in options:
            options[name] = True
            index += 1
        elif name in repeated and index + 1 < len(args):
            options[name].append(args[index + 1])
            index += 2
        elif name in values and name not in options and index + 1 < len(args):
            options[name] = args[index + 1]
            index += 2
        else:
            return None
    return options


def _report_failures(failures: Sequence[str]) -> int:
    """Each validate failure on stderr and exit 1, or ``validate: OK`` and exit 0."""
    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    if failures:
        return 1
    print("validate: OK")
    return 0


def _bench_commit(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench.commit import commit_run

    options = _bench_options(args, values=("--placement", "--date", "--review-branch"))
    if options is None or "--placement" not in options:
        return None
    # commit_run holds Ctrl+C until the secret is kept; this hold lasts until the operator has read what was
    # published, and a Ctrl+C held meanwhile then stops the command (spec 11.6, R3-31).
    with runner.deferred_interrupts():
        committed = commit_run(directory, placement=options["--placement"], date=options.get("--date"),
                               review_branch=options.get("--review-branch"))
        print(f"commitment pushed, so it is public: {committed.run_dir / store.COMMITMENT_NAME} in commit "
              f"{committed.commit}")
        print(f"commitment: {committed.commitment}")
        print(f"run secret kept outside the repository: {committed.secret_path}")
        if "--review-branch" in options:
            print(f"review required: open a PR from {options['--review-branch']}; play is refused until its "
                  "commitment reaches origin's default branch. Use your own run worktree at the reviewed commit "
                  "and retain the existing private secret.")
        print(f"next: record a third-party timestamp for commit {committed.commit} (an issue comment, a signed "
              f"release, or an OpenTimestamps proof), then run: spellbench bench run {directory} --run "
              f"{committed.run_dir.name} --proof <the timestamp's link>")
    return 0


def _bench_run(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench.run import run_benchmark

    options = _bench_options(args, values=("--run", "--proof", "--date", "--placement"), flags=("--unrated",))
    if options is None:
        return None
    committed = {"--run", "--proof"} <= set(options) and not {"--unrated", "--date", "--placement"} & set(options)
    unrated = "--unrated" in options and not {"--run", "--proof"} & set(options)
    if not (committed or unrated):
        return None
    result = run_benchmark(directory, run=options.get("--run"), proof=options.get("--proof"), unrated=unrated,
                           date=options.get("--date"), placement=options.get("--placement"))
    print(f"benchmark run published: {result.run_dir}")
    _print_games(result.summary)
    code = _report_failures(result.failures)
    _print_allocation(result.summary)
    record = result.summary.manifest.get("validity")
    if record is not None:
        print(f"validity: {record['verdict']} ({record['unit']['unit']})")
    if record is not None and record["verdict"] == "fail":
        # Published in full and excluded by its own record: no rating, and no snapshot from it.
        for failure in record["failures"]:
            print(f"validity: {failure}", file=sys.stderr)
        print("the run stays published and is excluded from measurement; it is not topped up or replaced",
              file=sys.stderr)
        return 1
    if code == 0 and result.summary.status == "complete":
        from ..bench import definition, panel
        benchmark = definition.load_benchmark(directory)
        if benchmark.opponent_panel and benchmark.evaluation_matchups is not None:
            # The definition listed what to play, so other matchups can be missing still, as after one of several shards.
            print("this run played the matchups listed in benchmark.json; once none is missing, compose the snapshot "
                  "with spellbench bench compose")
        elif benchmark.opponent_panel:
            path = panel.compose_benchmark(directory, unrated=not result.summary.rated)
            print(f"reference-panel snapshot published: {path}")
            code = _report_failures(validate_tournament_dir(path))
    return code


def _bench_reveal(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench import definition
    from ..bench.commit import attempt_dir, reveal_run, run_lock, withhold_run

    options = _bench_options(args, values=("--run", "--reason"), flags=("--withheld",))
    if options is None or "--run" not in options or {"--reason", "--withheld"} <= set(options):
        return None
    reason = options.get("--reason", "interrupted")
    if reason not in REVEAL_REASONS:
        return None
    name = options["--run"]
    definition.run_sort_key(name)  # a run name, never a path
    directory = directory.resolve()
    benchmark = definition.load_benchmark(directory)
    run_dir = directory / definition.RUNS_DIR / name
    # Only the invocation that owns the run reveals it, so a run another invocation is playing never is (R3-14).
    with run_lock(run_dir, benchmark_id=benchmark.id):
        attempt = attempt_dir(run_dir, benchmark_id=benchmark.id)
        before = set(attempt.iterdir()) if attempt.is_dir() else set()
        if "--withheld" in options:
            path = withhold_run(run_dir, benchmark_id=benchmark.id)
        else:
            path = reveal_run(run_dir, benchmark_id=benchmark.id, reason=reason)
        moved = sorted(entry.name for entry in (set(attempt.iterdir()) if attempt.is_dir() else set()) - before)
    if "--withheld" in options:
        print(f"WARNING: {benchmark.id} run {name} is published as withheld: its secret is lost, so nobody can check "
              "its commitment, and the site shows the run as withheld (spec 11.6)", file=sys.stderr)
        print(f"run withheld: {path}")
    else:
        print(f"run revealed: {path}")
    if moved:
        print(f"the unpublished files of the attempt ({', '.join(moved)}) moved outside the repository, to {attempt}")
    print("next: commit and push it; spec 11.6 publishes every committed run")
    return _report_failures(validate_tournament_dir(run_dir))


def _bench_rerun(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench.run import rerun_games

    options = _bench_options(args, values=("--placement",), repeated=("--game",))
    if options is None or not all(value.isascii() and value.isdigit() for value in options["--game"]):
        return None
    mismatches = rerun_games(directory, games=[int(value) for value in options["--game"]] or None,
                             placement=options.get("--placement"))
    for mismatch in mismatches:
        print(f"FAIL {mismatch}", file=sys.stderr)
    if mismatches:
        return 1
    print(f"OK {directory}: every replayed game matches its ledger row, field by field")
    return 0


def _bench_prepare(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench import definition
    from ..bench.panel import check_prepared, prepare_benchmark
    options = _bench_options(args, flags=("--unrated", "--check"))
    if options is None:
        return None
    if "--check" in options:
        problems = check_prepared(directory, unrated="--unrated" in options)
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        if not problems:
            print("prepare check: OK, benchmark.json is the file bench prepare writes here")
        return 1 if problems else 0
    targets = prepare_benchmark(directory, unrated="--unrated" in options)
    print(f"evaluation targets: {', '.join(targets) if targets else 'none; no games needed'}")
    listed = definition.load_benchmark(directory).evaluation_matchups
    if listed is not None:
        print(f"matchups to play ({len(listed)}, those still missing): " + ", ".join(f"{a} vs {b}" for a, b in listed))
    print("review and commit benchmark.json before bench commit" if targets else
          "next: spellbench bench compose to refit the saved results")
    return 0


def _bench_compose(directory: Path, args: Sequence[str]) -> int | None:
    from ..bench.panel import compose_benchmark
    options = _bench_options(args, values=("--date",), flags=("--unrated",))
    if options is None:
        return None
    path = compose_benchmark(directory, unrated="--unrated" in options, date=options.get("--date"))
    print(f"reference-panel snapshot published: {path}; no games played")
    if "--unrated" in options:
        print("unrated preview; excluded from the public leaderboard")
    return _report_failures(validate_tournament_dir(path))


def _cmd_bench(argv: Sequence[str]) -> int:
    # Imported inside each command so `spellbench bot`, spawned once per seat per game, starts without the
    # benchmark modules (and arena modules never import bench at module level, R3-4).
    commands = {"commit": _bench_commit, "run": _bench_run, "reveal": _bench_reveal, "rerun": _bench_rerun,
                "prepare": _bench_prepare, "compose": _bench_compose}
    if len(argv) < 2 or argv[0] not in commands or argv[1].startswith("--"):
        print(_BENCH_USAGE, file=sys.stderr)
        return 2
    code = commands[argv[0]](Path(argv[1]), argv[2:])
    if code is None:
        print(_BENCH_USAGE, file=sys.stderr)
        return 2
    return code


def _cmd_charts(argv: Sequence[str]) -> int:
    import tempfile

    from ..site.build import build_site
    from ..site.charts import preview_chart

    previews = [Path(argv[i + 1]) for i in range(2, len(argv) - 1, 2) if argv[i] == "--preview"]
    if len(argv) < 2 or len(argv) % 2 or len(previews) != (len(argv) - 2) // 2:
        print("usage: spellbench charts BENCHMARKS_DIR OUT_DIR [--preview RUN_DIR]...", file=sys.stderr)
        return 2
    for run_dir in previews:
        failures = validate_tournament_dir(run_dir)
        if failures:
            print(f"error: {run_dir} does not validate: " + "; ".join(failures), file=sys.stderr)
            return 1
    out_dir = Path(argv[1])
    written = []
    with tempfile.TemporaryDirectory() as scratch:
        site = Path(scratch) / "site"  # the site's own selection and validation choose every board
        for warning in build_site(Path(argv[0]), site):
            print(f"warning: {warning}", file=sys.stderr)
        out_dir.mkdir(parents=True, exist_ok=True)
        for chart in sorted((site / "charts").rglob("*.svg")):
            name = chart.name if chart.parent.name == "charts" else f"track-{chart.name}"
            (out_dir / name).write_bytes(chart.read_bytes())
            written.append(name)
    for run_dir in previews:
        name = f"preview-{run_dir.parent.parent.name}-{run_dir.name}.svg"
        (out_dir / name).write_bytes(preview_chart(run_dir).encode("utf-8"))
        written.append(name)
    print(f"charts written to {out_dir}: " + ", ".join(written))
    return 0


def _cmd_site(argv: Sequence[str]) -> int:
    # Imported here so `spellbench bot`, spawned once per seat per game, starts without the site modules.
    from ..site.build import build_site

    jobs = 1
    if len(argv) == 4 and argv[2] == "--jobs" and argv[3].isascii() and argv[3].isdigit():
        jobs, argv = int(argv[3]), argv[:2]
    if len(argv) != 2 or jobs < 1:
        print("usage: spellbench site BENCHMARKS_DIR OUT_DIR [--jobs N]", file=sys.stderr)
        return 2
    out_dir = Path(argv[1])
    for warning in build_site(Path(argv[0]), out_dir, workers=jobs):
        print(f"warning: {warning}", file=sys.stderr)
    print(f"site built: {out_dir}")
    return 0


def _cmd_bot(argv: Sequence[str]) -> int:
    if not argv or argv[0] not in BUILTIN_VERSIONS:
        print(
            f"usage: spellbench bot NAME [--seed N] (builtins: {', '.join(sorted(BUILTIN_VERSIONS))})",
            file=sys.stderr,
        )
        return 2
    name = argv[0]
    seed = 0
    rest = list(argv[1:])
    if rest:
        if len(rest) != 2 or rest[0] != "--seed":
            print("usage: spellbench bot NAME [--seed N]", file=sys.stderr)
            return 2
        try:
            seed = int(rest[1])
        except ValueError:
            print("--seed must be an integer", file=sys.stderr)
            return 2
        if seed < 0:
            print("--seed must be nonnegative", file=sys.stderr)
            return 2
    return bot.serve(create_builtin_bot(name, seed=seed), name=name, version=BUILTIN_VERSIONS[name])


def _conformance_options(argv: Sequence[str]) -> tuple[list[str], dict[str, Any]] | None:
    """The engine command and the ``check_engine`` keywords of ``conformance engine``, or None for a usage error.

    Everything after the first ``--`` is the engine command, so it may hold ``--`` and option names itself. Only
    the syntax is checked here: ``check_engine`` refuses values out of range (``games`` below 1, say).
    """
    args = list(argv)
    if not args or args[0] != "engine" or "--" not in args:
        return None
    split = args.index("--")
    options, engine = args[1:split], args[split + 1 :]
    if not engine or len(options) % 2:
        return None
    keywords: dict[str, Any] = {"decks": []}
    for flag, value in zip(options[::2], options[1::2]):
        if flag == "--deck":
            keywords["decks"].append(value)
        elif flag == "--format" and "format" not in keywords:
            keywords["format"] = value
        elif flag == "--games" and "games" not in keywords:
            if not value.isascii() or not value.isdigit():
                return None
            keywords["games"] = int(value)
        elif flag == "--timeout-s" and "timeout_s" not in keywords:
            try:
                keywords["timeout_s"] = float(value)
            except ValueError:
                return None
        else:
            return None
    if "format" not in keywords or not keywords["decks"]:
        return None
    return engine, keywords


def _cmd_conformance(argv: Sequence[str]) -> int:
    # Imported here so `spellbench bot`, spawned once per seat per game, starts without the conformance runner.
    from .. import conformance

    parsed = _conformance_options(argv)
    if parsed is None:
        print(_CONFORMANCE_USAGE, file=sys.stderr)
        return 2
    engine, keywords = parsed
    try:
        report = conformance.check_engine(engine, **keywords)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(_CONFORMANCE_USAGE, file=sys.stderr)
        return 2
    # An engine's error messages reach the details: escape what stdout cannot encode (a Windows pipe is cp1252).
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(report.render().encode(encoding, "backslashreplace").decode(encoding))
    return 0 if report.passed else 1


def _parse_deal_swap_options(argv: Sequence[str]) -> dict[str, Any] | None:
    """Parse ``deal-swap`` arguments, or return None on a usage error."""
    if not argv or argv[0].startswith("--"):
        return None
    run_dir = Path(argv[0])
    options = _bench_options(
        argv[1:],
        values=("--out", "--matchup", "--games", "--workers", "--placement"),
        flags=("--same-seats",),
    )
    if options is None or "--out" not in options or not options["--out"]:
        return None
    matchup: tuple[str, str] | None = None
    if "--matchup" in options:
        parts = options["--matchup"].split(",")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return None
        matchup = (parts[0], parts[1])
    games: list[int] | None = None
    if "--games" in options:
        parts = options["--games"].split(",")
        if not parts or not all(part.isascii() and part.isdigit() for part in parts):
            return None
        games = [int(part) for part in parts]
    workers: int | None = None
    if "--workers" in options:
        raw_workers = options["--workers"]
        if not raw_workers.isascii() or not raw_workers.isdigit():
            return None
        workers = int(raw_workers)
        if workers < 1:
            return None
    return {
        "run_dir": run_dir,
        "out_dir": Path(options["--out"]),
        "matchup": matchup,
        "games": games,
        "workers": workers,
        "same_seats": "--same-seats" in options,
        "placement": options.get("--placement"),
    }


def _cmd_deal_swap(argv: Sequence[str]) -> int:
    # Imported here so `spellbench bot`, spawned once per seat per game, starts without extra arena helpers.
    from . import deal_swap

    parsed = _parse_deal_swap_options(argv)
    if parsed is None:
        print(_DEAL_SWAP_USAGE, file=sys.stderr)
        return 2
    result = deal_swap.run_deal_swap(
        parsed["run_dir"],
        out_dir=parsed["out_dir"],
        matchup=parsed["matchup"],
        games=parsed["games"],
        workers=parsed["workers"],
        same_seats=parsed["same_seats"],
        placement=parsed["placement"],
    )
    totals = result.summary["totals"]
    mode = "same seats" if parsed["same_seats"] else "swapped seats"
    workers = result.summary["selection"]["workers"]
    print(f"deal-swap replay written (unrated diagnostic): {result.out_dir}")
    print(f"mode: {mode}, games: {totals['games']}, workers: {workers}")
    if parsed["same_seats"]:
        print(
            f"digests: {totals['digest_matches']}/{totals['games']} matched "
            f"({totals['digest_mismatches']} mismatched, {totals['failed_replays']} failed)"
        )
    print(f"files: {deal_swap.REPLAYS_NAME}, {deal_swap.SUMMARY_JSON_NAME}, {deal_swap.SUMMARY_MD_NAME}")
    return 1 if result.failed_replays else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(_USAGE, file=sys.stderr)
        return 2
    command, rest = args[0], args[1:]
    try:
        if command == "practice":
            from .. import practice_client

            return practice_client.main(rest)
        if command == "run":
            return _cmd_run(rest)
        if command == "validate":
            return _cmd_validate(rest)
        if command == "leaderboard":
            return _cmd_leaderboard(rest)
        if command == "deal-swap":
            return _cmd_deal_swap(rest)
        if command == "bench":
            return _cmd_bench(rest)
        if command == "site":
            return _cmd_site(rest)
        if command == "charts":
            return _cmd_charts(rest)
        if command == "bot":
            return _cmd_bot(rest)
        if command == "conformance":
            return _cmd_conformance(rest)
    except Exception as exc:
        if not _input_error(exc):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(_USAGE, file=sys.stderr)
    return 2


def _input_error(exc: Exception) -> bool:
    """Whether ``main`` reports ``exc`` as ``error: ...`` with exit 1 rather than a traceback (R3-29): an input
    error, or a launch guard's refusal (``ThroughputError``, ``PinningError``: neither is a ``ValueError``).
    ``PinningError`` is raised by bench code alone, which the command imported, so it is looked up here
    (arena never imports bench at module level, R3-4)."""
    from ..bench.pinning import PinningError

    return isinstance(exc, (runner.TournamentError, store.StoreError, ValidationError, ValueError, ThroughputError,
                            PinningError))


if __name__ == "__main__":
    sys.exit(main())

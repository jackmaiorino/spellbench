"""Hero charts: drawn from leaderboards and filed human sessions, never from hand-entered numbers."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from spellbench.site import charts

FILED_SESSION = (Path(__file__).resolve().parents[2] / "benchmarks" / "pauper-kernel-v2" / "human"
                 / "session-20261030-082938")


def row(name, elo, ci=(None, None), *, wins=10, losses=10, draws=0, rated=True, games=None):
    return {"name": name, "elo_milli": round(elo * 1000), "rated": rated, "wins": wins, "losses": losses,
            "draws": draws, "games": games if games is not None else wins + losses + draws,
            "ci95_elo_milli": None if ci[0] is None else [round(ci[0] * 1000), round(ci[1] * 1000)]}


def board(*rows, anchor="uniform"):
    return {"anchor": {"name": anchor, "bot_id": "a" * 64}, "status": "ok", "rows": list(rows),
            "evaluation": {"caveat": "Ladder rating: fixture caveat"}}


BOARD = board(row("uniform", 1000, (1000, 1000)), row("heuristic", 1120, (1060, 1180)),
              row("strong", 1500, (1440, 1560)), row("perfect", 1800, wins=20, losses=0),
              row("unplayed", 1300, rated=False))


def ledger_row(human_seat, winner, classification="natural", opponent="strong"):
    seats = [{"seat": "p0", "name": "human" if human_seat == "p0" else opponent},
             {"seat": "p1", "name": opponent if human_seat == "p0" else "human"}]
    return {"seats": seats, "winner": winner, "classification": classification}


def against(build, winner):
    """A game of the human (at p0) against one build of ``strong``."""
    return dict(ledger_row("p0", winner), seats=[{"seat": "p0", "name": "human", "bot_id": "h"},
                                                 {"seat": "p1", "name": "strong", "bot_id": build}])


def rated_build(build):
    """A board that rates one build of ``strong``."""
    return board(row("uniform", 1000, (1000, 1000)), dict(row("strong", 1500, (1440, 1560)), bot_id=build))


def session(rows, name="s1"):
    return charts.HumanSession(name, "human", "fixture clock: bank 30 min", tuple(rows))


def test_chart_labels_the_recorded_deck_bootstrap():
    svg = charts.benchmark_chart("fixture", "Fixture board", {**BOARD, "bt": {"bootstrap_unit": "deck"}}, label="x")
    assert "95% deck-resampled intervals for bots" in svg and "pair-resampled" not in svg


def test_benchmark_chart_draws_every_rated_row_with_bounds_and_the_heuristic_line():
    svg = charts.benchmark_chart("fixture", "Fixture board", BOARD, label="snapshots/2026-10-01",
                                 references=("uniform", "heuristic"))
    assert svg.startswith("<svg") and svg.count("<g><title>") == 4
    assert "unplayed" not in svg
    assert "&gt; 1800 (bound)" in svg  # all wins: a lower bound, not an interval
    assert "1500 [1440, 1560]" in svg
    assert "95% pair-resampled intervals for bots" in svg
    assert 'class="ref"' in svg and "heuristic is not on this board" not in svg
    assert "strong (reference)" not in svg and "heuristic (reference)" in svg
    assert "UNRATED PREVIEW" not in svg
    assert charts.benchmark_chart("fixture", "t", BOARD, label="x") == charts.benchmark_chart(
        "fixture", "t", BOARD, label="x")  # deterministic


def test_missing_heuristic_and_previews_are_labelled():
    plain = board(row("uniform", 1000, (1000, 1000)), row("strong", 1500, (1440, 1560)))
    svg = charts.benchmark_chart("fixture", "t", plain, label="runs/2026-10-01", preview=True)
    assert "heuristic is not on this board" in svg and "UNRATED PREVIEW" in svg


def test_human_records_count_natural_results_and_other_endings_apart():
    rows = [ledger_row("p0", "p0"), ledger_row("p1", "p1")] + [ledger_row("p0", "p1", "forfeit")] * 6
    records = charts.human_records([session(rows)])
    assert len(records) == 1
    record = records[0]
    assert (record.wins, record.losses, record.draws, record.other) == (2, 0, 0, {"forfeit lost by human": 6})
    svg = charts.benchmark_chart("fixture", "t", BOARD, label="x", sessions=[session(rows)])
    assert "human 2-0 (+6 forfeit lost by human)" in svg and "fixture clock: bank 30 min" in svg
    assert "other build" not in svg
    assert "(human, descriptive)" not in svg  # fewer than HUMAN_ESTIMATE_GAMES natural games


def test_a_record_against_another_build_is_marked_and_kept_out_of_the_estimate():
    rows = [against("old-build", "p0")] * 10
    svg = charts.benchmark_chart("fixture", "t", BOARD, label="x", sessions=[session(rows)])
    assert "human 10-0, other build" in svg and "(human, descriptive)" not in svg


def test_records_against_two_builds_of_one_bot_stay_apart():
    current = rated_build("new-build")
    played = session([against("old-build", "p0")] * 9 + [against("new-build", "p1")])
    for svg in (charts.benchmark_chart("fixture", "t", current, label="x", sessions=[played]),
                charts.track_chart({"id": "t", "title": "Track"}, [("one", current)], [played])[0]):
        assert "human 0-1; 9-0, other build" in svg and "human 9-1" not in svg
        assert svg.count('class="human ring"') == 2    # one mark for this person, and the legend's
    records = charts.human_records([played])
    assert sorted((r.opponent_id, r.wins, r.losses) for r in records) == [("new-build", 0, 1), ("old-build", 9, 0)]


def test_a_track_adds_up_the_records_against_its_boards_builds():
    """The boards rate different builds of the bot and the track has one row for it, so they share one record."""
    played = session([against("one", "p0")] * 9 + [against("two", "p1")] * 2
                     + [against("older", "p0")] * 3 + [against("oldest", "p1")])
    boards = [("first", rated_build("one")), ("second", rated_build("two"))]
    svg, _ = charts.track_chart({"id": "t", "title": "Track"}, boards, [played])
    assert "human 9-2; 3-1, other builds<" in svg


def test_a_track_marks_games_against_a_build_it_does_not_rate():
    """The second board lists a build without rating it, and the track leaves the third board out."""
    played = session([against("one", "p0")] * 4 + [against("unrated", "p1")] * 2 + [against("left-out", "p1")])
    unrated = board(row("uniform", 1000, (1000, 1000)), dict(row("strong", 1500, rated=False), bot_id="unrated"))
    left_out = {**rated_build("left-out"), "status": "fit_failed"}
    boards = [("first", rated_build("one")), ("second", unrated), ("third", left_out)]
    svg, _ = charts.track_chart({"id": "t", "title": "Track"}, boards, [played])
    assert "human 4-0; 0-3, other builds<" in svg


def test_a_track_counts_a_game_filed_under_two_of_its_boards_once(tmp_path):
    for bench_id in ("one", "two"):
        run = tmp_path / f"run-{bench_id}"
        run.mkdir()
        (run / "matches.jsonl").write_bytes((FILED_SESSION / "matches.jsonl").read_bytes())
        charts.write_session(run, tmp_path / "boards" / bench_id / "human" / "s", human="human", conditions="fixture",
                             note="filed under both")
        (tmp_path / "boards" / bench_id / "benchmark.json").write_text("{}", encoding="utf-8")
    (tmp_path / "boards" / "tracks.json").write_text(json.dumps({"schema": "spellbench-tracks/v1", "tracks": [
        {"id": "t", "title": "Track", "benchmarks": ["one", "two"]}]}), encoding="utf-8")
    played = charts.human_records(charts.load_human_sessions(tmp_path / "boards" / "one"))[0]
    rated = board(row("uniform", 1000, (1000, 1000)),
                  dict(row(played.opponent, 1500, (1440, 1560)), bot_id=played.opponent_id))
    files, _ = charts.site_charts(tmp_path / "boards", {name: (name, "x", rated, ()) for name in ("one", "two")})
    for name in ("charts/one.svg", "charts/two.svg", "charts/tracks/t.svg"):
        assert "human 2-0 (+6 forfeit lost by human)" in files[name].decode("utf-8"), name


@pytest.mark.parametrize(("score", "direction"), [(1.0, "lower"), (0.0, "upper")])
def test_the_bound_after_a_sweep_keeps_its_promise_of_97_5_percent(score, direction):
    """At the bound, winning (or losing) every game has a chance of 2.5%, whoever the opponents were."""
    for opponents in ([1500.0] * 10, [1300.0, 1500.0, 1700.0] * 4):
        value, lower, upper, bound = charts.human_estimate([(opponent, score) for opponent in opponents])
        assert value is None and bound == direction
        edge, away = (lower, upper) if direction == "lower" else (upper, lower)
        assert away is None
        win = [1 / (1 + 10 ** ((opponent - edge) / 400)) for opponent in opponents]
        chance = math.prod(p if direction == "lower" else 1 - p for p in win)
        assert math.isclose(chance, 0.025, rel_tol=1e-9)


def test_bots_with_the_same_rating_keep_the_boards_order():
    tied = board(row("uniform", 1000, (1000, 1000)), row("zeta", 1500, (1440, 1560)), row("alpha", 1500, (1440, 1560)))
    svg = charts.benchmark_chart("fixture", "t", tied, label="x")
    assert svg.index(">zeta<") < svg.index(">alpha<")


def test_an_interval_without_width_is_not_printed_as_a_certain_rating():
    """Every resampled pair came out the same. The pages say so as well, and the anchor alone is exact."""
    same = board(row("uniform", 1000, (1000, 1000)), row("strong", 1500, (1500, 1500)))
    svg = charts.benchmark_chart("fixture", "t", same, label="x")
    assert "1500 [not estimable]" in svg and "[1500, 1500]" not in svg and "1000 [1000, 1000]" in svg
    svg, _ = charts.track_chart({"id": "fixture", "title": "t"}, [("fixture", same)])
    assert "500 [not estimable]" in svg and "[500, 500]" not in svg and "0 [0, 0]" in svg


def test_human_estimate_needs_enough_games_and_bounds_a_perfect_record():
    wins = [ledger_row("p0", "p0")] * 10
    svg = charts.benchmark_chart("fixture", "t", BOARD, label="x", sessions=[session(wins)])
    assert "human (human, descriptive)" in svg and "(bound), 10 games" in svg
    assert "95% likelihood interval" in svg
    value, lower, upper, bound = charts.human_estimate([(1500.0, 1.0)] * 10)
    assert value is None and upper is None and bound == "lower" and 1500 < lower < 1900
    mixed = [(1500.0, 1.0)] * 6 + [(1500.0, 0.0)] * 4
    value, lower, upper, bound = charts.human_estimate(mixed)
    assert bound is None and lower < value < upper
    assert math.isclose(value, 1500 + 400 * math.log10(6 / 4), abs_tol=0.5)


def test_track_chart_reports_coverage_and_warnings(tmp_path):
    second = board(row("uniform", 1000, (1000, 1000)), row("strong", 1300, (1250, 1350)),
                   row("heuristic", 1100, (1050, 1150)))
    svg, warnings = charts.track_chart({"id": "t", "title": "Track"}, [("one", BOARD), ("two", second)])
    assert "2/2 boards" in svg and "1/2 boards" in svg and "approx." in svg
    assert "descriptive, not a common strength rating" in svg
    assert warnings == ()


def test_track_chart_claims_no_interval_for_a_bot_bounded_in_both_directions():
    boards = [("one", board(row("uniform", 1000, (1000, 1000)), row("bot", 1400, (1400, 1400), wins=64, losses=0))),
              ("two", board(row("uniform", 1000, (1000, 1000)), row("bot", 660, (660, 660), wins=0, losses=64))),
              ("three", board(row("uniform", 1000, (1000, 1000)), row("bot", 1120, (1040, 1200))))]
    svg, _ = charts.track_chart({"id": "t", "title": "Track"}, boards)
    drawn = svg.split("<g><title>bot: ")[1].split("</g>")[0]
    assert drawn.startswith("60 [not estimable] approx., 3/3 boards") and 'class="ci' not in drawn


def test_tracks_file_is_checked(tmp_path):
    assert charts.load_tracks(tmp_path) == []
    (tmp_path / "tracks.json").write_text(json.dumps({"schema": "spellbench-tracks/v1", "tracks": [
        {"id": "a", "title": "A", "benchmarks": []}]}), encoding="utf-8")
    with pytest.raises(charts.ChartError, match="nonempty benchmarks"):
        charts.load_tracks(tmp_path)
    (tmp_path / "tracks.json").write_text(json.dumps({"schema": "spellbench-tracks/v1", "tracks": [
        {"id": "../x", "title": "A", "benchmarks": ["b"]}]}), encoding="utf-8")
    with pytest.raises(charts.ChartError, match="an id"):
        charts.load_tracks(tmp_path)
    (tmp_path / "tracks.json").write_text(json.dumps({"schema": "spellbench-tracks/v1", "tracks": [
        {"id": "a", "title": "A", "benchmarks": ["b", "c", "b"]}]}), encoding="utf-8")
    with pytest.raises(charts.ChartError, match="lists a board twice"):
        charts.load_tracks(tmp_path)


def test_a_malformed_session_is_a_chart_error(tmp_path):
    (tmp_path / "bench" / "human" / "s1").mkdir(parents=True)
    with pytest.raises(charts.ChartError, match="not a readable human session"):
        charts.load_human_sessions(tmp_path / "bench")


def test_filed_session_round_trips(tmp_path):
    run = tmp_path / "session-x"
    run.mkdir()
    (run / "matches.jsonl").write_bytes((FILED_SESSION / "matches.jsonl").read_bytes())
    target = tmp_path / "bench" / "human" / "s1"
    charts.write_session(run, target, human="human", conditions="fixture", note="evaluation only")
    assert json.loads((target / "SESSION.json").read_text(encoding="utf-8"))["source"]["run"] == "session-x"
    loaded = charts.load_human_sessions(tmp_path / "bench")
    assert [s.name for s in loaded] == ["s1"]
    record = charts.human_records(loaded)[0]
    assert (record.wins, record.losses, record.other) == (2, 0, {"forfeit lost by human": 6})
    assert record.opponent_id is not None
    charts.write_session(run, tmp_path / "bench" / "human" / "s2", human="human", conditions="fixture", note="filed again")
    with pytest.raises(charts.ChartError, match="is filed in s1 and again in s2"):
        charts.load_human_sessions(tmp_path / "bench")

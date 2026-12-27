"""Public practice views show the game record and only the public report fields."""

from html import escape

from spellbench.practice.pages import community_page, result_page


def _report() -> dict:
    return {
        "id": "ab12" * 8,
        "name": "Test Bot",
        "version": "1.0",
        "finished": "2026-12-27T13:01:02Z",
        "board": "pauper-ladder-v3",
        "games": [
            {"game": 1, "deck": "Burn", "opponent": "heuristic", "seat": "p0", "result": "won", "reason": ""},
            {"game": 2, "deck": "Burn", "opponent": "heuristic", "seat": "p1", "result": "lost", "reason": ""},
        ],
    }


def test_empty_community_links_to_practice_and_rated_entry() -> None:
    page = community_page(())

    assert '<h1>Community results</h1>' in page
    assert 'href="/community" aria-current="page"' in page
    assert 'href="/">Run a practice test</a>' in page
    assert 'href="https://jackmaiorino.github.io/spellbench/">Spellbench</a>' in page
    assert 'href="https://jackmaiorino.github.io/spellbench/join.html">join the rated benchmark</a>' in page
    assert "commit before play" in page
    assert "two-game check or run a larger test" in page
    assert "choose to post the complete report" in page
    assert "No practice reports have been posted yet." in page


def test_community_renders_two_game_records_and_report_links_in_input_order() -> None:
    first = _report()
    second = {**first, "id": "cd34" * 8, "name": "Another Bot"}
    page = community_page((first, second))

    first_link = f'href="/community/{first["id"]}">Test Bot</a>'
    second_link = f'href="/community/{second["id"]}">Another Bot</a>'
    assert page.index(first_link) < page.index(second_link)
    assert "Version 1.0" in page
    assert '<time datetime="2026-12-27T13:01:02Z">2026-12-27 at 13:01 UTC</time>' in page
    assert "2 games scheduled · 1 win · 1 loss (0 by forfeit) · 0 draws · 0 games not played" in page
    assert "<script" not in page
    assert "<link" not in page
    assert "<form" not in page


def test_report_preserves_pairs_forfeits_draws_and_unplayed_games() -> None:
    report = _report()
    game = report["games"][0]
    report["games"].extend([
        {**game, "game": 3, "deck": "Elves", "opponent": "basilisk-3", "result": "draw", "reason": "Loop"},
        {**game, "game": 4, "deck": "Elves", "opponent": "basilisk-3", "seat": "p1", "result": "lost", "reason": "Timeout"},
        {**game, "game": 5, "opponent": "random", "result": "not played", "reason": "Session ended early"},
        {**game, "game": 6, "opponent": "random", "seat": "p1", "result": "not played", "reason": "Session ended early"},
    ])
    page = result_page(report)

    assert '<h1>Test Bot</h1>' in page
    assert '<a href="/community">All Community reports</a>' in page
    assert "6 games scheduled" in page
    assert "Board <code>pauper-ladder-v3</code>" in page
    record = "1 win · 2 losses (1 by forfeit) · 1 draw · 2 games not played"
    assert record in page
    assert record in community_page([report])
    assert [page.index(f"Game {number}</p>") for number in range(1, 7)] == sorted(
        page.index(f"Game {number}</p>") for number in range(1, 7)
    )
    assert "Burn mirror vs Heuristic · Bot seat p0" in page
    assert "Burn mirror vs Heuristic · Bot seat p1" in page
    assert "Elves mirror vs Basilisk 3 · Bot seat p0" in page
    assert "Burn mirror vs Random · Bot seat p1" in page
    assert '<p class="outcome">Lost</p>' in page
    assert '<p class="outcome">Draw</p><p class="meta">Loop</p>' in page
    assert '<p class="outcome">Lost by forfeit</p><p class="meta">Timeout</p>' in page
    assert page.count('<p class="outcome">Not played</p><p class="meta">Session ended early</p>') == 2
    assert "Spellbench records the games" in page
    assert "Authors supply the bot name and version. Community reports are unrated." in page


def test_rendering_escapes_data_and_ignores_extra_fields() -> None:
    payload = '\"><img src=x onerror="alert(1)"> & <'
    report = _report()
    report.update(
        id=payload, name=payload, version=payload, finished=payload, board=payload,
        private_token="PRIVATE_REPORT_DATA",
    )
    report["games"][0].update(
        game=payload, deck=payload, opponent=payload, seat=payload, result=payload, reason=payload,
        private_trace="PRIVATE_GAME_DATA",
    )

    for page in (community_page([report]), result_page(report)):
        assert payload not in page
        assert '<img' not in page
        assert escape(payload) in page
        assert 'datetime="' + escape(payload) + '"' in page
        assert "PRIVATE_REPORT_DATA" not in page
        assert "PRIVATE_GAME_DATA" not in page
    assert 'href="/community/%22%3E%3Cimg' in community_page([report])

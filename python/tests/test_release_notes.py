"""Exercise release windows and first-parent boundaries in isolated Git repositories."""

import io
import json
import sys
from datetime import date
from pathlib import Path

import pytest

from spellbench.arena.config import TournamentConfig


def test_kernel_example_uses_the_documented_adapter_and_catalog():
    root = Path(__file__).resolve().parents[2]
    config = TournamentConfig.from_json(json.loads((root / "examples/mtg-kernel.json").read_bytes()))
    command = config.engine_command
    assert (root / command[1]).is_file()
    assert command[command.index("--bridge") + 1] == "../mtg-kernel/target/release/agent_bridge_v1"
    assert command[command.index("--catalog") + 1] == "out/kernel-catalog.json"


@pytest.fixture
def notes(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import release_notes
    return release_notes


@pytest.mark.parametrize(("today", "window"), [
    ("2026-12-28", "2027-01-05"), ("2027-01-05", "2027-01-05"),
    ("2027-01-06", "2027-02-02"), ("2027-05-31", "2027-06-01"),
    ("2027-12-08", "2028-01-04"), ("2028-02-29", "2028-03-07"),
])
def test_first_tuesday(notes, today, window):
    assert notes.review_date(date.fromisoformat(today)) == date.fromisoformat(window)


def test_downloadable_calendar_matches_review_windows(notes):
    data = (Path(__file__).resolve().parents[2] / "docs/release-calendar.ics").read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b"")
    assert all(len(line) <= 75 for line in data.splitlines())
    events = data.replace(b"\r\n ", b"").decode("ascii")
    assert "DTSTART;VALUE=DATE:20270104\r\nRRULE:FREQ=WEEKLY;BYDAY=MO" in events
    assert f"DTSTART;VALUE=DATE:{notes.FIRST_REVIEW:%Y%m%d}\r\nRRULE:FREQ=MONTHLY;BYDAY=1TU" in events
    assert "/actions/workflows/release-notes.yml" in events


@pytest.fixture
def histories(notes, tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "published_tags", lambda slug: {
        "kernel-v2027.1.0", "kernel-v2027.1.1"} if slug.startswith("mtg-kernel/") else {
        "spellbench-v2027.1.0", "spellbench-v2027.1.0-rc.1", "play-v1.4.0", "kernel-v2027.1.0"})
    repos = {}
    for key, (slug, _) in notes.PROJECTS.items():
        repo = tmp_path / key
        repo.mkdir()
        repos[key] = repo
        notes.git(repo, "init", "-q", "-b", "main")
        notes.git(repo, "config", "user.name", "Test")
        notes.git(repo, "config", "user.email", "test@example.invalid")
        notes.git(repo, "config", "commit.gpgsign", "false")
        notes.git(repo, "config", "tag.gpgSign", "false")
        notes.git(repo, "commit", "-q", "--allow-empty", "-m", f"Before {key}")
        notes.git(repo, "symbolic-ref", "refs/remotes/origin/main", "refs/heads/main")
        monkeypatch.setitem(notes.PROJECTS, key, (slug, notes.git(repo, "rev-parse", "HEAD")))
    return repos


def test_combined_notes_and_independent_tags(notes, histories, tmp_path, monkeypatch):
    kernel, bench = histories["kernel"], histories["spellbench"]
    git = notes.git
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2027-01-03T18:59:59-05:00")
    git(kernel, "commit", "-q", "--allow-empty", "-m", "Fix an engine (#12)")
    git(kernel, "tag", "-a", "kernel-v2027.1.0", "-m", "Release")
    git(kernel, "tag", "kernel-v2027.1.1")
    git(bench, "commit", "-q", "--allow-empty", "-m", "Preserve this change (#22)")
    git(bench, "tag", "play-v1.4.0")
    git(bench, "tag", "kernel-v2027.1.0")
    git(bench, "tag", "spellbench-v2027.1.0-rc.1")
    git(bench, "checkout", "-q", "-b", "topic")
    git(bench, "commit", "-q", "--allow-empty", "-m", "Do not count a branch twice")
    git(bench, "tag", "spellbench-v2027.1.0")
    git(bench, "checkout", "-q", "main")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2027-01-03T19:00:00-05:00")
    git(bench, "merge", "-q", "--no-ff", "topic", "-m", "Merge pull request #31 from test/topic",
        "-m", "New [adapter](untrusted) <title>\nDo not copy this body")
    git(bench, "commit", "-q", "--allow-empty", "-m", "Direct edit")
    git(bench, "tag", "spellbench-v2027.2.0")  # tag awaiting verification
    out = tmp_path / "notes"
    monkeypatch.setattr(sys, "argv", ["release_notes", "--kernel", str(kernel), "--spellbench", str(bench),
                                      "--spellbench-ref", "HEAD", "--kernel-ref", "HEAD",
                                      "--out", str(out), "--as-of", "2027-01-05"])
    notes.main()
    assert {p.name for p in out.iterdir()} == {"weekly.md", "week-to-date.md", "kernel.md", "spellbench.md"}
    last = (out / "weekly.md").read_text(encoding="utf-8")
    assert "2026-12-28 to 2027-01-03" in last
    assert "mtg-kernel/mtg-kernel/pull/12" in last and "jackmaiorino/spellbench/pull/22" in last
    assert "/pull/31" not in last
    current = (out / "week-to-date.md").read_text(encoding="utf-8")
    assert "/pull/31" in current and "/pull/22" not in current
    assert "Skip this project" in (out / "kernel.md").read_text(encoding="utf-8")
    draft = (out / "spellbench.md").read_text(encoding="utf-8")
    assert "2027-01-05" in draft and "Compatibility unverified" in draft
    assert git(kernel, "rev-parse", "HEAD") in draft and git(bench, "rev-parse", "HEAD") in draft
    assert "/pull/22" in draft and "/pull/31" in draft and "Direct edit" in draft
    assert r"New \[adapter\](untrusted) \<title\>" in draft
    assert "Do not" not in draft and "Fix an engine" not in draft
    with pytest.raises(FileExistsError):
        notes.main()


def test_skipping_a_month_keeps_all_changes_after_last_tag(notes, histories):
    repo = histories["kernel"]
    notes.git(repo, "tag", "kernel-v2027.1.0")
    notes.git(repo, "commit", "-q", "--allow-empty", "-m", "Already released")
    notes.git(repo, "tag", "kernel-v2027.1.1")
    notes.git(repo, "commit", "-q", "--allow-empty", "-m", "Newer work")
    notes.git(repo, "tag", "viewer-demo-v8")
    candidate = notes.project(repo, "kernel", "HEAD", date(2027, 3, 1))
    assert [row.title for row in candidate.unreleased] == ["Newer work"]


def test_wrong_checkout_cannot_generate_a_draft(notes, histories):
    with pytest.raises(ValueError, match="outside the release history"):
        notes.project(histories["spellbench"], "kernel", "HEAD", date(2027, 1, 1))


@pytest.mark.parametrize(("token", "sign_in"), [(None, None), ("sample", "Bearer sample")])
def test_published_release_pages(notes, monkeypatch, token, sign_in):
    published = dict(tag_name="kernel-v2027.1.0", draft=False, prerelease=False, published_at="2027-01-05")
    pages = [[dict(published, draft=True)] * 100,
             [dict(published, tag_name="preview", prerelease=True),
              dict(published, tag_name="pending", published_at=None), published]]
    calls = []

    def get(request, timeout):
        calls.append(request)
        return io.BytesIO(json.dumps(pages.pop(0)).encode())

    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    if token:
        monkeypatch.setenv("GITHUB_TOKEN", token)
    monkeypatch.setattr(notes, "urlopen", get)
    assert notes.published_tags("test/sample") == {"kernel-v2027.1.0"}
    assert [request.full_url.rsplit("=", 1)[1] for request in calls] == ["1", "2"]
    assert [request.get_header("Authorization") for request in calls] == [sign_in] * 2


def test_unmerged_candidate_refused(notes, histories):
    repo = histories["kernel"]
    notes.git(repo, "checkout", "-q", "-b", "topic")
    notes.git(repo, "commit", "-q", "--allow-empty", "-m", "Not on main")
    with pytest.raises(ValueError, match="outside the release history"):
        notes.project(repo, "kernel", "HEAD", date(2027, 1, 1))

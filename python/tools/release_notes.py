"""Prepare the two independent software drafts and combined UTC changelog from public Git history."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

# Last first-parent main commits before 2026-12-01 UTC. No earlier software tags exist.
PROJECTS = {
    "kernel": ("mtg-kernel/mtg-kernel", "28ecb6b8ac0f5e56b5784b182d5a3e7486fc0756"),
    "spellbench": ("jackmaiorino/spellbench", "6d753a173c86401b167d71d424a9936ac3c4e4d0"),
}
FIRST_REVIEW = date(2027, 1, 5)


def review_date(today: date) -> date:
    """The first Tuesday on or after today, with January 2027 as the first window."""
    first = max(today, FIRST_REVIEW).replace(day=1)
    tuesday = first + timedelta(days=(1 - first.weekday()) % 7)
    if tuesday < today:
        return review_date((first + timedelta(days=31)).replace(day=1))
    return tuesday


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", repo, *args], encoding="utf-8").strip()


@dataclass(frozen=True)
class Change:
    day: date
    sha: str
    title: str
    pr: str | None

    def bullet(self, url: str) -> str:
        # Keep titles literal in both Markdown and GitHub job summaries.
        title = re.sub(r"([\\`*_[\]<>#|!~@])", r"\\\1", " ".join(self.title.split()))
        link = f"[#{self.pr}]({url}/pull/{self.pr})" if self.pr else f"[{self.sha[:10]}]({url}/commit/{self.sha})"
        return f"- {link} {title}"


def parse_change(sha: str, timestamp: str, subject: str, body: str) -> Change:
    day = datetime.fromtimestamp(int(timestamp), UTC).date()
    merge = re.match(r"Merge pull request #(\d+)\b", subject)
    squash = re.search(r" \(#(\d+)\)$", subject)
    if merge:
        return Change(day, sha, body.strip().split("\n", 1)[0] or subject, merge[1])
    if squash:
        return Change(day, sha, subject[:squash.start()], squash[1])
    return Change(day, sha, subject, None)


@dataclass(frozen=True)
class Project:
    key: str
    url: str
    base: str
    head: str
    changes: list[Change]
    unreleased: list[Change]


def published_tags(slug: str) -> set[str]:
    """A pushed tag alone can still be awaiting checks or attached to a draft."""
    # Without a sign-in GitHub counts requests by address, and its own machines share theirs.
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    published = set()
    page = 1
    while True:
        request = Request(f"https://api.github.com/repos/{slug}/releases?per_page=100&page={page}", headers=headers)
        with urlopen(request, timeout=30) as response:
            rows = json.load(response)
        published.update(r["tag_name"] for r in rows if not r["draft"] and not r["prerelease"] and r["published_at"])
        if len(rows) < 100:
            return published
        page += 1


def project(repo: Path, key: str, ref: str, since: date) -> Project:
    slug, initial = PROJECTS[key]
    if git(repo, "rev-parse", "--is-shallow-repository") != "false":
        raise ValueError(f"{key} needs complete main history and software tags")
    head = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    chain = git(repo, "rev-list", "--first-parent", "refs/remotes/origin/main").splitlines()
    if head not in chain or initial not in chain or chain.index(initial) < chain.index(head):
        raise ValueError(f"{key} candidate is outside the release history")
    chain = chain[chain.index(head):]
    # Only final software tags on the main line advance the base. A player,
    # preview or a tag on a merged side branch cannot hide unreleased work.
    stable = {git(repo, "rev-parse", f"refs/tags/{tag}" + "^{commit}") for tag in published_tags(slug)
              if re.fullmatch(rf"{key}-v\d{{4}}\.(?:[1-9]|1[0-2])\.(?:0|[1-9]\d*)", tag)}
    base = next(sha for sha in chain if sha in stable or sha == initial)
    # Include both weekly windows even if one straddles the last release.
    records = git(repo, "log", "--first-parent", "-z", "--format=%H%x00%ct%x00%s%x00%b",
                  f"{initial}..{head}")
    fields = iter(records.removesuffix("\0").split("\0") if records else [])
    changes = [parse_change(*row) for row in zip(fields, fields, fields, fields, strict=True)]
    pending = changes[:chain.index(base)]
    return Project(key, f"https://github.com/{slug}", base, head, [c for c in changes if c.day >= since], pending)


def weekly(projects: list[Project], start: date, end: date) -> str:
    lines = [f"# Development changelog, {start} to {end} UTC",
             "", "Changes merged to main. Release notes and published results are separate."]
    for p in projects:
        rows = [c.bullet(p.url) for c in p.changes if start <= c.day <= end]
        lines += ["", f"## {p.url.split('/')[-1]}", "", *(rows or ["No changes."])]
    return "\n".join(lines) + "\n"


def draft(p: Project, peer: Project, review: date) -> str:
    lines = [f"# {p.url.split('/')[-1]} release draft", "", f"Review on {review} UTC.",
             f"[Compare changes]({p.url}/compare/{p.base}...{p.head}) · "
             f"[Installation]({p.url}/blob/{p.head}/README.md) · "
             f"[Release guide]({p.url}/blob/main/docs/releases.md)", "",
             f"- Candidate [{p.head}]({p.url}/commit/{p.head})",
             f"- Proposed companion [{peer.head}]({peer.url}/commit/{peer.head})",
             "- Compatibility unverified. Attach the pair check and exact CI evidence before release.", ""]
    if not p.unreleased:
        return "\n".join(lines + ["No changes since the last release. Skip this project.", ""])
    topics = ("Rules and card coverage", "Engine interfaces, performance and reproducibility") if p.key == "kernel" else (
        "Arena, engines and protocol support", "Benchmark definitions and comparability")
    return "\n".join([*lines, "## Before publishing", "",
                      *[f"- [ ] {topic}" for topic in topics],
                      "- [ ] Breaking changes, migration and known limitations",
                      "- [ ] Installation instructions, asset checksums and verification links",
                      "", "## Changes to review", "", *(c.bullet(p.url) for c in p.unreleased), ""])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in PROJECTS:
        parser.add_argument(f"--{key}", type=Path, required=True)
        parser.add_argument(f"--{key}-ref", default="origin/main")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(UTC).date(),
                        help="UTC date for weekly windows and review date. The refs set the draft cutoffs.")
    args = parser.parse_args()
    monday = args.as_of - timedelta(days=args.as_of.weekday())
    prior = monday - timedelta(days=7)
    review = review_date(args.as_of)
    projects = [project(getattr(args, k), k, getattr(args, f"{k}_ref"), prior) for k in PROJECTS]
    files = {"weekly.md": weekly(projects, prior, monday - timedelta(days=1)),
             "week-to-date.md": weekly(projects, monday, args.as_of)}
    kernel, spellbench = projects
    files["kernel.md"] = draft(kernel, spellbench, review)
    files["spellbench.md"] = draft(spellbench, kernel, review)
    args.out.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        (args.out / name).write_text(body, encoding="utf-8", newline="\n")
    print(f"**Next release review on {review} UTC**")
    print()
    for p in projects:
        print(f"- [{p.key}]({p.url}/compare/{p.base}...{p.head}) · {len(p.unreleased)} changes for review")
    print()
    print(f"Drafts only. Files in `{args.out}`.")


if __name__ == "__main__":
    main()

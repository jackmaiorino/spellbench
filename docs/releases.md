# Spellbench releases

For stable software, choose a published [`spellbench-vYEAR.MONTH.PATCH` release](https://github.com/jackmaiorino/spellbench/releases?q=spellbench-v).
For the Windows player use [Play against Basilisk](https://jackmaiorino.github.io/spellbench/play/).
For a rated result use that board's recorded inputs. Until the first software
release passes its checks, `main` is a development checkout.

## Calendar

- Development and site deployments continue throughout the month.
- Each Monday review the combined changelog for the previous Monday to Sunday in UTC.
- **First Tuesday of each month, starting January 5, 2027**. The maintainer
  reviews each project separately. Ship meaningful, verified changes. Skip a
  quiet month and carry unfinished changes forward without a freeze.
- Urgent fixes can ship immediately after verification. Start with patch 0,
  then increment within that month, for example `spellbench-v2027.1.0` and
  `spellbench-v2027.1.1`. The [kernel](https://github.com/mtg-kernel/mtg-kernel/blob/main/docs/releases.md)
  uses its own `kernel-v` tags and patch numbers.

[Download the shared calendar](https://raw.githubusercontent.com/jackmaiorino/spellbench/main/docs/release-calendar.ics)
for both reviews. Dates are review opportunities. The notes workflow has read
access only and never creates tags, changes either repository or publishes a release.

## Prepare notes

Open the latest successful **main** run of **Release notes** in
[Spellbench](https://github.com/jackmaiorino/spellbench/actions/workflows/release-notes.yml)
or [mtg-kernel](https://github.com/mtg-kernel/mtg-kernel/actions/workflows/release-notes.yml).
Each main push refreshes that repository's report for both projects. Use
**Run workflow** on `main` to refresh on a quiet day. The summary shows the two
weekly windows. Download the `release-notes` artifact for the Markdown files.

| File | Contents |
| --- | --- |
| `weekly.md` | Last complete UTC week across both repos |
| `week-to-date.md` | Current week through the report date |
| `kernel.md` | Kernel changes, candidate revisions and checklist |
| `spellbench.md` | Spellbench changes, candidate revisions and checklist |

The two drafts start after their respective most recent published stable
software tags on the first-parent history of `main`. The first draft covers changes since
December 1, 2026 UTC. Merge and squash titles link to the PR. Other commits
link to their SHA. The tool checks the public GitHub release lists. A tag
awaiting checks, a draft, a prerelease or a player update never resets the range.
To recreate the report in sibling, full-history clones, run from Spellbench
with Python 3.13.14 and a fresh output directory.

```sh
git fetch origin main 'refs/tags/spellbench-v*:refs/tags/spellbench-v*'
git -C ../mtg-kernel fetch origin main 'refs/tags/kernel-v*:refs/tags/kernel-v*'
python python/tools/release_notes.py --kernel ../mtg-kernel --spellbench . --out out/release-notes
```

Use `--kernel-ref SHA` and `--spellbench-ref SHA` to select exact mainline commits.
Use `--as-of YYYY-MM-DD` to choose the weekly windows and review date. The refs
determine the draft cutoffs. Compare the recorded SHAs to the intended candidates
before using the notes.

## Check a pair

Use clean checkouts at the two selected commits. The core Pauper adapter wraps
the kernel's native `agent_bridge_v1` in [protocol v2](../spec/SPELLBENCH_PROTOCOL_V2.md).
Use the [kernel build prerequisites](https://github.com/mtg-kernel/mtg-kernel#getting-started)
and the pinned Python version. In a POSIX shell from Spellbench, with the kernel
in `../mtg-kernel` and a fresh `out` directory, stop on the first failure.

```sh
set -eu
uv sync --locked
mkdir -p out
git rev-parse HEAD
git -C ../mtg-kernel rev-parse HEAD
(cd ../mtg-kernel && cargo build --locked --release -j 4 -p mtg-kernel \
  --bin agent_bridge_v1 --bin spellbench_kernel_catalog)
bin=../mtg-kernel/target/release
"$bin/spellbench_kernel_catalog" > out/kernel-catalog.json
uv run --no-sync python integrations/mtg_kernel/check_engine_v2.py \
  --bridge "$bin/agent_bridge_v1" --catalog out/kernel-catalog.json \
  --deck Burn --output out/pair-check.json
```

The offline check validates and replays one Burn mirror, retries requests and
exercises reset after a capped group. Record both source SHAs, build settings,
the CI links and `pair-check.json` with its bridge, catalog and trace hashes.
This check covers the named adapter and fixture only. For an optional local
unrated tournament, [the example](../examples/mtg-kernel.json) uses the same
paths. Rated runs keep their [board-specific engine pins](../integrations/mtg_kernel/README.md#engine-pins).

## Publish one project

1. Select the exact reviewed first-parent commit on `main`. Verify the applicable
   CI and pair check for those revisions. If the newest companion does not work,
   use a verified earlier one or hold the affected release. The other project
   can proceed with its own tested pair.
2. Edit the corresponding draft. State what changed, who needs to migrate,
   installation steps, supported engines and protocol versions, limitations,
   benchmark comparability and the tested pair with evidence. Remove unchecked
   claims and internal detail. Include a SHA-256 list for attached downloads.
3. Create the next unused software tag on the checked commit in the releasing
   repository. Verify the remote tag resolves to that SHA. Never move a
   published tag. Wait for any tag checks. In GitHub Releases select that
   existing tag, attach the reviewed notes and files and save a draft.
   For GitHub's optional **Generate release notes**, explicitly select the
   preceding tag for the same software. Mark incompatible PRs with `breaking-change`
   so they appear first. Use the prepared draft for the first release.
4. Confirm the target and checksums, then publish. Verify the public release,
   tag, downloads and instructions from a clean checkout. Keep the prior
   release available. For a regression, document the affected versions and
   issue a new patch.

The software tag is independent of Python package versions, `play-v*`,
model identities, wire protocol versions and benchmark definitions. Follow
the [protocol version rules](../spec/SPELLBENCH_PROTOCOL_V2.md) for a wire
change. A software release never advances a rating, changes an earlier run
or establishes playing strength.

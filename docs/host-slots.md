# Core slots on reserved hosts

`python/tools/host_slots_v1.py` lets untimed work use the cores that timed work leaves idle. It works alongside the whole-host reservation (`host_reservation_v1.py` in mtg-kernel `python/tools`) and does not replace it.

The v1 lock at `C:/mtg-node/host-lock/<HOST>.lock` keeps its exact meaning. This tool never writes it, and existing launchers, rated runs and CI pause hooks need no change. Slot records live beside it, in `<HOST>.slots/`.

The scheduler supports native Windows and Linux. Other platforms cannot use its process accounting and are refused before any registry lookup.

Run every command for a Windows host with **Windows Python**, including `status`. Status cleans up records of exited processes. Linux cannot verify a Windows process ID. Never point a Linux or WSL scheduler at a Windows registry.

On an independent Linux host, use the **existing** whole-host registry and host name. Match `HOST_SLOTS_ROOT` to the location used by mtg-kernel's `host_reservation_v1.py` (`MTG_HOST_LOCK_ROOT`, default `/var/lib/mtg-node/host-lock`). Both tools derive the same host name from the machine by default. Leave `HOST_SLOTS_HOST` unset unless it exactly matches that name. A different directory or name can hide a whole-host reservation.

For example, on a new dedicated Linux worker, set both variables together **before any launches**. Use the same environment for every user and service on the host. This example assumes the operator has prepared the directory on local storage.

```sh
export MTG_HOST_LOCK_ROOT="${MTG_HOST_LOCK_ROOT:-/var/lib/mtg-node/host-lock}"
export HOST_SLOTS_ROOT="$MTG_HOST_LOCK_ROOT"
python3 python/tools/host_slots_v1.py status
```

Keep the host's `.slots`, `.util` and `.lock` entries directly inside the registry. Linux requires a verified local filesystem. Supported types are ext2, ext3, ext4, XFS, tmpfs, ramfs, overlay, Btrfs, ZFS, F2FS, squashfs and rootfs. The registry must be writable and belong to this host. A private container overlay can serve its own independent scheduler. It does not reserve resources on the outer host.

Shared and unknown filesystems are refused, including NFS, vboxsf, FUSE, fuseblk, DrvFS, 9p, virtiofs, CIFS and SMB3. These can present another host's files under different paths and device numbers. The tool also refuses redirected entries, separate mounts for those entries and paths whose identity cannot be verified. Use a separate temporary root for tests.

## Ordinary local builds and tests

On an enrolled host, run ordinary builds and tests through the installed
development queue from the checkout where the command belongs.
It takes the host slot and checks memory, commit, disk writes and compiler
capacity. Give every worker the same launcher path.
Use one claim per job. Keep the practice service, ladder, rated runs,
pinned research, timing runs, production and hosted CI on their existing routes.

In PowerShell, set `DEV_QUEUE` to the absolute path supplied by the operator.
Use native Python 3.11 or newer. Check the reported version and policy against
the installed release. Stop if the check fails or the values differ.

```powershell
if (-not $env:DEV_QUEUE) { throw 'Missing development queue path' }
python -I -B $env:DEV_QUEUE --status
if ($LASTEXITCODE -ne 0) { throw 'Queue status failed' }
```

For example, from a Windows checkout with the locked test environment already
installed, run the slot tests in the foreground. Replace these sample limits
and volume names with the actual needs of the whole process tree, including
temporary files and logs. Include every applicable STOP file.

```powershell
$work = 'spellbench-slots-' + [guid]::NewGuid().ToString('N')
python -I -B $env:DEV_QUEUE --lane spellbench --work-id $work `
    --cores 1 --ram-mib 1024 --commit-mib 1024 `
    --write-mib c=16 --write-mib n=64 --stop-file .\STOP `
    --wait-timeout 180 --max-seconds 180 -- `
    uv run --no-sync python -m pytest -q python/tests/test_host_slots.py
$code = $LASTEXITCODE
```

Preserve CPU restrictions, the toolchain and all required guards. Bound workers to
the actual claim. Use a temporary registry for simulated jobs inside a test.
For compilations, pass `--build-jobs` with the actual compiler concurrency.
Allow for waiting, execution, child cleanup and up to 30 seconds for the
final queue write.

Keep the command output and queue events. Match the started command's
`admitted` ID to its final `released` ID. Compare `exit_code` with `$code`
using the same 32 bits on Windows. A `started: false` event identifies an
attempt that never ran the command. Follow its retry ID if present. Exit
codes alone cannot distinguish a refusal from a test failure. Near the time
limit, check the command output and the host's `overdue` events for that ID
before classifying the result. On missing or inconsistent evidence, stop and
reconcile with the operator before a retry. Never bypass a hold with the
direct commands below.

## Untimed work: claim cores

```
python host_slots_v1.py run --lane LANE --work-id WORK --cores N [--wait] [--wait-timeout S] [--priority below_normal] -- COMMAND...
python host_slots_v1.py submit --log FILE --lane LANE --work-id WORK --cores N -- COMMAND...
```

`run` claims N free cores and pins `COMMAND` and every process it starts to them, at below-normal priority by default. On Windows this uses a job object, so the whole tree also dies if the runner is killed. When the tree ends, the claim is freed.

With `--wait`, the claim queues and starts in arrival order once cores are free. Without `--wait`, it exits with code 3 when there is no room. `submit` starts a detached waiting `run` that logs to `FILE`, and returns the claim id immediately.

On Windows, after the command exits, `run` ends leftover linker telemetry helpers only when every remaining job member is `vctip.exe` under the Microsoft Visual Studio directory in Program Files (including Build Tools). It checks membership and the full image path on the same handles it uses to end them. Any other or unidentified member keeps the tree draining normally. The runner still waits for an empty tree and preserves the command's exit code. When it ends helpers, the `end` event includes their names in `ended_helpers` and their count in `ended_helper_count`.

The command sees `HOST_SLOTS_CLAIM` and `HOST_SLOTS_CORES`. On Windows, `spellbench.arena.machine.usable_cpus()` counts only the pinned cores, so throughput planning sizes workers to the claim.

## Backfill: small jobs ahead of a waiting head

The queue is first come, first served, so a head request that does not fit blocks smaller requests behind it while cores sit idle. A request that declares a run time limit may start ahead of the head:

```
python host_slots_v1.py run --wait --max-seconds 900 --lane LANE --work-id WORK --cores 4 -- COMMAND...
```

It starts only when all of these hold:

- it fits in the cores free now, without taking any background claim's cores (it never suspends CI work);
- it and the head are both ordinary requests (later ordinary requests overtake a background head, so its protection could not hold), and the head was queued under the current per-host config (requests from launchers older than backfill are never jumped);
- no earlier request behind the head is also eligible;
- no timed reservation is held, and the host has at most 12 live claims (backfills and background claims included);
- it cannot delay the head. The live claims, backfills included, could end in any order, so every subset of them is checked: whenever ending that subset would let the head start with no backfills, the head must still start with the remaining backfills running, and an ordinary head must not need any background claim's cores that it would not have needed anyway (it would wait for them to suspend).

The guarantee covers claims ending. A timed reservation outranks the queue and can block any cores, so no backfill starts while one is held, and none can be proof against one acquired later. A later timed reservation suspends a backfill on its cores exactly as it suspends any other claim; backfill adds no suspension of its own. The no-delay check does not use durations. `--max-seconds` is at most 30 days. Past it, `status` lists the claim under `backfill` with `overdue: true`; it is not stopped, suspended or preempted for that. A request without `--max-seconds` waits its turn as before. The guarantee covers the head at the time of admission: if that head leaves the queue, the next one may wait for backfills already running.

Deploying: ticket names are chosen under the admission mutex, but older versions choose them before taking it. Replace every deployed copy while no `host_slots_v1.py` process of any version is running, so no older launcher can publish an earlier-named ticket after a backfill is proved.

## Interaction with timed work

Whenever the v1 lock is held and leaves a claim no room, every process in the claim is suspended. It resumes when the room comes back. A lock leaves no room when it has no core declaration, or when its declaration overlaps the claim's cores. A claim that would start under such a lock waits before starting.

Untimed work therefore never runs on a timed run's cores. It may, however, run on other cores of the same machine at the same time, sharing cache, memory bandwidth and the power budget.

## Timed work: give back the cores you do not need

Inside the v1 supervisor, wrap the timed command:

```
host_reservation_v1.py supervise --token T -- python host_slots_v1.py timed --cores 0-7 -- COMMAND...
```

`timed` checks that `MTG_HOST_RESERVATION_TOKEN` holds the lock and declares the cores. It waits for any claim on those cores to suspend; if one does not within 60 s, it refuses with exit 6. It then pins `COMMAND` to those cores and removes the declaration when the command's tree ends. Untimed claims may then use the rest of the host.

Between `acquire` and the `timed` declaration, a lock with no recorded cores reserves the whole host, so every claim pauses for a few seconds even when the declaration will cover other cores. To avoid that, record the cores when acquiring:

```
host_reservation_v1.py acquire --lane L --work-id W --release-condition TEXT --cores 0-7
```

Pass `--cores` only when the work is pinned to those cores, normally by `timed --cores` with the same set; unpinned work under such a lock would share cores with claims. The lock then reserves only those cores from the moment it exists, and again after `timed` ends while the lock is still held. A live `timed` declaration takes precedence while it runs. A held lock with neither recorded cores nor a live declaration still reserves the whole host, which covers every launcher written before this tool.

Declaring is a change to a run's execution. For a rated run, qualify throughput with the same declaration and the same background load before the commitment names it. Launchers whose busy refusal matches process names (for example `java`) also see suspended claim processes. `xmage_native_qualified_job.py` with a manifest `cores` declaration ignores matches pinned entirely outside those cores.

## Per-host config

The optional file `<HOST>.slots/config.json` controls what claims may use:

```json
{"cores": "23-0", "keep_free": 0, "priority": "below_normal"}
```

- `cores` lists the cores untimed work may use, in order of preference. The default is every logical CPU, highest-numbered first, so claims stay off the low-numbered P cores of hybrid Intel parts, which timed work usually declares.
- `keep_free` is the number of those cores that are never handed out.
- `priority` is the default priority for claims.

On the compute host, its owner's use comes first. Set `keep_free` so the owner always has room, and keep `below_normal`. Use `topology` to see which logical CPUs share a physical core and each core's efficiency class (P cores rank higher).

## Status

`python host_slots_v1.py status` prints:

- the timed reservation (lane, work and declared cores, never the token)
- live claims and their state (`running` or `suspended`)
- the queue
- backfilled claims, the head each one started ahead of, and whether it is past its declared limit
- the free cores

Records whose process has exited are removed as they are read.

Background queue filenames sort after ordinary queue filenames. This keeps
legacy filename-FIFO launchers compatible with the priority-aware CI allocator
and avoids an admission deadlock when both generations share a registry.

## Per-request core pools

`run` and `submit` accept `--core-pool 8-15` to restrict one request to those
configured logical CPUs. The existing reservation, ordinary/background claims,
queue order and shared mutex still govern admission. A request waits when its
pool lacks room even if CPUs outside the pool are free. The host configuration
is unchanged; omitting this option preserves the existing allocation behavior.

## Limits

- On Linux (independent runners and tests), containment is a process group. A process that leaves the group escapes affinity bookkeeping and suspension.
- Cores above 63 (a second Windows processor group) are not supported.
- During a v1 reclaim the lock is briefly absent, so claims may resume for one poll interval (2 s).

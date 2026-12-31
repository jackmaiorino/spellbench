# Practice host

This is an unrated service for one dedicated Debian 13 x86-64 VM. Leave the
official arena and registries on their existing hosts. The service accepts
protocol replies. It never runs submitted programs or accepts uploads of
matches, checkpoints or agent commands.

## Build and check

The [Linux job](../../.github/workflows/practice-linux.yml) builds the two
programs named below at the engine revision from the Pauper board. Use a
passing job on the reviewed revision and retain its artifact digest, source
commit and engine revision. The `practice-linux` artifact contains
`practice-linux.tar.gz`. Check its SHA-256 against the build log. Extract into
a new `bin` directory, then verify `SHA256SUMS` there. Do not use the Windows
executables in the player ZIP.

`prepare.py` verifies the [public player](https://github.com/jackmaiorino/spellbench/releases/download/play-v1.4.0/Basilisk-Windows-x64.zip)
and copies only its catalog, selected inference weights and descriptors.
It stages a separate play-only configuration. For Basilisk 3 it checks
the parameter bytes against the board's export receipt and uses the two
classic feature identifiers from that audit. Keep the rated configuration
and evaluation identities unchanged. The service runs this checkout's adapter,
whose view of the game is [newer than Pauper v3's](../../integrations/mtg_kernel/README.md#what-a-bot-sees-by-engine-version).

To check the application on an independent Linux development host, run from
the source root with Python 3.11 or newer. Use a new output path. Generated
configuration contains absolute paths, so prepare in the final location.

```sh
export PYTHONPATH="$PWD/python"
python3 deploy/practice/prepare.py player.zip bin data
python3 deploy/practice/check.py --local data
```

The loopback check runs Burn pairs against four opponents and all seven
deck pairs against Basilisk 3. It downloads the client, compares it to
the source, checks both seats, and tests publishing only in disposable
state. The hosted check also runs with a quarter CPU for the server, game
and client combined. It reads peak game memory, checks for out-of-memory
kills and verifies that no game processes remain. These are correctness
checks with the example bot.

## Service layout

Install only trusted files from the reviewed revision under
`/opt/spellbench`. Include `python/spellbench`, the v2 adapter modules and
`kernel_flat_bot.py` in `integrations/mtg_kernel`, `examples/minimal_bot.py`,
`deploy/practice`, the two public Pauper v3 files `benchmark.json` and
`ENGINE-AUDITS.json` under `benchmarks/pauper-ladder-v3`, and license notices.
Exclude credentials, developer settings, Git data and run directories.
Install the prepared data as `/opt/spellbench/data`. The service user needs
read access and execute access to the two native programs
`agent_bridge_v1` and `spellbench_scorer_v1`. Keep the installation owned by root.

Use system Python 3.13, `python3-waitress`, nginx, iproute2 and systemd with
unified cgroups and delegation. Use an unprivileged `spellbench` system
account. Prepare `/var/lib/spellbench-practice` with mode 0700 owned by
`spellbench`. Generate a random 32-byte `signing.key` there with mode 0600
**once**. Use exclusive creation. Preserve the key and `posts.sqlite3`
when updating. A replacement key invalidates outstanding receipts. Keep
backups private and use SQLite's backup API or a stopped service.

1. Install both units in `/etc/systemd/system` and
   `nginx-dependencies.conf` as an nginx service drop-in. The game worker
   requires a delegated memory and process subtree. It starts each game in
   a separate process and clears remaining game descendants before reuse.
2. Use only the included `loopback.conf` as an enabled site for staging.
   Disable the distribution's example site on this dedicated machine.
   Keep public ingress closed. Validate with `nginx -t` and reload systemd.
   Enable and start `spellbench-egress.service`, `spellbench-practice.service`
   and nginx. Check that the interface shows the intended token bucket.
3. Wait for the local catalog on `127.0.0.1:8765/api/v1/catalog`. Run
   `PYTHONPATH=/opt/spellbench/python python3 deploy/practice/check.py --port 8765`
   from the installation directory. This uses the real proxy and game
   limits. It makes no post. Verify no out-of-memory kills occurred and
   the game cgroup is empty afterward.
4. Expose port 80 for the ACME challenge only. Use a current Certbot with
   IP webroot support and a short-lived certificate for the VM's actual
   IPv4 address. Use certificate name `spellbench`, webroot `/var/www/acme`,
   the `shortlived` profile and a deploy hook to reload nginx. Test renewal
   and confirm the distribution renewal timer uses the same Certbot.
5. Enable `https.conf`, validate and reload nginx, then allow public TCP
   443. Verify TLS, the catalog, client download, an unpublished quick pair
   from outside the VM and the empty Community listing before advertising
   the service. Set the published client's `SERVER` and `SERVER_UNTIL` and
   update the host to the same reviewed bytes. Use an ISO 8601 UTC cutoff
   ending in `Z` at least one hour before the VM's scheduled stop. The Join
   page reads both values at build time. Publish a new client and refresh
   the site before the cutoff if the address is renewed.

## Operation

The server has one in-memory queue. Use a single Waitress process. The
socket and temporary game files live in `/run/spellbench-practice`. Only
nginx and local administrators should reach the socket. The proxy
overwrites the address header, disables access logs and compresses larger
responses. No proxy provider is necessary.

Create `/var/lib/spellbench-practice/paused` to finish the active session
and prevent another from starting. Remove it to resume. A restart interrupts
pending and active sessions and clears the in-memory allowance counters.
Posts and usable private receipts survive when state is preserved. To roll
back, close public access, stop the service, restore the previous reviewed
application and matching prepared data, and repeat the private check.

Use a VM, disk and transfer tier that fit the current billing allowance.
The outbound limit applies to the entire dedicated interface. At 480 kbit/s
it permits about 150 GiB in 31 days plus a small initial burst. Confirm
account-wide usage separately. Use a bounded VM lifetime and record its end.
Before stopping a VM with an ephemeral public address, take the old endpoint
out of circulation. Recheck billing, IP ownership, certificate, service health
and client origin before a restart or extension.

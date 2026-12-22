# Playing this board at home

- [Play new games](#play-new-games) on a build you make from public files. Start here.
- [Replay the published games](#replay-the-published-games) exactly, if you have the archived original files.

## Play new games

You need x64 Linux, or x64 Windows with Git Bash, and `git`, `curl`, `tar` and uv 0.11.29 or newer. DraftZero's
network also needs Docker with Linux containers. Allow 10 GB of disk and 8 GB of free memory for the setup.
In bash, from the repository root:

```bash
bash engines/xmage/scripts/home.sh --out ~/fdn-home --gnn
uv run --locked spellbench bench run ~/fdn-home/boards/try-gnn --unrated
```

The first command took 5 minutes on a 4-core hosted Linux machine. It downloads Java and Maven into that folder, builds
the engine and stops unless it matches the reviewed one byte for byte. It then prepares the card database, the bots,
the network's container image and two boards. If it stops, run it again: finished steps are kept.

The second plays one deck, 6 games, which took 20 minutes there. The games land in `~/fdn-home/boards/try-gnn/runs/`.
Without `--gnn` you need no Docker: the boards are then `try` and `full`, with the random and heuristic bots only.

`full-gnn` plays all sixteen decks, 384 games. A run that long needs a note of where it plays:

```bash
uv run --locked spellbench bench run ~/fdn-home/boards/full-gnn --unrated \
  --placement "main-pc=used: my machine; computehost=unavailable: none; runpod=unavailable: none"
```

It plays one game at a time and needs about 15 hours at that machine's speed. With 3 cores and 4 GB of memory for each
game, you can raise `workers` in that board's `benchmark.json`.

- **Disk:** a run refuses to start unless 60 GiB would stay free. For unrated runs,
  `export SPELLBENCH_DISK_RESERVE_GIB=10` lowers that.
- **Paths:** the boards read them from `boards/local.json`. Environment variables with the same names win, so use a new
  shell if you followed the replay steps below.
- **Updates:** after updating Spellbench, delete `model-inputs`, `model-build` and `boards` in that folder and run `home.sh`
  again. Your games are in `boards/*/runs`: move them out first if you want to keep them.
- **Your own bot:** add it to a board's `bots` as a [remote seat](../../docs/remote-seats.md#try-it-on-one-machine).

These results are unrated. The engine is the published one, but Java, the bots and the container are your own builds, so
do not compare them with the published ratings.

## Replay the published games

Use a current Spellbench checkout for the [unrated replay tool](../../docs/deal-swap.md).
The [published run](runs/2026-10-29-2/manifest.json) fixes the Windows executable
and engine file hashes. A new local build can be useful for development, but
it cannot reproduce those pins unless its bytes match. The source tree
contains neither the compiled runtime nor the original Docker image.

### Recover the launch scripts

In PowerShell at the repository root, choose an empty work directory outside
the checkout. The archive preserves the original bytes and leaves your branch
alone. Use a clone with the October commit available.

```powershell
$job = "D:/fdn-replay"
$src = "$job/source"
New-Item -ItemType Directory -Path $src -ErrorAction Stop | Out-Null
git archive --format=tar --output="$job/source.tar" 9d3269b6049997781e64b9cd875ba829daea6c62 python/tools python/spellbench engines/xmage/releases.json
tar -xf "$job/source.tar" -C $src
$env:XMAGE_VERIFIED_ENTRY = "$src/python/tools/xmage_verified_entry.py"
$env:XMAGE_GNN_SOURCE = "$src/python/tools"
$env:XMAGE_GNN_RUNTIME = "$src/python/tools/xmage_gnn_runtime.py"
$env:XMAGE_GNN_MANIFEST = "$src/engines/xmage/releases.json"
```

Use absolute paths. Environment values override the ignored
`benchmarks/local.json` file. Use forward slashes or escape backslashes in JSON.
Replace the example locations below with the locations of your archived inputs.

### Check the engine first

Even the two built-in bots use the model build's kit overlay. The original
engine needs a JDK 23.0.1 distribution, the engine's complete `lib` directory
and manifest, and a database directory containing **only** `cards.h2.mv.db`.
The [engine file list](runs/2026-10-29-2/manifest.json) includes the Python
executable itself. A Python version number alone cannot establish a match.
The [June 23 Windows x64 standalone interpreter](https://github.com/astral-sh/python-build-standalone/releases/download/20260623/cpython-3.13.14%2B20260623-x86_64-pc-windows-msvc-install_only_stripped.tar.gz)
contains a matching `python.exe`. To use it, verify the archive and unpack
it into the fresh work directory. This leaves the system Python unchanged.

```powershell
$archive = "$job/python.tar.gz"
$url = "https://github.com/astral-sh/python-build-standalone/releases/download/20260623/cpython-3.13.14%2B20260623-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ne "7c3159205dda0289a47e6dd1226c4e5800b1f99a03146cdc25a41fed8ef74f5a") { throw "Wrong Python archive" }
tar -xf $archive -C $job
if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$job/python/python.exe").Hash -ne "623f669041a962346e6a377408193e628bfc409d12e5851042a727685980813e") { throw "Wrong Python executable" }
```

Use the following variables with the archived engine and model files.
The `PYTHON` variable names the interpreter for the engine and bot. The
launcher starts it outside the harness's uv environment. Set `PYTHONPATH`
to this checkout's absolute Python directory or the standalone GNN
frontend fails with `ModuleNotFoundError: No module named 'spellbench'`.
Keep these settings local to the replay shell.

```powershell
$env:PYTHON = "$job/python/python.exe"
$env:PYTHONPATH = (Resolve-Path -LiteralPath ./python).Path
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:JAVA = "$job/jdk-23.0.1/bin/java.exe"
$env:XMAGE_BUILD = "$job/engine"
$env:XMAGE_BUILD_MANIFEST = "$job/engine/BUILD-MANIFEST.json"
$env:XMAGE_DB = "$job/db"
$env:XMAGE_MODEL_BUILD = "$job/model-build"
$env:XMAGE_ENGINE_WORK = "$job/work/engine"
uv run --locked python python/tools/fdn_draftzero_check.py --anchors-only
```

The checker compares the six engine files with the published manifest, checks
the jars and kit overlay, and verifies the participating bot identities.
It never starts a game. To exercise just these two bots after the check passes,
select game 0. The replay also plays a qualification game. Supply a fresh
output directory and enough capacity for the standard launch guard.

```powershell
uv run --locked spellbench deal-swap benchmarks/fdn-draftzero-v1/runs/2026-10-29-2 --games 0 --matchup uniform,heuristic --workers 1 --out "$job/anchors-0"
```

### Add DraftZero

The model build must include its original `BUILD.json` (SHA-256
`b99135cddeeae277dc02b931c5c0afc86a4b44104d5067c8304f1a650dd056d6`)
and all declared class and resource files. Keep the manifest unchanged
when relocating Commons Math. The separate jar path is checked against its
recorded hash. The CI compilation fixture cannot serve games.

```powershell
$env:XMAGE_GNN_MODEL_BUILD = $env:XMAGE_MODEL_BUILD
$env:XMAGE_SEARCH_MATH = "$job/math/commons-math3-3.6.1.jar"
$env:XMAGE_GNN_ROOT = "$job/gnn-inputs"
$env:XMAGE_AGENT_WORK = "$job/work/agent"
& $env:PYTHON $env:XMAGE_GNN_RUNTIME --help
uv run --locked python python/tools/xmage_release_assets.py fetch --manifest $env:XMAGE_GNN_MANIFEST --root $env:XMAGE_GNN_ROOT --asset draftzero-gnn-model --asset draftzero-gnn-vocab --asset draftzero-gnn-config --asset draftzero-gnn-graph-net
uv run --locked python python/tools/fdn_draftzero_check.py --files-only
uv run --locked python python/tools/fdn_draftzero_check.py
```

The help command checks the frontend imports under the actual interpreter.
Use `verify` in place of `fetch` for an existing input directory. The file
check additionally verifies the frozen frontend sources, model build, search
dependency and serving inputs. The final command also uses `docker image
inspect` on the exact ID from the [bot command](runs/2026-10-29-2/config.json).
It neither pulls an image nor runs a container. If the daemon is running
but the ID is missing, load an original `docker save` archive with
`docker load --input PATH`. Rebuilding the GNN target generally gives another ID.

The checker does not test inference, available resources or the game clock.
Use the [isolated backend instructions](../../integrations/xmage-models/README.md)
for a separate inference check. Keep any different build, local experiment
or replay outside the published run.

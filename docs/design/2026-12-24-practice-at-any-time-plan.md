# Practice at Any Time: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Anyone with a protocol v2 bot can run `python remote_seat.py practice -- <bot command>` at any time and get 14
unrated games against one of our bots, played on a small server that is always on.

**Architecture:** The author's side starts a fresh local bot process for each game and exchanges numbered messages with
the server over one encrypted connection that can be cut and restored. The server keeps a line of waiting authors and
plays each game in its own child process, with the arena's own game code.

**Tech Stack:** Python 3.11+ standard library, pytest, two mtg-kernel Rust programs built for Linux, systemd on Debian 13,
one Google e2-micro machine.

**Spec:** [2026-12-24-connect-in-seats.md](2026-12-24-connect-in-seats.md). This plan covers its practice half. Rated runs
get their own plan once this connection works, because they build on the `Link` of Task 4.

**Order:** Tasks 1 to 3 answer whether the $4 machine is enough. Tasks 4 and 5 don't depend on that and run alongside.
Tasks 6 to 8 follow.

## Global Constraints

- `remote_seat.py` stays one file that uses only the standard library, imports nothing from spellbench, and runs as a
  script on Python 3.11 and later on Windows, macOS and Linux.
- The actions `token`, `fingerprint`, `serve` and `relay --endpoint` behave as before. `test_remote_seat.py` passes
  unedited.
- `MAX_LINE_BYTES` stays equal to `wire.MAX_LINE_BYTES` (8 MiB). A line from a bot may have at most 256 KiB.
- Heartbeat every 15 seconds, 45 seconds of silence is a cut, four minutes without a connection ends the session.
- One session at a time: 14 games (seven decks, both seats) or 30 minutes. Per address one place in the line and three
  sessions a UTC day. An IPv6 address counts by its /64.
- Rated clocks: 120 s to greet, 60 s for `game_start`, 180 s per decision, as in `pauper-ladder-v3`.
- Nothing about a session is published or written to disk after it ends. Addresses are kept in memory only.
- Published runs, their bytes and all other bots stay as they are. No em-dash in any file.

## Review Focus

1. The bot prints a banner or debug text to stdout: the author reads which line broke the protocol and that such text
   belongs on stderr (Task 5).
2. The bot's command is wrong or the bot needs longer than two minutes to start: a clear message before anything
   connects, and no session used up (Task 5).
3. The author's laptop sleeps for ten minutes during a session: on waking the command says that the session is lost,
   shows the finished games and exits (Task 5).
4. The author presses Ctrl+C: their bot stops, the finished games are shown, and the next author starts within seconds
   (Tasks 5 and 6).
5. The author runs an old copy of the file: the server says to download it again (Task 6).

## Files

| File | Responsibility |
|---|---|
| `.github/workflows/practice-linux-build.yml` | Builds the two engine programs for Linux |
| `python/spellbench/practice/board.py` | Opponents, decks and the practice config |
| `python/spellbench/practice/play.py` | One game in one process |
| `python/spellbench/practice/service.py` | The line, the limits, sessions and connections |
| `python/spellbench/remote_seat.py` | `Link` and the `practice` action for authors |
| `deploy/connect-server/` | Setup script, systemd unit, runbook, and a session played without the network |
| `.github/workflows/practice-check.yml` | Practice from hosted Windows, macOS and Linux |

---

### Task 1: The engine programs for Linux

**Files:** Create `.github/workflows/practice-linux-build.yml`

**Interfaces:** Produces the artifact `practice-linux-x64`: `agent_bridge_v1`, `spellbench_scorer_v1`, `SHA256SUMS`, and
`BUILD.txt` with the commit, `rustc --version` and the runner image.

- [ ] **Step 1:** Write the workflow: `workflow_dispatch` and `pull_request` on its own path, `runs-on: ubuntu-24.04`,
  `timeout-minutes: 90`, `permissions: contents: read`. It checks out `mtg-kernel/mtg-kernel` at
  `d11d986d9db790425584512de1757d240a8553ff`, the engine of `pauper-ladder-v3`, and runs:

  ```bash
  CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=64 CARGO_PROFILE_RELEASE_INCREMENTAL=false \
    cargo build --release --locked -p mtg-kernel --bin agent_bridge_v1 --bin spellbench_scorer_v1
  ```

- [ ] **Step 2:** Commit: `Build the practice engine programs for Linux`.
- [ ] **Step 3:** Push the branch and open the pull request. Expected: the job passes, and `file agent_bridge_v1` in its
  log says `ELF 64-bit LSB ... x86-64`.

### Task 2: One practice game in one process

**Files:** Create `python/spellbench/practice/__init__.py`, `board.py`, `play.py`. Test: `python/tests/test_practice_play.py`

**Interfaces:**

- `board.OPPONENTS: Mapping[str, tuple[str, str]]`, the author's word to the board's bot name and label:
  `random` (`uniform`, "random"), `heuristic` (`heuristic`, "heuristic"), `basilisk-1` (`oh2-r2s1-b512`, "Basilisk 1"),
  `basilisk-2` (`chains-a-c4-u1048576`, "Basilisk 2"), `basilisk-3` (`fmw120b-q3c-u0165248`, "Basilisk 3").
  `board.DEFAULT_OPPONENT = "basilisk-1"`, `board.LEFT_OUT = ("Spy",)`.
- `board.practice_config(benchmark_dir: Path, opponent: str) -> TournamentConfig`: the board's own engine, extensions,
  rules and clocks, the pool without Spy, `pairs_per_matchup` 7, and two bots, `author` first. Raises `ValueError` for an
  unknown opponent.
- `board.Board(label: str, config: TournamentConfig, setup: RunSetup)` and
  `board.prepare(config: TournamentConfig, label: str) -> Board`. `prepare` runs `schedule.preflight` once, with the
  built-in bot `first` in the author's seat. The result serves every later session (checked on 2026-12-24: it takes about
  3 seconds, pickles to 11 KB and works under another run secret).
- `play.StdioPeer(stdin: BinaryIO, stdout: BinaryIO)`: a `wire.Peer` with `set_timeout(timeout_s: float | None)`.
- `play.PracticeResult(game: int, deck: str, result: str, reason: str)`, `result` being `won`, `lost`, `draw` or
  `not played`.
- `play.play(board: Board, *, name: str, version: str, game: int, secret: RunSecret, peer: Peer) -> PracticeResult`, with
  `game` from 1 to 14. It follows `arena.runner.play_one`, but the author's seat is
  `SubprocessDriver(spec, startup_ms=..., agent_factory=lambda: AgentProcess(peer=peer, startup_timeout_s=...))` and
  nothing is recorded.
- `python -m spellbench.practice.play JOB RESULT`: `JOB` is a pickle of `play`'s arguments except `peer`. The process makes
  its own `StdioPeer`, so the author's protocol lines run over stdin and stdout. `RESULT` receives the `PracticeResult`
  as JSON, with the game's `game_digest` beside it.

`reason` is empty for a natural end. For the author's forfeits it is, by cause: `timeout` "no answer in time", `stalling`
"too many moves without progress", `malformed_response` "an answer that isn't valid protocol", `invalid_selection` "an
illegal move", `agent_error` "your bot reported an error", `transport_error` "your bot stopped". A forfeit by our bot, a
halted and a truncated game are `not played`, "a problem on our side".

- [ ] **Step 1: Write the failing tests**

  ```python
  def test_the_practice_board_is_the_rated_board_without_spy():
      config = practice_config(BENCHMARKS / "pauper-ladder-v3", "basilisk-1")
      assert [d.catalog_id for d in config.deck_pool] == ["Wildfire", "Rally", "Affinity", "Elves", "Burn", "CawGates", "Faeries"]
      assert [b.name for b in config.bots] == ["author", "oh2-r2s1-b512"]
      assert len(schedule(config, RunSecret.generate())) == 14
      assert (config.time_control.startup_ms, config.time_control.max_decision_ms) == (120_000, 180_000)

  @pytest.mark.parametrize("command, result, reason", [
      ([BOT_ONE_LAND], "lost", ""),                       # it loses to the heuristic bot
      ([BOT_HOSTILE, "crash"], "lost", "your bot stopped"),
      ([BOT_HOSTILE, "out-of-range"], "lost", "an illegal move"),
      ([BOT_HOSTILE, "garbage"], "lost", "an answer that isn't valid protocol"),
  ])
  def test_a_game_reports_the_author_s_result(command, result, reason): ...   # fake engine, heuristic opponent, both seats

  def test_a_failure_of_our_bot_is_never_a_win(): ...         # opponent = hostile_bot("crash"): "not played", "a problem on our side"
  def test_the_child_process_plays_over_its_own_pipes(): ...  # runs the module, answers with bot_one_land.py, reads RESULT
  ```

- [ ] **Step 2:** Run `uv run --no-sync pytest python/tests/test_practice_play.py -q`. Expected: import errors.
- [ ] **Step 3:** Implement `board.py`, then `play.py`, to the signatures above.
- [ ] **Step 4:** Run the same command. Expected: all pass.
- [ ] **Step 5:** Commit: `Play one practice game per process`.

### Task 3: Is the $4 machine enough?

**Files:** Create `deploy/connect-server/README.md`, `setup.sh`, `local_session.py`

**Interfaces:** Produces a machine with the user `practice`, `/opt/spellbench` (this repository), `/opt/practice` (the
programs of Task 1, the catalog, the three networks, `local.json` with their paths) and `/etc/spellbench` (certificate).
`local_session.py [--opponent NAME] SECRET_HEX` plays a session without the network: 14 child processes of Task 2, one
after the other, with the heuristic bot (`spellbench bot heuristic`) on the other end of their pipes. It prints each game's
result, seconds and `game_digest`, and at the end `memory.peak` and `oom_kill` of the unit it runs in, where there is one.

- [ ] **Step 1:** Create the machine, in a project of its own:

  ```bash
  gcloud projects create "$PROJECT" && gcloud billing projects link "$PROJECT" --billing-account "$BILLING"
  gcloud services enable compute.googleapis.com --project "$PROJECT"
  gcloud compute addresses create connect --project "$PROJECT" --region us-east1 --network-tier STANDARD
  gcloud compute instances create connect --project "$PROJECT" --zone us-east1-b --machine-type e2-micro \
    --no-service-account --no-scopes --image-family debian-13 --image-project debian-cloud \
    --boot-disk-size 30GB --boot-disk-type pd-standard --address connect --network-tier STANDARD
  gcloud compute firewall-rules create practice --project "$PROJECT" --allow tcp:7443 --source-ranges 0.0.0.0/0
  ```

  Remove the network's default rules except SSH, and limit SSH to our address. Set a budget alert at $10 a month.
- [ ] **Step 2:** `setup.sh` installs git and openssl, makes the users and folders, makes the certificate (valid ten years,
  key readable by `practice` only), turns on automatic security updates without automatic restarts, and sets nftables
  rules: the user `practice` opens no outgoing connection, and an address gets at most 20 new connections a minute.
  Running it twice changes nothing the second time.
- [ ] **Step 3:** Run `local_session.py --opponent random` with the same secret on the server and with the pinned Windows
  engine. Expected: 14 equal digests.
- [ ] **Step 4:** Run `local_session.py --opponent basilisk-3` inside `systemd-run --wait --pipe --uid practice
  -p MemoryMax=700M -p MemorySwapMax=0 -p OOMPolicy=continue`. Expected: 14 results, none `not played`, under 30 minutes
  in total, and `oom_kill 0`. A missing counter is a failure. Write the peak memory and the time per game into the README.
- [ ] **Step 5: Decide.** If Step 4 fails, stop the work on practice and ask the maintainer whether to take the next size
  (e2-small, about $12 a month more). Tasks 4 and 5 can go on.
- [ ] **Step 6:** Commit: `Set up the connect server and measure practice on it`.

### Task 4: Messages that survive a cut

**Files:** Modify `python/spellbench/remote_seat.py`. Test: `python/tests/test_practice_link.py`

**Interfaces:**

```python
class LinkEnded(Exception):
    reason: str

class Link:
    def __init__(self, *, line_bytes: int = MAX_LINE_BYTES, waiting: int | None = None, heartbeat_s: float = 15.0,
                 cut_after_s: float = 45.0) -> None
    def send(self, kind: str, line: bytes) -> None                                # "S" (session) or "P3" (protocol, game 3)
    def receive(self, timeout_s: float | None = None) -> tuple[str, bytes] | None  # None when the time is up
    def attach(self, stream: TlsStream) -> bool   # blocks; True once the link has ended, False after a cut
    def end(self, reason: str) -> None            # the last message; nothing can be sent after it
    def disconnected_s(self) -> float             # 0.0 while a connection works
```

On the wire every frame starts with one ASCII line: `M <n> <kind>` followed by the message's own line, `A <n>` ("I have
everything up to n") or `H` (heartbeat). The end is a message like any other, of kind `E` with the reason as its line, so
a cut can't lose it: `receive` first returns everything sent before it and then raises `LinkEnded`. A new connection
starts with `A` from both sides, and each side then repeats what the other lacks. A message is kept until it is
confirmed, and one that already arrived is dropped. One writer thread per link does every write, so a stalled network
never blocks the reader. A second `attach` closes and replaces the first: nothing the old connection still delivers
counts, and its end is no cut of the new one. More than `waiting` unread messages, or one longer than `line_bytes`, end
the link with the reason `flood`.

- [ ] **Step 1: Write the failing tests** (in-memory streams that a test can cut; short times)

  ```python
  def test_messages_arrive_once_and_in_order_across_cuts(): ...          # 500 each way, a cut every 40
  def test_a_lost_confirmation_repeats_nothing(): ...                    # cut after delivery, before A
  def test_a_cut_inside_a_message_repeats_it_whole(): ...                # 1 MiB message cut in the middle
  def test_a_new_connection_replaces_the_old_one(): ...                  # late frames and the close of the old one change nothing
  def test_silence_is_a_cut(): ...                                       # attach returns False after cut_after_s
  def test_seventeen_unread_messages_end_a_link_that_allows_sixteen(): ...
  def test_an_oversized_message_ends_the_link(): ...
  def test_the_end_comes_after_every_message_even_across_a_cut(): ...    # result, done, end, then LinkEnded with the reason
  def test_it_works_over_real_tls(certificate): ...                      # localhost, one cut
  ```

- [ ] **Step 2:** Run `uv run --no-sync pytest python/tests/test_practice_link.py -q`. Expected: `AttributeError: Link`.
- [ ] **Step 3:** Implement `Link`.
- [ ] **Step 4:** Run the same command, then `python/tests/test_remote_seat.py`. Expected: all pass.
- [ ] **Step 5:** Commit: `Add a link that survives cuts`.

### Task 5: The author's command

**Files:** Modify `python/spellbench/remote_seat.py`. Test: `python/tests/test_practice_command.py`

**Interfaces:**

- `practice(command: Sequence[str], *, opponent: str = "basilisk-1", server: str = SERVER, server_sha256: str = SERVER_SHA256, out: TextIO | None = None) -> int`
  and `remote_seat.py practice [--opponent NAME] [--server HOST:PORT --server-sha256 HEX] -- COMMAND`.
  `SERVER` and `SERVER_SHA256` are filled in by Task 7.
- The first line to the server: `{"remote_seat": "spellbench-remote-seat/2", "practice": {"opponent": ..., "name": ...,
  "version": ...}}`, or after a cut `{"remote_seat": "spellbench-remote-seat/2", "resume": KEY}`. The answer:
  `{"ok": true, "session": KEY}` or `{"ok": false, "message": TEXT}`. Then both sides `attach`.
- Session messages from the server: `{"place": n}`, `{"game": n, "of": 14, "deck": NAME}`, `{"result": {"game", "deck",
  "result", "reason"}}`, `{"done": "finished" | "time" | "closing"}`.

Before it connects, the command starts the bot once and sends `hello`, which gives the name and version. For each `game`
it starts a fresh bot, and it stops that bot at the `result`. Protocol messages carry their game's number, and both sides
drop those of a game that is over, so a late answer never reaches the next game. A cut never needs a fresh bot, not even
before the greeting, because the session's link exists before its first game and loses nothing.

After a cut it dials again after 1, 2 and then every 5 seconds. It measures the slowest answer from passing on a `choose`
to receiving the reply. Exit codes: 0 done, 2 the bot doesn't start or greet, 3 the connection is lost for good,
4 refused, 130 Ctrl+C.

The exact words:

```
my-bot 1.0.0: 14 games against Basilisk 1
waiting, 2 ahead of you
 1/14  Wildfire  lost
 2/14  Wildfire  won
 3/14  Rally     lost: no answer in time
 4/14  Rally     not played: a problem on our side
5 won, 8 lost, 1 not played. Every move was legal. Slowest answer: 1.4 s.
```

"Every move was legal" becomes "1 illegal move." when a game ended that way. If the bot doesn't greet: "Your bot didn't
answer the greeting within 120 seconds." If it prints something else: "Your bot printed a line that isn't protocol:
`Loading model...`. Only protocol lines may go to stdout. Send other text to stderr." After four minutes without a
connection: "The connection was lost for more than four minutes, so the session is over."

- [ ] **Step 1: Write the failing tests** (a scripted server in a thread, real TLS on localhost)

  ```python
  def test_a_session_prints_every_game_and_the_summary(): ...          # exact text above, fresh bot pid per game
  def test_a_bot_that_does_not_start_never_connects(): ...             # exit 2, the server saw no connection
  def test_text_on_stdout_is_explained(): ...                          # hostile "stdout-noise": exit 2, the words above
  def test_a_cut_during_a_game_goes_unnoticed_by_the_bot(): ...        # the bot reads each request once
  def test_a_late_answer_is_dropped_with_its_game(): ...               # answers game 1 after its result
  def test_a_session_lost_for_good_shows_the_finished_games(): ...     # shortened limit, exit 3
  def test_ctrl_c_stops_the_bot_and_tells_the_server(): ...            # exit 130, reason "left" reaches the server
  def test_a_refusal_shows_the_server_s_words(): ...                   # exit 4
  def test_the_file_runs_alone(tmp_path): ...                          # copied to an empty folder, python -I, --help
  ```

- [ ] **Step 2:** Run `uv run --no-sync pytest python/tests/test_practice_command.py -q`. Expected: failures naming
  `practice`.
- [ ] **Step 3:** Implement `practice` and its parser entry. `main` must no longer read `--token-file` for every action.
- [ ] **Step 4:** Run the same command. Expected: all pass. Add a CI job that runs the three remote seat test files on
  `macos-15` and on Python 3.11 under `ubuntu-24.04`.
- [ ] **Step 5:** Commit: `Let authors practice with one command`.

### Task 6: The practice service

**Files:** Create `python/spellbench/practice/service.py`. Test: `python/tests/test_practice_service.py`

**Interfaces:**

- Consumes `Link` (host side with `line_bytes=256 * 1024, waiting=16`), `Board`, the child process of Task 2 and the
  messages of Task 5.
- `Limits(sessions_a_day: int = 3, session_s: float = 1800, waiting: int = 20, connections: int = 64, greeting_s: float = 10, give_up_s: float = 240, bytes_a_day: int = 5 * 10**9)`
- `PracticeService(*, listen: str, cert: Path, key: Path, boards: Mapping[str, Board], limits: Limits = Limits(), reserved: Callable[[], bool] = ..., memory_kills: Callable[[], int] = ..., now: Callable[[], float] = time.time)`
  with `port`, `serve_forever()` and `close()`. `reserved` is true while `/run/spellbench-connect/reserved` exists and is
  less than four hours old. `memory_kills` reads `oom_kill` from the service's own `memory.events`, and is 0 elsewhere.
- `python -m spellbench.practice.service --listen 0.0.0.0:7443 --cert ... --key ... --benchmark ... --local ...`

A session is counted when its first game starts. Its key is `secrets.token_urlsafe(32)`, new for each session and useless
once the session is over. After sending `bytes_a_day`, practice closes until the next UTC day, which keeps the server
within Google's free traffic.

Before each session the service creates `/run/spellbench-connect/busy`, then checks `reserved`, and removes `busy` if it
may not start. So whoever creates `reserved` and then waits for `busy` to go can't miss a session that is just starting.
Authors already in the line keep their place meanwhile. The rated half brings the command that does this.

If `memory_kills` rises during a game, that game is `not played`, "the game needed too much memory", whatever the child
reported. When a session ends for any reason, its child process and everything it started are killed. The words for
refusals:

| When | `message` |
|---|---|
| The address already waits or plays | You already have a practice session. |
| Three sessions today | You've had three practice sessions today. Try again tomorrow (UTC). |
| 20 authors wait, or 64 connections | Practice is full right now. Try again in a few minutes. |
| Daily traffic used up | Practice is closed for today. Try again tomorrow (UTC). |
| Reserved | A rated run is on. Practice opens again in about an hour. |
| Another protocol name | This copy of remote_seat.py is too old. Please download it again. |
| Unknown opponent | No such opponent. Choose one of: random, heuristic, basilisk-1, basilisk-2, basilisk-3. |

- [ ] **Step 1: Write the failing tests** (fake engine, the real `practice` command as the client)

  ```python
  def test_two_authors_play_one_after_the_other(): ...                 # the second sees "waiting, 1 ahead of you"
  def test_a_cut_in_every_phase_changes_no_result(): ...               # same secret with and without cuts, same results
  def test_a_quiet_author_loses_the_place_after_the_limit(): ...       # give_up_s=1; the next author starts
  def test_leaving_frees_the_place_at_once(): ...                      # the next author starts within 5 seconds
  def test_a_session_ends_when_its_time_is_up(): ...                   # session_s=2: done "time", child process gone
  def test_a_game_killed_for_memory_is_not_a_win(): ...                # memory_kills rises
  @pytest.mark.parametrize("case", REFUSALS)
  def test_refusals_use_the_agreed_words(case): ...                    # the table above, one IPv6 /64 as one address
  def test_only_the_session_s_own_key_resumes_it(): ...                # another key, and its own after the end: refused
  def test_a_waiting_author_does_not_start_during_a_reservation(): ... # keeps the place, starts when it ends
  def test_a_silent_stranger_is_dropped_after_the_greeting_time(): ...
  def test_a_flooding_bot_ends_only_its_own_session(): ...
  ```

- [ ] **Step 2:** Run `uv run --no-sync pytest python/tests/test_practice_service.py -q`. Expected: import errors.
- [ ] **Step 3:** Implement the service.
- [ ] **Step 4:** Run the same command ten times. Expected: all pass each time, and no child process is left.
- [ ] **Step 5:** Commit: `Serve practice sessions one at a time`.

### Task 7: Open it

**Files:** Create `deploy/connect-server/practice.service`, `.github/workflows/practice-check.yml`. Modify
`deploy/connect-server/README.md`, `python/spellbench/remote_seat.py` (`SERVER`, `SERVER_SHA256`)

- [ ] **Step 1:** The unit: `User=practice`, `MemoryMax=700M`, `MemorySwapMax=0`, `OOMPolicy=continue`, `CPUWeight=20`,
  `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `Restart=always`. The service sets
  `oom_score_adj` to 1000 for each game's process, so the kernel ends a game and not the service.
- [ ] **Step 2:** Install it, put the address and fingerprint into `remote_seat.py`, and practice from our PC. Expected: 14
  games with the printed summary.
- [ ] **Step 3:** `practice-check.yml` (`workflow_dispatch`) runs `practice` with `examples/minimal_bot.py` on
  `windows-2025`, `macos-15` and `ubuntu-24.04`, one after the other. Expected: exit code 0 and 14 game lines each time,
  none `not played`.
- [ ] **Step 4:** On the server: restart the machine and check that practice comes back alone; cut the network for 60
  seconds while the bot is thinking and check that the same game ends naturally; check that the user `practice` can't
  open a connection to the internet. Write the three results into the README.
- [ ] **Step 5:** Commit: `Open practice to everyone`.

### Task 8: Tell authors

**Files:** Modify `docs/remote-seats.md`, `README.md` ("Write a bot"), `python/spellbench/site/render.py` (`render_join`).
Test: `python/tests/test_site_render.py`

- [ ] **Step 1: Write the failing test:** the Join page contains `python remote_seat.py practice -- python my_bot.py`, a link
  to the raw `remote_seat.py` on `main`, and "Practice works at any time. You don't need to ask us."
- [ ] **Step 2:** Run `uv run --no-sync pytest python/tests/test_site_render.py -q -k join`. Expected: one failure.
- [ ] **Step 3:** Change the page, the README and the top of `docs/remote-seats.md`. Keep the anchor
  `#try-it-on-one-machine`, which two other files link to. Rated entries still say: open an issue.
- [ ] **Step 4:** Run the site tests and `uv run --no-sync spellbench site benchmarks <temp folder> --jobs 4`. Expected: all
  pass, and every published run validates.
- [ ] **Step 5:** Commit: `Tell authors how to practice`.

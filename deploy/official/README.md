# Run the Foundations entry service

This service is separate from practice. It accepts [explicit submissions](../../docs/official-foundations.md)
for `fdn-panel-v1` only. It never reads issues, imports old requests or
runs a submitted command on the host. Installing the package starts nothing.
Publish an address only when a broker and an authorized benchmark host are ready.

## Broker

Use one broker process, a private persistent directory outside Git and a trusted
TLS reverse proxy on the same machine. Run as a separate unprivileged user.
Use owner-only permissions on the directory and its backups, including ACLs on
Windows. Use the repository's pinned interpreter and install the optional extra.

~~~sh
uv sync --locked --extra official
uv run --no-sync python -m spellbench.official.broker --state "$STATE" --init
uv run --no-sync python -m spellbench.official.broker --state "$STATE" --behind-proxy
~~~

Choose a new directory for initialization. Keep it across restarts. The broker
listens on 127.0.0.1 port 8765. Restrict access to the proxy. Terminate TLS
there, forward WebSocket upgrades on the published path and **replace** any
client-supplied X-Real-IP with the actual peer address. Reject other paths and
origins. Limit open connections and connection rates, allowing for the shared
host, the author's control connection and eight short-lived game connections
per side during turnover. Allow ping traffic and long-lived connections.
Keep message bodies, IP addresses, credentials and game traffic out of logs.
Plain ws:// is for isolated loopback tests only.

The default limits are 32 waiting entries and 3 new entries per UTC day per
IPv4 address or IPv6 /64. Adjust with `--capacity` and `--daily`. Reconnecting
is free. A new submission clears stale address tags and expires offline queue
entries older than 24 hours. SQLite stores the public submission, a ticket
derived from the author's random key, a temporary keyed address tag, state
and result. Retain the database to prevent repeated dispatch. Treat it as
private. Never share the author's key or ask the author to send it to you.

## Benchmark host

Use a dedicated [panel checkout](../../benchmarks/fdn-panel-v1/README.md) at
the reviewed revision, with the same interpreter and extra. Keep the reference
builds, engine and all normal pin, storage and placement checks. Follow the
[rated run setup](../../README.md) for secrets, register, pin root and disk
reserve. The host needs outbound access to the broker and the public repository.
The broker needs no repository, game secrets or runner access.

* Create private, absolute SERVICE and EVIDENCE directories outside every Git
  worktree. Put EVIDENCE under the guarded job root. Retain it across host
  restarts. Use one evidence directory and one host owner per queue.
* Securely provision the broker's worker.key and relay.key into SERVICE.
  Write the exact wss:// address to the file named server in SERVICE.
  Keep these files out of pins, command lines, public artifacts and logs.
* Add SPELLBENCH_REMOTE_SEAT (the absolute Python executable running this
  worker) and FDN_ENTRIES (the absolute SERVICE directory) to the ignored
  benchmarks/local.json. Never substitute a key file for the directory.
  Keep placeholder variables unset in the environment for the preparation check.
* Set BOARD to benchmarks/fdn-panel-v1, STOP to the applicable absolute stop
  path and PLACEMENT to the measured placement note required by the launcher.
  Run under the authorized resource allocation with its own deadline, STOP
  monitoring and cleanup. Set JOBS and WAIT to the allowed entry count and
  maximum idle seconds per claim. Neither setting authorizes extra compute.

~~~sh
worker() {
  uv run --no-sync python -m spellbench.official.worker \
    --board "$BOARD" --service-dir "$SERVICE" --evidence "$EVIDENCE" \
    --stop-file "$STOP" "$@"
}
worker qualify --placement "$PLACEMENT" --jobs "$JOBS" --wait "$WAIT"
~~~

The worker takes one connected author at a time in arrival order. There is no
approval command or per-author allowlist. It checks four greetings, then runs
the existing guarded qualification against the fixed opponents with disposable
secrets. All trial games must end naturally. An incompatible greeting or a
confirmed entrant forfeit declines just that entry. A reference failure,
an unexplained disagreement between worker counts or a host guard failure
stops the batch for investigation. The worker saves private evidence,
a receipt and a proposed benchmark.json under EVIDENCE/TICKET. The public
board stays unchanged. Keep the service available during the review steps.

## Official attempt

1. Finish or reveal the preceding attempt first. On the latest reviewed board
   run `worker refresh "$TICKET"` to bring the private proposal up to date.
   This preserves credited entries. A service entrant with no credited games
   leaves the active roster if all its blocks failed validity or its commitment
   ended in a published reveal. The worker finds the ticket in the definition
   fixed by the original commitment. The attempt stays public and excluded.
   Its games cannot be repeated.
   Copy only the refreshed benchmark.json to the board on your review branch
   and follow [panel preparation](../../docs/reference-panels.md).
   Check that only this entry is scheduled, that the settings match its receipt
   and that the recorded roster, pins and schedule still agree. Run
   `uv run --no-sync spellbench bench prepare "$BOARD" --check`.
   Review and merge the public definition. Never commit the evidence directory.
2. From an owned branch at the reviewed default tip, publish a commitment with
   `uv run --no-sync spellbench bench commit "$BOARD" --review-branch "$BRANCH" --placement "$PLACEMENT"`.
   Review and merge that commitment separately. Keep the secret private.
3. On the run host at the commitment, use its run name and third-party timestamp
   link. `worker play --run "$RUN" --proof "$PROOF" --wait "$WAIT"` takes the
   qualified author when online. A timeout before a claim leaves the commitment
   pending. The worker checks capacity again and calls the standard locked runner.
   A disconnect during play can forfeit a game. Never top up or replay an attempt.
4. Review and publish every attempt, including failed validity or an interruption.
   For a rated run the worker also composes and checks a snapshot. After the
   run and snapshot merge, use `worker confirm "$TICKET"` in the matching
   checkout. The worker verifies the files against the fetched default branch
   and returns the snapshot Elo to the author. No other state reports a rating.

## Recovery

* Restart the broker with the same state. Authors reconnect with the same key.
  A running claim stays occupied across a crash. Use `worker current` to find
  the ticket if a claim reply was lost. Inspect host evidence before intervening.
  Never start a second copy to recover a notification.
* For a lost worker acknowledgement use `worker resend "$TICKET" "$PREVIOUS"`
  with the previous state from EVIDENCE/TICKET/updates. This only resends the
  recorded status update. If no update exists and the worker and its children
  are confirmed stopped, use `worker hold-interrupted "$TICKET" --worker-stopped`
  to free the queue. If the host already saved a validated publication receipt,
  the attempt goes to awaiting_publication. Use `worker confirm` after the
  result merges. Other interrupted attempts stay held.
* Preserve the attempt and inspect the standard manifest or reveal. For an
  abandoned commitment without one follow `spellbench bench reveal` and the
  normal publication checks. When the reveal merges, use `worker confirm "$TICKET"`
  to close the entry as unrated. A hold never gives permission to repeat a run.

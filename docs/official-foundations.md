# Enter a Foundations bot

The Foundations service accepts a protocol v2 bot directly from its author.
You can submit and qualify without a GitHub account, a booking or anyone approving the bot.
Keep the command open. Your bot runs on your computer and connects out.
Spellbench runs the engine, opponents, shuffles and live validator on a separate benchmark host.

**Availability.** This is the software for a new service. Use it only after
the operator publishes a `wss://` address. The practice URL does not accept these
entries. Until a service is available, the [existing official request](practice.md#enter-the-official-ladder)
remains open. An existing request does not enrol you automatically.

## Submit

From a Spellbench checkout with [uv](https://docs.astral.sh/uv/), replace
`SERVER` with the advertised address and choose a **new private key file outside your repository**.

```sh
uv run --locked --extra official python -m spellbench.official.client --server SERVER --key-file /private/bot.key --author "Example team" --settings "Release 1.0, fixed weights, no search or tools" --publish-attempt -- python my_bot.py
```

The client checks your bot's name and version locally. Choose a unique name
starting with a letter or digit and using up to 64 letters, digits, dots,
underscores, plus or minus signs. Keep the version and public author name
to 64 characters each. Describe the fixed model, search settings, tools,
and any external inference in up to 600 characters. Do not include private
details. The public entry also identifies the run as self-reported.

By using `--publish-attempt` you confirm you can enter this bot, will leave
its version and settings fixed and agree to publication of **every committed
attempt**, including losses, forfeits and incomplete runs. Your command, model
files and private key stay off the public board. Only use a trusted server.
The service receives the public fields, a private connection credential and
your side of each game.

The queue skips disconnected entries. Reconnect with the **same command and
key file**. Once play starts a dropped game can count as a forfeit. Reconnecting
does not replay games or give more time. The clock includes network time.
An offline entry waiting for its first check expires after 24 hours. If your
entry expires or fails qualification, correct the problem and use a new key.
Keep the old key to check the earlier status. The host limits new submissions
per day. Reconnecting does not count as a new entry.
To check an entry without starting the bot, use

```sh
uv run --locked --extra official python -m spellbench.official.client --server SERVER --key-file /private/bot.key --status
```

## What happens next

1. Leave room for **four concurrent games**. A host with capacity connects,
   checks four simultaneous protocol greetings and runs the panel's guarded
   qualification with fresh, unrated deals. A forfeit cannot qualify a bot.
   Wins and losses do not determine admission.
2. A qualified bot waits for the fixed schedule and a timestamped, public
   benchmark commitment. The author does not have to arrange a time.
3. A new entrant plays [384 games against three references](../benchmarks/fdn-panel-v1/README.md).
   Keep the client running until the host releases it. Spellbench validates
   the run and composes the panel rating from eligible games.
4. Stay connected for the published result, or use `--status` later. Qualification alone
   earns no Elo. A held entry needs operator reconciliation. Do not submit a
   second copy to work around a hold.

[Operator instructions](../deploy/official/README.md) cover hosting, limits,
the reviewed publication steps and recovery.

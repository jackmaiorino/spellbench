# MageZero P1

[MageZero](https://github.com/WillWroble/MageZero) is Will Wroble's AlphaZero-style system for XMage. This folder seals its
public Pauper network, [P1](https://huggingface.co/inkling616/MZ-Pauper-P1), into a container that plays as an ordinary
protocol v2 agent. The agent itself is the author's [Mage.Spellbench](https://github.com/WillWroble/mage/tree/ff1dcd376725ddd15444d5fae6bce2afafe92d64/Mage.Spellbench).
Where it has a choice, it rebuilds an XMage position from what its seat can see, with the opponent's hidden cards drawn at
random, and plays what the network scores highest. There is no search. The network picks actions, attackers, blockers, targets
and yes/no answers. Other choices, such as modes and amounts, come from XMage's own computer player. When only mana abilities
are on offer, the agent passes.

| Part | Pin |
|---|---|
| Agent and XMage | `WillWroble/mage` at `ff1dcd376725ddd15444d5fae6bce2afafe92d64` (MIT) |
| Model server and encoder vocabulary code | `WillWroble/MageZero` at `4559934d0f915a9f62bc5190afcefc73f0e347e0` (MIT) |
| Weights and vocabularies | `inkling616/MZ-Pauper-P1` at `7782159894264205727fce6750bba00df0d90809`, `model.pt.gz` SHA-256 `cd1b27f56ba91843d6f76db721ac9e315064d3f714830b4999a01cd49f801e72` (MIT) |
| Settings | entry `mz`: greedy policy, one drawn position, no mulligans, CPU, one thread |

`Dockerfile` pins the base images and Python packages too. Maven fetches XMage's libraries by version, so two builds need not
be byte-identical: a rated image is pinned by its ID. The [workflow](../../.github/workflows/magezero-agent.yml) builds the
image on a GitHub runner, lists its contents by SHA-256 and plays the check games.

```bash
docker build --tag spellbench-magezero integrations/magezero   # needs 12 GB of memory and 25 GB of disk
python integrations/magezero/magezero_agent.py --image "$(docker image inspect --format '{{.Id}}' spellbench-magezero)"
```

The image makes two changes, neither to the network nor to how the agent uses it:

- **Card database:** H2 opens it by the machine's own name, which nothing resolves without a network. The agent then knew only
  cards with simple names and passed whenever another was in play. `start.py` binds H2 to the loopback address.
- **Randomness:** the agent seeds XMage's random source for each game, but its XMage drew object, token and ability IDs and a
  few shuffles elsewhere. The agent takes equal choices in ID order, so replays differed. The build sends these draws through
  the seeded source, as Spellbench's own XMage does.

What to expect of it:

- **Isolation:** the container has no network, no files of the host and no lasting disk, and runs as an ordinary user.
- **Failure:** when the model answers with an error, or not within 10 seconds, the author's agent plays a default choice, and
  only its own log says so. `start.py` ends the container before such a choice is sent, so the game is a forfeit and not weak
  play. With less than about 15 seconds for a choice, the agent's own time limit can come first, and its default counts.
- **Default choices:** the agent does not support a few kinds of decision yet, such as some orderings and optional costs. It
  then declines or takes the first choice. It also passes when it cannot encode the position, such as one with a spell on the
  stack whose target is gone, and when XMage cannot carry out its choice, such as a spell that XMage finds no way to pay for.
  `magezero_check.py` plays complete games, replays them and counts these.
- **Training:** the network saw the opponent's hand in training and does not here, so expect it to play below its training level.

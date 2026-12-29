"""Select one practice opponent from the operator's public benchmark."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping

from .. import wire
from ..arena.config import BotSpec, TournamentConfig
from ..arena.manifest import isolation_refusals
from ..arena.runner import executed_config
from ..arena.schedule import RunSetup, preflight
from ..bench import definition
from ..builtins import BUILTIN_VERSIONS
from ..run_secret import RunSecret

OPPONENTS: Mapping[str, tuple[str, str]] = {
    "random": ("uniform", "random"),
    "heuristic": ("heuristic", "heuristic"),
    "basilisk-1": ("oh2-r2s1-b512", "Basilisk 1"),
    "basilisk-2": ("chains-a-c4-u1048576", "Basilisk 2"),
    "basilisk-3": ("fmw120b-q3c-u0165248", "Basilisk 3"),
}
DEFAULT_OPPONENT = "heuristic"
LEFT_OUT = ("Spy",)


@dataclass(frozen=True)
class Board:
    label: str
    config: TournamentConfig
    setup: RunSetup


def practice_config(benchmark_dir: Path, opponent: str, *, local: Path | None = None) -> TournamentConfig:
    """Use the base engine and clocks. Only the operator supplies paths, never a guest."""
    if opponent not in OPPONENTS:
        raise ValueError("unknown practice opponent")
    name, _ = OPPONENTS[opponent]
    benchmark = definition.load_benchmark(benchmark_dir)
    bot = benchmark.bot(name)
    if benchmark.id != "pauper-ladder-v3" or bot is None:
        raise ValueError("practice opponent unavailable on this board")
    expected = ("builtin", "spellbench") if name in BUILTIN_VERSIONS else ("subprocess", "jackmaiorino")
    if (bot.entry["type"], bot.entry.get("owner")) != expected:
        raise ValueError("unexpected practice opponent type or owner")

    # Keep the opponent's complete launch command, including model identity checks.
    # No registry checkpoint, rating schedule or alternate export form is needed.
    pool = tuple(deck for deck in benchmark.deck_pool if deck.catalog_id not in LEFT_OUT)
    practice = replace(benchmark, bots=(bot,), deck_pool=pool, opponent_panel=(), pairs_per_deck=1,
                       pairing="rotating_pool", validity=None, workers=1)
    document = practice.tournament_config("unrated-practice")
    document["rating_anchor"] = name
    document["bots"][0].pop("checkpoint", None)
    document["bots"][0].pop("evaluation_inputs", None)
    document["bots"].insert(0, {"name": "author", "version": "guest", "type": "subprocess",
                                "command": ["<remote-author>"]})
    config = TournamentConfig.from_json(document)
    if local is None:
        return config

    paths = wire.strict_json_loads(local.read_bytes())
    if any(type(value) is not str for value in paths.values()):
        raise ValueError("local paths must be strings")

    parts = config.engine_command + config.bots[1].command
    names = {name for part in parts for name in definition.PLACEHOLDER_PATTERN.findall(part)}
    values = definition.placeholder_values(names, paths, {})
    return executed_config(config, lambda part: definition.substitute(part, values))


def server_config(config: TournamentConfig) -> TournamentConfig:
    """Check only the processes the host can start, excluding the remote seat."""
    _, opponent = config.bots
    first = BotSpec("first", BUILTIN_VERSIONS["first"], "builtin")
    checked = replace(config, bots=(first, opponent))
    if isolation_refusals(checked):
        raise ValueError("unapproved practice opponent")
    return checked


def prepare(config: TournamentConfig, label: str) -> Board:
    """Resolve the full deck pool once, without ever launching an author command."""
    return Board(label, config, preflight(server_config(config), RunSecret.generate()))


def prepare_boards(configs: Mapping[str, TournamentConfig]) -> dict[str, Board]:
    """Check every trusted reference bot but preflight the common engine and deck pool only once."""
    if not configs:
        raise ValueError("select at least one practice opponent")
    checked = [server_config(config) for config in configs.values()]
    first = checked[0]
    if any(replace(c, bots=first.bots, rating_anchor=first.rating_anchor) != first for c in checked[1:]):
        raise ValueError("practice opponents require identical game settings")
    roster = (first.bots[0], *(c.bots[1] for c in checked))
    setup = preflight(replace(first, bots=roster), RunSecret.generate())
    return {name: Board(OPPONENTS[name][1], config, setup) for name, config in configs.items()}

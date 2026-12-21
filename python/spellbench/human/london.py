"""Show the whole redraw before asking a human which cards to bottom.

The London bridge needs the bottom group first, even for a hand that
will be shuffled away. Only translate the exact opening menus we know.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


def _hand(decision: Mapping[str, Any], seat: str, count: int) -> list | None:
    board = decision.get("observation") or {}
    if (board.get("turn") != 0 or board.get("phase_step") != "pregame"
            or board.get("viewer") != seat or decision.get("acting_seat") != seat):
        return None
    for player in board.get("players") or []:
        if player.get("seat") == seat and player.get("mulligans_taken") == count:
            return player.get("hand")
    return None


def _bottom(decision: Mapping[str, Any], seat: str, count: int, position: int) -> bool:
    group = decision.get("group") or {}
    hand = _hand(decision, seat, count)
    if (not hand or len(hand) != 7 - position or group.get("substep_index") != position
            or group.get("substep_count") != count):
        return False
    remaining = {card.get("object_id") for card in hand}
    if None in remaining or len(remaining) != len(hand):
        return False
    for candidate in decision.get("candidates") or []:
        action = candidate.get("semantic") or {}
        card = ((action.get("item") or {}).get("object") or {}).get("object_id")
        if (action.get("kind") != "order_pick" or action.get("purpose") != "mulligan_bottom"
                or action.get("position") != position or action.get("count") != count or card not in remaining):
            return False
        remaining.remove(card)
    return not remaining


def redraw(decision: Mapping[str, Any], seat: str) -> dict | None:
    """A display-only choice. At seven mulligans the engine skips the announcement entirely."""
    group = decision.get("group") or {}
    count = group.get("substep_count")
    if (type(count) is not int or not 0 < count < 7 or type(group.get("group_id")) is not int
            or not _bottom(decision, seat, count, 0)):
        return None
    return {"context": {"kind": "choice"}, "observation": decision["observation"],
            "candidates": [{"candidate_id": int(keep), "semantic": {"kind": "mulligan", "hand_size": 7,
                            "mulligans_taken": count, "keep": keep}} for keep in (False, True)]}


@dataclass
class OpeningChoice:
    """A human's answer applies only to this group and the very next announcement for this seat."""

    seat: str
    group_id: int
    count: int
    keep: bool
    position: int = 1

    def next_bottom(self, decision: Mapping[str, Any]) -> bool:
        if (self.position >= self.count or (decision.get("group") or {}).get("group_id") != self.group_id
                or not _bottom(decision, self.seat, self.count, self.position)):
            return False
        self.position += 1
        return True

    def announcement(self, decision: Mapping[str, Any]) -> int | None:
        group = decision.get("group") or {}
        hand = _hand(decision, self.seat, self.count)
        candidates = decision.get("candidates") or []
        if (self.position != self.count or group.get("group_id") != self.group_id + 1
                or group.get("substep_index") != 0 or group.get("substep_count") != 1
                or hand is None or len(hand) != 7 - self.count or len(candidates) != 2):
            return None
        by_choice = {}
        for candidate in candidates:
            action = candidate.get("semantic") or {}
            if (action.get("kind") != "mulligan" or action.get("mulligans_taken") != self.count
                    or action.get("hand_size") != len(hand) or type(action.get("keep")) is not bool):
                return None
            by_choice[action["keep"]] = candidate["candidate_id"]
        return by_choice[self.keep] if len(by_choice) == 2 else None

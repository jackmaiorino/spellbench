"""One loopback table for the portable player.

This is a small subset of the Manabrew relay protocol (see NOTICE.md). Only the
Spellbench host and its bot are services. A single browser can sit across from
the bot. There is no user directory, public matchmaking or spectator connection.
The existing Bridge still owns gameplay, visibility, prompts and disconnections.
"""

from __future__ import annotations

import json
import secrets
import threading
from typing import Any, Callable

from . import decks, view
from .host import HOST_NAME, PROTOCOL_VERSION, pool_deck


class LocalRoom:
    def __init__(self, bot: str, *, opponent_deck: str = "mirror", practice: bool = False,
                 choices: tuple[str, ...] = decks.ALL_DECKS, pending_save: Callable[[], bool] | None = None,
                 human_deck: str | None = None, max_games: int = 16,
                 match_snapshot: Callable[[], dict | None] | None = None) -> None:
        if match_snapshot is not None and human_deck not in choices:
            raise ValueError("Choose your deck in the launcher before starting a match.")
        self.bot = bot
        self.choices = choices
        self.opponent_deck = opponent_deck
        self.human_deck = human_deck
        self.finished_id: str | None = None
        self.round = 1
        self.human_first = True
        self.match_snapshot = match_snapshot
        self.max_games = 3 if match_snapshot is not None else max_games
        self._match_bot_deck = None
        self.practice = practice
        self.pending_save = pending_save
        self._ended = False
        self.closing = False
        self._submitted = None
        self.advice = None
        self.host_key = secrets.token_urlsafe(24)
        self.player_key = secrets.token_urlsafe(24)
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.connections: dict[str, Any] = {}
        self.seats: dict[str, dict[str, Any]] = {}
        self.player: str | None = None
        self.browser_name: str | None = None
        self.room: dict[str, Any] = {}
        self.game: dict[str, Any] | None = None
        self.replay: dict[str, dict[str, Any]] = {}

    def _send(self, name: str | None, kind: str, **fields) -> None:
        from websockets.exceptions import ConnectionClosed

        if name is not None and (ws := self.connections.get(name)) is not None:
            try:
                ws.send(json.dumps({"type": kind, **fields}, separators=(",", ":")))
            except ConnectionClosed:
                # The recipient's reader owns its cleanup. A browser closing mid-frame
                # must not tear down the separate host connection that sent the frame.
                pass

    def _info(self, recipient: str | None = None) -> dict[str, Any]:
        players = list(self.seats.values())
        if recipient == self.player and self.browser_name and self.browser_name != self.player:
            players = [{**p, "username": self.browser_name} if p["username"] == self.player else p for p in players]
        return {**self.room, "players": players, "status": "InGame" if self.game else "Lobby"}

    def _update(self) -> None:
        for name in (HOST_NAME, *self.seats):
            self._send(name, "RoomUpdate", room=self._info(name))

    def _auth(self, ws, request: dict[str, Any]) -> str | None:
        name = request.get("username")
        service = request.get("service") is True
        allowed = (request.get("type") == "Authenticate" and isinstance(name, str) and 0 < len(name) <= 128
                   and name not in self.connections and service == (name in (HOST_NAME, self.bot)))
        if service:
            allowed = allowed and request.get("password") == self.host_key
        else:
            allowed = allowed and request.get("password") == self.player_key
            # The stock client generates a new guest name on reload. Only an
            # authenticated browser returning to the vacant local seat can
            # reclaim its original name and the game's existing player order.
            if (allowed and self.human_deck and self.game and self.player and self.player not in self.connections
                    and self.seats.get(self.player, {}).get("connected") is False):
                name = self.player
            allowed = allowed and self.player in (None, name)
        if not allowed:
            ws.send(json.dumps({"type": "AuthResult", "success": False,
                                "error": "Close the other Play tab and retry this connection."}))
            return None
        self.connections[name] = ws
        if not service:
            self.player = name
            self.browser_name = request["username"]
        back = name in self.seats
        if back:
            self.seats[name]["connected"] = True
        self._send(name, "AuthResult", success=True, username=request["username"], player_id=request["username"],
                   reconnected=back, error=None, features=[])
        if not service and self.human_deck and self.room and not self.finished_id:
            # The launcher has already collected the human's deck. Open this
            # private table directly, including on a fresh tab after a reload.
            if not back:
                self.seats[name] = {"username": name, "is_bot": False, "connected": True, "ready": True,
                                    "selected_deck_name": self.human_deck}
            self._send(name, "RoomCreated", room=self._info(name), room_id=self.room["room_id"],
                       room_name=self.room["room_name"])
            if not back:
                self._update()
                self._deal_if_ready()
        if back:
            self._update()
            if self.game:
                # Manabrew matches the local seat using the name it sent, not
                # the one in AuthResult. Keep the host's game identity stable.
                game = self.game
                if name == self.player and name != self.browser_name:
                    human, bot = game["player_decks"]
                    game = {**game, "player_order": [self.browser_name, self.bot],
                            "player_decks": [{**human, "username": self.browser_name}, bot]}
                self._send(name, "GameStarted", **game)
                self._send(HOST_NAME, "PlayerConnected", username=name, room_id=self.room["room_id"])
        return name

    def _leave(self, name: str, *, disconnected: bool) -> None:
        if self.game and name in self.seats:
            self._send(HOST_NAME, "PlayerDisconnected" if disconnected else "PlayerLeft",
                       username=name, room_id=self.room["room_id"])
            if disconnected:
                self.seats[name]["connected"] = False
                return
        self.seats.pop(name, None)
        if disconnected:
            self.player = None
        else:
            self._send(name, "PlayerLeft", username=name, room_id=self.room.get("room_id"))
        self._update()

    def saving(self) -> bool:
        """Called under the room lock. EndGame can precede the ledger's final write."""
        if self._ended and self.pending_save is not None and self.pending_save():
            return True
        self._ended = False
        return False

    def _deal_if_ready(self) -> None:
        # Wait for the host to replace the placeholder, especially for a
        # random opponent. Use its actual draw throughout the table and game.
        bot = self.seats.get(self.bot, {})
        if (self.human_deck and not self.game and not self.finished_id and self.player
                and self.seats.get(self.player, {}).get("ready") and bot.get("ready")
                and decks.catalog_id(bot.get("selected_deck_name")) in self.choices):
            self._start(self.player)

    def can_rematch(self, match: dict | None) -> bool:
        """Called under the room lock after saving. Only advance a settled round."""
        if not self.finished_id or self.closing or self.game or self.round >= self.max_games:
            return False
        return self.match_snapshot is None or (
            match is not None and match["game"] == self.round and not match["over"] and match["active"] is None
            and match.get("chooser") in ("human", "bot")
        )

    def rematch(self, game_id: str, human_deck: str, *, play_first: bool | None = None) -> None:
        with self.lock:
            if human_deck not in self.choices:
                raise ValueError("Pick a supported deck for the next game.")
            if (not self.human_deck or not game_id or self.finished_id != game_id
                    or self.game or self.closing or self.saving()):
                raise ValueError("Wait for this game to finish saving before playing again.")
            if self.match_snapshot and self.human_deck != human_deck:
                raise ValueError("Keep the same deck throughout a best-of-three match.")
            match = self.match_snapshot() if self.match_snapshot else None
            if not self.can_rematch(match):
                raise ValueError("This table is complete or unavailable. Choose Change setup to play more games.")
            if match and match["chooser"] == "human":
                if type(play_first) is not bool:
                    raise ValueError("Choose whether to play first or draw first.")
                self.human_first = play_first
            else:
                if play_first is not None:
                    raise ValueError("You cannot choose the starting player for this game.")
                # Basilisk always takes the play when it chooses. Single games still alternate.
                self.human_first = False if match else not self.human_first
            self.human_deck = human_deck
            self.finished_id = None
            self.round += 1

    def _start(self, name: str) -> None:
        if self.closing or self.saving():
            self._send(name, "Error", code="players_not_ready", message="Wait for the previous game to save.")
            return
        if not all(self.seats.get(p, {}).get("ready") for p in (name, self.bot)):
            self._send(name, "Error", code="players_not_ready", message="Pick a starter deck and wait for Basilisk.")
            return
        # Manabrew requires a deck for every seat. These are the public, unshuffled
        # starter lists. The last lobby update from the bot may still be in flight.
        human = self.seats[name]["selected_deck_name"]
        bot = self.opponent_deck
        if bot == "mirror":
            bot = human
        elif bot == "random":
            bot = self.seats[self.bot]["selected_deck_name"]
        if decks.catalog_id(bot) is None:
            self._send(name, "Error", code="players_not_ready", message="Basilisk is picking a deck. Try again.")
            return
        if self.match_snapshot:
            if (self.finished_id or human != self.human_deck
                    or self._match_bot_deck not in (None, decks.catalog_id(bot))):
                self._send(name, "Error", code="invalid_deck", message="Keep both match decks fixed.")
                return
            self._match_bot_deck = decks.catalog_id(bot)
        deck_info = [{"username": who, "deck_name": label, "deck": decks.lobby_deck(decks.catalog_id(label))}
                     for who, label in ((name, human), (self.bot, bot))]
        self.game = {"room_id": self.room["room_id"], "game_id": secrets.token_hex(12),
                     "player_order": [name, self.bot], "player_decks": deck_info, "starting_life": 20}
        self._update()
        self._send(name, "GameStarted", **self.game)
        # The stock client's player order is a stable identity mapping. Only the local host
        # needs to know which engine seat the human will occupy in this match game.
        order = {"human_first": self.human_first} if self.match_snapshot else {}
        self._send(HOST_NAME, "GameStarted", **self.game, **order)

    def concede(self, game_id: str) -> None:
        """Forward the player's directive. Never apply a stale click to a rematch."""
        with self.lock:
            if (self.game is None or self.game["game_id"] != game_id or "state" not in self.replay
                    or self.player not in self.seats or HOST_NAME not in self.connections):
                raise ValueError("This game is not ready or has already ended.")
            self._send(HOST_NAME, "StateUpdate", from_player=self.player,
                       state={"kind": "directive", "fromPlayer": "player-0", "directive": {"type": "concede"}})

    def _hand_labels(self, prompt: dict[str, Any]) -> None:
        """The client's hand buttons append the card name. Don't repeat it for simple plays."""
        choice = prompt.get("input", {})
        if choice.get("type") != "chooseAction":
            return
        state = self.replay.get("state", {})
        zones = state.get("state", {}).get("gameView", {}).get("zones", [])
        hand = {c["id"]: c["identity"]["name"] for zone in zones
                if zone["zone"] == "hand" and zone["ownerId"] == state.get("forPlayer")
                for c in zone["cards"] if c.get("visibility") == "visible"}
        for action in choice["actions"]:
            name = hand.get(action.get("cardId"))
            label = view.printed_action(action.get("label") or "")
            if name and action.get("type") == "cast" and label in (f"Play {name}", f"Cast {name}"):
                action["label"] = label.split(" ", 1)[0]

    def _game_message(self, name: str, msg: dict[str, Any]) -> None:
        kind = msg["type"]
        if name == HOST_NAME and kind == "EndGame" and msg.get("game_id") == self.game["game_id"]:
            self.finished_id = self.game["game_id"]
            self.game = None
            self._ended = True
            self._submitted = None
            self.advice = None
            self.replay.clear()
            if self.player not in self.connections:
                self.player = None
            self.seats.clear()
            self._update()  # The Bridge seats the bot again.
        elif name == self.player and kind == "RequestResync":
            for state in self.replay.values():
                self._send(name, "StateUpdate", from_player=HOST_NAME, state=state)
        elif kind == "BroadcastState" and isinstance(state := msg.get("state"), dict):
            if name == HOST_NAME and msg.get("target_player") == self.player:
                if state.get("kind") == "log" and "advisor" in state.get("entry", {}):
                    if self.practice:
                        self.advice = state["entry"]["advisor"]
                    return
                if state.get("kind") in ("state", "prompt"):
                    self.replay[state["kind"]] = state
                if state.get("kind") == "prompt":
                    if self.human_deck:
                        self._hand_labels(state["prompt"])
                    self._submitted = None
                elif (state.get("kind") == "error" and self._submitted
                      and state.get("error", {}).get("promptId") == self._submitted["prompt"]["promptId"]):
                    # Restore a correctable selection on reload, never one that already closed.
                    if state["error"].get("code") != "stalePrompt":
                        self.replay["prompt"] = self._submitted
                    self._submitted = None
                self._send(self.player, "StateUpdate", from_player=HOST_NAME, state=state)
            elif name == self.player and name in self.seats and state.get("kind") in ("response", "directive"):
                prompt = self.replay.get("prompt", {}).get("prompt", {})
                if (state.get("kind") == "response" and self._submitted
                        and state.get("promptId") == self._submitted["prompt"]["promptId"]):
                    return  # double-click while waiting for the host
                if state.get("kind") == "response" and state.get("promptId") == prompt.get("promptId"):
                    self._submitted = self.replay.pop("prompt", None)
                    self.advice = None
                self._send(HOST_NAME, "StateUpdate", from_player=name, state=state)

    def _message(self, name: str, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "Ping":
            self._send(name, "Pong")
        elif kind == "BasiliskAutopass":
            if self.match_snapshot and name == self.player and name in self.seats:
                self._send(HOST_NAME, kind, username=name, enabled=msg.get("enabled") is True)
        elif kind == "ListRooms":
            self._send(name, "RoomList", rooms=[self._info(name)] if self.room and self.bot in self.seats else [])
        elif kind == "ListPlayers":
            self._send(name, "PlayerList", players=[])
        elif kind == "LeaveRoom" and name == self.player and name in self.seats:
            self._leave(name, disconnected=False)
        elif self.game:
            self._game_message(name, msg)
        elif self.human_deck and name == self.player:
            # Only the launcher's explicit start/rematch can open a new deal.
            return
        elif name == HOST_NAME and kind == "CreateRoom" and not self.room:
            self.room = {"room_id": secrets.token_hex(12), "room_name": msg["room_name"], "host": HOST_NAME,
                         "protocol_version": PROTOCOL_VERSION, "format": "Pauper", "engine": "Manabrew",
                         "hosted": True, "official": False, "password_protected": False, "max_players": 2,
                         "reconnect_timeout_s": msg["reconnect_timeout_s"]}
            self._send(name, "RoomCreated", room=self._info(), room_id=self.room["room_id"],
                       room_name=msg["room_name"])
        elif kind == "JoinRoom" and self.room and msg.get("room_id") == self.room["room_id"] and name != HOST_NAME:
            self.seats[name] = {"username": name, "is_bot": name == self.bot, "connected": True, "ready": False}
            self._update()
        elif kind == "SetDeckSelection" and name in self.seats:
            label = msg.get("deck_name")
            pending = name == self.bot and label == pool_deck()[0]
            if not pending and (not isinstance(label, str) or decks.catalog_id(label) not in self.choices):
                self._send(name, "Error", code="invalid_deck", message="Choose a supported Pauper starter deck.")
                return
            self.seats[name].update(selected_deck_name=label, ready=False)
            self._update()
        elif kind == "SetReady" and name in self.seats:
            seat = self.seats[name]
            seat["ready"] = msg.get("ready") is True and bool(seat.get("selected_deck_name"))
            if name == self.bot and seat["ready"]:
                self.ready.set()
            self._update()
            self._deal_if_ready()
        elif kind == "StartGame" and name == self.player:
            self._start(name)

    def connect(self, ws) -> None:
        from websockets.exceptions import ConnectionClosed

        try:
            request = json.loads(ws.recv(timeout=10))
            if not isinstance(request, dict):
                return
            with self.lock:
                name = self._auth(ws, request)
            if name is None:
                return
            for frame in ws:
                msg = json.loads(frame)
                if isinstance(msg, dict) and isinstance(msg.get("type"), str):
                    with self.lock:
                        self._message(name, msg)
        except (ConnectionClosed, TimeoutError, ValueError):
            pass
        finally:
            with self.lock:
                for who, connection in list(self.connections.items()):
                    if connection is ws:
                        del self.connections[who]
                        if who == self.player:
                            self._leave(who, disconnected=True)
                        break

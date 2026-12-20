"""Run the portable Basilisk player. Build the folder with tools/basilisk/package.py."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from .history import History
from .manabrew import client_download, decks, serve_client
from .manabrew.local_room import LocalRoom
from .match_clock import match_minutes, snapshot

ROOT = Path(__file__).resolve().parents[3]
LOOPBACK = "127.0.0.1"


class _ClientServer(ThreadingHTTPServer):
    # The stock game preloads many local font and asset files at once. On
    # Windows a smaller accept queue can drop those requests on a cold start.
    request_queue_size = 128


MODELS = {
    "1": ("oh2-r2s1-b512", "OH2R2S1B512", "f62f7654be9936d062098c1d509400c6c63a39a0af0494a65f294651228917be"),
    "2": ("chains-a-c4-u1048576", "CHAINS_A_C4_U1048576", "0137f2fcf60c83b9f0134e59930def7084376f2ad3305021a50a3807567c1894"),
    "3": ("basilisk-3", "MTG_KERNEL_LONDON_BASILISK_3",
          "df8328677cfa1a067facb4656fb55b752a2e411cc56b1a3746c660f2ef6abb85"),
    "4": ("basilisk-4", "MTG_KERNEL_LONDON_BASILISK_4",
          "a7dd5e070f710bb2d217b96b1ce6d1c83526b42ed8742f00473bfcb61cdd7f1c"),
}
LONDON = ("3", "4")
# Both lists can ask for Nyxborn Hydra's X, unrepresentable in the London policy.
EXCLUDED = ("Elves", "Wildfire")

# The upstream image hardcodes a mirror which refuses loopback origins. Only
# retarget its public art URLs, in the local deployment config. The browser
# obtains the card back directly from Scryfall. Symbols use our existing cache.
_ASSETS = r"""
(() => {
  const base = "https://pub-ffa167cacd604dd790f6c11b0f4423ca.r2.dev/__assets/";
  const fetchAsset = window.fetch.bind(window);
  window.fetch = (url, options) => {
    if (typeof url === "string" && url.startsWith(base)) {
      const path = url.slice(base.length);
      if (/^card-symbols\/[A-Za-z0-9]{1,16}\.svg$/.test(path)) {
        return fetchAsset("/scryfall-symbols/" + path.split("/")[1], options);
      }
      if (/^backs\/[a-zA-Z0-9/-]+\.jpg$/.test(path)) {
        return fetchAsset("https://backs.scryfall.io/" + path.slice(6), options);
      }
      if (/^sets\/[a-zA-Z0-9_-]+\.svg$/.test(path)) {
        return fetchAsset("https://svgs.scryfall.io/" + path, options);
      }
    }
    return fetchAsset(url, options);
  };
})();
"""


# The stock client sends the same pass for a click and for a countdown.
# Report only its priority mode over the local table connection. The browser
# doesn't fire a storage event in the document that wrote the preference.
_AUTOPASS = """
(() => {
  const key = "manabrew.promptPreferences";
  let table, last;
  function report() {
    if (!table || table.readyState !== WebSocket.OPEN) return;
    let enabled = false;
    try {
      const value = localStorage.getItem(key);
      const prefs = value === null ? {} : JSON.parse(value)?.state;
      // The stock client merges older settings over a default of fullControl: false.
      enabled = prefs != null && typeof prefs === "object" && !Array.isArray(prefs)
        && (prefs.fullControl === undefined || prefs.fullControl === false);
    } catch { /* Unavailable or malformed preferences keep the clock running. */ }
    if (enabled !== last) {
      table.send(JSON.stringify({type: "BasiliskAutopass", enabled}));
      last = enabled;
    }
  }
  window.WebSocket = class extends WebSocket {
    constructor(...args) {
      super(...args);
      if (new URL(this.url).origin === __RELAY__) {
        this.addEventListener("message", () => {
          table = this;
          last = undefined;
          report();
        }, {once: true});
      }
    }
  };
  const write = Storage.prototype.setItem;
  Storage.prototype.setItem = function(name, value) {
    write.apply(this, arguments);
    if (name === key) report();
  };
})();
"""


# Follow the stock client's own visible hand order, including manual reordering.
# In Practice, also wait for its Play/Cast buttons before showing a hand hint.
# No game actions or suggestions are sent to the client.
_BOARD = """
(() => {
  const launcher = __LAUNCHER__;
  if (parent === window) return;
  // Stock Manabrew 3.80 already preloads printed faces. Show them directly in
  // card choices instead of waiting for a generated frame for every option.
  // Keep an existing board's preferences, including its rendering style.
  try {
    const key = "manabrew-preferences";
    if (localStorage.getItem(key) === null) {
      localStorage.setItem(key, JSON.stringify({version: 6, state: {promptCardStyle: "printed"}}));
    }
  } catch { /* The board also works with browser storage disabled. */ }
  const findHand = () => document.querySelector('nav[aria-label="Game board controls"] details > summary');
  let list;
  const report = () => {
    // There is one labelled button per card, even if no image loaded.
    // Its accessible name is "<name>, in your hand, ...". Ignore action buttons.
    const cards = Array.from(list.querySelectorAll("button[aria-label]"), button => {
      const label = button.getAttribute("aria-label");
      const end = label.indexOf(", in your hand");
      return end > 0 ? label.slice(0, end) : "";
    });
    parent.postMessage({type: "hand-names", cards: cards.every(Boolean) ? cards : []}, launcher);
    if (__PRACTICE__) {
      const labels = Array.from(list.querySelectorAll("button"), b => b.textContent.trim());
      parent.postMessage({type: "hand-actions", labels: labels.filter(s => /^(Play|Cast) /.test(s))}, launcher);
    }
  };
  const changes = new MutationObserver(report);
  new MutationObserver(() => {
    if (list?.isConnected) return;
    if (list) {
      changes.disconnect();
      list = null;
      parent.postMessage("board-closed", launcher);
    }
    const hand = findHand();
    if (!hand?.textContent.startsWith("Your hand")) return;
    list = hand.parentElement;
    changes.observe(list, {childList: true, subtree: true, characterData: true, attributeFilter: ["aria-label"]});
    parent.postMessage("board-ready", launcher);
    report();
  }).observe(document, {childList: true, subtree: true});
  window.addEventListener("message", event => {
    if (event.origin !== launcher || event.source !== parent || event.data !== "show-hand") return;
    const hand = findHand();
    if (hand && hand.textContent.startsWith("Your hand")) {
      hand.parentElement.open = true;
      hand.focus({preventScroll: true});
      requestAnimationFrame(() => hand.scrollIntoView({block: "nearest"}));
    } else {
      parent.postMessage("hand-unavailable", launcher);
    }
  });
})();
"""


@dataclass(frozen=True)
class Options:
    model: str = "4"
    mode: str = "evaluation"
    policy: str = "fast"
    deck: str = "mirror"
    pace: float = 1.0
    human_deck: str = "Burn"
    best_of_three: bool = False

    @property
    def london(self) -> bool:
        return self.model in LONDON

    @property
    def choices(self) -> tuple[str, ...]:
        return tuple(d for d in decks.ALL_DECKS if not self.london or d not in EXCLUDED)

    def __post_init__(self) -> None:
        if (not isinstance(self.model, str) or self.model not in MODELS
                or self.mode not in ("evaluation", "practice")
                or self.policy not in ("sampled", "argmax", "fast", "deep", "branching")
                or self.policy == "fast" and not self.london
                or self.policy == "deep" and self.model != "4"
                or type(self.best_of_three) is not bool
                or self.policy == "branching" and not self.best_of_three
                or self.best_of_three and (self.model != "4" or self.policy not in ("fast", "deep", "branching"))
                or self.deck not in ("mirror", "random", *self.choices)
                or self.human_deck not in self.choices
                or type(self.pace) not in (int, float) or self.pace not in (0, 0.5, 1, 1.5)):
            raise ValueError("Choose a supported model, play style, deck and speed.")

    def profile(self, root: Path) -> dict:
        manifest = root / "bundle.json"
        bundle = json.loads(manifest.read_bytes())
        return {
            "mode": self.mode, "model": f"Basilisk {self.model}", "model_sha256": MODELS[self.model][2],
            "play_policy": "argmax" if self.policy == "argmax" else "sampled",
            "search_mode": self.policy if self.policy in ("fast", "deep", "branching") else "none",
            "settings": {"board_id": "pauper-london-human-v1" if self.london else "pauper-ladder-v3",
                         "engine_revision": bundle["london" if self.london else "kernel"],
                         "hand_knowledge": bundle["hand_knowledge"], "payment_policy": bundle["payment_policy"],
                         "bridge_sha256": bundle["files"]["bin/london_bridge.exe" if self.london
                                                          else "bin/agent_bridge_v1.exe"],
                         "bundle_version": bundle["version"], "bundle_sha256": digest(manifest),
                         "priority": "full" if self.london else "benchmark", "auto_graveyard_order": self.london,
                         "mulligan": "london" if self.london else "none", "bot_windows": self.london,
                         "bot_native": self.policy in ("fast", "deep", "branching"), "real_action_stops": True,
                         "client_autopass": self.london, "engine_autopay": True, "advisor": self.mode == "practice",
                         "planned_line": False, "opponent_deck_rule": self.deck,
                         "best_of_three": self.best_of_three,
                         "bank_minutes": match_minutes(self.policy) if self.best_of_three else 30,
                         "display_pace": self.pace},
        }


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root: Path) -> None:
    """Catch broken extracts and mixed versions before launching an engine."""
    for name, expected in json.loads((root / "bundle.json").read_bytes())["files"].items():
        path = root / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f"Missing or damaged file {name}. Extract the entire ZIP to a new folder.")


def configure(root: Path, folder: Path, model: str, *, argmax: bool = False) -> dict[str, str]:
    """Relocate the two references in the public model package, leaving the original files intact."""
    bot, prefix, checkpoint = MODELS[model]
    weights = root / "weights"
    binary = root / "bin"
    engine = root / "integrations/mtg_kernel"
    descriptor = json.loads((weights / "play-import-b.json").read_bytes())
    for key, filename in (("initialization", "initialization.json"), ("parameters", "parameters.f32le")):
        descriptor[key]["path"] = (weights / "init-generated-b" / filename).as_posix()
    imported = folder / "play-import-b.json"
    imported.write_text(json.dumps(descriptor, separators=(",", ":")), encoding="utf-8")
    config = json.loads((weights / f"{bot}.scorer.json").read_bytes())
    config["selection"] = "argmax-first-v1" if argmax else "sampled-wide-v1"
    config["source"]["play_import"] = {"path": imported.as_posix(), "sha256": digest(imported)}
    source = weights / f"{checkpoint}.json"
    if config["source"]["checkpoint"]["sha256"] != checkpoint or digest(source) != checkpoint:
        raise ValueError(f"Wrong checkpoint for Basilisk {model}. Extract the ZIP again.")
    config["source"]["checkpoint"]["path"] = source.as_posix()
    scorer = folder / "scorer.json"
    scorer.write_text(json.dumps(config), encoding="utf-8")
    suffix = ".exe" if os.name == "nt" else ""
    local = {
        "PYTHON": Path(sys.executable).as_posix(),
        "MTG_KERNEL_V2_BRIDGE": (binary / ("agent_bridge_v1" + suffix)).as_posix(),
        "MTG_KERNEL_SCORER": (binary / ("spellbench_scorer_v1" + suffix)).as_posix(),
        "MTG_KERNEL_PUBLIC_CATALOG": (binary / "catalog.json").as_posix(),
        "MTG_KERNEL_V2_ENGINE": (engine / "kernel_engine_v2.py").as_posix(),
        "MTG_KERNEL_V2_BOT": (engine / "kernel_flat_bot.py").as_posix(),
        f"{prefix}_SCORER_CONFIG": scorer.as_posix(),
        f"{prefix}_CHECKPOINT": source.as_posix(),
    }
    if model in LONDON:
        local.update({
            "MTG_KERNEL_LONDON_HUMAN_ENGINE": (engine / "london_human/kernel_engine_london_human_v1.py").as_posix(),
            "MTG_KERNEL_LONDON_HUMAN_BOT": (engine / "london_human/kernel_flat_bot_london_human_v1.py").as_posix(),
            "MTG_KERNEL_LONDON_HUMAN_BRIDGE": (binary / ("london_bridge" + suffix)).as_posix(),
        })
    return local


# Small, local deck covers. The stock picker always renders an image for the first
# card, even when the public catalog only has names, types and rules text.
_COVERS = {
    "Wildfire": ("913329", "ffbd79", "M35 60Q3 48 30 20Q27 34 40 31Q45 16 33 5Q76 40 35 60Z"),
    "Rally": ("79294d", "ffe0ab", "M18 60V7L53 16L43 25L53 37L18 28"),
    "Affinity": ("253c6e", "88e6ff", "M32 5L56 19V47L32 61L8 47V19ZM32 32L8 19M32 32L56 19M32 32V61"),
    "Elves": ("164e38", "c3ed8b", "M11 53Q2 14 55 8Q54 57 11 53ZM6 60L43 21M24 41L23 27M24 41L38 40"),
    "Spy": ("41305d", "e2bbff", "M3 32Q32 0 61 32Q32 64 3 32ZM42 32A10 10 0 1 1 22 32A10 10 0 1 1 42 32Z"),
    "Burn": ("932917", "ffcb6b", "M40 4L13 36H30L23 60L53 26H35Z"),
    "CawGates": ("235565", "ffe9ab", "M10 58V28A22 22 0 0 1 54 28V58M20 58V28A12 12 0 0 1 44 28V58"),
    "Faeries": ("273769", "b8c9ff", "M32 4Q34 30 59 32Q34 34 32 60Q30 34 5 32Q30 30 32 4ZM51 6V18M45 12H57"),
}


def starter(catalog: str) -> dict:
    deck = decks.preset(catalog)
    background, ink, mark = _COVERS[catalog]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 240">'
           f'<rect width="320" height="240" fill="#{background}"/>'
           f'<g fill="none" stroke="#{ink}"><circle cx="160" cy="91" r="65" opacity=".3"/>'
           f'<circle cx="160" cy="91" r="74" opacity=".2"/>'
           f'<path transform="translate(112 43) scale(1.5)" d="{mark}" stroke-width="3" '
           'stroke-linejoin="round" stroke-linecap="round"/></g></svg>')
    deck.update(label=catalog, desc="Pauper · 60-card starter deck")
    cover = next(card for card in deck["cards"] if card["name"] == deck["coverCardName"])
    cover["uris"]["art_crop"] = "data:image/svg+xml," + quote(svg)
    return deck


@contextlib.contextmanager
def table(dist: Path, symbols: Path, room: LocalRoom, *, parent: str | None = None):
    from websockets.sync.server import serve

    # Bind both ephemeral ports before constructing the browser's config. Only the local
    # client can open a browser socket. The two service connections have no Origin.
    with _ClientServer((LOOPBACK, 0), BaseHTTPRequestHandler) as http:
        origin = f"http://{LOOPBACK}:{http.server_port}"
        with serve(room.connect, LOOPBACK, 0, origins=[origin, None], compression=None, close_timeout=2) as relay:
            port = relay.socket.getsockname()[1]
            url = f"ws://{LOOPBACK}:{port}"
            config = {"relay": {"host": LOOPBACK, "port": port, "password": room.player_key},
                      "hubApiUrl": origin, "hostedAiEnabled": True}
            js = f"window.__MANABREW_RUNTIME__ = {json.dumps(config)};\n{_ASSETS}".encode()
            if room.match_snapshot:
                js += _AUTOPASS.replace("__RELAY__", json.dumps(url)).encode()
            if parent:
                js += (_BOARD.replace("__LAUNCHER__", json.dumps(parent))
                       .replace("__PRACTICE__", json.dumps(room.practice))).encode()
            cache = serve_client.SymbolCache(symbols)

            ancestors = parent or "'none'"

            class LocalClient(serve_client.make_handler(dist, js, cache, preset=starter, framed=bool(parent))):
                def do_GET(self) -> None:
                    if self.headers.get("Host") != f"{LOOPBACK}:{self.server.server_port}":
                        self.send_error(403)
                        return
                    path = urlsplit(self.path).path
                    if path == "/preset_decks/index.json":
                        presets = [decks.preset_id(d) for d in room.choices]
                        self._send(200, json.dumps(presets).encode(), "application/json")
                        return
                    # A local table has no community decks or online accounts.
                    if path == "/api/deckhub/entries":
                        self._send(200, b'{"entries":[],"total":0,"page":1,"pageSize":10}', "application/json")
                        return
                    if path == "/api/hub/capabilities":
                        self._send(200, b'{}', "application/json")
                        return
                    if path.startswith("/api/"):
                        self._send(404, b'{}', "application/json")
                        return
                    super().do_GET()

                def end_headers(self) -> None:
                    self.send_header("Content-Security-Policy",
                                     f"frame-ancestors {ancestors}; "
                                     f"connect-src 'self' {url} blob: data: https://*.scryfall.com "
                                     "https://*.scryfall.io https://cdn.jsdelivr.net https://raw.githubusercontent.com "
                                     "https://pub-ffa167cacd604dd790f6c11b0f4423ca.r2.dev")
                    super().end_headers()

            http.RequestHandlerClass = LocalClient
            threading.Thread(target=http.serve_forever, daemon=True).start()
            threading.Thread(target=relay.serve_forever, daemon=True).start()
            threading.Thread(target=cache.prewarm, daemon=True).start()
            try:
                yield origin + "/lobby", url
            finally:
                http.shutdown()


@contextlib.contextmanager
def session_process(cmd: list[str], **options):
    """Keep the engine, scorer and agents in a job owned by the launcher, never the user's browser."""
    if sys.platform == "win32":
        import ctypes as c
        from ctypes import wintypes as w

        class ExtendedLimits(c.Structure):
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Only LimitFlags is set.
            _fields_ = [("time_limits", c.c_int64 * 2), ("flags", w.DWORD), ("working_set", c.c_size_t * 2),
                        ("processes", w.DWORD), ("affinity", c.c_size_t), ("classes", w.DWORD * 2),
                        ("io_counters", c.c_uint64 * 6), ("memory_limits", c.c_size_t * 4)]

        win = c.WinDLL("kernel32", use_last_error=True)
        win.CreateJobObjectW.restype = w.HANDLE
        win.SetInformationJobObject.argtypes = (w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
        win.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
        win.CloseHandle.argtypes = (w.HANDLE,)
        job = win.CreateJobObjectW(None, None)
        if not job:
            raise c.WinError(c.get_last_error())
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        with subprocess.Popen(cmd, **options) as child:
            try:
                if sys.platform == "win32":
                    limits = ExtendedLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    if not (win.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
                            and win.AssignProcessToJobObject(job, int(child._handle))):
                        raise c.WinError(c.get_last_error())
                yield child
            finally:
                if child.poll() is None:
                    child.terminate()
    finally:
        if sys.platform == "win32":
            win.CloseHandle(job)


def command(root: Path, data: Path, folder: Path, room: LocalRoom, url: str, opts: Options,
            games: int) -> tuple[list[str], dict[str, str]]:
    profile = opts.profile(root)
    (folder / "player.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    values = configure(root, folder, opts.model, argmax=opts.policy == "argmax")
    local = folder / "local.json"
    local.write_text(json.dumps(values, indent=2), encoding="utf-8")
    # Resolve only the bundled programs, models and paths. Do not inherit debug output settings.
    env = {key: value for key, value in os.environ.items()
           if key not in values and not key.startswith(("BASILISK_", "MTG_", "MANABREW_"))}
    bot = MODELS[opts.model][0]
    board = root / "benchmarks" / profile["settings"]["board_id"]
    cmd = [sys.executable, "-B", "-u", "-X", "utf8", "-m", "spellbench.human", "--client", "manabrew",
           "--benchmark", str(board), "--opponent", bot, "--local", str(local), "--out", str(folder),
           "--no-record", "--player-history", str(data), "--port", "0", "--relay-url", url,
           "--room-name", room.bot, f"--relay-key={room.host_key}", "--opponent-deck", opts.deck,
           "--games", str(3 if opts.best_of_three else games), "--pace", str(opts.pace)]
    if opts.london:
        cmd.extend(["--full-priority", "--auto-graveyard-order", "--bot-windows", "--exclude-decks",
                    ",".join(EXCLUDED)])
    if opts.policy in ("fast", "deep", "branching"):
        cmd.extend(["--bot-native", "--basilisk-fast"])
    if opts.policy == "deep":
        cmd.append("--basilisk-deep")
    if opts.policy == "branching":
        cmd.append("--basilisk-branching")
    if opts.best_of_three:
        cmd.append("--best-of-three")
    if opts.mode == "practice":
        cmd.extend(["--advisor", bot, "--advisor-label", room.bot])
    return cmd, env


@contextlib.contextmanager
def session(data: Path, opts: Options, *, parent: str | None = None, games: int = 16, progress=lambda _: None):
    dist = client_download.install(data / "client", progress=progress)
    progress(f"Starting Basilisk {opts.model}…")
    folder = data / "sessions" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True)
    room = LocalRoom(f"Basilisk {opts.model}", opponent_deck=opts.deck, practice=opts.mode == "practice",
                     choices=opts.choices, pending_save=History(data).has_pending,
                     human_deck=opts.human_deck if parent else None, max_games=games,
                     match_snapshot=(lambda: snapshot(folder / "match.sqlite")) if opts.best_of_three else None)
    log = folder / "session.log"
    with table(dist, data / "symbols", room, parent=parent) as (page, url), log.open("wb") as stream:
        cmd, env = command(ROOT, data, folder, room, url, opts, games)
        with session_process(cmd, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT, env=env) as child:
            deadline = time.monotonic() + 60
            while not room.ready.wait(0.25):
                if child.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"Could not open the table. See {log}")
            yield page, room, child
            if child.poll() not in (None, 0):
                raise RuntimeError(f"The session stopped. See {log}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Play a local, unrated game in Manabrew.")
    parser.add_argument("model", choices=MODELS, nargs="?", help="open a table directly for a smoke test")
    parser.add_argument("--data", type=Path, default=ROOT.parent / "Play data")
    parser.add_argument("--opponent-deck", default="mirror")
    parser.add_argument("--policy", choices=["sampled", "fast", "deep", "argmax"], default="sampled")
    parser.add_argument("--mode", choices=["evaluation", "practice"], default="evaluation")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--games", type=int, default=16)
    parser.add_argument("--pace", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.games < 1:
        parser.error("choose at least one game")
    from .player import exclusive, serve_player

    try:
        data = args.data.resolve()
        data.mkdir(parents=True, exist_ok=True)
        print("Play against Basilisk\nChecking the game files...", flush=True)
        verify(ROOT)
        with exclusive(data):
            history = History(data)
            history.recover_interrupted()
            if args.model:
                opts = Options(args.model, args.mode, args.policy, args.opponent_deck, args.pace)
                with session(data, opts, games=args.games) as (page, _, child):
                    print(f"Open {page}", flush=True)
                    if not args.no_browser:
                        webbrowser.open(page)
                    while child.poll() is None:
                        time.sleep(0.25)
            else:
                serve_player(data, history, session, browser=not args.no_browser)
        return 0
    except KeyboardInterrupt:
        print("\nTable closed.")
        return 0
    except (HTTPException, OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"\nCannot start or continue play: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

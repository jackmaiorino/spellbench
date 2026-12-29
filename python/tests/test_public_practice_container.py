"""One-time release check on the dedicated draft PR. Close without merging.

The runner supplies only this test over stdin. No workspace, CI token or
receipt is mounted in Docker. An affirmative publish always uses loopback.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

IMAGE = "python@sha256:0601b079dbe4641570f9a6f8094aa12f927dca72f81bf7419fb32fd40184dbcb"
EXPECTED = "sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
BRANCH = "verify/practice-clean-container-20261229"


def test_public_practice_in_fresh_container():
    import pytest

    if sys.platform != "linux" or os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip("One-time live verification on the Linux runner of the draft PR")

    assert os.environ["GITHUB_EVENT_NAME"] == "pull_request"
    assert os.environ["GITHUB_REPOSITORY"] == "jackmaiorino/spellbench"
    assert os.environ["GITHUB_HEAD_REF"] == BRANCH
    pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())["pull_request"]
    assert pr["user"]["login"] == "jackmaiorino"
    assert pr["head"]["repo"]["full_name"] == "jackmaiorino/spellbench"
    assert pr["draft"] and pr["base"]["ref"] == "main"
    assert pr["head"]["ref"] == BRANCH and pr["base"]["sha"] == "51b826a4f9489cbc2b74911fc92da51ba7e74de2"

    name = "practice-verification-" + uuid.uuid4().hex
    subprocess.run(["docker", "pull", "--quiet", IMAGE], timeout=90, check=True)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE], text=True, timeout=10
    ).strip()
    assert image_id == EXPECTED
    args = [
        "docker", "run", "--rm", "--init", "--pull=never", "--name", name,
        "--user", "65534:65534", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--memory=384m", "--memory-swap=384m", "--cpus=1", "--pids-limit=64",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,mode=1777,size=32m", "--workdir", "/tmp",
        "-i", IMAGE, "/usr/bin/env", "-i", "HOME=/tmp", "PATH=/usr/local/bin:/usr/bin:/bin",
        "LANG=C.UTF-8", "PYTHONDONTWRITEBYTECODE=1", "python", "-I", "-B", "-",
    ]
    try:
        run = subprocess.run(args, input=Path(__file__).read_bytes(), capture_output=True, timeout=400)
    finally:
        remaining = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"name=^/{name}$"], timeout=10
        ).strip()
        if remaining:
            subprocess.run(["docker", "rm", "-f", name], timeout=10, check=True)
            pytest.fail("Docker did not automatically remove this test container")

    # Only predetermined milestones and elapsed times can leave the runner.
    lines = run.stdout.decode("ascii", "replace").splitlines()
    milestones = [s for s in lines if re.fullmatch(r"[A-Z_]{2,35} [0-9]{1,6}", s)]
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print("### Practice from a clean Python 3.11 container\n", file=summary)
        for line in milestones:
            check, ms = line.split()
            print(f"- {check.replace('_', ' ').lower()} ({int(ms) / 1000:.2f}s)", file=summary)
        print("- Removed the container and its temporary storage", file=summary)
    if run.returncode:
        errors = [s for s in lines if re.fullmatch(r"FAILED [A-Z_]{2,35} [A-Za-z]+ [0-9]+", s)]
        pytest.fail(f"Clean container exit {run.returncode}. Completed {milestones}. Failure {errors}")
    assert [s.split()[0] for s in milestones] == [
        "EMPTY_HOME", "PUBLIC_DOWNLOADS", "MENU_AND_OFFICIAL", "DEFAULT_PRIVATE",
        "CUSTOM_PRIVATE", "SESSION_LIMIT", "FIXTURE", "DISPOSABLE_PUBLISH",
    ]


if __name__ == "__main__":
    import signal
    import time
    import traceback

    signal.signal(signal.SIGALRM, lambda *_: os._exit(124))
    signal.alarm(380)
    step = "EMPTY_HOME"
    started = time.monotonic()

    def done(name):
        global started, step
        now = time.monotonic()
        print(step, int(1000 * (now - started)), flush=True)
        step, started = name, now

    try:
        import hashlib
        import http.client
        import shutil
        import ssl
        from contextlib import closing
        from html.parser import HTMLParser
        from urllib.parse import urlsplit

        origin = "https://35.211.86.61"
        repo = "https://github.com/jackmaiorino/spellbench"
        raw = "https://raw.githubusercontent.com/jackmaiorino/spellbench/main/"
        official = repo + "/issues/new?template=official-entry.yml"

        def need(value, message):
            if not value:
                raise RuntimeError(message)

        def get(url, status=200):
            target = urlsplit(url)
            public_hosts = {"jackmaiorino.github.io", "35.211.86.61", "raw.githubusercontent.com"}
            need(target.scheme == "https" and target.netloc in public_hosts, "Unexpected host")
            with closing(http.client.HTTPSConnection(target.netloc, timeout=20, context=ssl.create_default_context())) as conn:
                conn.request("GET", target.path, headers={"User-Agent": "Spellbench-external-verification"})
                with conn.getresponse() as response:
                    need(response.status == status, "Unexpected response code")
                    if url.startswith(origin + "/"):
                        need(response.getheader("Cache-Control") == "no-store", "Privacy headers")
                    body = response.read(262144)
                    need(0 < len(body) < 262144, "Unexpected response size")
                    return body

        def blob(body):
            return hashlib.sha1(b"blob " + str(len(body)).encode() + b"\0" + body).hexdigest()

        class Links(HTMLParser):
            def __init__(self, document):
                super().__init__()
                self.links = []
                self.choices = []
                self.options = 0
                self.feed(document.decode())
                self.close()

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag == "a":
                    self.links.append(values.get("href"))
                if tag == "option":
                    self.options += 1
                if tag == "input" and values.get("type") == "checkbox":
                    self.choices.append((values["name"], values["value"], "checked" in values))

        need(os.getuid() == 65534 and Path.cwd() == Path("/tmp") == Path.home(), "Unexpected workspace")
        need(not list(Path.cwd().iterdir()), "Expected an empty home directory")
        need(shutil.which("python") and sys.version_info >= (3, 11), "Python 3.11 or newer required")
        need(not os.getenv("SPELLBENCH_PRACTICE_SERVER"), "Default server required")
        done("PUBLIC_DOWNLOADS")

        join = get("https://jackmaiorino.github.io/spellbench/join.html")
        links = Links(join).links
        expected = (origin + "/", origin + "/community", official, repo + "/blob/main/docs/practice.md")
        need(all(url in links for url in expected), "Join links")
        need(b"2027-04-28T02:49:19Z" in join, "Practice availability date")
        picker = Links(get(origin + "/"))
        expected = ("/practice_client.py", "/community", official, repo + "/blob/main/examples/minimal_bot.py")
        need(all(url in picker.links for url in expected), "Practice links")
        need(blob(get(origin + "/planner.js")) == "76fd7361ac662f54fcfc2c6818417b5beff1484e", "Picker revision")
        guide = get(raw + "docs/practice.md")
        client_url = raw + "python/spellbench/practice_client.py"
        bot_url = raw + "examples/minimal_bot.py"
        need(client_url.encode() in guide and bot_url.encode() in guide, "Documentation")
        client = get(origin + "/practice_client.py")
        bot = get(bot_url)
        need(client == get(client_url), "Server and guide downloads differ")
        need(hashlib.sha256(client).hexdigest() == "8d3ce6c5b28ea18b28ce217611269a3404f00008567f2bcfe366150cb4940587",
             "Client revision")
        need(blob(bot) == "bc8753f96bb01d9d8ef31032ec1aca8bfe12f42b", "Example revision")
        Path("practice_client.py").write_bytes(client)
        Path("minimal_bot.py").write_bytes(bot)
        done("MENU_AND_OFFICIAL")

        def run(*args, stdin="", bad=False, env=None, timeout=160):
            if args[:1] == ("post",):
                need("--yes" not in args, "Use interactive preview")
                if stdin.strip().lower() == "yes":
                    need("--server" in args and args[args.index("--server") + 1] == local, "Loopback only")
                    need(re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", local), "Loopback only")
            proc = subprocess.run(
                ["python", "practice_client.py", *args],
                input=stdin, text=True, timeout=timeout, capture_output=True, env=env,
            )
            need((proc.returncode != 0) == bad, "Unexpected client status")
            return proc.stdout + proc.stderr

        catalog = json.loads(get(origin + "/api/v1/catalog"))
        listing = run("list")
        expected = [
            (key, value, value in {"heuristic", "Burn"})
            for key, values in (("opponent", catalog["opponents"]), ("deck", catalog["decks"]))
            for value in values
        ]
        need(picker.options == catalog["max_pairs"] == 7, "Pair limit")
        need(sorted(picker.choices) == sorted(expected), "Picker and API disagree")
        need(len(catalog["decks"]) == 7, "Deck count")
        need(set(catalog["opponents"]) == {"heuristic", "random", "basilisk-1", "basilisk-2", "basilisk-3"}, "Opponents")
        need(all(value in listing for _, value, _ in expected) and "7 pairs" in listing, "CLI list")
        need(official in run("official"), "Official link")
        need(b"every committed attempt" in get(raw + ".github/ISSUE_TEMPLATE/official-entry.yml"), "Official consent")
        done("DEFAULT_PRIVATE")

        def check_pair(deck, rival, *args):
            log = run(*args, "--", "python", "minimal_bot.py")
            need("Scheduled 2 games." in log and "Nothing posted" in log, "Expected a private pair")
            if "--out" in args:
                path = Path(args[args.index("--out") + 1])
            else:
                receipts = list((Path.home() / ".spellbench/practice").glob("*.json"))
                need(len(receipts) == 1, "Default receipt location")
                path = receipts[0]
            receipt = json.loads(path.read_bytes())
            report = receipt["report"]
            need(report["name"] == "minimal" and report["version"] == "1.0.0", "Bot identity")
            need(len(receipt["proof"]) == 64 and report["board"] == "pauper-ladder-v3", "Receipt")
            need(path.stat().st_mode & 0o777 == 0o600 and str(path) in log, "File permissions and path")
            rows = report["games"]
            seats = [(row["game"], row["deck"], row["opponent"], row["seat"]) for row in rows]
            need(seats == [(1, deck, rival, "p0"), (2, deck, rival, "p1")], "Matchup")
            results = [row["result"] for row in rows]
            need(all(s in {"won", "lost", "draw"} for s in results), "Incomplete game")
            need(all(not row["reason"] for row in rows), "Forfeit or host problem")
            offline = dict(os.environ, SPELLBENCH_PRACTICE_SERVER="http://127.0.0.1:1")
            shown = run("show", str(path), env=offline)
            need("Read locally" in shown and all(f"Game {n}" in shown for n in (1, 2)), "Offline view")
            tally = (f"{results.count('won')} won, {results.count('lost')} lost (including 0 forfeits), "
                     f"{results.count('draw')} drawn, 0 dropped")
            need(tally in log and tally in shown, "Summary disagrees with saved games")
            preview = run("post", str(path), stdin="no\n")
            need("Nothing posted" in preview and "Publish this report?" in preview, "Declined post")
            need(receipt["proof"] not in log + shown + preview, "Proof in client output")
            need(json.dumps(report, indent=2) in preview, "Whole-session preview")
            need(re.fullmatch("[0-9a-f]{32}", report["id"]), "Report ID")
            get(origin + "/community/" + report["id"], 404)
            need(report["id"].encode() not in get(origin + "/community"), "Private report listed")
            duplicate = run("--out", str(path), "--", "python", "minimal_bot.py", bad=True)
            need("already exists" in duplicate and json.loads(path.read_bytes()) == receipt, "Overwrite protection")

        check_pair("Burn", "heuristic")
        done("CUSTOM_PRIVATE")
        check_pair("Elves", "basilisk-1", "--out", "my result.json", "--opponent", "basilisk-1", "--deck", "Elves")
        done("SESSION_LIMIT")
        need("one to seven" in run("--repeat", "8", "--", "python", "minimal_bot.py", bad=True), "Pair limit")
        done("FIXTURE")

        # The live client test is complete. Only now load the pinned server and toy
        # engine into the container. The server listens on its own loopback interface.
        import secrets
        import tarfile
        import threading
        from pathlib import PurePosixPath

        base = Path.cwd() / "fixture"
        base.mkdir()
        pins = {
            "python/spellbench": "5a8cf914ce8dafe66bd447bcd1d278ee3f1e5863",
            "python/tests/arena_helpers.py": "d3d22742705dc398eea2bd1b9ff3318ec899094a",
            "python/tests/fake_v2_engine.py": "2ae8c39f57cf144ffd0167037798254833784566",
            "python/tests/fake_v2_world.py": "57c9207717ab147f9063ab7e44a17f21b2b8d81b",
        }
        revision = "51b826a4f9489cbc2b74911fc92da51ba7e74de2"
        total = 0
        with closing(http.client.HTTPSConnection("codeload.github.com", timeout=40)) as conn:
            conn.request("GET", "/jackmaiorino/spellbench/tar.gz/" + revision,
                         headers={"User-Agent": "Spellbench-disposable-check"})
            with conn.getresponse() as response:
                need(response.status == 200, "Fixture download")
                with tarfile.open(fileobj=response, mode="r|gz", bufsize=65536) as archive:
                    for entry in archive:
                        path = entry.name.partition("/")[2]
                        if not entry.isfile() or not (path.startswith("python/spellbench/") or path in pins):
                            continue
                        total += entry.size
                        need(entry.size >= 0 and total < 4 * 1024 * 1024, "Fixture size")
                        need(".." not in PurePosixPath(path).parts and not path.startswith("/"), "Fixture path")
                        output = base / path
                        output.parent.mkdir(exist_ok=True, parents=True)
                        with output.open("xb") as stream:
                            stream.write(archive.extractfile(entry).read())

        def tree(path):
            if path.is_file():
                return blob(path.read_bytes())
            items = sorted(path.iterdir(), key=lambda f: f.name + ("/" if f.is_dir() else ""))
            payload = b"".join(
                (b"40000 " if item.is_dir() else b"100644 ") + item.name.encode() + b"\0" + bytes.fromhex(tree(item))
                for item in items
            )
            return hashlib.sha1(b"tree " + str(len(payload)).encode() + b"\0" + payload).hexdigest()

        need(all(tree(base / path) == digest for path, digest in pins.items()), "Unexpected fixture files")
        done("DISPOSABLE_PUBLISH")
        src = str(base / "python")
        sys.path[:0] = [src, src + "/tests"]
        os.environ["PYTHONPATH"] = src
        from arena_helpers import builtin, make_config
        from spellbench.arena.config import TournamentConfig
        from spellbench.practice.board import prepare
        from spellbench.practice.reports import Reports
        from spellbench.practice.service import Application, local_server
        from spellbench.practice.session import Practice
        from spellbench.practice.worker import Worker

        config = make_config(
            base / "unused", [builtin("first"), builtin("heuristic")],
            deck_pool=("Burn", "Elves"), pairs=2, include_self_play=False,
        )
        board = prepare(TournamentConfig.from_json(config), "heuristic")
        db = Reports(base / "test.sqlite", secrets.token_bytes(32))
        practice = Practice({"heuristic": board}, db, Worker())
        app = Application(practice, db)
        try:
            with local_server(app, 0) as server:
                local = "http://127.0.0.1:" + str(server.server_port)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()

                def page(path, status=200):
                    with closing(http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                        conn.request("GET", path)
                        with conn.getresponse() as response:
                            need(response.status == status, "Community page status")
                            return response.read().decode()

                def post(confirm):
                    return run("post", "local-result.json", "--server", local, stdin=confirm + "\n", timeout=10)

                try:
                    log = run("--server", local, "--out", "local-result.json", "--deck", "Burn", "--deck", "Elves",
                              "--", "python", "minimal_bot.py", timeout=60)
                    receipt = json.loads(Path("local-result.json").read_bytes())
                    report = receipt["report"]
                    rows = report["games"]
                    seats = [(row["deck"], row["seat"]) for row in rows]
                    need(seats == [("Burn", "p0"), ("Burn", "p1"), ("Elves", "p0"), ("Elves", "p1")], "Pair order")
                    need(all(not row["reason"] and row["result"] in {"lost", "won", "draw"} for row in rows), "Game")
                    path = "/community/" + report["id"]
                    page(path, 404)
                    decline = post("")
                    need("Nothing posted" in decline and not db.recent(), "Blank response")
                    edited = dict(receipt, report=dict(report, games=rows[:2]))
                    Path("partial.json").write_text(json.dumps(edited))
                    invalid = run("post", "partial.json", "--server", local, bad=True, stdin="yes\n", timeout=10)
                    need("changed" in invalid and not db.recent(), "Partial result rejection")
                    yes, twice = post("yes"), post("yes")
                    need(local + path in yes and local + path in twice, "Stable result URL")
                    need(len(db.recent()) == 1 and db.find(report["id"]) == report, "Single complete post")
                    listing, details = page("/community"), page(path)
                    need(listing.count(path) == 1 and details.count("Bot seat") == 4, "Community HTML")
                    need(all(receipt["proof"] not in text for text in (log, decline, yes, twice, listing, details)),
                         "Private field exposed")
                finally:
                    server.shutdown()
                    thread.join(5)
        finally:
            practice.close()
        need(not (base / "unused").exists(), "Unexpected rated output")
        done("FINISHED")
    except Exception as exc:
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<stdin>" and f.name != "need"]
        line = frames[-1].lineno if frames else 0
        print("FAILED", step, type(exc).__name__, line, flush=True)
        sys.exit(1)

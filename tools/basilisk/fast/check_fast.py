"""Offline checks for the Fast overlay and the optional built London bridge."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import install

BASILISK_4 = "6895ab424606628c16783f0971ffdac890f6f45cb33c75ef9adca8b6b159a465"


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def check_source(root: Path):
    """Accept a clean source tree or extracted source archive. Never write into it."""
    expected = install.plan(root)
    check(len(expected) == len(install.PINS) + len(install.NEW), "unexpected patch size")
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp)
        for name in install.PINS:
            relative = Path("mtg-kernel/src") / name
            (copy / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / relative, copy / relative)
        plan = install.plan(copy)
        for path, text in expected.items():
            check(text == plan[copy / path.relative_to(root)], "unstable output")
        for target in plan:
            before = target.read_bytes() if target.exists() else None
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(b"unexpected content")
            try:
                install.plan(copy)
            except ValueError:
                pass
            else:
                raise AssertionError(f"accepted a modified or pre-existing target {target.name}")
            check(target.read_bytes() == b"unexpected content", "preflight modified a source file")
            if before is None:
                target.unlink()
            else:
                target.write_bytes(before)
    print("Fast source preflight and mismatch checks passed")


@contextmanager
def bridge_process(executable, config):
    env = os.environ.copy()
    env.pop("MTG_V4_SEARCH_FAILURE_STATE", None)
    env.pop("MTG_V4_SEARCH_BOUNDARY_FAILURE_STATE", None)
    env["BASILISK_FAST_V1"] = json.dumps(config)
    with subprocess.Popen(
        [executable, "--x-kernel-flat-v7", "--pauper-london-human-v1", "--private-v2-support"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
    ) as child:
        counter = 0

        def request(kind, **fields):
            nonlocal counter
            counter += 1
            message = dict(protocol="spellbench/v1", request_type=kind, request_id=str(counter), **fields)
            child.stdin.write(json.dumps(message).encode() + b"\n")
            child.stdin.flush()
            response = json.loads(child.stdout.readline(8 * 1024 * 1024))
            check(response["request_id"] == str(counter), "wrong request id")
            return response

        try:
            yield request
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
        check(child.returncode == 0, "bridge failed")


def check_bridge(executable, scorer, digest, bot, *, deep=False, branching=False, expired_at=None):
    config = dict(seat=bot, scorer_config=str(scorer.resolve()), model_state_sha256=digest, seed=997)
    if deep:
        config["deep"] = True
    if branching:
        config["branching"] = True
    other = "p1" if bot == "p0" else "p0"
    seats = ["p0", "p1"]
    game = "fast-check"
    reset = dict(
        game_id=game, format="pauper-bo1", game_seed=41,
        seats=[dict(seat=seat, deck=dict(catalog_id="Burn")) for seat in seats],
        max_decisions=4096, max_steps=4096, engine_window_seats=[other],
        priority_windows=["action-windows-v1" if seat == bot else "harness-v2" for seat in seats],
        auto_graveyard_order=True, trainer_choice_seats=[bot],
    )
    with bridge_process(executable, config) as request:
        check(request("hello")["response_type"] == "hello_ok", "handshake failed")
        for override in ({"trainer_choice_seats": []}, {"auto_graveyard_order": False}):
            check(request("reset", **(reset | override))["response_type"] == "error", "invalid reset allowed")
        view = request("reset", **reset)
        questions = 0
        rejected = False
        for _ in range(512):
            check(view["response_type"] == "decision", "no live search observed")
            step = view["step"]
            args = dict(game_id=game, expected_step=step)
            if view["acting_seat"] == bot:
                for override in ({"game_id": "different"}, {"expected_step": step + 1}, {"seat": bot}):
                    check(request("private_fast", **(args | override))["response_type"] == "error", "invalid pick allowed")
                budget = {}
                if branching:
                    for invalid in ({}, {"search_budget_ms": 1_490_001}):
                        check(request("private_fast", **args, **invalid)["response_type"] == "error",
                              "accepted an invalid Branching allowance")
                    budget["search_budget_ms"] = 8_000
                if step == expired_at:
                    budget["search_budget_ms"] = 0
                candidate = request("private_fast", **args, **budget)
                check(candidate["response_type"] == "private_fast", "pick failed")
                retry = request("private_fast", **args)
                check(candidate | {"request_id": retry["request_id"]} == retry, "retry drew again")
                check(candidate["seat"] == bot and candidate["step"] == step, "wrong seat or step")
                check(candidate["model_state_sha256"] == digest, "wrong policy digest")
                questions += 1
                stats = candidate["counters"]
                cap = 32000 if deep else 16000
                check(stats["questions"] == questions and (branching or stats["transitions"] <= cap),
                      "incorrect accounting")
                selected = view["candidates"][candidate["candidate_id"]]
                if step == expired_at:
                    check(stats["transitions"] == stats["worlds"] == stats["switches"] == 0,
                          "an expired search consumed work or changed the live move")
                    return step
                if rejected and stats["worlds"] > 0 and stats["transitions"] > 0:
                    mode = "Branching" if branching else "Deep" if deep else "Fast"
                    print(f"{mode} bridge {bot} passed", stats)
                    return step
            else:
                check(request("private_fast", **args)["response_type"] == "error", "queried the human seat")
                rejected = True
                selected = view["candidates"][0]
            view = request("step", **args, selection=dict(candidate_id=selected["candidate_id"],
                                                          semantic_echo=selected["semantic"]))
        raise AssertionError("no live search before the check bound")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="pinned, unmodified mtg-kernel tree")
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--scorer-config", type=Path)
    parser.add_argument("--model-state-sha256")
    options = parser.parse_args()
    native = options.bridge, options.scorer_config, options.model_state_sha256
    if (not options.source or any(native)) and not all(native):
        parser.error("supply --source or all three native arguments")
    if options.source:
        check_source(options.source)
    if options.bridge:
        for seat in ("p0", "p1"):
            check_bridge(*native, seat)
            first = check_bridge(*native, seat, deep=True)
            check_bridge(*native, seat, deep=True, expired_at=first)
            if options.model_state_sha256 == BASILISK_4:
                first = check_bridge(*native, seat, branching=True)
                check_bridge(*native, seat, branching=True, expired_at=first)

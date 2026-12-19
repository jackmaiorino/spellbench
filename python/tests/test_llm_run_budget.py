"""Real SQLite admission and usage accounting shared across worker processes."""

from __future__ import annotations

import sqlite3
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from spellbench.llm.prompt import Prompt
from spellbench.llm.provider import Completion, ProviderError
from spellbench.arena.config import BotSpec
from spellbench.llm.run_budget import BudgetedProvider, RunBudget, LIMIT_NAMES, check_hosted_budgets

PROMPT = Prompt(({"role": "user", "content": "choose"},), "a" * 64, 10)


def failed_run_recovery(parent, path, tmp_path, *, timeout_policy=None, no_cutoff=False):
    manifest = tmp_path / "abort-manifest.json"
    if not manifest.exists():
        manifest.write_text(json.dumps({"schema": "spellbench-tournament/v2",
            "protocol": {"name": "spellbench/v2"}, "run": {"status": "aborted", "rated": False}}), encoding="utf-8")
    receipt = path.with_suffix(".failure-receipt.json")
    summary = parent.summary()
    receipt.write_text(json.dumps({
        "schema": "spellbench-llm-failed-run-recovery/v1", "parent": str(parent.path.resolve()),
        "parent_sha256": hashlib.sha256(parent.path.read_bytes()).hexdigest(),
        "effective_deadline": summary["effective_deadline"], "purpose": "provider-diagnostics",
        "retained_run_manifest": str(manifest.resolve()),
        "retained_run_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    RunBudget.continue_failed_run(parent.path, path, model=parent.model,
        parent_sha256=hashlib.sha256(parent.path.read_bytes()).hexdigest(),
        expected_limits={name: summary["policy"][name] for name in LIMIT_NAMES},
        failure_receipt=receipt, failure_receipt_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest(),
        allow_timeout_forfeits=(summary["policy"].get("allow_timeout_forfeits", False)
                               if timeout_policy is None else timeout_policy), no_cutoff=no_cutoff)
    return RunBudget(path, model=parent.model), receipt, manifest


def test_authorized_recovery_removes_expired_cutoff_without_resetting_limits(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = budget(tmp_path, requests=2)
    parent.extend_deadline(parent.summary()["effective_deadline"] + 120)
    with pytest.raises(ProviderError):
        BudgetedProvider(Provider(ProviderError("subscription_sharing_usage_limit_exceeded")), parent).complete(PROMPT, timeout_s=30)
    before = parent.summary()
    database_bytes = parent.path.read_bytes()
    overlay = parent.path.with_name(parent.path.name + ".deadline-extension.json")
    overlay_bytes = overlay.read_bytes()
    monkeypatch.setattr(module.time, "time", lambda: before["effective_deadline"] + 1000)
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path, no_cutoff=True)
    child.check()
    after = child.summary()
    assert after["effective_deadline"] is None
    for name in ("requests", "accounted_tokens", "unknown_usage", "pending"):
        assert after[name] == before[name]
    for name in (*LIMIT_NAMES, "created_at", "deadline"):
        assert after["policy"][name] == before["policy"][name]
    assert parent.path.read_bytes() == database_bytes and overlay.read_bytes() == overlay_bytes
    provider = Provider(Completion("{}", parent.model, 11, 3, "recovered"))
    BudgetedProvider(provider, child).complete(PROMPT, timeout_s=30)
    assert 0 < provider.timeout_s <= 30
    assert child.summary()["requests"] == 2 and child.summary()["accounted_tokens"] == before["accounted_tokens"] + 14
    with pytest.raises(ProviderError, match="run_budget_requests_exhausted"):
        child.reserve(PROMPT, output_tokens=1024)


@pytest.mark.parametrize("limit", ["tokens", "inflight"])
def test_no_cutoff_recovery_keeps_token_and_concurrency_admission(tmp_path, limit):
    parent = budget(tmp_path, **({"tokens": 1050} if limit == "tokens" else {"max_inflight": 1}))
    with pytest.raises(ProviderError):
        BudgetedProvider(Provider(ProviderError("inference_failed")), parent).complete(PROMPT, timeout_s=30)
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path, no_cutoff=True)
    if limit == "inflight":
        child.reserve(PROMPT, output_tokens=1024)
    expected = "run_budget_tokens_exhausted" if limit == "tokens" else "run_budget_concurrency_exhausted"
    with pytest.raises(ProviderError, match=expected):
        child.reserve(PROMPT, output_tokens=1024)


@pytest.mark.parametrize("timeout_s", [float("inf"), float("nan"), 0, -1, True])
def test_no_cutoff_recovery_refuses_invalid_timeout_without_admitting_a_request(tmp_path, timeout_s):
    parent = budget(tmp_path)
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path, no_cutoff=True)
    with pytest.raises(ProviderError, match="timeout"):
        child.reserve(PROMPT, output_tokens=1024, timeout_s=timeout_s)
    assert child.summary()["requests"] == 0 and child.summary()["pending"] == 0


def test_failed_run_recovery_preserves_overlay_caps_abort_and_unknown_debit(tmp_path):
    parent = budget(tmp_path, allow_timeout_forfeits=True)
    parent.extend_deadline(parent.summary()["effective_deadline"] + 120)
    wrapped = BudgetedProvider(Provider(ProviderError("inference_failed")), parent)
    with pytest.raises(ProviderError):
        wrapped.complete(PROMPT, timeout_s=30)
    parent.fail("hosted_broker_failed")
    before = parent.summary()
    database_bytes = parent.path.read_bytes()
    overlay = parent.path.with_name(parent.path.name + ".deadline-extension.json")
    overlay_bytes = overlay.read_bytes()
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    after = child.summary()
    for name in ("requests", "failed", "unknown_usage", "uncertain_reserved_tokens", "accounted_tokens",
                 "reported_input_tokens", "reported_output_tokens", "effective_deadline"):
        assert after[name] == before[name]
    for name in (*LIMIT_NAMES, "created_at", "deadline", "allow_timeout_forfeits"):
        assert after["policy"][name] == before["policy"][name]
    assert after["policy"]["continuation"]["kind"] == "failed-run-recovery"
    assert parent.path.read_bytes() == database_bytes and overlay.read_bytes() == overlay_bytes
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        parent.check()
    provider = Provider(Completion("{}", parent.model, 11, 3, "diagnostic"))
    BudgetedProvider(provider, child).complete(PROMPT, timeout_s=30)
    assert child.summary()["requests"] == before["requests"] + 1
    assert child.summary()["accounted_tokens"] == before["accounted_tokens"] + 14


@pytest.mark.parametrize("target", ["receipt", "manifest", "overlay", "parent"])
def test_failed_run_recovery_refuses_changed_retained_evidence(tmp_path, target):
    parent = budget(tmp_path)
    parent.extend_deadline(parent.summary()["effective_deadline"] + 120)
    parent.fail("hosted_broker_failed")
    child, receipt, manifest = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    changed = {"receipt": receipt, "manifest": manifest, "parent": parent.path,
               "overlay": parent.path.with_name(parent.path.name + ".deadline-extension.json")}[target]
    with changed.open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ProviderError):
        child.reserve(PROMPT, output_tokens=1024)


def test_failed_run_recovery_does_not_retry_or_clear_a_new_failure(tmp_path):
    parent = budget(tmp_path)
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    provider = Provider(ProviderError("subscription_sharing_usage_limit_exceeded"))
    wrapped = BudgetedProvider(provider, child)
    with pytest.raises(ProviderError):
        wrapped.complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="provider_already_failed"):
        wrapped.complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        BudgetedProvider(provider, child).complete(PROMPT, timeout_s=30)
    assert provider.calls == 1 and child.summary()["unknown_usage"] == 1


@pytest.mark.parametrize("failure", ["healthy", "pending", "expired"])
def test_failed_run_recovery_refuses_unready_parent(tmp_path, failure, monkeypatch):
    parent = budget(tmp_path)
    if failure == "pending":
        parent.reserve(PROMPT, output_tokens=1024)
    if failure != "healthy":
        parent.fail("hosted_broker_failed")
    if failure == "expired":
        import spellbench.llm.run_budget as module
        expired = parent.summary()["effective_deadline"] + 1
        monkeypatch.setattr(module.time, "time", lambda: expired)
    codes = {"healthy": "run_budget_parent_not_failed", "pending": "run_budget_unresolved_request",
             "expired": "run_budget_deadline_exhausted"}
    with pytest.raises(ProviderError, match=codes[failure]):
        failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)


@pytest.mark.parametrize("status", ["complete", "invalid"])
def test_failed_run_recovery_requires_an_aborted_manifest(tmp_path, status):
    parent = budget(tmp_path)
    parent.fail("hosted_broker_failed")
    (tmp_path / "abort-manifest.json").write_text(json.dumps({"schema": "spellbench-tournament/v2",
        "protocol": {"name": "spellbench/v2"}, "run": {"status": status, "rated": False}}), encoding="utf-8")
    with pytest.raises(ProviderError, match="run_budget_recovery_changed"):
        failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)


@pytest.mark.parametrize("old_policy", [False, True])
def test_failed_run_recovery_cannot_change_timeout_policy(tmp_path, old_policy):
    parent = budget(tmp_path, allow_timeout_forfeits=old_policy)
    parent.fail("hosted_broker_failed")
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path, timeout_policy=not old_policy)


def test_rebound_successor_overlay_cannot_increase_inherited_cutoff(tmp_path):
    import spellbench.llm.run_budget as module
    parent = budget(tmp_path)
    parent.extend_deadline(parent.summary()["effective_deadline"] + 120)
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    path = child.path.with_name(child.path.name + ".deadline-extension.json")
    value = json.loads(path.read_bytes())
    value["effective_deadline"] += 1
    value["sha256"] = module._json_digest({key: item for key, item in value.items() if key != "sha256"})
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ProviderError, match="run_budget_recovery_changed"):
        child.reserve(PROMPT, output_tokens=1024)


def hosted_config(state, *, inline=True, extra=()):
    policy = state.summary()["policy"]
    path = ("--run-budget=" + str(state.path),) if inline else ("--run-budget", str(state.path))
    command = (sys.executable, "llm_hosted_bot.py", *path, "--model", state.model,
               "--max-run-requests", str(policy["max_requests"]),
               "--max-run-tokens", str(policy["max_reported_tokens"]),
               "--max-run-wall-seconds", str(policy["max_wall_seconds"]),
               "--max-inflight", str(policy["max_inflight"]),
               *(("--allow-timeout-forfeits",) if policy.get("allow_timeout_forfeits", False) else ()), *extra)
    bot = BotSpec("llm", "1", "subprocess", command=command)
    return SimpleNamespace(bots=(bot,), to_json=lambda: {"bots": [bot.to_json()], "workers": 4})


@pytest.mark.parametrize("inline", [False, True])
@pytest.mark.parametrize("no_cutoff", [False, True])
def test_recovery_qualification_hash_matches_origin_without_changing_execution(tmp_path, inline, no_cutoff):
    from spellbench.llm.run_budget import qualification_config
    from spellbench.arena.qualification import workload_id
    parent = budget(tmp_path)
    original = qualification_config(hosted_config(parent, inline=inline))
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path, no_cutoff=no_cutoff)
    config = hosted_config(child, inline=inline)
    executed = config.to_json()
    aliased = qualification_config(config)
    assert child.qualification_origin() == parent.path.resolve()
    assert workload_id(aliased) == workload_id(original)
    assert workload_id(executed) != workload_id(original)
    assert config.to_json() == executed
    assert child.summary()["requests"] == 0


def test_qualification_origin_stops_at_a_policy_changing_precommit_boundary(tmp_path):
    first = budget(tmp_path)
    first.fail("hosted_broker_failed")
    middle_path = tmp_path / "qualification.sqlite3"
    RunBudget.continue_qualification(first.path, middle_path, **continuation_arguments(first),
                                    allow_timeout_forfeits=True)
    middle = RunBudget(middle_path, model=first.model)
    middle.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(middle, tmp_path / "successor.sqlite3", tmp_path)
    assert child.qualification_origin() == middle_path.resolve()
    assert child.qualification_origin() != first.path.resolve()


@pytest.mark.parametrize("extra", [("--timeout-ms", "500"), ("--reasoning-effort", "high"),
                                  ("--history-decisions", "2")])
def test_qualification_path_alias_does_not_hide_request_setting_changes(tmp_path, extra):
    from spellbench.llm.run_budget import qualification_config
    from spellbench.arena.qualification import workload_id
    parent = budget(tmp_path)
    original = qualification_config(hosted_config(parent))
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    assert workload_id(qualification_config(hosted_config(child, extra=extra))) != workload_id(original)


def test_qualification_alias_refuses_failed_active_successor(tmp_path):
    from spellbench.llm.run_budget import qualification_config
    parent = budget(tmp_path)
    parent.fail("hosted_broker_failed")
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    config = hosted_config(child)
    child.fail("profile_renewal_failed")
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        qualification_config(config)


def test_non_recovery_budget_command_spelling_stays_unchanged(tmp_path):
    from spellbench.llm.run_budget import qualification_config
    state = budget(tmp_path)
    config = hosted_config(state)
    bot = config.bots[0]
    command = tuple(part.replace("\\", "/") if part.startswith("--run-budget=") else part
                    for part in bot.command)
    rewritten = BotSpec("llm", "1", "subprocess", command=command)
    raw = SimpleNamespace(bots=(rewritten,), to_json=lambda: {"bots": [rewritten.to_json()]})
    assert qualification_config(raw) == raw.to_json()


def budget(tmp_path, **changes):
    path = tmp_path / "run.sqlite3"
    settings = {"model": "luna", "requests": 8, "tokens": 8000, "wall_seconds": 60, **changes}
    RunBudget.create(path, **settings)
    return RunBudget(path, model="luna")


class Provider:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def complete(self, prompt, *, timeout_s):
        self.calls += 1
        self.timeout_s = timeout_s
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_deadline_used_up_in_admission_records_known_zero_usage(tmp_path, monkeypatch):
    from spellbench.llm import run_budget

    state = budget(tmp_path, allow_timeout_forfeits=True)
    provider = Provider(Completion("unused", "luna", 100, 20))
    clock = 0
    reserve = state.reserve

    def slow_reserve(*args, **kwargs):
        nonlocal clock
        result = reserve(*args, **kwargs)
        clock += 2
        return result

    monkeypatch.setattr(state, "reserve", slow_reserve)
    monkeypatch.setattr(run_budget, "time", SimpleNamespace(time=run_budget.time.time, monotonic=lambda: clock))
    with pytest.raises(ProviderError, match="^timeout$"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=1)
    summary = state.summary()
    assert provider.calls == 0
    assert summary["failed"] == summary["requests"] == 1
    assert summary["pending"] == summary["unknown_usage"] == summary["accounted_tokens"] == 0


def test_workers_cannot_create_reset_or_change_a_budget(tmp_path):
    with pytest.raises(ProviderError, match="run_budget_unavailable"):
        RunBudget(tmp_path / "absent.sqlite3", model="luna")
    state = budget(tmp_path)
    with pytest.raises(FileExistsError):
        RunBudget.create(state.path, model="luna", requests=900, tokens=9000, wall_seconds=900)
    with pytest.raises(ProviderError, match="run_budget_model_mismatch"):
        RunBudget(state.path, model="different-model")


def test_concurrent_connections_reserve_exactly_the_shared_request_limit(tmp_path):
    state = budget(tmp_path, requests=4, tokens=100_000, max_inflight=8)

    def reserve(_):
        try:
            return RunBudget(state.path, model="luna").reserve(PROMPT, output_tokens=1024)[0]
        except ProviderError as exc:
            assert exc.code == "run_budget_requests_exhausted"
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(20)))
    assert sorted(value for value in results if value is not None) == [1, 2, 3, 4]
    assert state.summary()["requests"] == 4


def test_inflight_tokens_and_concurrency_are_admitted_before_the_request(tmp_path):
    state = budget(tmp_path, tokens=1500, max_inflight=2)
    state.reserve(PROMPT, output_tokens=1024)
    with pytest.raises(ProviderError, match="run_budget_tokens_exhausted"):
        state.reserve(PROMPT, output_tokens=1024)


def test_concurrency_limit_is_shared(tmp_path):
    state = budget(tmp_path, max_inflight=1)
    state.reserve(PROMPT, output_tokens=1024)
    with pytest.raises(ProviderError, match="run_budget_concurrency_exhausted"):
        state.reserve(PROMPT, output_tokens=1024)


def test_reported_usage_replaces_reservation_and_is_not_double_counted(tmp_path):
    state = budget(tmp_path, requests=2, tokens=2500)
    provider = Provider(Completion('{"candidate_id":0}', "luna", 100, 20, "response-1"))
    wrapped = BudgetedProvider(provider, state)
    wrapped.complete(PROMPT, timeout_s=30)
    wrapped.complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_requests_exhausted"):
        wrapped.complete(PROMPT, timeout_s=30)
    summary = state.summary()
    assert provider.calls == summary["completed"] == 2
    assert summary["reported_input_tokens"] == 200 and summary["reported_output_tokens"] == 40
    assert summary["unknown_usage"] == summary["pending"] == summary["failed"] == 0


@pytest.mark.parametrize("allow_timeout_forfeits", [False, True])
def test_host_failure_preserves_inflight_usage_and_cannot_be_cleared_by_another_worker(tmp_path, allow_timeout_forfeits):
    state = budget(tmp_path, allow_timeout_forfeits=allow_timeout_forfeits)
    request, _ = state.reserve(PROMPT, output_tokens=1024)
    other = RunBudget(state.path, model="luna")
    other.fail("profile_renewal_failed")
    state.finish(request, result=Completion("choice", "luna", 100, 20), elapsed_ms=1)
    state.fail("later_host_failure")
    summary = RunBudget(state.path, model="luna").summary()
    assert summary["policy"]["terminal_error"] == "profile_renewal_failed"
    assert summary["requests"] == summary["completed"] == 1
    assert summary["reported_input_tokens"] == 100 and summary["reported_output_tokens"] == 20
    assert summary["unknown_usage"] == summary["pending"] == 0
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        other.reserve(PROMPT, output_tokens=1024)


@pytest.mark.parametrize("result,code,unknown", [
    (ProviderError("transport_error"), "transport_error", 1),
    (RuntimeError("never log this provider detail"), "provider_internal_error", 1),
    (Completion("{}", "luna", None, 1), "invalid_provider_usage", 1),
    (Completion("{}", "other-model", 100, 1), "run_budget_model_mismatch", 0),
    (Completion("{}", "luna", 100, 2048), "output_token_limit_exceeded", 0),
    (Completion("{}", "luna", 3000, 1), "run_budget_tokens_exceeded", 0),
])
@pytest.mark.parametrize("allow_timeout_forfeits", [False, True])
def test_failed_request_stops_every_worker_and_preserves_usage(tmp_path, result, code, unknown, allow_timeout_forfeits):
    state = budget(tmp_path, tokens=2500, allow_timeout_forfeits=allow_timeout_forfeits)
    provider = Provider(result)
    with pytest.raises(ProviderError, match=code):
        # This tests settled accounting, not scheduling latency on a CI runner.
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        RunBudget(state.path, model="luna").reserve(PROMPT, output_tokens=1024)
    assert state.summary()["unknown_usage"] == unknown
    assert state.summary()["failed"] == provider.calls == 1


@pytest.mark.parametrize("allow_timeout_forfeits", [False, True])
def test_a_killed_workers_unresolved_request_stops_admission(tmp_path, allow_timeout_forfeits):
    state = budget(tmp_path, allow_timeout_forfeits=allow_timeout_forfeits)
    request, _ = state.reserve(PROMPT, output_tokens=1024)
    with sqlite3.connect(state.path) as database:
        database.execute("UPDATE requests SET lease_deadline=0 WHERE id=?", (request,))
    with pytest.raises(ProviderError, match="run_budget_unresolved_request"):
        state.reserve(PROMPT, output_tokens=1024)
    assert state.summary()["pending"] == state.summary()["unknown_usage"] == 1


def test_entry_limits_must_match_the_shared_ledger(tmp_path):
    state = budget(tmp_path)
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget(state.path, model="luna", expected_limits={"max_requests": 9})


def test_expired_budget_stops_before_any_provider_request(tmp_path, monkeypatch):
    state = budget(tmp_path)
    import spellbench.llm.run_budget as module
    now = module.time.time()
    monkeypatch.setattr(module.time, "time", lambda: now + 61)
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == 0


def failed_budget(tmp_path, **changes):
    state = budget(tmp_path, **changes)
    BudgetedProvider(Provider(Completion("{}", "luna", 100, 20)), state).complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), state).complete(PROMPT, timeout_s=30)
    return state


def continuation_arguments(state):
    policy = state.summary()["policy"]
    return {"model": "luna", "parent_sha256": hashlib.sha256(state.path.read_bytes()).hexdigest(),
            "expected_limits": {name: policy[name] for name in LIMIT_NAMES}}


def continue_budget(state, path):
    RunBudget.continue_qualification(state.path, path, **continuation_arguments(state))
    return RunBudget(path, model="luna")


def test_continuation_preserves_original_bytes_deadline_failures_and_uncertain_reservation(tmp_path):
    parent = failed_budget(tmp_path)
    original = parent.path.read_bytes()
    policy = parent.summary()["policy"]
    successor = continue_budget(parent, tmp_path / "successor.sqlite3")
    successor.check()
    summary = successor.summary()
    assert summary["requests"] == 2 and summary["completed"] == summary["failed"] == summary["unknown_usage"] == 1
    assert summary["active_failed"] == summary["active_unknown_usage"] == summary["pending"] == 0
    assert summary["reported_input_tokens"] == 100 and summary["reported_output_tokens"] == 20
    assert summary["uncertain_reserved_tokens"] == 1034 and summary["accounted_tokens"] == 1154
    for name in (*LIMIT_NAMES, "created_at", "deadline"):
        assert summary["policy"][name] == policy[name]
    BudgetedProvider(Provider(Completion("{}", "luna", 50, 10)), successor).complete(PROMPT, timeout_s=30)
    assert successor.summary()["requests"] == 3 and successor.summary()["accounted_tokens"] == 1214
    assert parent.path.read_bytes() == original
    with sqlite3.connect(parent.path.as_uri() + "?mode=ro", uri=True) as database:
        assert database.execute("SELECT status,error FROM requests ORDER BY id").fetchall() == [
            ("completed", None), ("failed", "timeout")]
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        parent.reserve(PROMPT, output_tokens=1024)
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        RunBudget(parent.path, model="luna")


@pytest.mark.parametrize("problem,code", [
    ("healthy", "parent_not_failed"), ("pending", "unresolved_request"),
    ("model", "model_mismatch"), ("limits", "limits_mismatch"),
    ("hash", "parent_changed"), ("expired", "deadline_exhausted"),
])
def test_continuation_rejects_unsettled_or_changed_parent_and_wrong_original_policy(tmp_path, monkeypatch, problem, code):
    parent = budget(tmp_path) if problem in {"healthy", "pending"} else failed_budget(tmp_path)
    if problem == "pending":
        parent.reserve(PROMPT, output_tokens=1024)
        parent.fail("profile_renewal_failed")
    arguments = continuation_arguments(parent)
    if problem == "model":
        arguments["model"] = "different-model"
    elif problem == "limits":
        arguments["expected_limits"]["max_requests"] += 1
    elif problem == "hash":
        arguments["parent_sha256"] = "0" * 64
    elif problem == "expired":
        import spellbench.llm.run_budget as module
        now = module.time.time()
        monkeypatch.setattr(module.time, "time", lambda: now + 61)
    with pytest.raises(ProviderError, match=code):
        RunBudget.continue_qualification(parent.path, tmp_path / "refused.sqlite3", **arguments)
    assert not (tmp_path / "refused.sqlite3").exists()


@pytest.mark.parametrize("mutation", ["deadline", "created_at", "max_requests", "model", "offset",
                                      "unknown", "uncertain", "downgrade", "parent", "claim", "origin"])
def test_every_transaction_rejects_continuation_and_retained_parent_tampering(tmp_path, mutation):
    parent = failed_budget(tmp_path)
    child = continue_budget(parent, tmp_path / "child.sqlite3")
    if mutation == "parent":
        with parent.path.open("ab") as stream:
            stream.write(b"changed retained bytes")
    elif mutation == "claim":
        claim = parent.path.with_name(parent.path.name + ".continuation.json")
        data = json.loads(claim.read_bytes())
        data["successor"] = str(tmp_path / "different.sqlite3")
        claim.write_text(json.dumps(data))
    elif mutation == "origin":
        child.path.with_name(child.path.name + ".continuation-origin.json").unlink()
    else:
        with sqlite3.connect(child.path) as database:
            policy = json.loads(database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0])
            if mutation in {"deadline", "created_at", "max_requests"}:
                policy[mutation] += 1
            elif mutation == "model":
                policy["model"] = "another-model"
            elif mutation == "downgrade":
                policy["schema"] = "spellbench-llm-run-budget/v1"
                del policy["continuation"]
            else:
                field = {"offset": "requests", "unknown": "unknown_usage", "uncertain": "uncertain_reserved_tokens"}[mutation]
                policy["continuation"]["inherited"][field] = 0
            database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    with pytest.raises(ProviderError):
        child.reserve(PROMPT, output_tokens=1024)


@pytest.mark.parametrize("extended_wall_seconds", [None, 120])
def test_concurrent_creators_select_exactly_one_successor_without_changing_parent(tmp_path, extended_wall_seconds):
    parent = failed_budget(tmp_path)
    original = parent.path.read_bytes()
    arguments = continuation_arguments(parent)

    def create(index):
        target = tmp_path / f"child-{index}.sqlite3"
        try:
            RunBudget.continue_qualification(parent.path, target, **arguments, extended_wall_seconds=extended_wall_seconds)
            return target
        except ProviderError as exc:
            assert exc.code == "run_budget_attempt_continued"
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(create, range(8)))
    children = [path for path in results if path is not None]
    assert len(children) == 1 and len(list(tmp_path.glob("child-*.sqlite3"))) == 1
    assert parent.path.read_bytes() == original
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        RunBudget.continue_qualification(parent.path, tmp_path / "fork.sqlite3", **arguments)
    RunBudget(children[0], model="luna").check()


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_parent_with_unsealed_sqlite_pages_is_refused_without_modifying_original(tmp_path, suffix):
    parent = failed_budget(tmp_path)
    arguments = continuation_arguments(parent)
    original = parent.path.read_bytes()
    parent.path.with_name(parent.path.name + suffix).write_bytes(b"unsealed pages")
    with pytest.raises(ProviderError, match="run_budget_parent_unsealed"):
        RunBudget.continue_qualification(parent.path, tmp_path / "child.sqlite3", **arguments)
    assert parent.path.read_bytes() == original


def test_successor_workers_share_only_the_remaining_original_request_allowance(tmp_path):
    parent = failed_budget(tmp_path, requests=5, tokens=100_000, max_inflight=8)
    child = continue_budget(parent, tmp_path / "child.sqlite3")

    def reserve(_):
        try:
            return RunBudget(child.path, model="luna").reserve(PROMPT, output_tokens=100)[0]
        except ProviderError as exc:
            assert exc.code == "run_budget_requests_exhausted"
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(16)))
    assert sorted(result for result in results if result is not None) == [1, 2, 3]
    assert child.summary()["requests"] == 5


def test_uncertain_parent_reservation_remains_charged_at_admission_and_completion(tmp_path):
    parent = failed_budget(tmp_path, tokens=1300)
    child = continue_budget(parent, tmp_path / "child.sqlite3")
    with pytest.raises(ProviderError, match="run_budget_tokens_exhausted"):
        child.reserve(PROMPT, output_tokens=1000)
    request, _ = child.reserve(PROMPT, output_tokens=100)
    assert child.finish(request, result=Completion("{}", "luna", 200, 0), elapsed_ms=1) == "run_budget_tokens_exceeded"
    assert child.summary()["accounted_tokens"] == 1354
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        RunBudget(child.path, model="luna").check()


def test_another_failure_stops_successor_workers_and_a_later_attempt_carries_all_ancestors(tmp_path):
    parent = failed_budget(tmp_path)
    child = continue_budget(parent, tmp_path / "child.sqlite3")
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), child).complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        RunBudget(child.path, model="luna").reserve(PROMPT, output_tokens=1024)
    original_child = child.path.read_bytes()
    grandchild = continue_budget(child, tmp_path / "grandchild.sqlite3")
    summary = grandchild.summary()
    assert summary["requests"] == 3 and summary["failed"] == summary["unknown_usage"] == 2
    assert summary["uncertain_reserved_tokens"] == 2068 and summary["accounted_tokens"] == 2188
    grandchild.check()
    assert child.path.read_bytes() == original_child
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        child.check()


def test_host_only_failure_is_visible_without_inventing_inherited_requests(tmp_path):
    parent = budget(tmp_path)
    parent.fail("profile_renewal_failed")
    child = continue_budget(parent, tmp_path / "child.sqlite3")
    summary = child.summary()
    assert summary["host_failures"] == 1 and summary["requests"] == summary["failed"] == summary["unknown_usage"] == 0
    child.check()


def test_explicit_qualification_continuation_cli_keeps_original_deadline(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = failed_budget(tmp_path)
    arguments = continuation_arguments(parent)
    deadline = parent.summary()["policy"]["deadline"]
    target = tmp_path / "cli.sqlite3"
    monkeypatch.setattr(sys, "argv", ["run_budget", "continue-qualification", str(parent.path), str(target),
                                    "--model", "luna", "--parent-sha256", arguments["parent_sha256"],
                                    "--max-requests", "8", "--max-tokens", "8000",
                                    "--max-wall-seconds", "60", "--max-inflight", "4"])
    assert module.main() == 0
    assert RunBudget(target, model="luna").summary()["policy"]["deadline"] == deadline


def test_timeout_opt_in_allows_a_fresh_provider_but_never_reuses_the_failed_instance(tmp_path):
    state = budget(tmp_path, allow_timeout_forfeits=True)
    provider = Provider(ProviderError("timeout"))
    wrapped = BudgetedProvider(provider, state)
    with pytest.raises(ProviderError, match="timeout"):
        wrapped.complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="provider_already_failed"):
        wrapped.complete(PROMPT, timeout_s=30)
    state.check()
    assert provider.calls == 1
    other = Provider(Completion("{}", "luna", 100, 20))
    BudgetedProvider(other, RunBudget(state.path, model="luna")).complete(PROMPT, timeout_s=30)
    summary = state.summary()
    assert summary["requests"] == 2 and summary["completed"] == summary["failed"] == summary["unknown_usage"] == 1
    assert summary["active_timeout_forfeits"] == 1 and summary["active_terminal_failures"] == 0
    assert summary["uncertain_reserved_tokens"] == 1034 and summary["accounted_tokens"] == 1154
    assert other.calls == 1
    with sqlite3.connect(state.path.as_uri() + "?mode=ro", uri=True) as database:
        assert database.execute("SELECT status,error,input_tokens,output_tokens FROM requests ORDER BY id").fetchall() == [
            ("failed", "timeout", None, None), ("completed", None, 100, 20)]


def test_opted_in_timeouts_keep_unknown_reservations_until_original_token_cap(tmp_path):
    state = budget(tmp_path, tokens=2500, allow_timeout_forfeits=True)
    for _ in range(2):
        with pytest.raises(ProviderError, match="timeout"):
            BudgetedProvider(Provider(ProviderError("timeout")), state).complete(PROMPT, timeout_s=30)
    summary = state.summary()
    assert summary["failed"] == summary["unknown_usage"] == summary["active_timeout_forfeits"] == 2
    assert summary["accounted_tokens"] == summary["uncertain_reserved_tokens"] == 2068
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_tokens_exhausted"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == 0 and state.summary()["requests"] == 2


@pytest.mark.parametrize("limit", ["requests", "deadline"])
def test_timeout_forfeit_does_not_relax_original_request_or_time_limits(tmp_path, monkeypatch, limit):
    state = budget(tmp_path, requests=1, allow_timeout_forfeits=True)
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), state).complete(PROMPT, timeout_s=30)
    if limit == "deadline":
        import spellbench.llm.run_budget as module
        state_deadline = state.summary()["policy"]["deadline"]
        monkeypatch.setattr(module.time, "time", lambda: state_deadline)
    else:
        with pytest.raises(ProviderError, match="run_budget_requests_exhausted"):
            state.check()
        return
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        state.check()


@pytest.mark.parametrize("code", ["http_401", "inference_failed", "incomplete_response", "abandoned", "transport_error"])
def test_only_exact_settled_timeout_errors_are_tolerated(tmp_path, code):
    state = budget(tmp_path, allow_timeout_forfeits=True)
    with pytest.raises(ProviderError, match=code):
        BudgetedProvider(Provider(ProviderError(code)), state).complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check(allow_pending=True)
    assert state.summary()["active_timeout_forfeits"] == 0


def test_timeout_with_known_zero_usage_still_consumes_request_without_unknown_charge(tmp_path):
    state = budget(tmp_path, allow_timeout_forfeits=True)
    request, _ = state.reserve(PROMPT, output_tokens=1024)
    assert state.finish(request, result=Completion("", "luna", 0, 0), elapsed_ms=0, error="timeout") == "timeout"
    state.check()
    summary = state.summary()
    assert summary["requests"] == summary["failed"] == summary["active_timeout_forfeits"] == 1
    assert summary["unknown_usage"] == summary["accounted_tokens"] == 0


def test_timeout_label_does_not_make_an_abandoned_row_safe(tmp_path):
    state = budget(tmp_path, allow_timeout_forfeits=True)
    request, _ = state.reserve(PROMPT, output_tokens=1024)
    with sqlite3.connect(state.path) as database:
        database.execute("UPDATE requests SET status='abandoned',error='timeout',input_tokens=0,output_tokens=0 WHERE id=?", (request,))
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check(allow_pending=True)
    assert state.summary()["active_timeout_forfeits"] == 0


@pytest.mark.parametrize("allowed,expected", [(False, True), (True, False)])
def test_timeout_policy_must_match_explicit_hosted_expectation(tmp_path, allowed, expected):
    state = budget(tmp_path, allow_timeout_forfeits=allowed)
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget(state.path, model="luna", expected_limits={"allow_timeout_forfeits": expected})
    RunBudget(state.path, model="luna", expected_limits={"allow_timeout_forfeits": allowed}).check()


def test_existing_ledger_cannot_acquire_opt_in_by_adding_a_flag_to_legacy_schema(tmp_path):
    state = failed_budget(tmp_path)
    with sqlite3.connect(state.path) as database:
        policy = json.loads(database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0])
        policy["allow_timeout_forfeits"] = True
        database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    with pytest.raises(ProviderError, match="run_budget_unavailable"):
        RunBudget(state.path, model="luna", expected_limits={"allow_timeout_forfeits": True})


def test_explicit_timeout_continuation_keeps_both_legacy_ancestors_and_all_usage(tmp_path):
    parent = failed_budget(tmp_path)
    parent_bytes = parent.path.read_bytes()
    child = continue_budget(parent, tmp_path / "child.sqlite3")
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), child).complete(PROMPT, timeout_s=30)
    child_bytes = child.path.read_bytes()
    arguments = continuation_arguments(child)
    target = tmp_path / "allowed.sqlite3"
    RunBudget.continue_qualification(child.path, target, **arguments, allow_timeout_forfeits=True)
    successor = RunBudget(target, model="luna", expected_limits={**arguments["expected_limits"], "allow_timeout_forfeits": True})
    successor.check()
    assert parent.path.read_bytes() == parent_bytes and child.path.read_bytes() == child_bytes
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), successor).complete(PROMPT, timeout_s=30)
    successor.check()
    summary = successor.summary()
    assert summary["requests"] == 4 and summary["failed"] == summary["unknown_usage"] == 3
    assert summary["inherited"]["failed"] == 2 and summary["active_timeout_forfeits"] == 1
    assert summary["accounted_tokens"] == 3222 and summary["uncertain_reserved_tokens"] == 3102
    for name in (*LIMIT_NAMES, "created_at", "deadline"):
        assert summary["policy"][name] == json.loads(sqlite_policy(parent.path))[name]
    assert summary["policy"]["continuation"]["allow_timeout_forfeits"] is True


def sqlite_policy(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as database:
        return database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0]


@pytest.mark.parametrize("mutation", ["flag", "continuation_flag", "schema"])
def test_timeout_continuation_rejects_silent_policy_changes(tmp_path, mutation):
    parent = failed_budget(tmp_path)
    target = tmp_path / "allowed.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent), allow_timeout_forfeits=True)
    with sqlite3.connect(target) as database:
        policy = json.loads(database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0])
        if mutation == "flag":
            policy["allow_timeout_forfeits"] = False
        elif mutation == "continuation_flag":
            policy["continuation"]["allow_timeout_forfeits"] = False
        else:
            policy["schema"] = "spellbench-llm-run-budget/v2"
        database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    with pytest.raises(ProviderError):
        RunBudget(target, model="luna").check()


def test_opted_in_healthy_timeout_history_cannot_create_another_successor(tmp_path):
    state = failed_budget(tmp_path, allow_timeout_forfeits=True)
    with pytest.raises(ProviderError, match="run_budget_parent_not_failed"):
        RunBudget.continue_qualification(state.path, tmp_path / "refused.sqlite3",
                                         **continuation_arguments(state), allow_timeout_forfeits=True)
    state.fail("profile_renewal_failed")
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget.continue_qualification(state.path, tmp_path / "downgrade.sqlite3", **continuation_arguments(state))
    target = tmp_path / "repaired.sqlite3"
    RunBudget.continue_qualification(state.path, target, **continuation_arguments(state), allow_timeout_forfeits=True)
    successor = RunBudget(target, model="luna", expected_limits={"allow_timeout_forfeits": True})
    successor.check()
    assert successor.summary()["host_failures"] == 1 and successor.summary()["uncertain_reserved_tokens"] == 1034


def test_explicit_timeout_opt_in_cli_is_bound_in_successor(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = failed_budget(tmp_path)
    arguments = continuation_arguments(parent)
    target = tmp_path / "cli.sqlite3"
    monkeypatch.setattr(sys, "argv", ["run_budget", "continue-qualification", str(parent.path), str(target),
                                    "--model", "luna", "--parent-sha256", arguments["parent_sha256"],
                                    "--max-requests", "8", "--max-tokens", "8000",
                                    "--max-wall-seconds", "60", "--max-inflight", "4", "--allow-timeout-forfeits"])
    assert module.main() == 0
    successor = RunBudget(target, model="luna", expected_limits={"allow_timeout_forfeits": True})
    assert successor.summary()["policy"]["schema"] == "spellbench-llm-run-budget/v3"


def test_wall_extension_retains_both_legacy_ancestors_and_matches_hosted_child_limits(tmp_path):
    original = failed_budget(tmp_path, wall_seconds=7200)
    original_bytes = original.path.read_bytes()
    parent = continue_budget(original, tmp_path / "repair.sqlite3")
    with pytest.raises(ProviderError, match="timeout"):
        BudgetedProvider(Provider(ProviderError("timeout")), parent).complete(PROMPT, timeout_s=30)
    parent_bytes = parent.path.read_bytes()
    parent_policy = parent.summary()["policy"]
    arguments = continuation_arguments(parent)
    target = tmp_path / "extended.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **arguments,
                                     allow_timeout_forfeits=True, extended_wall_seconds=14400)
    state = RunBudget(target, model="luna", expected_limits={**arguments["expected_limits"],
                                                            "max_wall_seconds": 14400, "allow_timeout_forfeits": True})
    state.check()
    summary = state.summary()
    policy = summary["policy"]
    assert original.path.read_bytes() == original_bytes and parent.path.read_bytes() == parent_bytes
    assert policy["created_at"] == parent_policy["created_at"]
    assert policy["deadline"] == parent_policy["created_at"] + 14400 and policy["max_wall_seconds"] == 14400
    for name in ("max_requests", "max_reported_tokens", "max_inflight"):
        assert policy[name] == parent_policy[name]
    assert policy["continuation"]["wall_extension"] == {
        "parent_max_wall_seconds": 7200, "parent_deadline": parent_policy["deadline"], "extended_wall_seconds": 14400}
    assert summary["requests"] == 3 and summary["failed"] == summary["unknown_usage"] == 2
    assert summary["reported_input_tokens"] == 100 and summary["reported_output_tokens"] == 20
    assert summary["accounted_tokens"] == 2188 and summary["uncertain_reserved_tokens"] == 2068
    bot = BotSpec("luna", "0.1", "subprocess", command=("python", "llm_hosted_bot.py", "--model", "luna",
                  "--run-budget=" + str(target), "--max-run-requests", "8", "--max-run-tokens", "8000",
                  "--max-run-wall-seconds", "14400", "--allow-timeout-forfeits"))
    check_hosted_budgets(SimpleNamespace(bots=(bot,)))
    BudgetedProvider(Provider(Completion("{}", "luna", 50, 10)), state).complete(PROMPT, timeout_s=30)
    assert state.summary()["requests"] == 4 and state.summary()["accounted_tokens"] == 2248
    with pytest.raises(ProviderError, match="run_budget_attempt_continued"):
        parent.check()


@pytest.mark.parametrize("next_extension", [None, 18000])
def test_later_continuation_validates_each_wall_boundary_and_original_creation_time(tmp_path, next_extension):
    parent = failed_budget(tmp_path, wall_seconds=7200)
    target = tmp_path / "first.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent),
                                     allow_timeout_forfeits=True, extended_wall_seconds=14400)
    first = RunBudget(target, model="luna")
    first.fail("profile_renewal_failed")
    original_policy = first.summary()["policy"]
    original_bytes = first.path.read_bytes()
    last = tmp_path / "last.sqlite3"
    RunBudget.continue_qualification(first.path, last, **continuation_arguments(first),
                                     allow_timeout_forfeits=True, extended_wall_seconds=next_extension)
    expected_wall = 14400 if next_extension is None else next_extension
    state = RunBudget(last, model="luna", expected_limits={"max_wall_seconds": expected_wall, "allow_timeout_forfeits": True})
    state.check()
    summary = state.summary()
    assert first.path.read_bytes() == original_bytes
    assert summary["policy"]["created_at"] == original_policy["created_at"]
    assert summary["policy"]["deadline"] == original_policy["created_at"] + expected_wall
    assert summary["requests"] == 2 and summary["failed"] == summary["unknown_usage"] == 1
    assert summary["host_failures"] == 1 and summary["accounted_tokens"] == 1154
    assert ("wall_extension" in summary["policy"]["continuation"]) == (next_extension is not None)


def test_explicit_extension_can_recover_expired_failed_parent_without_renewing_start(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = failed_budget(tmp_path)
    arguments = continuation_arguments(parent)
    original = parent.path.read_bytes()
    created = parent.summary()["policy"]["created_at"]
    monkeypatch.setattr(module.time, "time", lambda: created + 61)
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        RunBudget.continue_qualification(parent.path, tmp_path / "implicit.sqlite3", **arguments)
    target = tmp_path / "explicit.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **arguments, extended_wall_seconds=120)
    state = RunBudget(target, model="luna", expected_limits={"max_wall_seconds": 120})
    state.check()
    assert state.summary()["policy"]["deadline"] == created + 120
    assert state.summary()["accounted_tokens"] == 1154 and parent.path.read_bytes() == original
    BudgetedProvider(Provider(Completion("{}", "luna", 10, 1)), state, output_tokens=100).complete(PROMPT, timeout_s=30)
    monkeypatch.setattr(module.time, "time", lambda: created + 120)
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        state.check()
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        state.reserve(PROMPT, output_tokens=100)


@pytest.mark.parametrize("problem,code", [("healthy", "parent_not_failed"), ("pending", "unresolved_request"),
                                        ("requests", "requests_exhausted"), ("tokens", "tokens_exhausted"),
                                        ("extension_expired", "deadline_exhausted")])
def test_extension_cannot_bypass_parent_health_pending_requests_or_exhausted_caps(tmp_path, monkeypatch, problem, code):
    import spellbench.llm.run_budget as module
    if problem in {"healthy", "pending"}:
        parent = budget(tmp_path)
        if problem == "pending":
            parent.reserve(PROMPT, output_tokens=100)
            parent.fail("profile_renewal_failed")
    else:
        settings = {"requests": 2} if problem == "requests" else ({"tokens": 1154} if problem == "tokens" else {})
        parent = failed_budget(tmp_path, **settings)
    arguments = continuation_arguments(parent)
    original = parent.path.read_bytes()
    created = parent.summary()["policy"]["created_at"]
    # Even an expired healthy parent cannot be continued.
    monkeypatch.setattr(module.time, "time", lambda: created + (121 if problem == "extension_expired" else 61))
    target = tmp_path / "refused.sqlite3"
    with pytest.raises(ProviderError, match=code):
        RunBudget.continue_qualification(parent.path, target, **arguments, extended_wall_seconds=120)
    assert not target.exists() and parent.path.read_bytes() == original


@pytest.mark.parametrize("value", [True, False, 0, -1, 60, 59, 120.0, float("inf")])
def test_extension_requires_an_explicit_integer_larger_than_parent_limit(tmp_path, value):
    parent = failed_budget(tmp_path)
    target = tmp_path / "refused.sqlite3"
    with pytest.raises(ValueError):
        RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent), extended_wall_seconds=value)
    assert not target.exists()


@pytest.mark.parametrize("mutation", ["parent_wall", "parent_deadline", "child_wall", "deadline", "created_at", "requests", "implicit"])
def test_wall_boundary_rejects_invalid_semantics_even_when_markers_match_child(tmp_path, mutation):
    parent = failed_budget(tmp_path)
    target = tmp_path / "extended.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent), extended_wall_seconds=120)
    policy = json.loads(sqlite_policy(target))
    extension = policy["continuation"]["wall_extension"]
    if mutation == "parent_wall":
        extension["parent_max_wall_seconds"] += 1
    elif mutation == "parent_deadline":
        extension["parent_deadline"] += 1
    elif mutation == "child_wall":
        extension["extended_wall_seconds"] += 1
    elif mutation in {"deadline", "created_at"}:
        policy[mutation] += 0.25
    elif mutation == "requests":
        policy["max_requests"] += 1
    else:
        del policy["continuation"]["wall_extension"]
    with sqlite3.connect(target) as database:
        database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    for marker in [target.with_name(target.name + ".continuation-origin.json"),
                   parent.path.with_name(parent.path.name + ".continuation.json")]:
        data = json.loads(marker.read_bytes())
        data["policy"] = {key: value for key, value in policy.items() if key != "terminal_error"}
        marker.write_text(json.dumps(data))
    with pytest.raises(ProviderError):
        RunBudget(target, model="luna").check()


def test_extension_cli_keeps_parent_expected_wall_and_binds_combined_timeout_opt_in(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = failed_budget(tmp_path, wall_seconds=7200)
    arguments = continuation_arguments(parent)
    created = parent.summary()["policy"]["created_at"]
    target = tmp_path / "cli.sqlite3"
    monkeypatch.setattr(sys, "argv", ["run_budget", "continue-qualification", str(parent.path), str(target),
                                    "--model", "luna", "--parent-sha256", arguments["parent_sha256"],
                                    "--max-requests", "8", "--max-tokens", "8000", "--max-wall-seconds", "7200",
                                    "--max-inflight", "4", "--allow-timeout-forfeits", "--extended-wall-seconds", "14400"])
    assert module.main() == 0
    state = RunBudget(target, model="luna", expected_limits={"max_wall_seconds": 14400, "allow_timeout_forfeits": True})
    assert state.summary()["policy"]["deadline"] == created + 14400
    assert state.summary()["policy"]["continuation"]["wall_extension"]["parent_max_wall_seconds"] == 7200


def deadline_marker(path):
    return path.with_name(path.name + ".deadline-extension.json")


def test_same_path_deadline_overlay_keeps_database_and_measured_policy_byte_identical(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    parent = failed_budget(tmp_path, wall_seconds=7200)
    target = tmp_path / "active.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent),
                                     allow_timeout_forfeits=True, extended_wall_seconds=14400)
    state = RunBudget(target, model="luna", expected_limits={"max_wall_seconds": 14400})
    before = state.summary()
    original_bytes, parent_bytes = target.read_bytes(), parent.path.read_bytes()
    extended = before["policy"]["deadline"] + 3600
    # Between phases an expired baseline can be extended, with settled usage.
    monkeypatch.setattr(module.time, "time", lambda: before["policy"]["deadline"] + 1)
    state.extend_deadline(extended)
    state.check()
    after = state.summary()
    assert target.read_bytes() == original_bytes and parent.path.read_bytes() == parent_bytes
    assert after["policy"] == before["policy"]
    assert after["original_deadline"] == before["policy"]["deadline"] and after["effective_deadline"] == extended
    for name in ("requests", "completed", "failed", "unknown_usage", "accounted_tokens", "uncertain_reserved_tokens"):
        assert after[name] == before[name]
    marker = deadline_marker(target).read_bytes()
    state.extend_deadline(extended)
    assert deadline_marker(target).read_bytes() == marker and target.read_bytes() == original_bytes
    with pytest.raises(ProviderError, match="run_budget_deadline_extension_conflict"):
        state.extend_deadline(extended + 60)
    # Existing hosted commands retain the measured 14400-second baseline.
    bot = BotSpec("luna", "0.1", "subprocess", command=("python", "llm_hosted_bot.py", "--model", "luna",
                  "--run-budget=" + str(target), "--max-run-requests", "8", "--max-run-tokens", "8000",
                  "--max-run-wall-seconds", "14400", "--allow-timeout-forfeits"))
    check_hosted_budgets(SimpleNamespace(bots=(bot,)))


def test_reserve_provider_timeout_finish_and_check_use_effective_deadline(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    state = budget(tmp_path)
    baseline = state.summary()["policy"]["deadline"]
    state.extend_deadline(baseline + 40)
    monkeypatch.setattr(module.time, "time", lambda: baseline + 10)
    state.check()
    calls = []
    class TimedProvider:
        def complete(self, prompt, *, timeout_s):
            calls.append(timeout_s)
            return Completion("{}", "luna", 10, 1)
    BudgetedProvider(TimedProvider(), state, output_tokens=100).complete(PROMPT, timeout_s=60)
    assert len(calls) == 1 and calls[0] == 30
    assert state.summary()["completed"] == 1
    request, remaining = state.reserve(PROMPT, output_tokens=100)
    assert remaining == 30
    monkeypatch.setattr(module.time, "time", lambda: baseline + 40)
    assert state.finish(request, result=Completion("{}", "luna", 10, 1), elapsed_ms=1) == "run_budget_deadline_exhausted"
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()


def test_overlay_expiry_stops_admission_before_provider_call(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    state = budget(tmp_path)
    deadline = state.summary()["policy"]["deadline"] + 30
    state.extend_deadline(deadline)
    monkeypatch.setattr(module.time, "time", lambda: deadline)
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        state.check()
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_deadline_exhausted"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == state.summary()["requests"] == 0


@pytest.mark.parametrize("problem,code", [("pending", "unresolved_request"), ("failure", "already_failed"),
                                        ("host", "already_failed"), ("requests", "requests_exhausted"),
                                        ("tokens", "tokens_exhausted"), ("deadline", "deadline_exhausted")])
def test_deadline_overlay_refuses_active_failures_unresolved_or_exhausted_budget(tmp_path, problem, code):
    settings = {"requests": 1} if problem == "requests" else ({"tokens": 11} if problem == "tokens" else {})
    state = budget(tmp_path, **settings)
    if problem == "pending":
        state.reserve(PROMPT, output_tokens=100)
    elif problem == "failure":
        with pytest.raises(ProviderError, match="timeout"):
            BudgetedProvider(Provider(ProviderError("timeout")), state).complete(PROMPT, timeout_s=30)
    elif problem == "host":
        state.fail("profile_renewal_failed")
    elif problem in {"requests", "tokens"}:
        BudgetedProvider(Provider(Completion("{}", "luna", 10, 1)), state, output_tokens=1).complete(PROMPT, timeout_s=30)
    baseline = state.summary()["policy"]["deadline"]
    original = state.path.read_bytes()
    with pytest.raises(ProviderError, match=code):
        state.extend_deadline(baseline if problem == "deadline" else baseline + 60)
    assert state.path.read_bytes() == original and not deadline_marker(state.path).exists()


@pytest.mark.parametrize("value", [True, None, "future", float("nan"), float("inf"), -float("inf"), 10**400])
def test_deadline_overlay_requires_an_explicit_finite_timestamp(tmp_path, value):
    state = budget(tmp_path)
    with pytest.raises(ValueError):
        state.extend_deadline(value)
    assert not deadline_marker(state.path).exists()


@pytest.mark.parametrize("mutation", ["deadline", "schema", "path", "seal", "settings", "extra", "truncated"])
def test_every_operation_refuses_deadline_overlay_tampering(tmp_path, mutation):
    state = budget(tmp_path)
    state.extend_deadline(state.summary()["policy"]["deadline"] + 60)
    marker = deadline_marker(state.path)
    value = json.loads(marker.read_bytes())
    if mutation == "settings":
        with sqlite3.connect(state.path) as database:
            policy = json.loads(sqlite_policy(state.path))
            policy["max_inflight"] += 1
            database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    elif mutation == "truncated":
        marker.write_text('{"schema":')
    else:
        if mutation == "deadline":
            value["effective_deadline"] += 60
        elif mutation == "schema":
            value["schema"] = "unsupported"
        elif mutation == "path":
            value["budget"] = str(tmp_path / "other.sqlite3")
        elif mutation == "seal":
            value["sha256"] = "0" * 64
        else:
            value["allow_timeout_forfeits"] = True
        marker.write_text(json.dumps(value))
    for operation in [state.summary, state.check, lambda: state.reserve(PROMPT, output_tokens=100),
                      lambda: RunBudget(state.path, model="luna")]:
        with pytest.raises(ProviderError):
            operation()


def test_deadline_overlay_transplant_refuses_even_with_identical_sqlite_bytes(tmp_path):
    state = budget(tmp_path)
    state.extend_deadline(state.summary()["policy"]["deadline"] + 60)
    copied = tmp_path / "copied.sqlite3"
    copied.write_bytes(state.path.read_bytes())
    deadline_marker(copied).write_bytes(deadline_marker(state.path).read_bytes())
    with pytest.raises(ProviderError, match="run_budget_deadline_extension_changed"):
        RunBudget(copied, model="luna")


def test_terminal_host_failure_remains_terminal_with_original_overlay_seal(tmp_path):
    state = budget(tmp_path)
    state.extend_deadline(state.summary()["policy"]["deadline"] + 60)
    marker = deadline_marker(state.path).read_bytes()
    state.fail("profile_renewal_failed")
    assert state.summary()["policy"]["terminal_error"] == "profile_renewal_failed"
    assert deadline_marker(state.path).read_bytes() == marker
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()


@pytest.mark.parametrize("same_value", [True, False])
def test_concurrent_deadline_operators_select_one_exclusive_value(tmp_path, same_value):
    state = budget(tmp_path)
    baseline = state.summary()["policy"]["deadline"]
    original = state.path.read_bytes()
    def extend(index):
        deadline = baseline + 60 + (0 if same_value else index)
        try:
            RunBudget(state.path, model="luna").extend_deadline(deadline)
            return deadline
        except ProviderError as exc:
            assert exc.code == "run_budget_deadline_extension_conflict"
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(extend, range(8)))
    winners = [value for value in results if value is not None]
    assert len(winners) == (8 if same_value else 1)
    assert state.summary()["effective_deadline"] == winners[0]
    assert state.path.read_bytes() == original


def test_continuation_cannot_drop_or_copy_an_existing_deadline_overlay(tmp_path):
    state = budget(tmp_path)
    state.extend_deadline(state.summary()["policy"]["deadline"] + 60)
    state.fail("profile_renewal_failed")
    target = tmp_path / "continued.sqlite3"
    with pytest.raises(ProviderError, match="run_budget_deadline_extension_present"):
        RunBudget.continue_qualification(state.path, target, **continuation_arguments(state))
    assert not target.exists()


def test_explicit_deadline_cli_keeps_baseline_cap_and_sqlite_bytes(tmp_path, monkeypatch):
    import spellbench.llm.run_budget as module
    state = budget(tmp_path, wall_seconds=14400)
    original = state.path.read_bytes()
    baseline = state.summary()["policy"]["deadline"]
    deadline = baseline + 60
    monkeypatch.setattr(sys, "argv", ["run_budget", "extend-deadline", str(state.path), "--model", "luna",
                                    "--deadline", str(deadline), "--max-requests", "8", "--max-tokens", "8000",
                                    "--max-wall-seconds", "14400", "--max-inflight", "4"])
    assert module.main() == 0
    assert state.path.read_bytes() == original and state.summary()["policy"]["max_wall_seconds"] == 14400
    assert state.summary()["effective_deadline"] == deadline


def test_deadline_overlay_preserves_opted_in_timeout_reservations_at_admission_and_finish(tmp_path):
    state = failed_budget(tmp_path, tokens=1300, allow_timeout_forfeits=True)
    before = state.summary()
    original = state.path.read_bytes()
    state.extend_deadline(before["policy"]["deadline"] + 60)
    assert state.path.read_bytes() == original
    assert state.summary()["accounted_tokens"] == 1154 and state.summary()["unknown_usage"] == 1
    with pytest.raises(ProviderError, match="run_budget_tokens_exhausted"):
        state.reserve(PROMPT, output_tokens=1000)
    request, _ = state.reserve(PROMPT, output_tokens=100)
    assert state.finish(request, result=Completion("{}", "luna", 200, 0), elapsed_ms=1) == "run_budget_tokens_exceeded"
    assert state.summary()["accounted_tokens"] == 1354
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()


PROVIDER_FAILURE_SCHEMA = "spellbench-llm-run-budget/v5"
PROVIDER_POLICY = {"allow_timeout_forfeits": True, "allow_http503_forfeits": True,
                   "allow_provider_failure_forfeits": True, "max_consecutive_forfeits": 3}
PROVIDER_FLAGS = ("--allow-http503-forfeits", "--allow-provider-failure-forfeits", "--max-consecutive-forfeits", "3")


def forfeit(state, code="inference_failed"):
    with pytest.raises(ProviderError, match=code):
        BudgetedProvider(Provider(ProviderError(code)), state).complete(PROMPT, timeout_s=30)


def succeed(state):
    BudgetedProvider(Provider(Completion("{}", "luna", 10, 2)), state).complete(PROMPT, timeout_s=30)


def test_provider_failure_opt_in_forfeits_one_request_and_keeps_unknown_usage_charged(tmp_path):
    state = budget(tmp_path, **PROVIDER_POLICY)
    provider = Provider(ProviderError("inference_failed"))
    wrapped = BudgetedProvider(provider, state)
    with pytest.raises(ProviderError, match="inference_failed"):
        wrapped.complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="provider_already_failed"):
        wrapped.complete(PROMPT, timeout_s=30)
    state.check()
    summary = state.summary()
    assert provider.calls == 1 and summary["policy"]["schema"] == PROVIDER_FAILURE_SCHEMA
    assert summary["policy"]["max_consecutive_forfeits"] == 3
    assert summary["requests"] == summary["failed"] == summary["unknown_usage"] == 1
    assert summary["active_provider_failure_forfeits"] == 1 and summary["active_terminal_failures"] == 0
    assert summary["active_timeout_forfeits"] == summary["active_http503_forfeits"] == 0
    assert summary["uncertain_reserved_tokens"] == summary["accounted_tokens"] == PROMPT.bytes + 1024
    other = Provider(Completion("{}", "luna", 100, 20))
    BudgetedProvider(other, RunBudget(state.path, model="luna")).complete(PROMPT, timeout_s=30)
    summary = state.summary()
    assert other.calls == 1 and summary["requests"] == 2 and summary["completed"] == 1
    assert summary["accounted_tokens"] == PROMPT.bytes + 1024 + 120
    with sqlite3.connect(state.path.as_uri() + "?mode=ro", uri=True) as database:
        assert database.execute("SELECT status,error,input_tokens,output_tokens FROM requests ORDER BY id").fetchall() == [
            ("failed", "inference_failed", None, None), ("completed", None, 100, 20)]


def test_provider_failure_forfeits_stay_charged_until_the_original_token_cap(tmp_path):
    state = budget(tmp_path, tokens=2500, **PROVIDER_POLICY)
    for code in ("inference_failed", "http_500"):
        forfeit(state, code)
    summary = state.summary()
    assert summary["failed"] == summary["unknown_usage"] == summary["active_provider_failure_forfeits"] == 2
    assert summary["accounted_tokens"] == summary["uncertain_reserved_tokens"] == 2068
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_tokens_exhausted"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == 0 and state.summary()["requests"] == 2


def test_provider_failure_forfeit_does_not_relax_the_request_cap(tmp_path):
    state = budget(tmp_path, requests=1, **PROVIDER_POLICY)
    forfeit(state)
    with pytest.raises(ProviderError, match="run_budget_requests_exhausted"):
        state.check()
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_requests_exhausted"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == 0 and state.summary()["requests"] == 1


@pytest.mark.parametrize("policy", [{}, {"allow_timeout_forfeits": True}, {"allow_http503_forfeits": True},
                                    {"allow_timeout_forfeits": True, "allow_http503_forfeits": True}])
def test_provider_failure_stays_terminal_without_its_policy(tmp_path, policy):
    state = budget(tmp_path, **policy)
    forfeit(state)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()
    summary = state.summary()
    assert summary["active_provider_failure_forfeits"] == 0 and summary["active_terminal_failures"] == 1
    assert "allow_provider_failure_forfeits" not in summary["policy"]
    assert "max_consecutive_forfeits" not in summary["policy"]
    assert summary["policy"]["schema"] != PROVIDER_FAILURE_SCHEMA
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    assert provider.calls == 0


def test_provider_failure_policy_keeps_budget_owned_and_abandoned_failures_terminal(tmp_path):
    state = budget(tmp_path, **PROVIDER_POLICY)
    with pytest.raises(ProviderError, match="run_budget_model_mismatch"):
        BudgetedProvider(Provider(Completion("{}", "another-model", 1, 1)), state).complete(PROMPT, timeout_s=30)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()
    assert state.summary()["active_provider_failure_forfeits"] == 0
    other = budget(tmp_path / "abandoned", **PROVIDER_POLICY)
    request, _ = other.reserve(PROMPT, output_tokens=1024)
    with sqlite3.connect(other.path) as database:
        database.execute("UPDATE requests SET status='abandoned',error='inference_failed' WHERE id=?", (request,))
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        other.check(allow_pending=True)
    assert other.summary()["active_provider_failure_forfeits"] == 0


def _terminal_provider_codes():
    from spellbench.llm.chatgpt import PLAN_ERROR_CODES
    return ["http_401", "http_403", "credentials_expired", *sorted(PLAN_ERROR_CODES)]


@pytest.mark.parametrize("code", _terminal_provider_codes())
def test_account_and_authorization_failures_stay_terminal_under_the_policy(tmp_path, code):
    from spellbench.llm.run_budget import provider_failure_code
    assert provider_failure_code(code) is False
    state = budget(tmp_path, **PROVIDER_POLICY)
    forfeit(state, code)
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()
    assert state.summary()["active_provider_failure_forfeits"] == 0


@pytest.mark.parametrize("code", ["http_429", "http_500", "http_502", "http_504", "inference_failed",
                                  "incomplete_response", "transport_error", "provider_internal_error"])
def test_transient_provider_failures_forfeit_under_the_policy(tmp_path, code):
    state = budget(tmp_path, **PROVIDER_POLICY)
    forfeit(state, code)
    state.check()
    assert state.summary()["active_provider_failure_forfeits"] == 1


def test_forfeit_counters_partition_the_failed_rows(tmp_path):
    state = budget(tmp_path, **{**PROVIDER_POLICY, "max_consecutive_forfeits": 8})
    RunBudget(state.path, model="luna", expected_limits={**PROVIDER_POLICY, "max_consecutive_forfeits": 8}).check()
    for code in ("timeout", "http_503", "inference_failed", "http_429"):
        forfeit(state, code)
    state.check()
    summary = state.summary()
    assert summary["active_terminal_failures"] == 0 and summary["failed"] == 4
    assert summary["active_timeout_forfeits"] == summary["active_http503_forfeits"] == 1
    assert summary["active_provider_failure_forfeits"] == 2
    assert (summary["active_timeout_forfeits"] + summary["active_http503_forfeits"]
            + summary["active_provider_failure_forfeits"]) == summary["failed"]
    assert summary["uncertain_reserved_tokens"] == 4 * (PROMPT.bytes + 1024)


@pytest.mark.parametrize("changes", [
    {"allow_timeout_forfeits": False}, {"allow_http503_forfeits": False},
    {"max_consecutive_forfeits": None}, {"max_consecutive_forfeits": 0}, {"max_consecutive_forfeits": True},
    {"max_consecutive_forfeits": "3"}, {"allow_provider_failure_forfeits": False},
])
def test_create_refuses_an_incomplete_provider_failure_policy(tmp_path, changes):
    settings = {**PROVIDER_POLICY, **changes}
    with pytest.raises(ValueError, match="provider-failure forfeits need"):
        RunBudget.create(tmp_path / "run.sqlite3", model="luna", requests=8, tokens=8000, wall_seconds=60, **settings)
    assert not (tmp_path / "run.sqlite3").exists()


def test_create_refuses_a_non_boolean_provider_failure_policy(tmp_path):
    with pytest.raises(ValueError, match="availability policy must be boolean"):
        RunBudget.create(tmp_path / "run.sqlite3", model="luna", requests=8, tokens=8000, wall_seconds=60,
                         **{**PROVIDER_POLICY, "allow_provider_failure_forfeits": "yes"})
    assert not (tmp_path / "run.sqlite3").exists()


@pytest.mark.parametrize("flags,schema", [({}, "spellbench-llm-run-budget/v1"),
                                          ({"allow_timeout_forfeits": True}, "spellbench-llm-run-budget/v3"),
                                          ({"allow_http503_forfeits": True}, "spellbench-llm-run-budget/v4")])
def test_existing_policies_do_not_gain_the_provider_failure_keys(tmp_path, flags, schema):
    state = budget(tmp_path, **flags)
    policy = json.loads(sqlite_policy(state.path))
    assert policy["schema"] == schema
    assert "allow_provider_failure_forfeits" not in policy and "max_consecutive_forfeits" not in policy
    RunBudget(state.path, model="luna", expected_limits={"allow_provider_failure_forfeits": False,
                                                         "max_consecutive_forfeits": None}).check()


def test_legacy_forfeit_policies_have_no_streak_stop(tmp_path):
    state = budget(tmp_path, allow_timeout_forfeits=True, allow_http503_forfeits=True)
    for code in ("timeout", "http_503", "timeout", "http_503"):
        forfeit(state, code)
    state.check()
    assert state.summary()["forfeit_streak"] is False and state.summary()["policy"]["terminal_error"] is None


@pytest.mark.parametrize("expected", [{"allow_provider_failure_forfeits": False}, {"max_consecutive_forfeits": None},
                                      {"max_consecutive_forfeits": 4}])
def test_provider_failure_policy_must_match_explicit_hosted_expectation(tmp_path, expected):
    state = budget(tmp_path, **PROVIDER_POLICY)
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget(state.path, model="luna", expected_limits={**PROVIDER_POLICY, **expected})
    RunBudget(state.path, model="luna", expected_limits=PROVIDER_POLICY).check()
    legacy = budget(tmp_path / "legacy")
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget(legacy.path, model="luna", expected_limits={"max_consecutive_forfeits": 3})


@pytest.mark.parametrize("ledger,change", [
    ({}, {"schema": "spellbench-llm-run-budget/v5", "allow_provider_failure_forfeits": True}),
    (PROVIDER_POLICY, {"schema": "spellbench-llm-run-budget/v4"}),
    (PROVIDER_POLICY, {"allow_provider_failure_forfeits": False}),
    (PROVIDER_POLICY, {"allow_provider_failure_forfeits": "true"}),
    (PROVIDER_POLICY, {"max_consecutive_forfeits": None}),
    (PROVIDER_POLICY, {"max_consecutive_forfeits": 0}),
    (PROVIDER_POLICY, {"max_consecutive_forfeits": True}),
    (PROVIDER_POLICY, {"allow_timeout_forfeits": False}),
    ({"allow_http503_forfeits": True}, {"max_consecutive_forfeits": 3}),
])
def test_provider_failure_policy_needs_its_schema_and_streak(tmp_path, ledger, change):
    state = budget(tmp_path, **ledger)
    with sqlite3.connect(state.path) as database:
        policy = json.loads(database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0])
        for key, value in change.items():
            if value is None:
                policy.pop(key, None)
            else:
                policy[key] = value
        database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy),))
    with pytest.raises(ProviderError, match="run_budget_unavailable"):
        RunBudget(state.path, model="luna")


def test_a_forfeit_streak_of_any_kind_stops_admission_and_fails_the_budget(tmp_path):
    state = budget(tmp_path, **PROVIDER_POLICY)
    for code in ("timeout", "http_503", "inference_failed"):
        forfeit(state, code)
    assert state.summary()["forfeit_streak"] is True
    provider = Provider(Completion("{}", "luna", 1, 1))
    with pytest.raises(ProviderError, match="run_budget_forfeit_streak"):
        BudgetedProvider(provider, state).complete(PROMPT, timeout_s=30)
    summary = state.summary()
    assert provider.calls == 0 and summary["requests"] == 3
    assert summary["policy"]["terminal_error"] == "hosted_broker_failed" and summary["host_failures"] == 1
    with pytest.raises(ProviderError, match="run_budget_already_failed"):
        state.check()


def test_the_launcher_check_also_trips_the_streak(tmp_path):
    state = budget(tmp_path, **PROVIDER_POLICY)
    for _ in range(3):
        forfeit(state)
    with pytest.raises(ProviderError, match="run_budget_forfeit_streak"):
        check_hosted_budgets(hosted_config(state, extra=PROVIDER_FLAGS))
    assert state.summary()["policy"]["terminal_error"] == "hosted_broker_failed"


def test_a_completed_request_resets_the_streak(tmp_path):
    state = budget(tmp_path, requests=16, tokens=100_000, **PROVIDER_POLICY)
    forfeit(state)
    forfeit(state, "http_503")
    succeed(state)
    forfeit(state, "timeout")
    forfeit(state)
    state.check()
    assert state.summary()["forfeit_streak"] is False
    succeed(state)
    forfeit(state)
    forfeit(state)
    forfeit(state)
    with pytest.raises(ProviderError, match="run_budget_forfeit_streak"):
        state.check()


def test_pending_requests_neither_count_nor_break_the_streak(tmp_path):
    state = budget(tmp_path, **PROVIDER_POLICY)
    forfeit(state)
    forfeit(state)
    pending, _ = state.reserve(PROMPT, output_tokens=1024)
    state.check(allow_pending=True)
    forfeit(state)
    with pytest.raises(ProviderError, match="run_budget_forfeit_streak"):
        state.check(allow_pending=True)
    assert state.summary()["policy"]["terminal_error"] == "hosted_broker_failed"
    assert state.finish(pending, result=Completion("{}", "luna", 1, 1), elapsed_ms=1) is None
    assert state.summary()["pending"] == 0


def test_provider_failure_policy_survives_failed_run_recovery_with_all_usage(tmp_path):
    parent = budget(tmp_path, **PROVIDER_POLICY)
    forfeit(parent)
    parent.fail("hosted_broker_failed")
    before = parent.summary()
    child, _, _ = failed_run_recovery(parent, tmp_path / "successor.sqlite3", tmp_path)
    after = child.summary()
    assert after["policy"]["allow_provider_failure_forfeits"] is True
    assert after["policy"]["max_consecutive_forfeits"] == 3
    assert after["policy"]["schema"] == PROVIDER_FAILURE_SCHEMA
    assert after["unknown_usage"] == 1 and after["accounted_tokens"] == before["accounted_tokens"]
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        RunBudget(child.path, model="luna", expected_limits={"max_consecutive_forfeits": 4})
    forfeit(child, "http_500")
    child.check()
    assert child.summary()["uncertain_reserved_tokens"] == 2 * (PROMPT.bytes + 1024)


def _rebind_continuation_policy(parent, child_path, change):
    """Rewrite the child policy and both continuation markers consistently, so only the
    ancestor policy comparison can notice the change."""
    with sqlite3.connect(child_path) as database:
        policy = json.loads(database.execute("SELECT json FROM policy WHERE id=1").fetchone()[0])
        change(policy)
        database.execute("UPDATE policy SET json=? WHERE id=1", (json.dumps(policy, sort_keys=True),))
    static = {key: value for key, value in policy.items() if key != "terminal_error"}
    for marker in (parent.path.with_name(parent.path.name + ".continuation.json"),
                   child_path.with_name(child_path.name + ".continuation-origin.json")):
        record = json.loads(marker.read_bytes())
        record["policy"] = static
        marker.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")


def _drop_policy(policy):
    del policy["allow_provider_failure_forfeits"], policy["max_consecutive_forfeits"]
    policy["schema"] = "spellbench-llm-run-budget/v4"


def _add_policy(policy):
    policy.update(allow_provider_failure_forfeits=True, max_consecutive_forfeits=3, schema=PROVIDER_FAILURE_SCHEMA)


@pytest.mark.parametrize("parent_flag,change", [
    (True, _drop_policy), (False, _add_policy),
    (True, lambda policy: policy.update(max_consecutive_forfeits=4)),
])
def test_continuation_cannot_drop_add_or_change_the_provider_failure_policy(tmp_path, parent_flag, change):
    flags = PROVIDER_POLICY if parent_flag else {"allow_timeout_forfeits": True, "allow_http503_forfeits": True}
    parent = budget(tmp_path, **flags)
    parent.fail("hosted_broker_failed")
    target = tmp_path / "child.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent), allow_timeout_forfeits=True)
    child = RunBudget(target, model="luna")
    assert child.summary()["policy"].get("allow_provider_failure_forfeits", False) is parent_flag
    child.check()
    _rebind_continuation_policy(parent, target, change)
    with pytest.raises(ProviderError, match="run_budget_continuation_changed"):
        RunBudget(target, model="luna")


@pytest.mark.parametrize("recorded", [True, False])
def test_only_an_authorized_failed_run_increase_may_record_a_provider_failure_enable(tmp_path, recorded):
    parent = budget(tmp_path, allow_timeout_forfeits=True, allow_http503_forfeits=True)
    parent.fail("hosted_broker_failed")
    target = tmp_path / "child.sqlite3"
    RunBudget.continue_qualification(parent.path, target, **continuation_arguments(parent), allow_timeout_forfeits=True)

    def enable(policy):
        _add_policy(policy)
        policy["continuation"]["enable_provider_failure_forfeits"] = recorded
    _rebind_continuation_policy(parent, target, enable)
    with pytest.raises(ProviderError, match="run_budget_continuation_changed"):
        RunBudget(target, model="luna")


@pytest.mark.parametrize("extra", [
    PROVIDER_FLAGS + ("--allow-provider-failure-forfeits",),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits=true", "--max-consecutive-forfeits", "3"),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits=false", "--max-consecutive-forfeits", "3"),
    PROVIDER_FLAGS + ("--max-consecutive-forfeits", "3"),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits", "--max-consecutive-forfeits=3"),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits", "--max-consecutive-forfeits"),
])
def test_launcher_refuses_ambiguous_provider_failure_flags(tmp_path, extra):
    from spellbench.llm.run_budget import qualification_config
    state = budget(tmp_path, **PROVIDER_POLICY)
    with pytest.raises(ProviderError, match="run_budget_ambiguous_command"):
        check_hosted_budgets(hosted_config(state, extra=extra))
    with pytest.raises(ProviderError, match="run_budget_ambiguous_command"):
        qualification_config(hosted_config(state, extra=extra))


@pytest.mark.parametrize("extra", [
    (), ("--allow-http503-forfeits",),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits"),
    ("--allow-http503-forfeits", "--allow-provider-failure-forfeits", "--max-consecutive-forfeits", "4"),
    ("--allow-http503-forfeits", "--max-consecutive-forfeits", "3"),
])
def test_launcher_refuses_a_command_that_disagrees_with_the_ledger(tmp_path, extra):
    state = budget(tmp_path, **PROVIDER_POLICY)
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        check_hosted_budgets(hosted_config(state, extra=extra))


def test_launcher_accepts_only_the_bound_provider_failure_policy(tmp_path):
    from spellbench.llm.run_budget import hosted_inflight_limit, qualification_config
    state = budget(tmp_path, **PROVIDER_POLICY)
    forfeit(state)
    bound = hosted_config(state, extra=PROVIDER_FLAGS)
    check_hosted_budgets(bound)
    assert qualification_config(bound) == bound.to_json()
    assert hosted_inflight_limit(SimpleNamespace(bots=bound.bots, matchups=None)) == 4
    legacy = budget(tmp_path / "legacy", allow_timeout_forfeits=True, allow_http503_forfeits=True)
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        check_hosted_budgets(hosted_config(legacy, extra=PROVIDER_FLAGS))
    with pytest.raises(ProviderError, match="run_budget_limits_mismatch"):
        check_hosted_budgets(hosted_config(legacy, extra=("--allow-http503-forfeits", "--max-consecutive-forfeits", "3")))
    check_hosted_budgets(hosted_config(legacy, extra=("--allow-http503-forfeits",)))


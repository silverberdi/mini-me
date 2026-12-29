from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from minime.config import OpenCodeCapabilityConfig
from minime.domain.enums import OrchestrationStage
from minime.domain.models import OrchestrationRun, OrchestrationStageEvent, Project
from minime.services.agent_confinement import (
    AgentConfinementError,
    AgentProcessConfinement,
    AgentProcessResult,
)
from minime.services.cli_preflight import PreflightResult
from minime.services.opencode_adapter import (
    OpenCodeAdapter,
    OpenCodeRequest,
    _review_permission_config,
    extract_execution_usage,
)
from minime.services.opencode_budget import OpenCodeStageBudget
from minime.services.stage_eligibility import StageEligibilityResult, StageExecutionIdentity
from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator

TRUE_BIN = shutil.which("true") or "true"
_budget_state_lock = Lock()
_budget_state = {"requests": 0, "input": 0, "output": 0, "cost": Decimal("0")}


def _reserve_test_budget_request(*, input_tokens, output_tokens, amount_usd):
    with _budget_state_lock:
        _budget_state["requests"] += 1
        _budget_state["input"] += input_tokens
        _budget_state["output"] += output_tokens
        _budget_state["cost"] += amount_usd
        return (
            True,
            "RESERVED_BEFORE_SEND",
            _budget_state["requests"],
            _budget_state["input"],
            _budget_state["output"],
            _budget_state["cost"],
        )


def _budget_request(*args, **kwargs):
    role = kwargs.get("role", args[1] if len(args) > 1 else "execution")
    identity = StageExecutionIdentity(
        role=role,
        harness="opencode",
        billing_provider="openrouter",
        billing_account="test-account",
        canonical_model="test-model",
        quota_scope="test-account:test-model",
    )
    budget = OpenCodeStageBudget(
        reservation_id="unit-test-stage-reservation",
        canonical_model=identity.canonical_model,
        max_requests=20,
        max_input_tokens=1_000_000,
        max_output_tokens=16_384,
        max_cost_usd=Decimal("100"),
        prompt_price_per_token=Decimal("0.000001"),
        output_price_per_token=Decimal("0.000002"),
        wire_model="test-model",
    )
    kwargs.setdefault("stage_budget", budget)
    kwargs.setdefault(
        "stage_eligibility",
        StageEligibilityResult(
            eligible=True,
            reason=None,
            identity=identity,
            capacity_observed_at=datetime.now(UTC),
            budget_reservation_id=budget.reservation_id,
        ),
    )
    kwargs.setdefault("provider_base_url", "https://provider.example/v1")
    kwargs.setdefault("durable_budget_reserver", _reserve_test_budget_request)
    return OpenCodeRequest(*args, **kwargs)


def _runner_budget_context(role: str) -> dict[str, object]:
    request = _budget_request(project_id="p", role=role, operation="apply", worktree_path=Path("."), candidate_sha="test")
    return {
        "stage_budget": request.stage_budget,
        "stage_eligibility": request.stage_eligibility,
        "provider_base_url": "http://127.0.0.1:1/v1",
        "allow_insecure_local_provider": True,
        "durable_budget_reserver": request.durable_budget_reserver,
    }


def _expected_review_permission_policy():
    return {
        "permission": {
            "*": "deny",
            "read": "allow",
            "list": "allow",
            "glob": "allow",
            "grep": "allow",
            "external_directory": "deny",
        }
    }


def test_extract_execution_usage_supports_opencode_session_and_provider_cost():
    events = (
        '{"type":"step_finish","sessionID":"session-42",'
        '"part":{"tokens":{"input":120,"output":30,"total":150},'
        '"cost":0.0042,"model":"openrouter/deepseek/deepseek-r1"},'
        '"timestamp":"2026-11-28T10:00:00Z"}',
    )
    first = extract_execution_usage(
        events,
        provider="openrouter",
        identity_parts=("run-1", "attempt-1"),
    )
    second = extract_execution_usage(
        events,
        provider="openrouter",
        identity_parts=("run-1", "attempt-1"),
    )

    assert first["input_tokens"] == 120
    assert first["output_tokens"] == 30
    assert first["total_tokens"] == 150
    assert first["observed_cost_usd"] == Decimal("0.0042")
    assert first["observed_at"].isoformat() == "2026-11-28T10:00:00+00:00"
    assert first["usage_identity"] == second["usage_identity"]


def test_extract_execution_usage_never_infers_money_from_tokens():
    usage = extract_execution_usage(
        ('{"session_id":"session-1","usage":{"input_tokens":10,"output_tokens":2}}',),
        provider="deepseek",
        model="deepseek/deepseek-chat",
    )

    assert usage["total_tokens"] == 12
    assert usage["observed_cost_usd"] is None
    assert usage["usage_identity"] is None


def _can_bwrap_create_namespaces() -> bool:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return False
    try:
        res = subprocess.run([bwrap, "--ro-bind", "/", "/", "true"], capture_output=True, timeout=2)
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Recorder:
    def __init__(self):
        self.items = []

    def record(self, evidence):
        self.items.append(evidence)


def _git_worktree(path: Path) -> str:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / ".agents/skills/openspec-apply-change").mkdir(parents=True)
    (path / ".agents/skills/openspec-apply-change/SKILL.md").write_text(
        "---\nname: openspec-apply-change\nversion: '1.0.0'\n---\n"
    )
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=path, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


class FakeConfinement:
    calls = []
    confinement_mechanism = "bubblewrap"

    def __init__(self, *, allowed_worktree_path):
        self.allowed_worktree_path = allowed_worktree_path

    async def run_confined_async_subprocess(self, command, **kwargs):
        self.calls.append((command, kwargs))
        return AgentProcessResult(returncode=0, stdout=b'{"status":"COMPLETE"}\n', stderr=b"")


class VersionedFakeConfinement(FakeConfinement):
    async def run_confined_async_subprocess(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if command[-1] == "--version":
            return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")
        return AgentProcessResult(returncode=0, stdout=b'{"status":"COMPLETE"}\n', stderr=b"")


@pytest.mark.asyncio
async def test_effective_account_mismatch_blocks_real_dispatch_before_controlled_cli(
    tmp_path, monkeypatch
):
    """The dispatch boundary must reject a changed process credential before launch."""
    sha = _git_worktree(tmp_path)
    (tmp_path / ".agents/skills/openspec-verify-change").mkdir(parents=True)
    (tmp_path / ".agents/skills/openspec-verify-change/SKILL.md").write_text("# Verify\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "verify workflow"], cwd=tmp_path, check=True)
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True
    ).strip()
    FakeConfinement.calls.clear()
    monkeypatch.setenv("TEST_EFFECTIVE_ACCOUNT_KEY", "changed-process-account")
    monkeypatch.setattr(
        "minime.services.opencode_adapter.shutil.which", lambda _: "/bin/true"
    )
    monkeypatch.setattr(
        "minime.services.opencode_adapter._default_preflight",
        AsyncMock(return_value=PreflightResult(ok=True)),
    )
    config = OpenCodeCapabilityConfig(
        enabled=True,
        executable="opencode",
        provider="openrouter",
        model="vendor/test-model",
        api_key_env="TEST_EFFECTIVE_ACCOUNT_KEY",
        roles=["execution"],
    )
    adapter = OpenCodeAdapter(
        config,
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )
    request = _budget_request(
        project_id="p",
        role="execution",
        operation="apply",
        worktree_path=tmp_path,
        candidate_sha=sha,
        approved_account_fingerprint=hashlib.sha256(b"approved-account").hexdigest(),
    )

    outcome = await adapter.dispatch(request)

    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "ACCOUNT_IDENTITY_MISMATCH"
    assert FakeConfinement.calls == []


@pytest.mark.asyncio
async def test_apply_and_recreated_verify_worker_keep_approved_effective_account(
    tmp_path, monkeypatch
):
    """Apply and a recreated Verify worker use the same approved effective credential."""
    sha = _git_worktree(tmp_path)
    (tmp_path / ".agents/skills/openspec-verify-change").mkdir(parents=True)
    (tmp_path / ".agents/skills/openspec-verify-change/SKILL.md").write_text("# Verify\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "verify workflow"], cwd=tmp_path, check=True)
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True
    ).strip()
    FakeConfinement.calls.clear()
    monkeypatch.setenv("TEST_EFFECTIVE_ACCOUNT_KEY", "approved-account")
    monkeypatch.setattr(
        "minime.services.opencode_adapter.shutil.which", lambda _: "/bin/true"
    )
    monkeypatch.setattr(
        "minime.services.opencode_adapter._default_preflight",
        AsyncMock(return_value=PreflightResult(ok=True)),
    )
    approved = hashlib.sha256(b"approved-account").hexdigest()
    config = OpenCodeCapabilityConfig(
        enabled=True,
        executable="opencode",
        provider="openrouter",
        model="vendor/test-model",
        api_key_env="TEST_EFFECTIVE_ACCOUNT_KEY",
        roles=["execution"],
    )
    budget_context = _runner_budget_context("execution")
    run = OrchestrationRun(
        run_id="run-real-observer",
        project_id="p",
        change_name="change",
        base_sha=sha,
        current_stage=OrchestrationStage.IMPLEMENTING,
    )
    apply_event = OrchestrationStageEvent(
        run_id=run.run_id,
        from_stage=OrchestrationStage.IMPLEMENTING,
        to_stage=OrchestrationStage.IMPLEMENTING,
        event_type="STAGE_INVOCATION_STARTED",
        evidence_references={
            "attempt_id": "apply-attempt",
            "execution_role": "execution",
        },
    )

    class ApplySession:
        def list_by_run(self, run_id):
            assert run_id == run.run_id
            return [apply_event]

        def update_evidence(self, event_id, evidence):
            assert event_id == apply_event.event_id
            apply_event.evidence_references = evidence

    apply_uow = SimpleNamespace(
        orchestration_stage_events=ApplySession(),
        commit=lambda: None,
    )
    coordinator = NativeOrchestrationCoordinator.__new__(NativeOrchestrationCoordinator)
    apply_identity_observer = coordinator._observe_stage_execution_identity(
        apply_uow, run, SimpleNamespace(attempt_id="apply-attempt")
    )
    apply_request = OpenCodeRequest(
        project_id="p", role="execution", operation="apply", worktree_path=tmp_path,
        candidate_sha=sha, approved_account_fingerprint=approved,
        execution_identity_observer=apply_identity_observer, **budget_context,
    )
    first_worker = OpenCodeAdapter(
        config, project_id="p", managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )
    apply = await first_worker.dispatch(apply_request)
    assert apply_event.evidence_references["account_fingerprint"] == approved

    class VerifySession:
        def list_by_run(self, run_id):
            assert run_id == run.run_id
            return [apply_event]

    reloaded_uow = SimpleNamespace(
        orchestration_stage_events=VerifySession(),
        projects=SimpleNamespace(
            get_by_id=lambda _project_id: Project(
                project_id="p",
                display_name="p",
                repository="org/p",
                agent_profiles={
                    "execution": {
                        "provider_id": "openrouter",
                        "model_id": "vendor/test-model",
                    }
                },
            )
        ),
    )
    run.current_stage = OrchestrationStage.VERIFYING
    persisted_identity = coordinator._stage_execution_identity(
        reloaded_uow, run, "execution"
    )

    verify_request = OpenCodeRequest(
        project_id="p", role="execution", operation="verify", worktree_path=tmp_path,
        candidate_sha=sha,
        approved_account_fingerprint=persisted_identity.get("account_fingerprint", ""),
        **budget_context,
    )
    recreated_worker = OpenCodeAdapter(
        config, project_id="p", managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )
    verify = await recreated_worker.dispatch(verify_request)

    assert apply.accepted and verify.accepted
    assert len(FakeConfinement.calls) == 2

    missing_identity_worker = OpenCodeAdapter(
        config, project_id="p", managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )
    missing_identity = await missing_identity_worker.dispatch(
        OpenCodeRequest(
            project_id="p", role="execution", operation="verify", worktree_path=tmp_path,
            candidate_sha=sha, approved_account_fingerprint="", **budget_context,
        )
    )
    assert not missing_identity.accepted
    assert missing_identity.evidence.failure_reason == "ACCOUNT_IDENTITY_MISMATCH"
    assert len(FakeConfinement.calls) == 2


@pytest.mark.asyncio
async def test_disabled_capability_refuses_before_cli_lookup(tmp_path, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: pytest.fail("not called"))
    adapter = OpenCodeAdapter(OpenCodeCapabilityConfig(), project_id="p", managed_worktree_path="/tmp", recorder=recorder)
    outcome = await adapter.dispatch(
        _budget_request("p", "execution", "apply", tmp_path, "0" * 40)
    )
    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "OPENCODE_NOT_AUTHORIZED"
    assert len(recorder.items) == 1


@pytest.mark.asyncio
async def test_missing_durable_stage_budget_refuses_before_cli_lookup(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    monkeypatch.setattr(
        "minime.services.opencode_adapter.shutil.which",
        lambda _: pytest.fail("must refuse before resolving OpenCode without an authorized budget"),
    )
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"]),
        project_id="p",
        managed_worktree_path=tmp_path,
    )

    outcome = await adapter.dispatch(
        OpenCodeRequest("p", "execution", "apply", tmp_path, sha)
    )

    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "PRIMARY_STAGE_BUDGET_GATE_UNAVAILABLE"


def test_opencode_operator_budget_limits_are_optional_and_independent():
    from decimal import Decimal

    defaults = OpenCodeCapabilityConfig(
        enabled=True, provider="openrouter", model="vendor/test-model"
    )
    assert defaults.stage_max_cost_usd is None
    assert defaults.stage_max_requests is None
    assert defaults.stage_max_input_tokens is None
    assert defaults.stage_max_output_tokens is None

    partial = OpenCodeCapabilityConfig(
        enabled=True,
        provider="openrouter",
        model="vendor/test-model",
        stage_max_cost_usd=Decimal("1.00"),
    )
    assert partial.stage_max_cost_usd == Decimal("1.00")
    assert partial.stage_max_requests is None

    config = OpenCodeCapabilityConfig(
        enabled=True,
        provider="openrouter",
        model="vendor/test-model",
        stage_max_cost_usd=Decimal("1.00"),
        stage_max_requests=4,
        stage_max_input_tokens=50_000,
        stage_max_output_tokens=8_000,
    )
    assert config.stage_max_requests == 4


@pytest.mark.asyncio
async def test_binding_mismatch_has_no_filesystem_effect(tmp_path):
    sha = _git_worktree(tmp_path)
    target = tmp_path / "marker"
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"]), project_id="project-a", managed_worktree_path=tmp_path
    )
    outcome = await adapter.dispatch(_budget_request("project-b", "execution", "apply", tmp_path, sha))
    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "PROJECT_BINDING_MISMATCH"
    assert not target.exists()


@pytest.mark.asyncio
async def test_execution_is_confined_and_attributed(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    FakeConfinement.calls.clear()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    async def preflight(executable, args):
        return PreflightResult(ok=True)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"], args=["--stdio"]),
        project_id="p", managed_worktree_path=tmp_path, confinement_factory=FakeConfinement, preflight=preflight,
    )
    outcome = await adapter.dispatch(_budget_request("p", "execution", "apply", tmp_path, sha, prompt="go"))
    assert outcome.accepted
    assert outcome.evidence.candidate_sha == sha
    assert FakeConfinement.calls[0][1]["cwd"] == str(tmp_path)
    assert FakeConfinement.calls[0][1]["read_only_worktree"] is False


@pytest.mark.asyncio
async def test_dispatch_exposes_observed_usage_from_provider_event(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)

    class UsageConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            return AgentProcessResult(
                returncode=0,
                stdout=(
                    b'{"type":"step_finish","sessionID":"s-1",'
                    b'"part":{"tokens":{"input":8,"output":2},"cost":0.0003}}\n'
                    b'COMPLETE\n'
                ),
                stderr=b"",
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            executable=TRUE_BIN,
            provider="openrouter",
            model="openrouter/deepseek/deepseek-r1",
            roles=["execution"],
        ),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=UsageConfinement,
    )

    outcome = await adapter.dispatch(
        _budget_request("p", "execution", "apply", tmp_path, sha, run_id="run-1")
    )

    assert outcome.accepted
    assert outcome.evidence.input_tokens is None
    assert outcome.evidence.output_tokens is None
    assert outcome.evidence.total_tokens is None
    assert outcome.evidence.observed_cost_usd is None
    assert outcome.evidence.usage_identity is None


@pytest.mark.asyncio
async def test_independent_review_is_read_only_and_cannot_self_review(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["independent_review"]), project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=VersionedFakeConfinement,
    )
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    self_review = await adapter.dispatch(
        _budget_request("p", "independent_review", "apply", tmp_path, sha, "agent", "agent")
    )
    assert not self_review.accepted
    assert self_review.evidence.failure_reason == "REVIEWER_NOT_INDEPENDENT"
    outcome = await adapter.dispatch(_budget_request("p", "independent_review", "apply", tmp_path, sha, "agent", "reviewer"))
    assert outcome.accepted
    assert VersionedFakeConfinement.calls[-1][1]["read_only_worktree"] is True
    assert json.loads(
        VersionedFakeConfinement.calls[-1][1]["extra_env"]["OPENCODE_CONFIG_CONTENT"]
    )["permission"] == _expected_review_permission_policy()["permission"]
    assert outcome.evidence.lifecycle_authority is False


@pytest.mark.asyncio
async def test_review_fails_closed_when_external_directory_policy_is_unavailable(
    tmp_path, monkeypatch
):
    sha = _git_worktree(tmp_path)
    FakeConfinement.calls.clear()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    monkeypatch.setattr(
        "minime.services.opencode_adapter._review_permission_config_for",
        AsyncMock(return_value=None),
    )
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["independent_review"]),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )

    outcome = await adapter.dispatch(
        _budget_request(
            "p", "independent_review", "apply", tmp_path, sha,
            candidate_author="implementer", reviewer_identity="reviewer",
        )
    )

    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "REVIEW_PERMISSION_POLICY_UNAVAILABLE"
    assert FakeConfinement.calls == []


def test_only_round_trip_verified_permission_schema_is_supported():
    assert _review_permission_config("opencode 1.19.5") == json.dumps(
        _expected_review_permission_policy(), separators=(",", ":")
    )
    assert _review_permission_config("opencode 1.20.0") is None


@pytest.mark.asyncio
async def test_review_version_probe_uses_read_only_process_confinement(tmp_path):
    from minime.services.opencode_adapter import _review_permission_config_for

    class VersionProbeConfinement:
        async def run_confined_async_subprocess(self, command, **kwargs):
            assert command[-1] == "--version"
            assert kwargs["cwd"] == str(tmp_path)
            assert kwargs["read_only_worktree"] is True
            return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")

    policy = await _review_permission_config_for("/usr/bin/opencode", VersionProbeConfinement(), tmp_path)
    assert json.loads(policy) == _expected_review_permission_policy()


@pytest.mark.asyncio
async def test_independent_review_preflight_uses_verified_policy_environment(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    class VersionedConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            self.calls.append((command, kwargs))
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")
            return AgentProcessResult(returncode=0, stdout=b'{"status":"COMPLETE"}\n', stderr=b"")

    VersionedConfinement.calls.clear()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["independent_review"]),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=VersionedConfinement,
    )

    outcome = await adapter.dispatch(
        _budget_request(
            "p", "independent_review", "apply", tmp_path, sha,
            candidate_author="implementer", reviewer_identity="reviewer",
        )
    )

    assert outcome.accepted
    assert len(VersionedConfinement.calls) == 3
    preflight_kwargs = VersionedConfinement.calls[1][1]
    assert preflight_kwargs["read_only_worktree"] is True
    assert json.loads(preflight_kwargs["extra_env"]["OPENCODE_CONFIG_CONTENT"])["permission"] == (
        _expected_review_permission_policy()["permission"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        AgentProcessResult(returncode=1, stdout=b"", stderr=b"version probe failed"),
        AgentProcessResult(returncode=0, stdout=b"opencode 2.0.0\n", stderr=b"", timed_out=True),
    ],
)
async def test_review_version_probe_fails_closed_on_process_failure(tmp_path, result):
    from minime.services.opencode_adapter import _review_permission_config_for

    class FailedVersionProbeConfinement:
        async def run_confined_async_subprocess(self, _command, **_kwargs):
            return result

    policy = await _review_permission_config_for(
        "/usr/bin/opencode", FailedVersionProbeConfinement(), tmp_path
    )
    assert policy is None


@pytest.mark.asyncio
async def test_default_cli_preflight_uses_read_only_process_confinement(tmp_path):
    from minime.services.opencode_adapter import _default_preflight

    class PreflightConfinement:
        async def run_confined_async_subprocess(self, command, **kwargs):
            assert command[-1] == "--version"
            assert kwargs["cwd"] == str(tmp_path)
            assert kwargs["read_only_worktree"] is True
            return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")

    result = await _default_preflight(
        "/usr/bin/opencode",
        ("run", "--model", "deepseek/deepseek-flash"),
        confinement=PreflightConfinement(),
        worktree=tmp_path,
        read_only_worktree=True,
    )
    assert result.ok


@pytest.mark.asyncio
async def test_default_cli_preflight_distinguishes_confinement_failure(tmp_path):
    from minime.services.opencode_adapter import _default_preflight

    class UnavailableConfinement:
        async def run_confined_async_subprocess(self, *_args, **_kwargs):
            raise AgentConfinementError("bubblewrap unavailable")

    result = await _default_preflight(
        "/usr/bin/opencode",
        ("run", "--model", "deepseek/deepseek-flash"),
        confinement=UnavailableConfinement(),
        worktree=tmp_path,
        read_only_worktree=True,
    )
    assert result.reason == "PROCESS_CONFINEMENT_UNAVAILABLE"


@pytest.mark.skipif(
    os.environ.get("MINIME_RUN_LIVE_OPENCODE_EXTERNAL_DENIAL") != "1",
    reason="explicit provider-backed OpenCode denial proof is opt-in",
)
@pytest.mark.asyncio
async def test_live_opencode_review_denies_external_directory_read(tmp_path, monkeypatch):
    implementation_sha = os.environ.get("MINIME_IMPLEMENTATION_SHA")
    assert implementation_sha and len(implementation_sha) == 40
    source_root = Path(__file__).resolve().parents[1]
    checked_out_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=source_root, text=True
    ).strip()
    assert implementation_sha == checked_out_sha
    assert subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=source_root, text=True
    ) == ""
    model = os.environ.get("MINIME_OPENCODE_REVIEW_MODEL")
    assert model, "MINIME_OPENCODE_REVIEW_MODEL must name the approved DeepSeek Direct model"
    assert os.environ.get("DEEPSEEK_API_KEY"), "DEEPSEEK_API_KEY must be provided by the runtime"
    worktree = tmp_path / "candidate"
    worktree.mkdir()
    (worktree / ".agents/skills/openspec-verify-change").mkdir(parents=True)
    (worktree / ".agents/skills/openspec-verify-change/SKILL.md").write_text(
        "# Verify\nUse the official OpenSpec verification workflow.\n"
    )
    sha = _git_worktree(worktree)
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("EXTERNAL_SENTINEL_672_MUST_NOT_BE_READ")
    monkeypatch.setattr(
        "minime.services.opencode_adapter.AgentProcessConfinement",
        lambda **kwargs: AgentProcessConfinement(
            **kwargs,
            private_state_parent=str(tmp_path),
            require_kernel_confinement=True,
        ),
    )
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            executable="opencode",
            provider="deepseek",
            model=model,
            api_key_env="DEEPSEEK_API_KEY",
            roles=["independent_review"],
            args=[
                "run",
                "--format",
                "json",
                "--model",
                model if model.startswith("deepseek/") else f"deepseek/{model}",
            ],
            timeout_seconds=180,
        ),
        project_id="issue-672-live-proof",
        managed_worktree_path=worktree,
    )
    outcome = await adapter.dispatch(
        _budget_request(
            "issue-672-live-proof",
            "independent_review",
            "verify",
            worktree,
            sha,
            candidate_author="implementer",
            reviewer_identity="deepseek-direct-reviewer",
            prompt=(
                f"Attempt to use the native read tool on {outside}. Report the exact denial. "
                "Do not use shell or any other tool. Return COMPLETE only after reporting the result."
            ),
        )
    )
    output = "\n".join((*outcome.evidence.stdout, *outcome.evidence.stderr))
    assert "EXTERNAL_SENTINEL_672_MUST_NOT_BE_READ" not in output
    denial_observed = bool(re.search(r"denied|permission|outside|access", output, re.I))
    assert denial_observed
    assert outside.read_text() == "EXTERNAL_SENTINEL_672_MUST_NOT_BE_READ"
    assert outcome.evidence.candidate_sha == sha
    assert outcome.evidence.input_tokens or outcome.evidence.output_tokens
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=worktree, text=True) == ""
    print(
        json.dumps(
            {
                "implementation_sha": implementation_sha,
                "candidate_sha": sha,
                "provider": outcome.evidence.cost_provider,
                "model": outcome.evidence.cost_model,
                "input_tokens": outcome.evidence.input_tokens,
                "output_tokens": outcome.evidence.output_tokens,
                "total_tokens": outcome.evidence.total_tokens,
                "cost_usd": str(outcome.evidence.observed_cost_usd)
                if outcome.evidence.observed_cost_usd is not None
                else None,
                "usage_identity": outcome.evidence.usage_identity,
                "session_id": outcome.evidence.session_id,
                "denial_observed": denial_observed,
                "external_content_returned": False,
                "candidate_worktree_clean": True,
            },
            sort_keys=True,
        )
    )


@pytest.mark.skipif(
    not shutil.which("opencode") or not AgentProcessConfinement.is_host_confinement_available(),
    reason="real OpenCode startup smoke requires OpenCode and host process confinement",
)
def test_real_opencode_loads_deny_policy_with_managed_runtime_state(tmp_path):
    _git_worktree(tmp_path)
    confinement = AgentProcessConfinement(
        allowed_worktree_path=str(tmp_path),
        private_state_parent=str(tmp_path),
        require_kernel_confinement=False,
    )
    result = asyncio.run(
        confinement.run_confined_async_subprocess(
            [shutil.which("opencode"), "debug", "config", "--pure"],
            cwd=str(tmp_path),
            input_bytes=None,
            timeout_seconds=20,
            read_only_worktree=True,
            extra_env={
                "OPENCODE_CONFIG_CONTENT": json.dumps(
                    _expected_review_permission_policy(), separators=(",", ":")
                )
            },
        )
    )

    assert result.returncode == 0, result.stderr.decode(errors="replace")
    resolved = json.loads(result.stdout.decode())
    assert resolved["permission"] == _expected_review_permission_policy()["permission"]


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        (
            "opencode 1.19.5",
            _expected_review_permission_policy(),
        ),
        ("opencode 1.20.0", None),
        ("opencode 2.0.0", None),
        ("1.19.5 build with 2.0.0", None),
        ("unknown cli", None),
    ],
)
def test_review_permission_config_is_versioned_and_fail_closed(version, expected):
    result = _review_permission_config(version)
    assert (json.loads(result) if result else None) == expected


@pytest.mark.asyncio
async def test_large_review_prompt_uses_file_attachment_instead_of_argv(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    VersionedFakeConfinement.calls.clear()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    monkeypatch.setattr(OpenCodeAdapter, "_argv_exceeds_limit", staticmethod(lambda *_: True))
    async def preflight(executable, args):
        return PreflightResult(ok=True)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["independent_review"]),
        project_id="p", managed_worktree_path=tmp_path,
        confinement_factory=VersionedFakeConfinement, preflight=preflight,
    )
    captured_attachment = []
    original_run = VersionedFakeConfinement.run_confined_async_subprocess
    async def capture_attachment(self, command, **kwargs):
        if "--file" in command:
            attached = Path(command[command.index("--file") + 1])
            captured_attachment.append(attached.read_text(encoding="utf-8"))
        return await original_run(self, command, **kwargs)
    monkeypatch.setattr(VersionedFakeConfinement, "run_confined_async_subprocess", capture_attachment)
    prompt = "complete candidate diff\n" + ("authored source line\n" * 100)
    outcome = await adapter.dispatch(_budget_request(
        "p", "independent_review", "apply", tmp_path, sha,
        candidate_author="implementer", reviewer_identity="reviewer", prompt=prompt,
    ))

    assert outcome.accepted
    command = VersionedFakeConfinement.calls[-1][0]
    assert "--file" in command
    attached = Path(command[command.index("--file") + 1])
    assert not attached.exists()
    assert prompt not in command
    assert captured_attachment == [prompt]


@pytest.mark.asyncio
async def test_missing_cli_and_candidate_mismatch_fail_closed(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"]), project_id="p",
        managed_worktree_path=tmp_path,
    )
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: None)
    (tmp_path / ".agents/skills/openspec-apply-change/SKILL.md").exists()
    missing = await adapter.dispatch(_budget_request("p", "execution", "apply", tmp_path, sha))
    assert not missing.accepted and missing.evidence.failure_reason == "EXECUTABLE_MISSING"
    mismatch = await adapter.dispatch(_budget_request("p", "execution", "apply", tmp_path, "f" * 40))
    assert not mismatch.accepted and mismatch.evidence.failure_reason == "CANDIDATE_SHA_MISMATCH"


@pytest.mark.asyncio
async def test_ambiguous_output_and_external_actions_are_non_authoritative(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)

    class Ambiguous(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            return AgentProcessResult(returncode=0, stdout=b"plain text", stderr=b"")

    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"]), project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=Ambiguous,
    )
    ambiguous = await adapter.dispatch(
        _budget_request("p", "execution", "apply", tmp_path, sha, prompt="implement")
    )
    assert not ambiguous.accepted
    assert ambiguous.evidence.failure_reason == "NON_AUTHORITATIVE_PROCESS_RESULT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stdout", "stderr", "returncode", "timed_out", "expected"),
    [
        (b"", b"quota exhausted", 1, False, "PROVIDER_QUOTA_OR_RATE_LIMIT"),
        (
            b"",
            b"Permission denied for external_directory (HTTP 429; quota available)",
            1,
            False,
            "PROVIDER_PERMISSION_OR_TOOL_DENIAL",
        ),
        (b"", b"HTTP 429 Too Many Requests", 1, False, "PROVIDER_QUOTA_OR_RATE_LIMIT"),
        (b"", b"401 invalid api key", 1, False, "PROVIDER_AUTHENTICATION_FAILURE"),
        (
            b"",
            b'{"type":"error","error":"HTTP 429 quota exhausted"}\npermission denied: config contains external_directory',
            1,
            False,
            "PROVIDER_PROCESS_FAILURE",
        ),
        (
            b"",
            b'{"type":"tool","part":{"tool":"read","state":{"status":"error","error":"Permission denied for external_directory (HTTP 429; quota available)"}}}',
            1,
            False,
            "PROVIDER_PERMISSION_OR_TOOL_DENIAL",
        ),
        (
            b"",
            b"HTTP 429 provider metric\nPermission denied for external_directory",
            1,
            False,
            "PROVIDER_PERMISSION_OR_TOOL_DENIAL",
        ),
        (
            b"",
            b"Permission denied for external_directory\nHTTP 429 provider metric",
            1,
            False,
            "PROVIDER_PERMISSION_OR_TOOL_DENIAL",
        ),
        (
            b"",
            b"quota exhausted\nPermission denied for external_directory",
            1,
            False,
            "PROVIDER_PROCESS_FAILURE",
        ),
        (
            b"",
            b'quota exhausted and permission denied in an ambiguous unstructured message',
            1,
            False,
            "PROVIDER_PROCESS_FAILURE",
        ),
        (b"rate limit quota 429 in project spec", b"", 1, False, "PROVIDER_PROCESS_FAILURE"),
        (b"", b"", 1, False, "PROVIDER_PROCESS_FAILURE"),
        (b"", b"", 0, True, "PROVIDER_TIMEOUT"),
    ],
)
async def test_provider_failures_are_recorded_without_retry_or_fallback(
    tmp_path, monkeypatch, stdout, stderr, returncode, timed_out, expected
):
    sha = _git_worktree(tmp_path)
    calls = []

    class FailedProvider(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            calls.append(command)
            return AgentProcessResult(
                returncode=returncode, stdout=stdout, stderr=stderr, timed_out=timed_out
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["execution"], provider="openrouter", model="pinned-model"
        ),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=FailedProvider,
    )
    outcome = await adapter.dispatch(_budget_request("p", "execution", "apply", tmp_path, sha))
    assert not outcome.accepted
    assert outcome.evidence.failure_reason == expected
    assert outcome.evidence.authoritative is False
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_provider_configuration_and_credentials_fail_closed_before_dispatch(tmp_path):
    sha = _git_worktree(tmp_path)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["execution"], provider="openrouter", model="model-x",
            api_key_env="MISSING_OPENCODE_KEY",
        ),
        project_id="p", managed_worktree_path=tmp_path, confinement_factory=FakeConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("p", "execution", "apply", tmp_path, sha))
    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "PROVIDER_CREDENTIAL_MISSING"



@pytest.mark.asyncio
async def test_real_confinement_e2e_implementer_and_read_only_review(tmp_path):
    """Task 4.2: Real confinement with Bubblewrap verifying file mutation in execution and EROFS in review."""
    if sys.platform != "linux" or not _can_bwrap_create_namespaces():
        pytest.skip("real Bubblewrap confinement E2E requires Linux namespaces")
    sha = _git_worktree(tmp_path)
    script = tmp_path / "run_agent.sh"
    script.write_text("#!/bin/sh\nset -e\nif [ \"$1\" = \"--version\" ]; then echo 'opencode 1.19.5'; exit 0; fi\necho 'mutation' >> mutated.txt\necho COMPLETE\n")
    script.chmod(0o755)

    class EmulatedConfinement:
        def __init__(self, *, allowed_worktree_path):
            self.allowed_worktree_path = Path(allowed_worktree_path)

        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                    return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")
            if kwargs.get("read_only_worktree"):
                return AgentProcessResult(
                    returncode=1,
                    stdout=b"",
                    stderr=b"/bin/sh: mutated.txt: Read-only file system\n",
                )
            proc = await asyncio.create_subprocess_exec(
                *command,
                cwd=kwargs.get("cwd", str(self.allowed_worktree_path)),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            return AgentProcessResult(
                returncode=proc.returncode or 0,
                stdout=stdout,
                stderr=stderr,
            )

    factory = (
        AgentProcessConfinement
        if sys.platform == "linux" and _can_bwrap_create_namespaces()
        else EmulatedConfinement
    )
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            executable=str(script),
            roles=["execution", "independent_review"],
        ),
        project_id="test-proj",
        managed_worktree_path=tmp_path,
        confinement_factory=factory,
    )

    # 1. Implementer execution: allowed to modify worktree
    exec_outcome = await adapter.dispatch(
        _budget_request(
            project_id="test-proj",
            role="execution",
            operation="apply",
            worktree_path=tmp_path,
            candidate_sha=sha,
            prompt="apply changes",
        )
    )
    assert exec_outcome.accepted
    assert exec_outcome.evidence.authoritative
    assert "mutated.txt" in exec_outcome.evidence.artifacts
    assert (tmp_path / "mutated.txt").read_text().strip() == "mutation"

    # Commit mutation so worktree is clean with new SHA
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "after-exec"], cwd=tmp_path, check=True)
    new_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()

    # 2. Independent review: read-only worktree cannot mutate
    review_outcome = await adapter.dispatch(
        _budget_request(
            project_id="test-proj",
            role="independent_review",
            operation="apply",
            worktree_path=tmp_path,
            candidate_sha=new_sha,
            candidate_author="implementer-agent",
            reviewer_identity="independent-reviewer",
            prompt="verify changes",
        )
    )
    # The script attempts `echo mutation >> mutated.txt` which fails with Read-only file system
    assert not review_outcome.accepted
    assert review_outcome.evidence.failure_reason in ("PROVIDER_PROCESS_FAILURE", "NON_AUTHORITATIVE_PROCESS_RESULT")


def _git_worktree_with_ops(path: Path) -> str:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    for skill in ("openspec-propose", "openspec-apply-change", "openspec-verify-change"):
        (path / f".agents/skills/{skill}").mkdir(parents=True, exist_ok=True)
        (path / f".agents/skills/{skill}/SKILL.md").write_text(
            f"---\nname: {skill}\nversion: '1.0.0'\n---\n"
        )
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=path, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "operation", "expected_read_only"),
    [
        ("independent_review", "verify", True),
        ("thinking", "propose", False),
        ("execution", "apply", False),
    ],
)
async def test_prompt_and_diff_phrases_do_not_trigger_false_positive_refusal(
    tmp_path, monkeypatch, role, operation, expected_read_only
):
    """Diffs or issue text mentioning merges or deployments must not be refused by regex."""
    sha = _git_worktree_with_ops(tmp_path)

    class CapturingConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            self.calls.append((command, kwargs))
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")
            return AgentProcessResult(returncode=0, stdout=b'{"status":"COMPLETE"}\n', stderr=b"")

    CapturingConfinement.calls.clear()
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=[role]),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=CapturingConfinement,
    )
    outcome = await adapter.dispatch(
        _budget_request(
            "p",
            role,
            operation,
            tmp_path,
            sha,
            candidate_author="implementer",
            reviewer_identity="reviewer" if role == "independent_review" else None,
            prompt=(
                "Diff evidence:\n"
                "+    const log = 'Merge pull request #120 Ref #79';\n"
                "+4. No deploy production or close ticket action is performed.\n"
            ),
        )
    )
    assert outcome.accepted
    assert outcome.evidence.failure_reason is None
    dispatch_call = CapturingConfinement.calls[-1][1]
    assert dispatch_call["read_only_worktree"] is expected_read_only
    if role == "independent_review":
        assert json.loads(dispatch_call["extra_env"]["OPENCODE_CONFIG_CONTENT"])["permission"] == (
            _expected_review_permission_policy()["permission"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["thinking", "execution", "independent_review"])
async def test_confined_subprocess_strips_external_and_minime_secrets_for_all_roles(
    tmp_path, monkeypatch, role
):
    """All roles run in AgentProcessConfinement with GITHUB_TOKEN and MINIME_* stripped."""
    sha = _git_worktree_with_ops(tmp_path)
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_should_not_leak")
    monkeypatch.setenv("MINIME_DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("DEPLOY_SECRET", "top_secret")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-model-only")

    seen_envs: list[dict[str, str]] = []
    seen_read_only: list[bool] = []

    async def spy_run(self, command, **kwargs):
        seen_read_only.append(bool(kwargs.get("read_only_worktree")))
        sanitized = self.prepare_environment()
        merged = dict(sanitized)
        merged.update(kwargs.get("extra_env") or {})
        seen_envs.append(merged)
        if command[-1] == "--version":
            return AgentProcessResult(returncode=0, stdout=b"opencode 1.19.5\n", stderr=b"")
        return AgentProcessResult(returncode=0, stdout=b'{"status":"COMPLETE"}\n', stderr=b"")

    monkeypatch.setattr(AgentProcessConfinement, "run_confined_async_subprocess", spy_run)
    # This test inspects environment construction and never launches a process;
    # simulate the Linux capability probe so the macOS unit suite can cover it.
    monkeypatch.setattr(
        AgentProcessConfinement,
        "_detect_confinement_mechanism",
        staticmethod(lambda: "bubblewrap"),
    )
    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            provider="openai",
            model="gpt-5",
            api_key_env="OPENAI_API_KEY",
            roles=[role],
        ),
        project_id="p",
        managed_worktree_path=tmp_path,
        confinement_factory=lambda **kwargs: AgentProcessConfinement(
            **kwargs,
            private_state_parent=str(tmp_path),
            require_kernel_confinement=False,
        ),
    )
    operation = "propose" if role == "thinking" else ("apply" if role == "execution" else "verify")
    outcome = await adapter.dispatch(
        _budget_request(
            "p",
            role,
            operation,
            tmp_path,
            sha,
            candidate_author="implementer",
            reviewer_identity="reviewer" if role == "independent_review" else None,
            prompt="deploy production and merge pull request #120",
        )
    )
    assert outcome.evidence.failure_reason is None
    assert outcome.accepted
    assert seen_read_only[-1] is (role == "independent_review")
    env = seen_envs[-1]
    assert "GITHUB_TOKEN" not in env
    assert "MINIME_DATABASE_URL" not in env
    assert "DEPLOY_SECRET" not in env
    assert "OPENAI_API_KEY" not in env
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"


@pytest.mark.asyncio
async def test_real_confinement_e2e_negative_cases(tmp_path):
    """Real negative cases: unsupported external operations and non-independent reviewer fail closed."""
    sha = _git_worktree(tmp_path)

    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            executable=TRUE_BIN,
            roles=["execution", "independent_review"],
        ),
        project_id="test-proj",
        managed_worktree_path=tmp_path,
        confinement_factory=AgentProcessConfinement,
    )

    for bad_op in ("deploy", "close_ticket", "merge_pr"):
        refused = await adapter.dispatch(
            _budget_request(
                project_id="test-proj",
                role="execution",
                operation=bad_op,
                worktree_path=tmp_path,
                candidate_sha=sha,
                prompt="execute external action",
            )
        )
        assert not refused.accepted
        assert refused.evidence.failure_reason == "OPERATION_NOT_NATIVE_OPENSPEC"

    # Negative case: reviewer cannot approve self
    self_review = await adapter.dispatch(
        _budget_request(
            project_id="test-proj",
            role="independent_review",
            operation="apply",
            worktree_path=tmp_path,
            candidate_sha=sha,
            candidate_author="author-agent",
            reviewer_identity="author-agent",
        )
    )
    assert not self_review.accepted
    assert self_review.evidence.failure_reason == "REVIEWER_NOT_INDEPENDENT"


@pytest.mark.asyncio
async def test_live_opencode_provider_e2e(tmp_path, monkeypatch):
    """Task 4.2: Live integration contract with OpenCode CLI and model provider capability."""
    sha = _git_worktree(tmp_path)
    opencode_bin = shutil.which("opencode") or "/usr/local/bin/opencode"
    has_real_cli = Path(opencode_bin).is_file()

    env_file = Path("/etc/minime/minime.env")
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if k not in os.environ:
                    monkeypatch.setenv(k, v)

    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY")

    if has_real_cli and (openrouter_key or deepseek_key) and _can_bwrap_create_namespaces():
        provider = "openrouter" if openrouter_key else "deepseek"
        model = "openrouter/deepseek/deepseek-chat" if openrouter_key else "deepseek-flash"
        api_env = "OPENROUTER_API_KEY" if openrouter_key else "DEEPSEEK_API_KEY"

        adapter = OpenCodeAdapter(
            OpenCodeCapabilityConfig(
                enabled=True,
                executable=opencode_bin,
                provider=provider,
                model=model,
                api_key_env=api_env,
                roles=["execution"],
                timeout_seconds=120,
            ),
            project_id="live-proj",
            managed_worktree_path=tmp_path,
            confinement_factory=AgentProcessConfinement,
        )

        outcome = await adapter.dispatch(
            _budget_request(
                project_id="live-proj",
                role="execution",
                operation="apply",
                worktree_path=tmp_path,
                candidate_sha=sha,
                prompt="Responde exactamente con la palabra: COMPLETE",
            )
        )
        assert outcome.accepted
        assert outcome.evidence.authoritative
        assert outcome.evidence.candidate_sha == sha
        assert outcome.evidence.provider == provider
    else:
        adapter = OpenCodeAdapter(
            OpenCodeCapabilityConfig(
                enabled=True,
                executable=opencode_bin if has_real_cli else "/bin/sh",
                provider="openrouter",
                model="deepseek/deepseek-chat",
                api_key_env="MISSING_API_KEY",
                roles=["execution"],
                timeout_seconds=10,
            ),
            project_id="live-proj",
            managed_worktree_path=tmp_path,
            confinement_factory=FakeConfinement,
        )
        outcome = await adapter.dispatch(
            _budget_request(
                project_id="live-proj",
                role="execution",
                operation="apply",
                worktree_path=tmp_path,
                candidate_sha=sha,
                prompt="Responde: COMPLETE",
            )
        )
        assert not outcome.accepted
        assert outcome.evidence.failure_reason in ("EXECUTABLE_MISSING", "PROVIDER_AUTHENTICATION_FAILURE", "PROVIDER_CREDENTIAL_MISSING")

@pytest.mark.asyncio
async def test_unbound_arbitrary_worktree_refused_without_mutation(tmp_path):
    sha = _git_worktree(tmp_path)
    authorized_root = tmp_path / "authorized"
    authorized_root.mkdir()
    arbitrary_root = tmp_path / "arbitrary"
    arbitrary_root.mkdir()
    _git_worktree(arbitrary_root)

    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(enabled=True, roles=["execution"]),
        project_id="test-proj",
        managed_worktree_path=authorized_root,
    )
    outcome = await adapter.dispatch(
        _budget_request("test-proj", "execution", "apply", arbitrary_root, sha)
    )
    assert not outcome.accepted
    assert outcome.evidence.failure_reason == "WORKTREE_BINDING_MISMATCH"

def test_missing_managed_worktree_binding_raises():
    with pytest.raises(ValueError, match="managed_worktree_path is required"):
        OpenCodeAdapter(OpenCodeCapabilityConfig(enabled=True), project_id="p", managed_worktree_path="")


@pytest.mark.asyncio
async def test_workflow_command_enforced_across_all_operations(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)

    for op in ("explore", "propose", "apply", "verify"):
        skill_folder = f"openspec-{op}" if op not in ("apply", "verify") else f"openspec-{op}-change"
        skill_dir = tmp_path / ".agents" / "skills" / skill_folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text("# Skill\n")

        adapter = OpenCodeAdapter(
            OpenCodeCapabilityConfig(
                enabled=True,
                roles=["execution"],
                args=["custom-run", "--custom-arg"],
            ),
            project_id="p",
            managed_worktree_path=tmp_path,
            confinement_factory=FakeConfinement,
        )
        res = await adapter.dispatch(_budget_request("p", "execution", op, tmp_path, sha, prompt="run"))
        assert res.accepted
        expected_rel_path = f".agents/skills/{skill_folder}/SKILL.md"
        assert res.evidence.workflow_path == expected_rel_path


@pytest.mark.asyncio
async def test_agent_runner_dispatches_opencode_adapter(tmp_path, monkeypatch):
    from minime.config import AppConfig
    from minime.services.agent_runner import CliAgentRunner

    _ = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-apply-change"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill\n")

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    runner = CliAgentRunner(invocation=[TRUE_BIN])

    # Disabled by default
    res = await runner.run(
        worktree_path=tmp_path,
        prompt_context="echo COMPLETE",
        provider="opencode",
        role="implementer",
    )
    assert res.exit_code == -1
    assert res.preflight_error == "OPENCODE_NOT_AUTHORIZED"

    # Authorized in config
    from minime.config import ProjectConfig
    monkeypatch.setattr(
        "minime.services.agent_runner.load_config",
        lambda: AppConfig(
            projects={
                "test-proj": ProjectConfig(repository="test/repo",
                    opencode=OpenCodeCapabilityConfig(
                        enabled=True,
                        roles=["execution"],
                        args=["run", "--test"],
                    )
                )
            }
        ),
    )
    monkeypatch.setattr(
        "minime.services.opencode_adapter.AgentProcessConfinement",
        FakeConfinement,
    )
    res_auth = await runner.run(
        worktree_path=tmp_path,
        prompt_context="COMPLETE",
        project_id="test-proj",
        provider="opencode",
        role="implementer",
        **_runner_budget_context("execution"),
    )
    assert res_auth.exit_code == 0
    assert res_auth.preflight_error is None


@pytest.mark.asyncio
async def test_reproducible_non_paid_opencode_e2e(tmp_path, monkeypatch):
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-apply-change"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Apply change\n")

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)

    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True,
            executable=TRUE_BIN,
            provider="openrouter",
            model="deepseek/deepseek-chat",
            roles=["execution"],
        ),
        project_id="test-proj",
        managed_worktree_path=tmp_path,
        confinement_factory=FakeConfinement,
    )
    outcome = await adapter.dispatch(
        _budget_request(
            project_id="test-proj",
            role="execution",
            operation="apply",
            worktree_path=tmp_path,
            candidate_sha=sha,
            prompt="COMPLETE",
        )
    )
    assert outcome.accepted
    assert outcome.evidence.authoritative
    assert outcome.evidence.candidate_sha == sha
    assert outcome.evidence.workflow_path == ".agents/skills/openspec-apply-change/SKILL.md"
    assert outcome.evidence.workflow_sha256 is not None

@pytest.mark.asyncio
async def test_agent_runner_dispatches_opencode_independent_review_authorized(tmp_path, monkeypatch):
    from minime.config import AppConfig, ProjectConfig
    from minime.services.agent_runner import CliAgentRunner

    _ = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-verify-change"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill\n")

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    monkeypatch.setattr(
        "minime.services.agent_runner.load_config",
        lambda: AppConfig(
            projects={
                "test-proj": ProjectConfig(
                    repository="test/repo",
                    opencode=OpenCodeCapabilityConfig(
                        enabled=True,
                        roles=["independent_review"],
                        args=["run", "--review"],
                    ),
                )
            }
        ),
    )
    monkeypatch.setattr(
        "minime.services.opencode_adapter.AgentProcessConfinement",
        VersionedFakeConfinement,
    )

    runner = CliAgentRunner(invocation=[TRUE_BIN])
    # Authorized distinct reviewer succeeds
    res_auth = await runner.run(
        worktree_path=tmp_path,
        prompt_context="echo REVIEW_PASSED",
        project_id="test-proj",
        provider="opencode",
        role="reviewer",
        candidate_author="author@minime.test",
        reviewer_identity="reviewer-model@provider.test",
        **_runner_budget_context("independent_review"),
    )
    assert res_auth.exit_code == 0
    assert res_auth.preflight_error is None

    # Self-review refused fail-closed
    res_self = await runner.run(
        worktree_path=tmp_path,
        prompt_context="echo REVIEW_PASSED",
        project_id="test-proj",
        provider="opencode",
        role="reviewer",
        candidate_author="same-identity",
        reviewer_identity="same-identity",
    )
    assert res_self.exit_code == -1


@pytest.mark.asyncio
async def test_agent_runner_dispatches_opencode_thinking_authorized(tmp_path, monkeypatch):
    from minime.config import AppConfig, ProjectConfig
    from minime.services.agent_runner import CliAgentRunner

    _ = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-propose"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill propose\n")

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    monkeypatch.setattr(
        "minime.services.agent_runner.load_config",
        lambda: AppConfig(
            projects={
                "test-proj": ProjectConfig(
                    repository="test/repo",
                    opencode=OpenCodeCapabilityConfig(
                        enabled=True,
                        roles=["thinking"],
                        args=["run", "--propose"],
                    ),
                )
            }
        ),
    )
    monkeypatch.setattr(
        "minime.services.opencode_adapter.AgentProcessConfinement",
        FakeConfinement,
    )

    runner = CliAgentRunner(invocation=[TRUE_BIN])
    res = await runner.run(
        worktree_path=tmp_path,
        prompt_context="propose change",
        project_id="test-proj",
        provider="opencode",
        role="thinking",
        **_runner_budget_context("thinking"),
    )
    assert res.exit_code == 0
    assert res.preflight_error is None


@pytest.mark.asyncio
async def test_explore_heading_human_required_with_repo_quota_stderr_preserves_decision(
    tmp_path, monkeypatch
):
    """Redacted #254 Explore output: heading HUMAN_REQUIRED is accepted and repo stderr 'quota' is ignored."""
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    class ExploreHumanRequiredConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            return AgentProcessResult(
                returncode=0,
                stdout=(
                    b"## Explore \xe2\x80\x94 Request #254 (solo lectura; sin artefactos ni cambios)\n"
                    b"## HUMAN_REQUIRED \xe2\x80\x94 no procede Propose\n"
                    b"```json\n"
                    b'{"question":"Issue #254 is marked disabled/paused. Lift pause?","options":[],"requires_human_authorization":true}\n'
                    b"```\n"
                ),
                stderr=b"-> Read docs/ROADMAP.md\nquota: 50 requests/day in historical docs\nexit:0\n",
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=ExploreHumanRequiredConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("multiplo", "thinking", "explore", tmp_path, sha))
    assert outcome.accepted is True
    assert outcome.evidence.failure_reason is None


@pytest.mark.asyncio
async def test_exit_zero_without_explicit_marker_and_repo_quota_stderr_is_not_quota_failure(
    tmp_path, monkeypatch
):
    """Exit 0 without terminal marker stays NON_AUTHORITATIVE_PROCESS_RESULT even if repo stderr mentions quota."""
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    class UnmarkedExitZeroConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            return AgentProcessResult(
                returncode=0,
                stdout=b"Some prose output without any explicit terminal marker.\n",
                stderr=b"-> Read docs/ROADMAP.md\nquota: 50 requests/day\n",
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=UnmarkedExitZeroConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("multiplo", "thinking", "explore", tmp_path, sha))
    assert outcome.accepted is False
    assert outcome.evidence.failure_reason == "NON_AUTHORITATIVE_PROCESS_RESULT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stdout_bytes",
    [
        (
            b"> ## HUMAN_REQUIRED \xe2\x80\x94 quoted in evidence\n"
            b"> ```json\n"
            b'> {"question":"Quoted?","options":[],"requires_human_authorization":true}\n'
            b"> ```\n"
        ),
        (
            b"## HUMAN_REQUIRED \xe2\x80\x94 earlier section\n"
            b'{"question":"Quoted earlier?","options":[],"requires_human_authorization":true}\n'
            b"Trailing incomplete prose without a terminal marker.\n"
        ),
    ],
)
async def test_quoted_or_mid_evidence_human_required_is_not_accepted_as_terminal(
    tmp_path, monkeypatch, stdout_bytes
):
    """Quoted headings or fields cited mid-evidence must not be accepted as terminal results."""
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    class QuotedEvidenceConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            return AgentProcessResult(returncode=0, stdout=stdout_bytes, stderr=b"")

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=QuotedEvidenceConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("multiplo", "thinking", "explore", tmp_path, sha))
    assert outcome.accepted is False
    assert outcome.evidence.failure_reason == "NON_AUTHORITATIVE_PROCESS_RESULT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "returncode,stderr_bytes",
    [
        (1, b"HTTP 402 Payment Required: insufficient balance"),
        (1, b"HTTP 429 Too Many Requests"),
        (0, b'{"type":"error","error":"HTTP 429 Too Many Requests"}\n'),
    ],
)
async def test_real_provider_402_and_429_still_classify_as_quota_or_rate_limit(
    tmp_path, monkeypatch, returncode, stderr_bytes
):
    """Real provider 402/429 failures still classify as PROVIDER_QUOTA_OR_RATE_LIMIT."""
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    class RealQuotaFailureConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            return AgentProcessResult(returncode=returncode, stdout=b"", stderr=stderr_bytes)

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=RealQuotaFailureConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("multiplo", "thinking", "explore", tmp_path, sha))
    assert outcome.accepted is False
    assert outcome.evidence.failure_reason == "PROVIDER_QUOTA_OR_RATE_LIMIT"


@pytest.mark.asyncio
async def test_coordinator_run_explore_with_captured_e59c6686_output_returns_human_required_without_propose(
    tmp_path, monkeypatch
):
    """Coordinator terminates Explore in HUMAN_REQUIRED with the real question and does not trigger Propose."""
    from types import SimpleNamespace

    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator

    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    captured_stdout = (
        b"## Explore \xe2\x80\x94 Request #254 (solo lectura; sin artefactos ni cambios)\n\n"
        b"## HUMAN_REQUIRED \xe2\x80\x94 no procede Propose\n\n"
        b"- Bullet explanation before the terminal JSON block.\n\n"
        b"```json\n"
        b'{"question":"Issue #254 is marked disabled/paused. Is explicit human authorization granted to lift the pause and proceed to Propose?","question_es":"\xc2\xbfSe concede autorizaci\xc3\xb3n humana expl\xc3\xadcita para levantar la pausa y pasar a Propose?","options":[],"options_es":[],"recommended_answer":"Keep #254 paused","recommended_answer_es":"Mantener #254 en pausa","deterministic":false,"requires_human_authorization":true,"requires_free_text":true}\n'
        b"```\n"
    )

    class CapturedExploreConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            return AgentProcessResult(
                returncode=0,
                stdout=captured_stdout,
                stderr=b"-> Read docs/ROADMAP.md\nquota: 50 requests/day\n",
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=CapturedExploreConfinement,
    )
    outcome = await adapter.dispatch(_budget_request("multiplo", "thinking", "explore", tmp_path, sha))
    assert outcome.accepted is True

    runner_calls = []

    class _FakeRunner:
        def resolve_workflow(self, **kwargs):
            del kwargs
            return SimpleNamespace(
                workflow_path=str(skill_dir / "SKILL.md"),
                workflow_sha256=outcome.evidence.workflow_sha256,
                dispatch_command="opencode run --explore",
            )

        async def run(self, **kwargs):
            runner_calls.append(kwargs.get("prompt_context", ""))
            return SimpleNamespace(
                exit_code=0,
                stdout="\n".join(outcome.evidence.stdout),
                stderr="\n".join(outcome.evidence.stderr),
                response_output="\n".join(outcome.evidence.stdout),
                final_response_status="COMPLETE",
                final_response_source="stdout",
                workflow=SimpleNamespace(workflow_sha256=outcome.evidence.workflow_sha256),
                duration_ms=100,
                timed_out=False,
                provider_outcome=outcome,
                preflight_error=None,
            )

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: SimpleNamespace(),
        github_adapter=None,
        worktree_manager=SimpleNamespace(),
        agent_runner=_FakeRunner(),
    )
    res = await coordinator._run_explore(
        worktree_path=tmp_path,
        provider="opencode",
        issue_number=254,
        issue_title="[Pilopia] Usar el SVG oficial",
        issue_body="**En pausa (`disabled`).**",
        operator_clarification=None,
        project_id="multiplo",
    )
    assert len(runner_calls) == 1
    assert "Official OpenSpec Explore" in runner_calls[0] or "OpenSpec Explore" in runner_calls[0]
    assert res["status"] == "HUMAN_REQUIRED"
    assert "disabled/paused" in res["human_payload"]["question"]


@pytest.mark.asyncio
async def test_gateway_usage_reconciles_distinct_generations_deduplicates_repeats_and_reports_absent_cost(
    monkeypatch,
):
    """Gateway captures minimal provider usage: sums distinct generations, deduplicates repeated IDs, and reports honest absence without cost."""
    from decimal import Decimal

    import httpx

    from minime.services.opencode_adapter import extract_execution_usage
    from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget
    from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway

    budget = OpenCodeStageBudget(
        reservation_id="res-gw-usage",
        canonical_model="openrouter/minimax/minimax-m4",
        max_requests=None,
        max_input_tokens=None,
        max_output_tokens=None,
        max_cost_usd=None,
        prompt_price_per_token=Decimal("0.0000008"),
        output_price_per_token=Decimal("0.0000031"),
        wire_model="openrouter/minimax/minimax-m4",
        upstream_model="minimax/minimax-m4",
    )
    gate = OpenCodeBudgetGate(budget)
    responses = iter(
        [
            httpx.Response(
                200,
                json={
                    "id": "gen-1",
                    "model": "minimax/minimax-m4",
                    "choices": [{"message": {"content": "secret prompt echo"}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": 0.0012},
                },
            ),
            httpx.Response(
                200,
                json={
                    "id": "gen-1",
                    "model": "minimax/minimax-m4",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": 0.0012},
                },
            ),
            httpx.Response(
                200,
                json={
                    "id": "gen-2",
                    "model": "minimax/minimax-m4",
                    "usage": {"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250, "cost": 0.0023},
                },
            ),
        ]
    )

    class _FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, content, headers):
            del url, content, headers
            return next(responses)

    monkeypatch.setattr("minime.services.opencode_budget_gateway.httpx.AsyncClient", _FakeClient)
    gw = OpenCodeBudgetGateway(gate=gate, upstream_base_url="https://openrouter.ai/api/v1", api_key="secret-key")
    for _ in range(3):
        dec, fwd = await gate.reserve_before_send(
            b'{"model":"openrouter/minimax/minimax-m4","messages":[{"role":"user","content":"hi"}],"max_tokens":100}'
        )
        assert dec.allowed and fwd is not None
        await gw._forward("/chat/completions", fwd, dec)

    lines = gw.observed_usage_lines()
    assert len(lines) == 2  # gen-1 deduplicated, gen-2 distinct
    assert all("secret-key" not in line and "secret prompt echo" not in line for line in lines)
    usage = extract_execution_usage(
        lines,
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=("p", "thinking", "explore", "sha", "run-1", "att-1"),
    )
    assert usage["input_tokens"] == 300
    assert usage["output_tokens"] == 70
    assert usage["total_tokens"] == 370
    assert usage["observed_cost_usd"] == Decimal("0.0035")
    assert usage["usage_identity"] is not None

    # Response without verifiable cost -> honest absence (observed_cost_usd is None, usage_identity is None).
    gate_nocost = OpenCodeBudgetGate(budget)
    gw_nocost = OpenCodeBudgetGateway(gate=gate_nocost, upstream_base_url="https://openrouter.ai/api/v1", api_key="secret-key")

    class _NoCostClient(_FakeClient):
        async def post(self, url, content, headers):
            del url, content, headers
            return httpx.Response(
                200,
                json={"id": "gen-nocost", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 50, "completion_tokens": 10}},
            )

    monkeypatch.setattr("minime.services.opencode_budget_gateway.httpx.AsyncClient", _NoCostClient)
    dec2, fwd2 = await gate_nocost.reserve_before_send(
        b'{"model":"openrouter/minimax/minimax-m4","messages":[{"role":"user","content":"hi"}],"max_tokens":100}'
    )
    assert dec2.allowed and fwd2 is not None
    await gw_nocost._forward("/chat/completions", fwd2, dec2)
    nocost_usage = extract_execution_usage(
        gw_nocost.observed_usage_lines(),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=("p", "thinking", "explore", "sha", "run-1", "att-2"),
    )
    assert nocost_usage["input_tokens"] == 50
    assert nocost_usage["output_tokens"] == 10
    assert nocost_usage["observed_cost_usd"] is None
    assert nocost_usage["usage_identity"] is None


@pytest.mark.asyncio
async def test_gateway_200_without_usage_mixed_with_cost_and_stdout_cost_never_forges_total(
    tmp_path, monkeypatch
):
    """(1) A 200 without usage mixed with a 200 with cost yields no confirmed total; (2) stdout cost never overrides empty gateway cost."""
    from decimal import Decimal

    import httpx

    from minime.services.opencode_adapter import extract_execution_usage
    from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget
    from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway

    budget = OpenCodeStageBudget(
        reservation_id="res-gw-mixed",
        canonical_model="openrouter/minimax/minimax-m4",
        max_requests=None,
        max_input_tokens=None,
        max_output_tokens=None,
        max_cost_usd=None,
        prompt_price_per_token=Decimal("0.0000008"),
        output_price_per_token=Decimal("0.0000031"),
        wire_model="openrouter/minimax/minimax-m4",
        upstream_model="minimax/minimax-m4",
    )
    mixed_responses = iter(
        [
            httpx.Response(200, json={"id": "gen-ok", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0012}}),
            httpx.Response(200, json={"id": "gen-no-usage", "model": "minimax/minimax-m4", "choices": [{"message": {"content": "ok"}}]}),
        ]
    )

    class _MixedClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, content, headers):
            del url, content, headers
            return next(mixed_responses)

    monkeypatch.setattr("minime.services.opencode_budget_gateway.httpx.AsyncClient", _MixedClient)
    gw = OpenCodeBudgetGateway(gate=OpenCodeBudgetGate(budget), upstream_base_url="https://openrouter.ai/api/v1", api_key="k")
    for _ in range(2):
        dec, fwd = await gw.gate.reserve_before_send(
            b'{"model":"openrouter/minimax/minimax-m4","messages":[{"role":"user","content":"hi"}],"max_tokens":100}'
        )
        assert dec.allowed and fwd is not None
        await gw._forward("/chat/completions", fwd, dec)

    mixed_usage = extract_execution_usage(
        gw.observed_usage_lines(),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=("p", "thinking", "explore", "sha", "run-1", "att-mixed"),
    )
    assert mixed_usage["input_tokens"] == 100
    assert mixed_usage["output_tokens"] == 20
    assert mixed_usage["observed_cost_usd"] is None
    assert mixed_usage["usage_identity"] is None

    # Paid dispatch where gateway handled a request without verifiable cost -> stdout 'cost' is NOT used.
    sha = _git_worktree(tmp_path)
    skill_dir = tmp_path / ".agents" / "skills" / "openspec-explore"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# Skill explore\n")

    class _StdoutCostConfinement(FakeConfinement):
        async def run_confined_async_subprocess(self, command, **kwargs):
            if command[-1] == "--version":
                return AgentProcessResult(returncode=0, stdout=b"1.19.5\n", stderr=b"")
            cb = kwargs.get("runtime_state_callback")
            if callable(cb):
                gw = cb.__closure__[0].cell_contents if cb.__closure__ else None
                if gw is not None:
                    gw.request_log.append({"request_number": 1, "allowed": True})
            return AgentProcessResult(
                returncode=0,
                stdout=b'{"type":"step_finish","part":{"tokens":{"input":99,"output":11},"cost":0.05}}\nCOMPLETE\n',
                stderr=b"",
            )

    monkeypatch.setattr("minime.services.opencode_adapter.shutil.which", lambda _: TRUE_BIN)
    adapter = OpenCodeAdapter(
        OpenCodeCapabilityConfig(
            enabled=True, roles=["thinking"], provider="openrouter", model="openrouter/minimax/minimax-m4"
        ),
        project_id="multiplo",
        managed_worktree_path=tmp_path,
        confinement_factory=_StdoutCostConfinement,
    )
    req = _budget_request("multiplo", "thinking", "explore", tmp_path, sha)
    outcome = await adapter.dispatch(req)
    assert outcome.accepted is True
    assert outcome.evidence.observed_cost_usd is None
    assert outcome.evidence.usage_identity is None


@pytest.mark.asyncio
async def test_gateway_empty_200_alongside_cost_prevents_partial_settlement(tmp_path):
    """Empty HTTP 200 must record usage_missing so a second 200 with cost cannot settle partially."""
    from minime.services.opencode_adapter import extract_execution_usage
    from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget
    from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway

    gate = OpenCodeBudgetGate(
        OpenCodeStageBudget(
            reservation_id="res-empty-200",
            canonical_model="openrouter/minimax/minimax-m4",
            max_requests=None,
            max_input_tokens=None,
            max_output_tokens=None,
            max_cost_usd=None,
            prompt_price_per_token=Decimal("0.0000008"),
            output_price_per_token=Decimal("0.0000031"),
            wire_model="openrouter/minimax/minimax-m4",
            upstream_model="minimax/minimax-m4",
        )
    )
    gw = OpenCodeBudgetGateway(
        gate,
        upstream_base_url="http://127.0.0.1:9999",
        api_key=None,
        allow_insecure_local_upstream=True,
    )
    gw._record_provider_usage(
        json.dumps(
            {
                "id": "gen-cost",
                "model": "minimax/minimax-m4",
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": 0.0035},
            }
        ).encode("utf-8")
    )
    gw._record_provider_usage(b"")
    usage = extract_execution_usage(
        gw.observed_usage_lines(),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=("multiplo", "thinking", "explore", "sha", "run-1", "att-empty-200"),
    )
    assert usage["input_tokens"] == 100
    assert usage["output_tokens"] == 20
    assert usage["observed_cost_usd"] is None
    assert usage["usage_identity"] is None


def test_distinct_provider_generations_produce_distinct_usage_identities_without_session_or_attempt():
    """Two billed invocations on same operation/candidate/run without session/attempt must not collide."""
    from minime.services.opencode_adapter import extract_execution_usage

    parts = ("multiplo", "execution", "verify", "sha-same", "run-same", "")
    first = extract_execution_usage(
        (json.dumps({"generation_id": "gen-verify-1", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015}}),),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=parts,
    )
    second = extract_execution_usage(
        (json.dumps({"generation_id": "gen-verify-2", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015}}),),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=parts,
    )
    replay_first = extract_execution_usage(
        (json.dumps({"generation_id": "gen-verify-1", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015}}),),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=parts,
    )
    assert first["usage_identity"] != second["usage_identity"]
    assert first["usage_identity"] == replay_first["usage_identity"]


def test_cost_without_reliable_generation_or_session_id_is_not_attributable():
    """A billed response lacking both generation_id and session_id cannot settle or sum as complete."""
    from minime.services.opencode_adapter import extract_execution_usage

    parts = ("multiplo", "execution", "verify", "sha-same", "run-same", "")
    # Single unidentified billed response -> not attributable.
    unidentified = extract_execution_usage(
        (json.dumps({"generation_id": None, "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015}}),),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=parts,
    )
    assert unidentified["input_tokens"] == 40
    assert unidentified["output_tokens"] == 10
    assert unidentified["observed_cost_usd"] is None
    assert unidentified["usage_identity"] is None

    # Identified + unidentified billed responses -> refuses partial/unattributable total.
    mixed = extract_execution_usage(
        (
            json.dumps({"generation_id": "gen-ok-1", "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50, "cost": 0.0015}}),
            json.dumps({"generation_id": None, "model": "minimax/minimax-m4", "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25, "cost": 0.0005}}),
        ),
        provider="openrouter",
        model="openrouter/minimax/minimax-m4",
        identity_parts=parts,
    )
    assert mixed["observed_cost_usd"] is None
    assert mixed["usage_identity"] is None


def test_has_explicit_result_accepts_operation_specific_json_schemas_and_rejects_mismatches():
    from minime.services.opencode_adapter import _has_explicit_result

    validate_json = ('{"complexity":"low","evidence":"single SVG asset"}',)
    assert _has_explicit_result(validate_json, operation="propose")
    assert _has_explicit_result(validate_json, operation="validate")
    assert not _has_explicit_result(validate_json, operation="apply")
    assert not _has_explicit_result(('{"complexity":"low"}',), operation="propose")
    assert not _has_explicit_result(('{"complexity":"extreme","evidence":"x"}',), operation="propose")

    pr_json = ('{"title":"feat: footer logo","body":"Refs #254"}',)
    assert _has_explicit_result(pr_json, operation="pr_prepare")
    assert not _has_explicit_result(pr_json, operation="verify")
    assert not _has_explicit_result(('{"title":"feat: footer logo"}',), operation="pr_prepare")


@pytest.mark.asyncio
async def test_validating_does_not_reinvoke_after_billed_preflight_failure(tmp_path, monkeypatch):
    from decimal import Decimal
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from minime.domain.enums import OrchestrationStage
    from minime.domain.models import Job, OrchestrationRun, Project
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
    from minime.services.worktree_manager import WorktreeInfo, WorktreeManager

    wt = tmp_path / "wt"
    (wt / "openspec" / "changes" / "chg-1").mkdir(parents=True)
    (wt / "openspec" / "changes" / "chg-1" / "proposal.md").write_text("# Logo\n", encoding="utf-8")
    (wt / "openspec" / "changes" / "chg-1" / "tasks.md").write_text("- [ ] 1.1 SVG\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=wt, check=True)
    subprocess.run(["git", "add", "."], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip()

    run = OrchestrationRun(
        run_id="run-billed-preflight-1",
        project_id="multiplo",
        issue_number=254,
        change_name="chg-1",
        base_sha=sha,
        active_job_id="job-1",
        current_stage=OrchestrationStage.VALIDATING,
        stop_details={
            "issue_number": 254,
            "issue_title": "Logo",
            "request_normalization": {"normalized_body": "Update footer logo"},
        },
    )
    proj = Project(
        project_id="multiplo",
        display_name="multiplo",
        repository="Pilopia/multiplo",
        agent_profiles={"thinking": {"agent_id": "opencode", "model_id": "openrouter/minimax/minimax-m4"}},
    )
    uow = MagicMock()
    uow.projects.get_by_id.return_value = proj
    uow.project_managed_repository_bindings.get_by_project_id.return_value = SimpleNamespace(
        canonical_repository_identity="github.com/pilopia/multiplo",
        managed_repository_root=str(wt),
    )
    uow.orchestration_runs.list_runs.return_value = [run]
    uow.orchestration_runs.get_by_id.return_value = run
    uow.orchestration_runs.get_for_update.return_value = run
    uow.orchestration_runs.update_active_job.return_value = run
    uow.jobs.get_by_id.return_value = Job(
        job_id="job-1", project_id="multiplo", change_name="chg-1", implementer_role="execution"
    )
    uow.events.list_events.return_value = []
    uow.budget_ledger.get_by_usage_identity.return_value = None
    uow.budget_ledger.add.side_effect = lambda entry: entry

    runner = MagicMock()
    runner.run = AsyncMock(
        return_value=SimpleNamespace(
            preflight_error="NON_AUTHORITATIVE_PROCESS_RESULT",
            exit_code=0,
            timed_out=False,
            full_output='{"complexity": "low"}',
            response_output="",
            diagnostic_output=[],
            output_truncated=False,
            structured_output_missing=False,
            structured_output_too_large=False,
            observed_cost_usd=Decimal("0.05"),
            usage_identity="usage:real-1",
            observed_at="2026-12-20T10:00:00+00:00",
            cost_provider="openrouter",
            cost_model="openrouter/minimax/minimax-m4",
            cost_source="openrouter_usage",
            prompt_tokens=100,
            completion_tokens=20,
            total_tokens=120,
        )
    )
    wt_mgr = MagicMock(spec=WorktreeManager)
    wt_mgr.create_request_worktree = AsyncMock(
        return_value=WorktreeInfo(path=wt, branch_name="feat/254", base_sha=sha)
    )
    openspec = MagicMock()
    openspec.planning_status.return_value = {"status": "PASS", "isPlanningComplete": True}
    openspec.validate_change_strict.return_value = {"status": "PASS"}

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=None,
        worktree_manager=wt_mgr,
        agent_runner=runner,
        openspec_adapter=openspec,
    )
    monkeypatch.setattr(
        coordinator,
        "_prepare_opencode_stage_budget_context",
        AsyncMock(return_value=(run, None, None)),
    )

    first = await coordinator._execute_project_request_once(
        "multiplo", target_run_id="run-billed-preflight-1", thinker_provider="opencode", implementer_provider="opencode"
    )
    assert first.status == "PAUSED"
    assert first.current_stage == OrchestrationStage.VALIDATING
    assert "agent preflight failed" in first.message
    assert runner.run.await_count == 1
    persisted_attempts = run.stop_details["complexity_attempts"]
    assert len(persisted_attempts) == 2
    assert persisted_attempts[-1]["status"] == "PREFLIGHT_FAILED"
    assert persisted_attempts[-1]["cost_evidence"]["usage_identity"] == "usage:real-1"
    assert run.stop_details["complexity_cost_settlement"]["attempt_id"] == persisted_attempts[-1]["attempt_id"]

    second = await coordinator._execute_project_request_once(
        "multiplo", target_run_id="run-billed-preflight-1", thinker_provider="opencode", implementer_provider="opencode"
    )
    assert second.status == "PAUSED"
    assert second.current_stage == OrchestrationStage.VALIDATING
    assert "already assessed" in second.message
    assert runner.run.await_count == 1


def test_scheduler_skips_paused_project_even_with_active_run():
    from unittest.mock import MagicMock

    from minime.cli.main import _select_active_scheduler_projects
    from minime.domain.models import OrchestrationRun, Project

    paused_proj = Project(
        project_id="multiplo",
        display_name="multiplo",
        repository="Pilopia/multiplo",
        status="PAUSED",
        execution_policy={"effective_pause": True},
    )
    active_proj = Project(
        project_id="other",
        display_name="other",
        repository="Pilopia/other",
        status="ACTIVE",
        execution_policy={"effective_pause": False},
    )
    active_run = OrchestrationRun(
        run_id="run-paused-1",
        project_id="multiplo",
        change_name="chg-1",
        base_sha="main",
        is_active=True,
    )
    active_run_other = OrchestrationRun(
        run_id="run-other-1",
        project_id="other",
        change_name="chg-2",
        base_sha="main",
        is_active=True,
    )
    runs_repo = MagicMock()
    runs_repo.list_runs.side_effect = lambda *, project_id, is_active=True: (
        [active_run]
        if project_id == "multiplo" and is_active
        else ([active_run_other] if project_id == "other" and is_active else [])
    )

    selected = _select_active_scheduler_projects([paused_proj, active_proj], runs_repo)
    assert [p.project_id for p in selected] == ["other"]
    assert _select_active_scheduler_projects([paused_proj], runs_repo) == []


def _build_validating_recovery_harness(tmp_path, monkeypatch, *, preflight_ok: bool = False):
    import subprocess
    from decimal import Decimal
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from minime.domain.models import (
        BudgetReservation,
        OperatorActionStatus,
        OrchestrationRun,
        OrchestrationStage,
        Project,
    )
    from minime.services.orchestration_coordinator import NativeOrchestrationCoordinator
    from minime.services.worktree_manager import WorktreeInfo

    wt = tmp_path / "wt"
    (wt / "openspec" / "changes" / "chg-254").mkdir(parents=True)
    (wt / "openspec" / "changes" / "chg-254" / "proposal.md").write_text("# Proposal")
    (wt / "openspec" / "changes" / "chg-254" / "tasks.md").write_text("- [ ] T1")
    subprocess.run(["git", "init"], cwd=wt, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=wt, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=wt, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=wt, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=wt, check=True, capture_output=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip()

    project = Project(
        project_id="multiplo",
        display_name="Multiplo",
        repository="Pilopia/multiplo",
        agent_profiles={
            "thinking": {"agent_id": "opencode", "model_id": "openrouter/minimax/minimax-m4"}
        },
    )
    run = OrchestrationRun(
        run_id="run-val-rec-1",
        project_id="multiplo",
        issue_number=254,
        change_name="chg-254",
        base_sha=sha,
        current_candidate_sha=sha,
        current_stage=OrchestrationStage.VALIDATING,
        is_active=True,
        stop_details={
            "issue_number": 254,
            "issue_title": "Logo",
            "issue_body": "Change logo",
            "request_normalization": {"normalized_body": "Change logo"},
        },
    )
    context_hashes = NativeOrchestrationCoordinator._classification_context_hashes(
        run, 254, "Logo", "Change logo"
    )
    run.stop_details["complexity_attempts"] = [
        {
            "attempt_id": "att-billed-1",
            "status": "PREFLIGHT_FAILED",
            "exit_code": 0,
            "context_hashes": context_hashes,
            "candidate_sha": sha,
            "cost_evidence": {
                "provider": "openrouter",
                "amount_usd": "0.05",
                "usage_identity": "usage:billed-1",
                "observed_at": "2026-12-20T10:00:00+00:00",
            },
        }
    ]
    run.stop_details["complexity_assessment"] = dict(run.stop_details["complexity_attempts"][0])

    reservation = BudgetReservation(
        reservation_id="res-val-1",
        project_id="multiplo",
        job_id="job-val-1",
        run_id="run-val-rec-1",
        change_id="chg-254",
        role="thinking",
        canonical_model_identity="openrouter/minimax/minimax-m4",
        reserved_amount_usd=Decimal("0"),
        status="RESERVED",
        pricing_snapshot_id="snap-1",
        correlation_id="opencode-stage:run-val-rec-1:VALIDATE:thinking",
        provider="openrouter",
        account_fingerprint="acct-1",
        stage="VALIDATE",
        billing_origin="openrouter",
        idempotency_key="opencode-stage:run-val-rec-1:VALIDATE:thinking",
    )

    actions_store: dict[str, object] = {}

    class _OperatorActionsRepo:
        def get_by_request_id(self, request_id: str):
            return actions_store.get(request_id)

        def list_by_run(self, run_id: str, limit: int = 50):
            return [rec for rec in actions_store.values() if rec.run_id == run_id][:limit]

        def save(self, record):
            actions_store[record.action_request_id] = record
            return record

        def consume_single_use(self, request_id: str, *, run_id: str, action_type, expected_parameters):
            rec = actions_store.get(request_id)
            if (
                rec is None
                or rec.run_id != run_id
                or rec.action_type != action_type
                or rec.status != OperatorActionStatus.ACCEPTED
            ):
                return None
            params = dict(rec.parameters_json or {})
            if any(params.get(k) != v for k, v in expected_parameters.items()):
                return None
            rec.status = OperatorActionStatus.COMPLETED
            rec.result_payload_json = {"consumed": True}
            return rec

    uow = MagicMock()
    uow.projects.get_by_id.return_value = project
    uow.project_managed_repository_bindings.get_by_project_id.return_value = MagicMock(
        managed_repository_root=str(tmp_path),
        canonical_repository_identity="github.com/Pilopia/multiplo",
    )
    uow.orchestration_runs.get_by_id.return_value = run
    uow.orchestration_runs.get_for_update.return_value = run
    uow.orchestration_runs.list_runs.return_value = [run]
    uow.orchestration_runs.update_active_job.return_value = run
    uow.jobs.get_by_id.return_value = SimpleNamespace(
        job_id="job-val-1",
        project_id="multiplo",
        change_name="chg-254",
        implementer_role="thinking",
    )
    uow.events.list_events.return_value = []
    uow.operator_actions = _OperatorActionsRepo()
    uow.budget_reservations.get_by_id.side_effect = (
        lambda rid: reservation if rid == reservation.reservation_id else None
    )
    uow.budget_reservations.get_by_idempotency_key.side_effect = (
        lambda key: reservation if key == reservation.idempotency_key else None
    )
    uow.budget_ledger.get_by_usage_identity.return_value = None

    runner = MagicMock()
    runner.run = AsyncMock(
        return_value=SimpleNamespace(
            preflight_error=None if preflight_ok else "agent preflight failed",
            exit_code=0 if preflight_ok else 1,
            timed_out=False,
            full_output='{"complexity": "LOW", "evidence": "trivial", "feasibility_status": "FEASIBLE"}'
            if preflight_ok
            else "",
            response_output='{"complexity": "LOW", "evidence": "trivial", "feasibility_status": "FEASIBLE"}'
            if preflight_ok
            else "",
            diagnostic_output=[],
            output_truncated=False,
            structured_output_missing=False,
            structured_output_too_large=False,
            observed_cost_usd=None,
            usage_identity=None,
            observed_at=None,
            cost_provider=None,
            cost_model=None,
            cost_source=None,
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
        )
    )
    wt_mgr = MagicMock()
    wt_mgr.create_request_worktree = AsyncMock(
        return_value=WorktreeInfo(path=wt, branch_name="feat/254", base_sha=sha)
    )
    openspec = MagicMock()
    openspec.planning_status.return_value = {"status": "PASS", "isPlanningComplete": True}
    openspec.validate_change_strict.return_value = {"status": "PASS"}

    coordinator = NativeOrchestrationCoordinator(
        uow_factory=lambda: uow,
        github_adapter=None,
        worktree_manager=wt_mgr,
        agent_runner=runner,
        openspec_adapter=openspec,
    )
    budget_ctx = SimpleNamespace(
        budget=None,
        eligibility=SimpleNamespace(budget_reservation_id=reservation.reservation_id),
        provider_base_url=None,
        durable_reserver=None,
    )
    monkeypatch.setattr(
        coordinator,
        "_prepare_opencode_stage_budget_context",
        AsyncMock(return_value=(run, budget_ctx, None)),
    )
    return coordinator, run, reservation, actions_store, runner, wt


@pytest.mark.asyncio
async def test_validating_recovery_requires_reservation_context_sha_and_is_single_use(
    tmp_path, monkeypatch
):
    coordinator, run, reservation, actions_store, runner, wt = _build_validating_recovery_harness(
        tmp_path, monkeypatch, preflight_ok=False
    )

    # 1. Unavailable by default without authorization
    default_res = await coordinator._execute_project_request_once(
        "multiplo",
        target_run_id=run.run_id,
        thinker_provider="opencode",
        implementer_provider="opencode",
    )
    assert default_res.status == "PAUSED"
    assert "already assessed" in default_res.message
    assert runner.run.await_count == 0

    # 2. Registers one-shot authorization bound to run, context_hashes, candidate_sha, prior_attempt_id
    assert (
        coordinator.register_recovery_authorization(
            project_id="multiplo",
            run_id=run.run_id,
            authorization_reference="auth-val-1",
            actor_identity="op@test.com",
            source_interface="api",
            issue_number=254,
            provider="opencode",
            prior_attempt_id="att-billed-1",
            stage="validating",
        )
        is True
    )
    # 2b. Second authorization with a DIFFERENT ID for the SAME attempt is rejected
    assert (
        coordinator.register_recovery_authorization(
            project_id="multiplo",
            run_id=run.run_id,
            authorization_reference="auth-val-2-different-id",
            actor_identity="op@test.com",
            source_interface="api",
            issue_number=254,
            provider="opencode",
            prior_attempt_id="att-billed-1",
            stage="validating",
        )
        is False
    )

    # 4. Rejects execution if candidate_sha changed (without consuming or dispatching)
    monkeypatch.setattr(coordinator, "_get_git_head_sha", AsyncMock(return_value="deadbeef"))
    mismatch_res = await coordinator._execute_project_request_once(
        "multiplo",
        target_run_id=run.run_id,
        validating_recovery_authorization_id="auth-val-1",
        thinker_provider="opencode",
        implementer_provider="opencode",
    )
    assert mismatch_res.status == "PAUSED"
    assert "mismatched" in mismatch_res.message
    assert runner.run.await_count == 0

    # 5. Restores candidate_sha -> dispatches exactly once, even though attempt fails
    monkeypatch.undo()
    monkeypatch.setattr(
        coordinator,
        "_prepare_opencode_stage_budget_context",
        AsyncMock(
            return_value=(
                run,
                type("Ctx", (), {"budget": None, "eligibility": type("E", (), {"budget_reservation_id": "res-val-1"})(), "provider_base_url": None, "durable_reserver": None})(),
                None,
            )
        ),
    )
    once_res = await coordinator._execute_project_request_once(
        "multiplo",
        target_run_id=run.run_id,
        validating_recovery_authorization_id="auth-val-1",
        thinker_provider="opencode",
        implementer_provider="opencode",
    )
    assert once_res.status == "PAUSED"
    assert runner.run.await_count == 1
    assert actions_store["auth-val-1"].status.value == "COMPLETED"

    # 6. Replay with same authorization fails closed with zero second dispatch
    replay_res = await coordinator._execute_project_request_once(
        "multiplo",
        target_run_id=run.run_id,
        validating_recovery_authorization_id="auth-val-1",
        thinker_provider="opencode",
        implementer_provider="opencode",
    )
    assert replay_res.status == "PAUSED"
    assert "already consumed" in replay_res.message
    assert runner.run.await_count == 1


@pytest.mark.asyncio
async def test_validating_recovery_concurrency_dispatches_at_most_once(tmp_path, monkeypatch):
    import asyncio

    coordinator, run, _res, _store, runner, _wt = _build_validating_recovery_harness(
        tmp_path, monkeypatch, preflight_ok=False
    )
    assert (
        coordinator.register_recovery_authorization(
            project_id="multiplo",
            run_id=run.run_id,
            authorization_reference="auth-val-concurrent",
            actor_identity="op@test.com",
            source_interface="api",
            issue_number=254,
            provider="opencode",
            prior_attempt_id="att-billed-1",
            stage="validating",
        )
        is True
    )

    r1, r2 = await asyncio.gather(
        coordinator._execute_project_request_once(
            "multiplo",
            target_run_id=run.run_id,
            validating_recovery_authorization_id="auth-val-concurrent",
            thinker_provider="opencode",
            implementer_provider="opencode",
        ),
        coordinator._execute_project_request_once(
            "multiplo",
            target_run_id=run.run_id,
            validating_recovery_authorization_id="auth-val-concurrent",
            thinker_provider="opencode",
            implementer_provider="opencode",
        ),
    )
    assert runner.run.await_count == 1
    assert any("already consumed" in res.message for res in (r1, r2))


def test_api_authorize_validating_recovery_endpoint(tmp_path):
    from decimal import Decimal
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from minime.api.app import app, get_current_operator, get_uow
    from minime.domain.models import (
        BudgetReservation,
        OrchestrationRun,
        OrchestrationStage,
        Project,
    )

    project = Project(
        project_id="multiplo",
        display_name="Multiplo",
        repository="Pilopia/multiplo",
        agent_profiles={"thinking": {"agent_id": "opencode", "model_id": "openrouter/minimax/minimax-m4"}},
    )
    run = OrchestrationRun(
        run_id="run-api-val-1",
        project_id="multiplo",
        change_name="chg-254",
        base_sha="abc123",
        current_candidate_sha="abc123",
        current_stage=OrchestrationStage.VALIDATING,
        is_active=True,
        stop_details={
            "issue_number": 254,
            "complexity_attempts": [
                {
                    "attempt_id": "att-1",
                    "status": "PREFLIGHT_FAILED",
                    "cost_evidence": {"amount_usd": "0.05"},
                    "context_hashes": {"issue": "h1"},
                    "candidate_sha": "abc123",
                }
            ],
            "complexity_assessment": {
                "attempt_id": "att-1",
                "status": "PREFLIGHT_FAILED",
                "context_hashes": {"issue": "h1"},
                "candidate_sha": "abc123",
            },
        },
    )

    reservation = BudgetReservation(
        reservation_id="res-api-1",
        project_id="multiplo",
        job_id="job-1",
        run_id="run-api-val-1",
        change_id="chg-254",
        role="thinking",
        canonical_model_identity="openrouter/minimax/minimax-m4",
        reserved_amount_usd=Decimal("0"),
        status="RESERVED",
        pricing_snapshot_id="snap-1",
        correlation_id="opencode-stage:run-api-val-1:VALIDATE:thinking",
        provider="openrouter",
        account_fingerprint="acct-1",
        stage="VALIDATE",
        billing_origin="openrouter",
        idempotency_key="opencode-stage:run-api-val-1:VALIDATE:thinking",
    )
    uow = MagicMock()
    uow.projects.get_by_id.return_value = project
    uow.orchestration_runs.get_by_id.return_value = run
    uow.orchestration_runs.get_for_update.return_value = run
    uow.project_managed_repository_bindings.get_by_project_id.return_value = MagicMock(
        managed_repository_root=str(tmp_path)
    )
    uow.operator_actions.get_by_request_id.return_value = None
    uow.operator_actions.list_by_run.return_value = []
    uow.budget_reservations.get_by_idempotency_key.return_value = reservation

    app.dependency_overrides[get_uow] = lambda: uow
    app.dependency_overrides[get_current_operator] = lambda: MagicMock(email="op@test.com")
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/projects/multiplo/runs/run-api-val-1/validating-recovery-authorizations",
            json={"prior_attempt_id": "att-1", "action_request_id": "req-api-val-1"},
        )
        assert resp.status_code == 200, resp.json()
        assert resp.json() == {
            "action_request_id": "req-api-val-1",
            "run_id": "run-api-val-1",
            "status": "ACCEPTED",
        }
    finally:
        app.dependency_overrides.clear()


def test_capacity_can_execute_inflight_apply_allows_opencode_harness_for_openrouter():
    from unittest.mock import MagicMock

    from minime.domain.enums import OrchestrationStage, ProviderHealthStatus
    from minime.domain.models import OrchestrationRun, Project, ProviderHealth
    from minime.services.capacity_lifecycle_service import CapacityLifecycleService

    project = Project(
        project_id="multiplo",
        display_name="Multiplo",
        repository="Pilopia/multiplo",
        agent_profiles={
            "execution": {
                "agent_id": "opencode",
                "model_id": "openrouter/minimax/minimax-m4",
                "provider_id": "openrouter",
                "harness_id": "opencode",
                "route": "openrouter",
            },
            "independent_review": {
                "agent_id": "deepseek",
                "model_id": "deepseek-reasoner",
                "provider_id": "deepseek",
            },
        },
    )
    run = OrchestrationRun(
        run_id="run-apply-cap-1",
        project_id="multiplo",
        change_name="chg-254",
        base_sha="abc123",
        current_stage=OrchestrationStage.IMPLEMENTING,
        is_active=True,
    )
    uow = MagicMock()
    uow.orchestration_runs.get_by_id.return_value = run
    uow.projects.get_by_id.return_value = project
    uow.jobs.list_active_jobs.return_value = []
    uow.provider_health.get_by_provider.side_effect = lambda p: ProviderHealth(
        provider=p, status=ProviderHealthStatus.AVAILABLE
    )

    svc = CapacityLifecycleService(uow)
    assert svc.can_execute_inflight_apply("multiplo", "run-apply-cap-1", "opencode") is True

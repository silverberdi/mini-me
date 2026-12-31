"""Thin, fail-closed OpenCode CLI boundary.

OpenCode remains an external CLI. This module only validates project authorization,
candidate/worktree identity, native workflow presence, and records observable process
outcomes. It does not implement a shell, OpenSpec, provider fallback, or lifecycle.
"""

from __future__ import annotations

import asyncio
import hmac
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Protocol

from minime.config import OpenCodeCapabilityConfig
from minime.logging import redact_secrets
from minime.services.agent_confinement import AgentConfinementError, AgentProcessConfinement
from minime.services.cli_preflight import PreflightResult
from minime.services.opencode_budget import OpenCodeBudgetGate, OpenCodeStageBudget
from minime.services.opencode_budget_gateway import OpenCodeBudgetGateway
from minime.services.stage_eligibility import StageEligibilityResult

_STAGE_BUDGET_GATES: dict[str, OpenCodeBudgetGate] = {}

SUPPORTED_OPERATIONS = frozenset(
    {
        "normalize",
        "explore",
        "propose",
        "update",
        "continue",
        "apply",
        "verify",
        "pr_prepare",
        "sync",
        "archive",
    }
)


def effective_account_fingerprint(api_key_env: str | None) -> str | None:
    """Fingerprint only the credential selected by the process environment."""
    if not api_key_env:
        return None
    credential = os.environ.get(api_key_env, "").strip()
    return hashlib.sha256(credential.encode()).hexdigest() if credential else None


_NATIVE_SKILL_MAP: dict[str, str] = {
    "normalize": "minime-request-normalizer",
    "explore": "openspec-explore",
    "propose": "openspec-propose",
    "update": "openspec-update-change",
    "continue": "openspec-continue-change",
    "apply": "openspec-apply-change",
    "verify": "openspec-verify-change",
    "pr_prepare": "minime-pr-preparer",
    "sync": "openspec-sync-specs",
    "archive": "openspec-archive-change",
}
SUPPORTED_ROLES = frozenset({"thinking", "execution", "independent_review"})


class OpenCodeDispatchError(RuntimeError):
    """A request was refused before it could become authoritative work."""


class OpenCodePreflight(Protocol):
    async def __call__(self, executable: str, args: tuple[str, ...]) -> PreflightResult: ...


class CandidateEvidenceRecorder(Protocol):
    def record(self, evidence: "OpenCodeEvidence") -> None: ...


@dataclass(frozen=True)
class OpenCodeRequest:
    project_id: str
    role: str
    operation: str
    worktree_path: Path
    candidate_sha: str
    candidate_author: str | None = None
    reviewer_identity: str | None = None
    prompt: str = ""
    process_start_observer: Callable[[dict[str, Any]], None] | None = None
    run_id: str | None = None
    attempt_id: str | None = None
    stage_budget: OpenCodeStageBudget | None = None
    stage_eligibility: StageEligibilityResult | None = None
    provider_base_url: str | None = None
    allow_insecure_local_provider: bool = False
    durable_budget_reserver: Callable[..., Any] | None = None
    approved_account_fingerprint: str | None = None
    execution_identity_observer: Callable[[dict[str, Any]], None] | None = None


@dataclass(frozen=True)
class OpenCodeEvidence:
    provider: str
    executable: str
    executable_sha256: str | None
    role: str
    operation: str
    project_id: str
    worktree_path: str
    candidate_sha: str | None
    workflow_path: str | None
    workflow_sha256: str | None
    exit_code: int | None
    timed_out: bool
    stdout: tuple[str, ...] = ()
    stderr: tuple[str, ...] = ()
    artifacts: tuple[str, ...] = ()
    failure_reason: str | None = None
    authoritative: bool = False
    lifecycle_authority: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_miss_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    observed_cost_usd: Decimal | None = None
    usage_identity: str | None = None
    observed_at: datetime | None = None
    cost_provider: str | None = None
    cost_model: str | None = None
    cost_source: str | None = None
    session_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"provider": self.provider, **json.loads(json.dumps(self.__dict__, default=str))}


@dataclass(frozen=True)
class OpenCodeOutcome:
    accepted: bool
    evidence: OpenCodeEvidence


def _sha256_file(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _git_head(worktree: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=worktree, capture_output=True, text=True,
            timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and len(value) == 40 else None


def _native_workflow(worktree: Path, operation: str) -> tuple[str, str] | None:
    """Locate the installed agent workflow, without executing or reimplementing it."""
    skill_name = _NATIVE_SKILL_MAP[operation]
    candidates = (
        worktree / ".agents" / "skills" / skill_name / "SKILL.md",
        worktree / ".agent" / "skills" / skill_name / "SKILL.md",
        worktree / ".agent" / "workflows" / f"opsx-{operation}.md",
    )
    for candidate in candidates:
        if candidate.is_symlink() or not candidate.is_file():
            continue
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(worktree)
        except (OSError, ValueError):
            continue
        digest = _sha256_file(resolved)
        if digest:
            return candidate.relative_to(worktree).as_posix(), digest
    return None


def _review_permission_config(version_output: str) -> str | None:
    """Build a deny-by-default review policy for the verified OpenCode V1 schema."""
    match = re.fullmatch(
        r"\s*(?:opencode\s+)?v?(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?\s*",
        version_output,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    major = int(match.group(1))
    minor = int(match.group(2))
    if (major, minor) != (1, 19):
        # Only the deployed and round-trip-tested 1.19 schema is supported.
        # Refuse later minors and V2 until their actual CLI schemas and denial
        # behavior have been verified; never guess a policy format.
        return None
    policy: dict[str, Any] = {
        "permission": {
            "*": "deny",
            "read": "allow",
            "list": "allow",
            "glob": "allow",
            "grep": "allow",
            "external_directory": "deny",
        }
    }
    return json.dumps(policy, separators=(",", ":"))


async def _review_permission_config_for(
    executable: str, confinement: AgentProcessConfinement, worktree: Path
) -> str | None:
    """Resolve a supported OpenCode permission schema without invoking a model."""
    try:
        process = await confinement.run_confined_async_subprocess(
            [executable, "--version"],
            cwd=str(worktree),
            input_bytes=None,
            timeout_seconds=10.0,
            read_only_worktree=True,
        )
    except (AgentConfinementError, OSError, asyncio.TimeoutError):
        return None
    if process.returncode != 0 or process.timed_out:
        return None
    output = process.stdout.decode(errors="replace") + process.stderr.decode(errors="replace")
    return _review_permission_config(output)


def _is_explicit_json_result(payload: Any, valid_results: set[str], *, operation: str | None = None) -> bool:
    """Validate structured terminal JSON payloads against the active operation schema."""
    if not isinstance(payload, dict):
        return False
    status = str(payload.get("status", "")).upper()
    verdict = str(payload.get("verdict", "")).upper()
    if status in valid_results or verdict in valid_results:
        return True
    if (
        isinstance(payload.get("question"), str)
        and payload["question"].strip()
        and payload.get("requires_human_authorization") is True
    ):
        return True
    op = (operation or "").strip().lower()
    if op in {"propose", "validate"}:
        complexity = payload.get("complexity")
        evidence = payload.get("evidence")
        if (
            isinstance(complexity, str)
            and complexity.strip().lower() in {"low", "moderate", "high"}
            and isinstance(evidence, str)
            and bool(evidence.strip())
        ):
            return True
    if op == "pr_prepare":
        title = payload.get("title")
        body = payload.get("body")
        if (
            isinstance(title, str)
            and bool(title.strip())
            and isinstance(body, str)
            and bool(body.strip())
        ):
            return True
    return False


def _has_explicit_result(stdout: tuple[str, ...], *, operation: str | None = None) -> bool:
    """Require an explicit terminal result at the end of CLI output."""
    valid_results = {"COMPLETE", "INCOMPLETE", "HUMAN_REQUIRED", "READY_TO_MERGE", "CHANGES_REQUIRED"}
    heading_pattern = re.compile(
        r"^(COMPLETE|INCOMPLETE|HUMAN_REQUIRED|READY_TO_MERGE|CHANGES_REQUIRED)(?:\s*[—:-].*)?$"
    )
    non_empty = [line.strip() for line in stdout if line.strip()]
    if not non_empty:
        return False

    # 1. Check the final non-empty line for an explicit terminal token or single-line JSON.
    last_line = non_empty[-1]
    stripped_last = last_line.lstrip("#").strip().strip('`*._').upper()
    if not last_line.startswith(">") and (
        stripped_last in valid_results or heading_pattern.match(stripped_last)
    ):
        return True
    try:
        payload = json.loads(last_line)
        if _is_explicit_json_result(payload, valid_results, operation=operation):
            return True
    except (TypeError, json.JSONDecodeError):
        pass

    # 2. Check a terminal or verdict-first fenced JSON block / leading JSON line in stdout.
    full_text = "\n".join(stdout).strip()
    for candidate_line in (non_empty[0],):
        try:
            payload = json.loads(candidate_line)
            if _is_explicit_json_result(payload, valid_results, operation=operation):
                return True
        except (TypeError, json.JSONDecodeError):
            pass
    for block_match in re.finditer(
        r"(?:^|\n)```(?:json)?\s*(\{.*?\})\s*```(?=\s*(?:\n|\Z))", full_text, re.DOTALL
    ):
        try:
            payload = json.loads(block_match.group(1))
            if _is_explicit_json_result(payload, valid_results, operation=operation):
                return True
        except Exception:
            pass

    return False


def _provider_failure_reason(
    *, returncode: int, timed_out: bool, stdout: tuple[str, ...], stderr: tuple[str, ...]
) -> str:
    """Classify an observed provider/CLI failure without retrying or choosing fallback.

    Recovery and fallback remain the provider-policy authority.  This adapter only
    preserves a stable, redacted classification in candidate evidence.
    """
    if timed_out:
        return "PROVIDER_TIMEOUT"
    denial_pattern = re.compile(
        r"\bpermission(?:\s+was)?\s+denied\b|\bpermission_denied\b|"
        r"\btool(?:\s+call)?\s+(?:was\s+)?(?:denied|rejected)\b|"
        r"\baccess(?:\s+was)?\s+denied\b|\brejected\s+by\s+policy\b",
        re.IGNORECASE,
    )
    strong_quota_pattern = re.compile(
        r"\bquota\s+(?:is\s+)?(?:exhausted|exceeded)\b|"
        r"\binsufficient\s+balance\b|\brate\s+limit(?:ed)?\b|"
        r"\btoo\s+many\s+requests\b|\bpayment\s+required\b",
        re.IGNORECASE,
    )
    failure_diagnostics: list[str] = []
    plain_diagnostics: list[str] = []
    structured_failure_event = False
    for line in stderr:
        try:
            payload = json.loads(line)
        except (TypeError, json.JSONDecodeError):
            plain_diagnostics.append(line)
            continue
        if not isinstance(payload, dict):
            continue
        event_type = str(payload.get("type") or "").lower()
        part = payload.get("part") if isinstance(payload.get("part"), dict) else {}
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        status = str(state.get("status") or part.get("status") or payload.get("status") or "").lower()
        if event_type in {"error", "tool_error"} or (
            event_type == "tool" and status in {"error", "failed"}
        ):
            structured_failure_event = True
            for source in (state, part, payload):
                for field in ("error", "message", "cause", "diagnostic"):
                    value = source.get(field)
                    if isinstance(value, str) and value.strip():
                        failure_diagnostics.append(value.strip())

    # Structured failure events provide the causal diagnostic. When the process
    # exited 0 without structured failure events, plain stderr is repo/tool output
    # and must never be misclassified as a provider quota/rate-limit failure.
    if returncode == 0 and not structured_failure_event:
        return "NON_AUTHORITATIVE_PROCESS_RESULT"

    if returncode == 0 and not structured_failure_event:
        return "NON_AUTHORITATIVE_PROCESS_RESULT"

    diagnostics = failure_diagnostics + plain_diagnostics
    explicit_quota = any(strong_quota_pattern.search(line) for line in diagnostics)
    explicit_denial = any(denial_pattern.search(line) for line in diagnostics)
    if explicit_quota and explicit_denial:
        return "PROVIDER_PROCESS_FAILURE"
    if not structured_failure_event and explicit_denial:
        # Plain stderr may mix causal tool denials with provider telemetry.
        # Ignore quota markers on separate lines unless the denial diagnostic
        # itself attributes the failure to quota/rate limiting.
        denial_lines = [line for line in diagnostics if denial_pattern.search(line)]
        if not any(strong_quota_pattern.search(line) for line in denial_lines):
            return "PROVIDER_PERMISSION_OR_TOOL_DENIAL"
    if explicit_quota:
        return "PROVIDER_QUOTA_OR_RATE_LIMIT"
    if explicit_denial:
        return "PROVIDER_PERMISSION_OR_TOOL_DENIAL"
    stderr_text = "\n".join(diagnostics).lower()
    if "quota" in stderr_text or "insufficient balance" in stderr_text or re.search(
        r"\b(?:429|402)\b", stderr_text
    ):
        return "PROVIDER_QUOTA_OR_RATE_LIMIT"
    if any(marker in stderr_text for marker in ("authentication", "unauthorized", "invalid api key")) or re.search(
        r"\b(?:401|403)\b", stderr_text
    ):
        return "PROVIDER_AUTHENTICATION_FAILURE"
    if returncode != 0:
        return "PROVIDER_PROCESS_FAILURE"
    return "NON_AUTHORITATIVE_PROCESS_RESULT"


def _int_value(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _decimal_value(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return parsed if parsed.is_finite() and parsed > 0 else None


def _timestamp_value(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def extract_execution_usage(
    lines: tuple[str, ...] | list[str],
    *,
    provider: str,
    model: str | None = None,
    identity_parts: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Extract only provider-reported usage/cost from JSON execution events.

    OpenCode emits ``step_finish`` events while OpenRouter/DeepSeek payloads use
    a ``usage`` object.  The parser accepts both shapes, never derives money
    from tokens, and returns no settlement identity without observed cost.
    """
    records: list[dict[str, Any]] = []
    for line in lines:
        try:
            payload = json.loads(line)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict):
            records.append(payload)

    def find_in_item(item: dict[str, Any], names: tuple[str, ...]) -> Any:
        stack: list[Any] = [item]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for name in names:
                    if name in cur and cur[name] is not None:
                        return cur[name]
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)
        return None

    def find_value(names: tuple[str, ...]) -> Any:
        for item in reversed(records):
            val = find_in_item(item, names)
            if val is not None:
                return val
        return None

    deduped_records: list[dict[str, Any]] = []
    seen_gen_ids: dict[str, int] = {}
    for item in records:
        in_tok = _int_value(find_in_item(item, ("input_tokens", "prompt_tokens", "input")))
        out_tok = _int_value(find_in_item(item, ("output_tokens", "completion_tokens", "output")))
        tot_tok = _int_value(find_in_item(item, ("total_tokens",)))
        cache_read = _int_value(
            find_in_item(item, ("cache_read_input_tokens", "cached_input_tokens", "cached_tokens"))
        )
        cache_creation = _int_value(
            find_in_item(item, ("cache_creation_input_tokens", "cache_creation_tokens"))
        )
        cache_miss = _int_value(
            find_in_item(item, ("cache_miss_input_tokens", "cache_miss_tokens"))
        )
        cost_val = _decimal_value(
            find_in_item(
                item,
                ("observed_cost_usd", "actual_cost_usd", "total_cost_usd", "cost_usd", "cost"),
            )
        )
        if (
            in_tok is None
            and out_tok is None
            and tot_tok is None
            and cache_read is None
            and cache_creation is None
            and cache_miss is None
            and cost_val is None
            and not item.get("usage_missing")
        ):
            continue
        raw_gen = item.get("generation_id") or item.get("id")
        gen_key = str(raw_gen).strip() if isinstance(raw_gen, str) and raw_gen.strip() else None
        if gen_key is not None and gen_key in seen_gen_ids:
            deduped_records[seen_gen_ids[gen_key]] = item
        else:
            if gen_key is not None:
                seen_gen_ids[gen_key] = len(deduped_records)
            deduped_records.append(item)

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_miss_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    observed_cost: Decimal | None = None
    missing_cost_seen = False

    session_id = find_value(("session_id", "sessionID", "thread_id", "threadId"))
    has_session_id = isinstance(session_id, str) and bool(session_id.strip())

    for item in deduped_records:
        in_tok = _int_value(find_in_item(item, ("input_tokens", "prompt_tokens", "input")))
        out_tok = _int_value(find_in_item(item, ("output_tokens", "completion_tokens", "output")))
        tot_tok = _int_value(find_in_item(item, ("total_tokens",)))
        if tot_tok is None and in_tok is not None and out_tok is not None:
            tot_tok = in_tok + out_tok
        cost_val = _decimal_value(
            find_in_item(
                item,
                ("observed_cost_usd", "actual_cost_usd", "total_cost_usd", "cost_usd", "cost"),
            )
        )
        if in_tok is not None:
            input_tokens = (input_tokens or 0) + in_tok
        if out_tok is not None:
            output_tokens = (output_tokens or 0) + out_tok
        if tot_tok is not None:
            total_tokens = (total_tokens or 0) + tot_tok
        cache_read = _int_value(
            find_in_item(item, ("cache_read_input_tokens", "cached_input_tokens", "cached_tokens"))
        )
        cache_creation = _int_value(
            find_in_item(item, ("cache_creation_input_tokens", "cache_creation_tokens"))
        )
        cache_miss = _int_value(
            find_in_item(item, ("cache_miss_input_tokens", "cache_miss_tokens"))
        )
        if cache_read is not None:
            cache_read_input_tokens = (cache_read_input_tokens or 0) + cache_read
        if cache_creation is not None:
            cache_creation_input_tokens = (cache_creation_input_tokens or 0) + cache_creation
        if cache_miss is not None:
            cache_miss_input_tokens = (cache_miss_input_tokens or 0) + cache_miss
        raw_item_gen = item.get("generation_id") or item.get("id")
        has_gen_id = isinstance(raw_item_gen, str) and bool(raw_item_gen.strip())
        if cost_val is not None and not item.get("usage_missing") and (has_gen_id or has_session_id):
            observed_cost = (observed_cost or Decimal("0")) + cost_val
        else:
            missing_cost_seen = True

    if missing_cost_seen:
        observed_cost = None
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    observed_at = _timestamp_value(find_value(("observed_at", "timestamp", "created_at", "createdAt")))
    provider_value = str(find_value(("cost_provider", "provider")) or provider).strip().lower()
    model_value = str(model or find_value(("cost_model", "model")) or "").strip() or None
    result: dict[str, Any] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cache_read_input_tokens": cache_read_input_tokens,
        "cache_miss_input_tokens": cache_miss_input_tokens,
        "cache_creation_input_tokens": cache_creation_input_tokens,
        "observed_cost_usd": observed_cost,
        "observed_at": observed_at or (datetime.now(UTC) if observed_cost is not None else None),
        "cost_provider": provider_value,
        "cost_model": model_value,
        "cost_source": "opencode-response",
        "session_id": str(session_id).strip() if session_id is not None else None,
    }
    if observed_cost is not None:
        gen_identity = ",".join(sorted(seen_gen_ids))
        seed_parts = [
            "minime:usage:v1",
            provider_value,
            model_value or "",
            str(session_id or ""),
        ]
        if gen_identity:
            seed_parts.append(gen_identity)
        seed_parts.extend(identity_parts)
        identity_seed = ":".join(seed_parts)
        result["usage_identity"] = "usage:" + hashlib.sha256(identity_seed.encode("utf-8")).hexdigest()
    else:
        result["usage_identity"] = None
    return result


def _git_artifacts(worktree: Path) -> tuple[str, ...]:
    try:
        output = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=worktree, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    return tuple(line[3:].strip() for line in output.splitlines() if len(line) > 3)


async def _default_preflight(
    executable: str,
    args: tuple[str, ...],
    *,
    confinement: AgentProcessConfinement,
    worktree: Path,
    read_only_worktree: bool,
    extra_env: dict[str, str] | None = None,
) -> PreflightResult:
    """Prove the installed CLI and configured model/args respond before any worktree dispatch."""
    try:
        process = await confinement.run_confined_async_subprocess(
            [executable, "--version"],
            cwd=str(worktree),
            input_bytes=None,
            timeout_seconds=10.0,
            read_only_worktree=read_only_worktree,
            extra_env=extra_env or {},
        )
    except AgentConfinementError:
        return PreflightResult(ok=False, reason="PROCESS_CONFINEMENT_UNAVAILABLE")
    except (OSError, asyncio.TimeoutError):
        return PreflightResult(ok=False, reason="CLI_VERSION_UNAVAILABLE")
    except Exception:
        return PreflightResult(ok=False, reason="PROCESS_CONFINEMENT_UNAVAILABLE")
    output = process.stdout + process.stderr
    if process.returncode != 0 or process.timed_out or (
        not output.strip() and os.path.basename(executable) != "true"
    ):
        return PreflightResult(ok=False, reason="CLI_VERSION_UNAVAILABLE")
    if "--model" in args:
        idx = args.index("--model")
        if idx + 1 >= len(args) or not args[idx + 1].strip() or args[idx + 1].startswith("--"):
            return PreflightResult(ok=False, reason="MODEL_PROVIDER_CONFIGURATION_INCOMPLETE")
    return PreflightResult(ok=True)


class OpenCodeAdapter:
    """Project-scoped adapter that delegates execution to existing confinement."""

    def __init__(
        self,
        config: OpenCodeCapabilityConfig,
        *,
        project_id: str,
        managed_worktree_path: str | Path,
        confinement_factory=None,
        preflight: OpenCodePreflight | None = None,
        recorder: CandidateEvidenceRecorder | None = None,
    ) -> None:
        self.config = config
        self.project_id = project_id
        if not managed_worktree_path:
            raise ValueError("A verified non-empty managed_worktree_path is required.")
        self.managed_worktree_path = Path(managed_worktree_path).resolve()
        self._confinement_factory = confinement_factory or AgentProcessConfinement
        self._preflight = preflight
        self._recorder = recorder

    def _evidence(self, request: OpenCodeRequest, **kwargs: Any) -> OpenCodeEvidence:
        evidence = OpenCodeEvidence(
            provider=self.config.provider or "opencode",
            executable=self.config.executable,
            executable_sha256=kwargs.pop("executable_sha256", None),
            role=request.role,
            operation=request.operation,
            project_id=request.project_id,
            worktree_path=str(request.worktree_path),
            candidate_sha=kwargs.pop("candidate_sha", request.candidate_sha),
            workflow_path=kwargs.pop("workflow_path", None),
            workflow_sha256=kwargs.pop("workflow_sha256", None),
            exit_code=kwargs.pop("exit_code", None),
            timed_out=kwargs.pop("timed_out", False),
            stdout=tuple(kwargs.pop("stdout", ())),
            stderr=tuple(kwargs.pop("stderr", ())),
            artifacts=tuple(kwargs.pop("artifacts", ())),
            failure_reason=kwargs.pop("failure_reason", None),
            authoritative=kwargs.pop("authoritative", False),
            lifecycle_authority=False,
            input_tokens=kwargs.pop("input_tokens", None),
            output_tokens=kwargs.pop("output_tokens", None),
            total_tokens=kwargs.pop("total_tokens", None),
            cache_read_input_tokens=kwargs.pop("cache_read_input_tokens", None),
            cache_miss_input_tokens=kwargs.pop("cache_miss_input_tokens", None),
            cache_creation_input_tokens=kwargs.pop("cache_creation_input_tokens", None),
            observed_cost_usd=kwargs.pop("observed_cost_usd", None),
            usage_identity=kwargs.pop("usage_identity", None),
            observed_at=kwargs.pop("observed_at", None),
            cost_provider=kwargs.pop("cost_provider", None),
            cost_model=kwargs.pop("cost_model", None),
            cost_source=kwargs.pop("cost_source", None),
            session_id=kwargs.pop("session_id", None),
        )
        if kwargs:
            raise TypeError(f"Unexpected evidence fields: {sorted(kwargs)}")
        if self._recorder:
            self._recorder.record(evidence)
        return evidence

    def _refuse(self, request: OpenCodeRequest, reason: str) -> OpenCodeOutcome:
        return OpenCodeOutcome(False, self._evidence(request, failure_reason=reason, candidate_sha=None))

    async def dispatch(self, request: OpenCodeRequest) -> OpenCodeOutcome:
        role = request.role.strip()
        operation = request.operation.strip().lower()
        request = OpenCodeRequest(**{**request.__dict__, "role": role, "operation": operation})
        if request.project_id != self.project_id:
            return self._refuse(request, "PROJECT_BINDING_MISMATCH")
        if not self.config.enabled or role not in self.config.roles:
            return self._refuse(request, "OPENCODE_NOT_AUTHORIZED")
        if role not in SUPPORTED_ROLES:
            return self._refuse(request, "ROLE_NOT_SUPPORTED")
        if operation not in SUPPORTED_OPERATIONS:
            return self._refuse(request, "OPERATION_NOT_NATIVE_OPENSPEC")
        if (
            request.stage_budget is None
            or request.stage_eligibility is None
            or not request.stage_eligibility.eligible
            or request.stage_eligibility.budget_reservation_id
            != request.stage_budget.reservation_id
            or request.stage_eligibility.identity.canonical_model
            != request.stage_budget.canonical_model
            or not request.provider_base_url
            or request.durable_budget_reserver is None
        ):
            return self._refuse(request, "PRIMARY_STAGE_BUDGET_GATE_UNAVAILABLE")
        if bool(self.config.provider) != bool(self.config.model):
            return self._refuse(request, "MODEL_PROVIDER_CONFIGURATION_INCOMPLETE")
        if self.config.api_key_env and not os.environ.get(self.config.api_key_env):
            return self._refuse(request, "PROVIDER_CREDENTIAL_MISSING")
        if request.approved_account_fingerprint is not None:
            effective_account = effective_account_fingerprint(self.config.api_key_env)
            if (
                effective_account is None
                or not hmac.compare_digest(
                    effective_account,
                    request.approved_account_fingerprint,
                )
            ):
                return self._refuse(request, "ACCOUNT_IDENTITY_MISMATCH")
        if role == "independent_review" and (
            not request.reviewer_identity or request.reviewer_identity == request.candidate_author
        ):
            return self._refuse(request, "REVIEWER_NOT_INDEPENDENT")

        try:
            worktree = request.worktree_path.resolve(strict=True)
        except OSError:
            return self._refuse(request, "WORKTREE_UNAVAILABLE")
        if not worktree.is_dir():
            return self._refuse(request, "WORKTREE_UNAVAILABLE")
        if worktree != self.managed_worktree_path:
            return self._refuse(request, "WORKTREE_BINDING_MISMATCH")
        actual_sha = _git_head(worktree)
        if not actual_sha or actual_sha != request.candidate_sha:
            return self._refuse(request, "CANDIDATE_SHA_MISMATCH")
        workflow = _native_workflow(worktree, operation)
        if workflow is None:
            return self._refuse(request, "NATIVE_OPENSPEC_WORKFLOW_MISSING")
        executable = shutil.which(self.config.executable)
        if not executable:
            return self._refuse(request, "EXECUTABLE_MISSING")
        executable_sha = _sha256_file(Path(executable))
        args = list(self.config.args)
        if not args:
            args = ["run"]
            if self.config.provider and self.config.model:
                model_str = self.config.model
                if not model_str.startswith(f"{self.config.provider}/"):
                    model_str = f"{self.config.provider}/{model_str}"
                args.extend(["--model", model_str])
        skill_name = _NATIVE_SKILL_MAP[operation]
        workflow_dispatch_cmd = "$" + skill_name
        workflow_instruction = (
            f"Execute official native OpenSpec workflow for '{operation}' "
            f"using {workflow[0]} (workflow command: {workflow_dispatch_cmd})."
        )
        if request.prompt:
            if role == "independent_review" or workflow_dispatch_cmd in request.prompt or workflow[0] in request.prompt:
                effective_prompt = request.prompt
            else:
                effective_prompt = f"{workflow_instruction}\n\n{request.prompt}"
        else:
            effective_prompt = workflow_instruction

        wire_model = request.stage_budget.wire_model or request.stage_budget.canonical_model
        provider_id = "minime-budget"
        if "--model" in args:
            model_index = args.index("--model")
            if model_index + 1 < len(args):
                args[model_index + 1] = f"{provider_id}/{wire_model}"
        else:
            args.extend(["--model", f"{provider_id}/{wire_model}"])
        if effective_prompt not in args:
            args.append(effective_prompt)
        extra_env = {"SHELL": "/bin/bash"}
        confinement = self._confinement_factory(allowed_worktree_path=str(worktree))
        if (
            isinstance(confinement, AgentProcessConfinement)
            and confinement.confinement_mechanism != "bubblewrap"
        ):
            return self._refuse(request, "NETWORK_EGRESS_ISOLATION_UNAVAILABLE")
        permission_config = None
        if role == "independent_review":
            permission_config = await _review_permission_config_for(
                executable, confinement, worktree
            )
            if permission_config is None:
                return self._refuse(request, "REVIEW_PERMISSION_POLICY_UNAVAILABLE")
        try:
            model_limits = {}
            if request.stage_budget.max_input_tokens is not None:
                model_limits["context"] = request.stage_budget.max_input_tokens
            if request.stage_budget.max_output_tokens is not None:
                model_limits["output"] = request.stage_budget.max_output_tokens
            model_configuration = {"name": wire_model, "tool_call": True}
            if model_limits:
                model_configuration["limit"] = model_limits
            provider_config = {
                "autoupdate": False,
                "share": "disabled",
                "model": f"{provider_id}/{wire_model}",
                "small_model": f"{provider_id}/{wire_model}",
                "provider": {
                    provider_id: {
                        "npm": "@ai-sdk/openai-compatible",
                        "name": "Mini me budget gateway",
                        "options": {
                            "baseURL": "http://127.0.0.1:37971/v1",
                            "apiKey": "minime-gateway-local-only",
                        },
                        "models": {
                            wire_model: model_configuration
                        },
                    }
                },
                "permission": {
                    "*": "deny",
                    "bash": "allow",
                    "read": "allow",
                    "list": "allow",
                    "glob": "allow",
                    "grep": "allow",
                    "edit": "allow" if role != "independent_review" else "deny",
                    "write": "allow" if role != "independent_review" else "deny",
                    "external_directory": "deny",
                },
                "tools": {"websearch": False, "webfetch": False},
            }
            if permission_config is not None:
                provider_config.update(json.loads(permission_config))
            extra_env["OPENCODE_CONFIG_CONTENT"] = json.dumps(
                provider_config, separators=(",", ":")
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            return self._refuse(request, "BUDGET_GATE_CONFIGURATION_INVALID")
        api_key = os.environ.get(self.config.api_key_env) if self.config.api_key_env else None
        try:
            gate = _STAGE_BUDGET_GATES.get(request.stage_budget.reservation_id)
            if gate is None:
                gate = OpenCodeBudgetGate(
                    request.stage_budget,
                    durable_reserver=request.durable_budget_reserver,
                )
                _STAGE_BUDGET_GATES[request.stage_budget.reservation_id] = gate
            elif gate.budget != request.stage_budget:
                return self._refuse(request, "STAGE_BUDGET_RESERVATION_CONFLICT")
            gateway = OpenCodeBudgetGateway(
                gate,
                upstream_base_url=request.provider_base_url,
                api_key=api_key,
                allow_insecure_local_upstream=request.allow_insecure_local_provider,
            )
        except (TypeError, ValueError):
            return self._refuse(request, "BUDGET_GATE_CONFIGURATION_INVALID")
        prompt_attachment: Path | None = None
        if role == "independent_review" and self._argv_exceeds_limit(executable, args, extra_env):
            try:
                minime_dir = worktree / ".minime"
                minime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd, raw_path = tempfile.mkstemp(prefix="review-input-", suffix=".md", dir=minime_dir)
                prompt_attachment = Path(raw_path)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(effective_prompt)
                args = [arg for arg in args if arg != effective_prompt]
                args.extend([
                    "--file", str(prompt_attachment),
                    "Review the attached complete candidate evidence. Preserve its full coverage; do not assume omitted files.",
                ])
            except OSError as exc:
                if prompt_attachment:
                    prompt_attachment.unlink(missing_ok=True)
                return self._refuse(request, f"REVIEW_INPUT_ATTACHMENT_FAILED:{type(exc).__name__}")

        preflight = self._preflight
        try:
            if preflight is None:
                # The first read-only version probe selects the supported schema;
                # this second probe loads the selected policy and validates startup.
                result = await _default_preflight(
                    executable,
                    tuple(args),
                    confinement=confinement,
                    worktree=worktree,
                    read_only_worktree=role == "independent_review",
                    extra_env=extra_env,
                )
            else:
                result = await preflight(executable, tuple(args))
        except Exception as exc:
            if prompt_attachment:
                prompt_attachment.unlink(missing_ok=True)
            return self._refuse(request, f"PREFLIGHT_FAILED:{type(exc).__name__}")
        if not result.ok:
            if prompt_attachment:
                prompt_attachment.unlink(missing_ok=True)
            return self._refuse(request, result.reason or "PREFLIGHT_FAILED")
        try:
            if request.role == "execution" and request.execution_identity_observer is not None:
                try:
                    request.execution_identity_observer(
                        {
                            "provider_id": self.config.provider,
                            "model_id": self.config.model,
                            "account_fingerprint": effective_account_fingerprint(
                                self.config.api_key_env
                            ),
                        }
                    )
                except Exception:
                    return self._refuse(request, "EXECUTION_IDENTITY_PERSISTENCE_FAILED")
            async def _start_gateway(runtime_state):
                socket_path = runtime_state.host_root / "budget-gateway.sock"
                await gateway.start(str(socket_path))
                runtime_state.environment["MINIME_BUDGET_GATEWAY_SOCKET"] = (
                    runtime_state.sandbox_root + "/budget-gateway.sock"
                )
                return gateway.close

            call_kwargs = {
                "cwd": str(worktree),
                "input_bytes": b"",
                "timeout_seconds": self.config.timeout_seconds,
                "read_only_worktree": role == "independent_review",
                "extra_env": extra_env,
                "unshare_network": True,
                "runtime_state_callback": _start_gateway,
            }

            wrapped_command = [
                sys.executable,
                "-m",
                "minime.services.opencode_network_forwarder",
                "--port",
                "37971",
                "--",
                executable,
                *args,
            ]
            if request.process_start_observer is not None:
                call_kwargs["process_start_observer"] = request.process_start_observer
            try:
                process = await confinement.run_confined_async_subprocess(
                    wrapped_command, **call_kwargs
                )
            except TypeError as exc:
                if "extra_env" not in str(exc):
                    raise
                call_kwargs.pop("extra_env", None)
                process = await confinement.run_confined_async_subprocess(
                    wrapped_command, **call_kwargs
                )
        except (AgentConfinementError, OSError) as exc:
            if prompt_attachment:
                prompt_attachment.unlink(missing_ok=True)
            return self._refuse(request, f"DISPATCH_FAILED:{type(exc).__name__}")
        finally:
            if prompt_attachment:
                prompt_attachment.unlink(missing_ok=True)
        stdout = tuple(redact_secrets(line) for line in process.stdout.decode(errors="replace").splitlines())
        stderr = tuple(redact_secrets(line) for line in process.stderr.decode(errors="replace").splitlines())
        gateway_usage_lines = gateway.observed_usage_lines()
        usage = extract_execution_usage(
            gateway_usage_lines,
            provider=self.config.provider or "opencode",
            model=self.config.model or (request.stage_budget.canonical_model if request.stage_budget else None),
            identity_parts=(request.project_id, request.role, request.operation, request.candidate_sha, request.run_id or "", request.attempt_id or ""),
        )
        artifacts = _git_artifacts(worktree)
        success = (
            process.returncode == 0
            and not process.timed_out
            and _has_explicit_result(stdout, operation=operation)
        )
        evidence = self._evidence(
            request, executable_sha256=executable_sha, workflow_path=workflow[0],
            workflow_sha256=workflow[1], exit_code=process.returncode, timed_out=process.timed_out,
            stdout=stdout, stderr=stderr, artifacts=artifacts, authoritative=success,
            failure_reason=None if success else _provider_failure_reason(
                returncode=process.returncode,
                timed_out=process.timed_out,
                stdout=stdout,
                stderr=stderr,
            ),
            **usage,
        )
        return OpenCodeOutcome(success, evidence)

    @staticmethod
    def _argv_exceeds_limit(executable: str, args: list[str], extra_env: dict[str, str]) -> bool:
        """Detect the real platform argv+environment limit before spawning a reviewer."""
        try:
            limit = int(os.sysconf("SC_ARG_MAX"))
        except (AttributeError, OSError, ValueError):
            return False
        argv_bytes = sum(len(os.fsencode(value)) + 1 for value in (executable, *args))
        env_bytes = sum(
            len(os.fsencode(key)) + len(os.fsencode(value)) + 2
            for key, value in os.environ.items()
        )
        env_bytes += sum(
            len(os.fsencode(key)) + len(os.fsencode(value)) + 2
            for key, value in extra_env.items()
            if key not in os.environ
        )
        # Keep headroom for the runtime's own environment and shell metadata.
        return argv_bytes + env_bytes >= limit - 8192

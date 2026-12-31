"""Consolidated agent process runner with sandboxing, capacity preflight, and dynamic OpenSpec resolution."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from minime.config import (
    AppConfig,
    CliInvocationProfile,
    load_config,
    resolve_cli_invocation,
)
from minime.domain.enums import ExternalOutcome
from minime.domain.models import JobLog
from minime.logging import get_logger, redact_secrets
from minime.services.agent_confinement import AgentConfinementError, AgentProcessConfinement
from minime.services.opencode_adapter import extract_execution_usage

logger = get_logger("services.agent_runner")

_SKILL_NAME_RE = re.compile(r"(?m)^name:\s*([A-Za-z0-9._-]+)\s*$")
_SKILL_VERSION_RE = re.compile(r"(?m)^\s+version:\s*['\"]?([A-Za-z0-9._-]+)['\"]?\s*$")


class CapacityExhaustedError(RuntimeError):
    """Raised when configured provider capacity cannot safely admit the invocation."""

    def __init__(self, provider_id: str, message: str) -> None:
        super().__init__(message)
        self.provider_id = provider_id


class NativeOpenSpecWorkflowUnavailable(ValueError):
    """Raised when an official OpenSpec workflow is missing or incompatible."""


@dataclass(frozen=True)
class ResolvedWorkflow:
    provider: str
    operation: str
    workflow_name: str
    workflow_path: str
    workflow_sha256: str
    change_name: str
    dispatch_command: str


@dataclass(frozen=True)
class AgentWorkflowHandoff:
    """The agent's terminal answer, not authority over OpenSpec artifacts."""

    status: str
    summary: str
    pending: tuple[str, ...]
    summary_es: str | None = None
    pending_es: tuple[str, ...] = ()


class BoundedJobLogCapture:
    """Persist one bounded, redacted extract per output stream and invocation."""

    MAX_MESSAGE_CHARS = 12_000

    def __init__(self, job_id: str, repository: Any) -> None:
        self.job_id = job_id
        self.repository = repository
        self._flushed: set[tuple[str, str]] = set()

    def flush(self, stdout: str = "", stderr: str = "") -> int:
        saved = 0
        for stream, value in (("stdout", stdout), ("stderr", stderr)):
            message = redact_secrets(str(value or ""))[-self.MAX_MESSAGE_CHARS :]
            if not message:
                continue
            key = (stream, message)
            if key in self._flushed:
                continue
            self.repository.save(
                JobLog(
                    job_id=self.job_id, stream=stream, message=message, timestamp=datetime.now(UTC)
                )
            )
            self._flushed.add(key)
            saved += 1
        return saved

    def flush_result(self, result: Any) -> int:
        return self.flush(
            "\n".join(getattr(result, "stdout", ()) or ()),
            "\n".join(getattr(result, "stderr", ()) or ()),
        )


def parse_agent_workflow_handoff(answer: str) -> AgentWorkflowHandoff | None:
    """Accept one explicit handoff in the authoritative final message only."""
    prefix = "MINIME_WORKFLOW_RESULT:"
    lines = [
        line.strip()[len(prefix) :].strip()
        for line in answer.splitlines()
        if line.strip().startswith(prefix)
    ]
    if len(lines) != 1:
        return None
    try:
        payload = json.loads(lines[0])
    except (ValueError, TypeError):
        return None
    legacy_keys = frozenset({"status", "summary", "pending"})
    localized_keys = legacy_keys | {"summary_es", "pending_es"}
    if not isinstance(payload, dict) or frozenset(payload) not in {legacy_keys, localized_keys}:
        return None
    status = payload["status"]
    summary = payload["summary"]
    pending = payload["pending"]
    if status not in {"COMPLETE", "INCOMPLETE", "HUMAN_REQUIRED"}:
        return None
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 2000:
        return None
    if (
        not isinstance(pending, list)
        or len(pending) > 30
        or not all(
            isinstance(item, str) and bool(item.strip()) and len(item) <= 1000 for item in pending
        )
    ):
        return None
    if (status == "COMPLETE" and pending) or (status != "COMPLETE" and not pending):
        return None
    summary_es = payload.get("summary_es")
    pending_es = payload.get("pending_es")
    if summary_es is not None and (
        not isinstance(summary_es, str) or not summary_es.strip() or len(summary_es) > 2000
    ):
        return None
    if pending_es is not None and (
        not isinstance(pending_es, list)
        or len(pending_es) > 30
        or not all(
            isinstance(item, str) and bool(item.strip()) and len(item) <= 1000
            for item in pending_es
        )
    ):
        return None
    if status == "HUMAN_REQUIRED" and (
        not summary_es or pending_es is None or len(pending_es) != len(pending)
    ):
        return None
    return AgentWorkflowHandoff(
        status=status,
        summary=summary.strip(),
        pending=tuple(pending),
        summary_es=summary_es.strip() if isinstance(summary_es, str) else None,
        pending_es=tuple(pending_es or ()),
    )


@dataclass(frozen=True)
class AgentExecutionResult:
    exit_code: int
    timed_out: bool
    stdout: list[str]
    stderr: list[str]
    duration_ms: int
    preflight_error: str | None = None
    environment_error: bool = False
    workflow: ResolvedWorkflow | None = None
    structured_output: list[str] | None = None
    diagnostic_output: list[str] | None = None
    output_truncated: bool = False
    structured_output_missing: bool = False
    structured_output_too_large: bool = False
    final_response: str | None = None
    final_response_status: str | None = None
    final_response_source: str | None = None
    workflow_handoff: AgentWorkflowHandoff | None = None
    workflow_handoff_required: bool = False
    provider_used: str | None = None
    profile_used: str | None = None
    model_used: str | None = None
    # Monetary data is optional and must be supplied by a provider adapter as
    # observed evidence. Token counters alone are never converted into cost.
    observed_cost_usd: Decimal | None = None
    usage_identity: str | None = None
    observed_at: datetime | None = None
    cost_source: str | None = None
    cost_model: str | None = None
    cost_provider: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_miss_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None

    @property
    def full_output(self) -> str:
        return "\n".join(self.stdout + self.stderr)

    @property
    def response_output(self) -> str:
        """Return only the authoritative provider response channel, excluding diagnostics.

        If final_response_status is specified:
        - Only 'COMPLETE' allows access to final_response.
        - If final_response is missing, empty, or whitespace, it returns ""
          (never falls back to diagnostic stdout or incidental output).
        If final_response_status is not specified (e.g. legacy test fixtures without status):
        - Returns explicit final_response if present, then structured_output, then stdout.
        """
        if self.final_response_status is not None:
            if self.final_response_status != "COMPLETE":
                return ""
            if self.final_response is not None and self.final_response.strip():
                return self.final_response.strip()
            return ""
        if self.final_response is not None and self.final_response.strip():
            return self.final_response.strip()
        if self.structured_output is not None:
            return "\n".join(self.structured_output).strip()
        return "\n".join(self.stdout).strip()

    def contains_token(self, token: str) -> bool:
        return token in self.full_output


class CliAgentRunner:
    """Unified runner for thinker, implementer, and reviewer agents under process confinement."""

    MAX_OUTPUT_LINES = 2500
    MAX_LINE_CHARS = 4000
    MAX_STRUCTURED_OUTPUT_BYTES = 1_048_576
    MAX_FINAL_RESPONSE_BYTES = MAX_STRUCTURED_OUTPUT_BYTES

    @classmethod
    def _extract_final_response(
        cls, stdout: bytes, provider: str, *, captured_incompletely: bool = False
    ) -> tuple[str | None, str, str]:
        """Extract a complete provider answer BEFORE diagnostic log abbreviations.

        This method has no authority over OpenSpec stages: it verifies transport
        completeness only. An incomplete Codex event stream cannot degrade to
        plain text and accidentally authorize a stage from tool logs.
        """
        if captured_incompletely or len(stdout) > 8 * 1024 * 1024:
            return None, "TRUNCATED", "stdout"
        try:
            raw_text = stdout.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return None, "TRUNCATED", "stdout"
        raw_lines = raw_text.splitlines()
        events: list[dict[str, Any]] = []
        recognized = {
            "thread.started",
            "turn.started",
            "turn.completed",
            "turn.failed",
            "item.started",
            "item.updated",
            "item.completed",
        }
        has_native_events = False
        malformed = False
        for line in raw_lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except (TypeError, ValueError):
                malformed = True
                continue
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                malformed = True
                continue
            if event["type"] in recognized:
                has_native_events = True
            events.append(event)
        if has_native_events:
            if provider.lower() != "codex" or malformed:
                return None, "AMBIGUOUS", "codex_ndjson"
            completed = 0
            failed = False
            final_messages: list[str] = []
            for event in events:
                event_type = event.get("type")
                if event_type == "turn.failed":
                    failed = True
                elif event_type == "turn.completed":
                    completed += 1
                elif event_type == "item.completed":
                    item = event.get("item")
                    if not isinstance(item, dict):
                        return None, "AMBIGUOUS", "codex_ndjson"
                    if item.get("type") == "agent_message":
                        if completed or not isinstance(item.get("text"), str):
                            return None, "AMBIGUOUS", "codex_ndjson"
                        if item["text"].strip():
                            final_messages.append(item["text"])
            if failed or completed != 1 or not final_messages:
                return None, "AMBIGUOUS", "codex_ndjson"
            answer = final_messages[-1]
            source = "codex_ndjson"
        else:
            answer = raw_text
            source = "stdout_text"
        if not answer.strip():
            return None, "MISSING", source
        if len(answer.encode("utf-8")) > cls.MAX_FINAL_RESPONSE_BYTES:
            return None, "TRUNCATED", source
        return redact_secrets(answer), "COMPLETE", source

    def __init__(
        self,
        invocation: CliInvocationProfile | list[str] | None = None,
        capacity_service: Any | None = None,
        profiles: dict[tuple[str, str], CliInvocationProfile] | None = None,
    ) -> None:
        if isinstance(invocation, CliInvocationProfile):
            if invocation.prompt_transport not in {"stdin", "argument"}:
                raise ValueError(f"Unsupported prompt transport '{invocation.prompt_transport}'.")
            self.profile = invocation
            self.command = [invocation.executable, *invocation.args]
        elif isinstance(invocation, list):
            self.profile = None
            self.command = list(invocation)
        else:
            self.profile = None
            self.command = []
        self.capacity_service = capacity_service
        self.profiles = profiles or {}

    @classmethod
    def for_project_profiles(
        cls,
        project_profiles: dict[str, Any],
        *,
        config: AppConfig | None = None,
        capacity_service: Any | None = None,
        provider_model_repository: Any | None = None,
    ) -> "CliAgentRunner":
        """Build verified CLI invocations from the persisted F2 profile selection."""
        if not isinstance(project_profiles, dict):
            raise ValueError("Project agent profiles are missing or invalid.")
        invocation_role_map = {
            "thinking": "implementer",
            "execution": "implementer",
            "independent_review": "reviewer",
            "fallback": "implementer",
        }
        canonical_role_map = {
            "thinking": "thinker",
            "execution": "implementer",
            "independent_review": "reviewer",
            "fallback": "backup",
        }
        resolved: dict[tuple[str, str], CliInvocationProfile] = {}
        from minime.services.provider_registry import (
            CanonicalProfileResolver,
            reconcile_canonical_profile,
        )

        for profile_name, invocation_role in invocation_role_map.items():
            raw = project_profiles.get(profile_name)
            if hasattr(raw, "model_dump"):
                raw = raw.model_dump()
            if not isinstance(raw, dict):
                raise ValueError(f"Project profile '{profile_name}' is missing or invalid.")
            reconciled = reconcile_canonical_profile(
                profile_name, raw, repository=provider_model_repository
            )
            harness = reconciled["harness_id"]
            canonical_provider = reconciled["provider_id"]
            provider = "antigravity" if harness == "agy" else harness
            canonical_resolution = None
            if provider_model_repository is not None and not reconciled["is_native"]:
                selection: dict[str, Any] = {
                    "provider_id": canonical_provider,
                    "harness_id": harness,
                    "canonical_model_id": reconciled["canonical_model_id"],
                    "route": reconciled["route"],
                    "account_fingerprint": reconciled["account_fingerprint"] or "",
                    "effort": reconciled["effort"],
                }
                if profile_name in {"execution", "fallback"}:
                    selection["required_operations"] = ["apply", "verify"]
                canonical_resolution = CanonicalProfileResolver(
                    provider_model_repository
                ).resolve(canonical_role_map[profile_name], selection)
            profile = resolve_cli_invocation(
                provider,
                invocation_role,
                config or load_config(),
                model=reconciled["canonical_model_id"] or None,
                effort=reconciled["effort"],
            )
            profile = replace(
                profile,
                canonical_provider_id=canonical_provider,
                harness_id=harness,
                route=(
                    canonical_resolution.get("route")
                    if canonical_resolution is not None
                    else reconciled["route"]
                ),
                account_fingerprint=(
                    canonical_resolution.get("account_fingerprint")
                    if canonical_resolution is not None
                    else reconciled["account_fingerprint"]
                ),
            )
            resolved[(profile_name, provider)] = profile
        return cls(
            capacity_service=capacity_service,
            profiles=resolved,
        )

    def resolve_workflow(
        self,
        worktree_path: str | Path,
        provider: str,
        operation: str,
        change_name: str,
    ) -> ResolvedWorkflow:
        """Dynamically resolve and verify official OpenSpec workflow in the worktree."""
        root = Path(worktree_path).resolve(strict=True)
        prov = provider.lower()
        prov = "antigravity" if prov == "agy" else prov
        op = operation.lower()

        if prov == "codex":
            op_to_skill = {
                "explore": "openspec-explore",
                "propose": "openspec-propose",
                "update": "openspec-update-change",
                "apply": "openspec-apply-change",
                "continue": "openspec-continue-change",
                "verify": "openspec-verify-change",
                "sync": "openspec-sync-specs",
                "archive": "openspec-archive-change",
            }
            if op in {"normalize", "pr_prepare"}:
                skill_name = (
                    "minime-request-normalizer" if op == "normalize" else "minime-pr-preparer"
                )
                rel_path = Path(".agents/skills") / skill_name / "SKILL.md"
                dispatch_cmd = f"${skill_name} {change_name}"
                check_parts = (".agents", ".agents/skills", f".agents/skills/{skill_name}")
            else:
                skill_folder = op_to_skill.get(op, f"openspec-{op}")
                rel_path = Path(".agents/skills") / skill_folder / "SKILL.md"
                dispatch_cmd = f"${skill_folder} {change_name}"
                check_parts = (".agents", ".agents/skills", f".agents/skills/{skill_folder}")
        elif prov in ("antigravity", "agy"):
            if op in {"normalize", "pr_prepare"}:
                skill_name = (
                    "minime-request-normalizer" if op == "normalize" else "minime-pr-preparer"
                )
                skill_candidates = (
                    Path(".agent/skills") / skill_name / "SKILL.md",
                    Path(".agents/skills") / skill_name / "SKILL.md",
                )
                rel_path = next(
                    (candidate for candidate in skill_candidates if (root / candidate).is_file()),
                    None,
                )
                dispatch_cmd = f"/{skill_name} {change_name}"
                check_parts = (".agent", ".agent/skills", ".agents", ".agents/skills")
                if rel_path is None:
                    raise NativeOpenSpecWorkflowUnavailable(
                        "Installed minime-request-normalizer skill is missing for Antigravity."
                    )
            else:
                op_to_file = {
                    "explore": "opsx-explore.md",
                    "propose": "opsx-propose.md",
                    "update": "opsx-update.md",
                    "apply": "opsx-apply.md",
                    "verify": "opsx-verify.md",
                    "sync": "opsx-sync.md",
                    "archive": "opsx-archive.md",
                }
                workflow_file = op_to_file.get(op, f"opsx-{op}.md")
                dispatch_cmd = f"/opsx-{op} {change_name}"
                workflow_candidates = (
                    Path(".agent/workflows") / workflow_file,
                    Path(".agents/workflows") / workflow_file,
                )
                for candidate in workflow_candidates:
                    if candidate.is_symlink():
                        raise NativeOpenSpecWorkflowUnavailable(
                            f"Installed OpenSpec workflow path contains a symlink: {candidate}"
                        )
                rel_path = next(
                    (
                        candidate
                        for candidate in workflow_candidates
                        if (root / candidate).is_file()
                    ),
                    None,
                )
                check_parts = (".agent", ".agent/workflows", ".agents", ".agents/workflows")
        elif prov == "opencode":
            op_to_skill = {
                "normalize": "minime-request-normalizer",
                "explore": "openspec-explore",
                "propose": "openspec-propose",
                "update": "openspec-update-change",
                "apply": "openspec-apply-change",
                "continue": "openspec-continue-change",
                "verify": "openspec-verify-change",
                "pr_prepare": "minime-pr-preparer",
                "sync": "openspec-sync-specs",
                "archive": "openspec-archive-change",
            }
            skill_folder = op_to_skill.get(op, f"openspec-{op}")
            skill_candidates = (
                Path(".agents/skills") / skill_folder / "SKILL.md",
                Path(".agent/skills") / skill_folder / "SKILL.md",
            )
            rel_path = next(
                (candidate for candidate in skill_candidates if (root / candidate).is_file()),
                None,
            )
            dispatch_cmd = f"${skill_folder} {change_name}"
            check_parts = (".agents", ".agents/skills", ".agent", ".agent/skills")
        else:
            raise NativeOpenSpecWorkflowUnavailable(
                f"Dynamic OpenSpec resolution is not supported for provider '{provider}'."
            )

        if rel_path is None:
            raise NativeOpenSpecWorkflowUnavailable(
                f"Installed {prov} OpenSpec workflow '{op}' is missing or not a regular file."
            )
        full_path = root / rel_path
        # Verify no symlinks in check_parts
        for part in check_parts:
            p = root / part
            if p.is_symlink():
                raise NativeOpenSpecWorkflowUnavailable(
                    f"Installed OpenSpec workflow path contains a symlink: {part}"
                )

        if full_path.is_symlink() or not full_path.is_file():
            if op == "verify":
                raise NativeOpenSpecWorkflowUnavailable(
                    f"Native OpenSpec Verify workflow is not installed for '{prov}' at {rel_path}."
                )
            raise NativeOpenSpecWorkflowUnavailable(
                f"Installed {prov} OpenSpec workflow '{op}' is missing or not a regular file at {rel_path}."
            )

        resolved_file = full_path.resolve(strict=True)
        try:
            resolved_file.relative_to(root)
        except ValueError as exc:
            raise NativeOpenSpecWorkflowUnavailable(
                "Installed OpenSpec workflow escapes the authorized worktree."
            ) from exc

        content = resolved_file.read_bytes()
        sha256 = hashlib.sha256(content).hexdigest()

        return ResolvedWorkflow(
            provider=prov,
            operation=op,
            workflow_name=rel_path.stem,
            workflow_path=rel_path.as_posix(),
            workflow_sha256=sha256,
            change_name=change_name,
            dispatch_command=dispatch_cmd,
        )

    def check_capacity_preflight(
        self,
        project_id: str | None,
        provider_id: str,
        role: str,
        *,
        run_id: str | None = None,
        workflow: ResolvedWorkflow | None = None,
    ) -> tuple[str, str | None]:
        """Preflight provider capacity and quota before agent dispatch."""
        if self.capacity_service is not None and project_id:
            if (
                role in {"implementer", "execution"}
                and run_id
                and workflow
                and workflow.operation == "apply"
                and callable(getattr(self.capacity_service, "can_execute_inflight_apply", None))
                and callable(
                    getattr(self.capacity_service, "fallback_provider_for_inflight_apply", None)
                )
            ):
                if self.capacity_service.can_execute_inflight_apply(
                    project_id, run_id, provider_id
                ):
                    return provider_id, None
                fallback_provider = self.capacity_service.fallback_provider_for_inflight_apply(
                    project_id, run_id, provider_id
                )
                if fallback_provider:
                    if self._profile_for(role, fallback_provider, profile_name="fallback") is None:
                        raise CapacityExhaustedError(
                            provider_id=provider_id,
                            message="The configured fallback has no verified executor profile.",
                        )
                    return fallback_provider, "fallback"
                raise CapacityExhaustedError(
                    provider_id=provider_id,
                    message=f"No eligible configured fallback is available for in-flight Apply on '{project_id}'.",
                )
            # Check capacity if method available
            if hasattr(self.capacity_service, "can_admit_change"):
                decision = self.capacity_service.can_admit_change(project_id)
                allowed = decision[0] if isinstance(decision, tuple) else decision
                if not allowed:
                    raise CapacityExhaustedError(
                        provider_id=provider_id,
                        message=f"Capacity service rejected admission for project '{project_id}'.",
                    )
        return provider_id, None

    def _profile_for(
        self, role: str, provider: str, *, profile_name: str | None = None
    ) -> CliInvocationProfile | None:
        normalized_provider = "antigravity" if provider.lower() == "agy" else provider.lower()
        selected_profile = profile_name or {
            "thinker": "thinking",
            "implementer": "execution",
            "reviewer": "independent_review",
        }.get(role, role)
        profile = self.profiles.get((selected_profile, normalized_provider))
        if profile_name is not None:
            return profile
        return profile or self.profile

    def provider_for_role(self, role: str) -> str:
        """Return the provider selected by the verified persisted F2 profile."""
        profile_name = {
            "thinker": "thinking",
            "implementer": "execution",
            "reviewer": "independent_review",
        }.get(role, role)
        providers = [provider for name, provider in self.profiles if name == profile_name]
        if len(providers) != 1:
            raise ValueError(f"No unique verified F2 provider is configured for role '{role}'.")
        return providers[0]

    @staticmethod
    def observed_usage(result: AgentExecutionResult) -> dict[str, int] | None:
        """Extract only an explicit Codex turn.completed usage event; never infer counters."""
        for line in reversed(getattr(result, "diagnostic_output", None) or []):
            try:
                event = json.loads(line)
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(event, dict) or event.get("type") != "turn.completed":
                continue
            usage = event.get("usage")
            if not isinstance(usage, dict):
                continue
            if not all(
                type(usage.get(key)) is int and usage[key] >= 0
                for key in ("input_tokens", "output_tokens")
            ):
                continue
            return {
                key: usage[key]
                for key in ("input_tokens", "cached_input_tokens", "output_tokens")
                if type(usage.get(key)) is int and usage[key] >= 0
            }
        return None

    def _command_for_prompt(
        self, prompt_context: str, profile: CliInvocationProfile | None
    ) -> list[str]:
        if profile and profile.prompt_transport == "argument":
            raw_cmd = [
                profile.executable,
                *(arg.replace("{prompt}", prompt_context) for arg in profile.args),
            ]
        elif profile:
            raw_cmd = [profile.executable, *profile.args]
        else:
            raw_cmd = list(self.command)

        if raw_cmd:
            search_path = f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '')}"
            resolved = shutil.which(raw_cmd[0], path=search_path)
            if resolved:
                raw_cmd[0] = resolved
        return raw_cmd

    @staticmethod
    def _configure_mcp_command(
        command: list[str], provider: str, socket_path: str, working_directory: str | None = None
    ) -> list[str]:
        import json

        adapter = {
            "command": sys.executable,
            "args": ["-m", "minime.mcp.agent_bridge", socket_path],
        }
        normalized = provider.lower()
        if normalized == "codex":
            # Codex accepts TOML overrides on exec; values contain only the local socket path.
            options = [
                "-c",
                f"mcp_servers.mini_me.command={json.dumps(adapter['command'])}",
                "-c",
                f"mcp_servers.mini_me.args={json.dumps(adapter['args'])}",
            ]
            if working_directory:
                options.extend(["-c", f"mcp_servers.mini_me.cwd={json.dumps(working_directory)}"])
            insertion = command.index("exec") + 1 if "exec" in command else len(command)
            return [*command[:insertion], *options, *command[insertion:]]
        raise ValueError(
            "The selected agent CLI has no supported ephemeral MCP stdio configuration."
        )

    @staticmethod
    def _antigravity_mcp_config(socket_path: str, working_directory: str | None) -> dict[str, Any]:
        adapter: dict[str, Any] = {
            "command": sys.executable,
            "args": ["-m", "minime.mcp.agent_bridge", socket_path],
        }
        if working_directory:
            adapter["cwd"] = working_directory
        return {"mcpServers": {"mini_me": adapter}}

    async def run(
        self,
        worktree_path: Path,
        prompt_context: str,
        timeout_seconds: float | None = None,
        project_id: str | None = None,
        role: str = "implementer",
        provider: str = "antigravity",
        workflow: ResolvedWorkflow | None = None,
        output_schema: dict[str, Any] | None = None,
        output_last_message_path: Path | None = None,
        candidate_author: str | None = None,
        reviewer_identity: str | None = None,
        process_start_observer: Any = None,
        execution_identity_observer: Any = None,
        approved_account_fingerprint: str | None = None,
        run_id: str | None = None,
        stage_budget: Any = None,
        stage_eligibility: Any = None,
        provider_base_url: str | None = None,
        allow_insecure_local_provider: bool = False,
        durable_budget_reserver: Any = None,
    ) -> AgentExecutionResult:
        """Execute agent under confinement with capacity preflight."""
        # 1. Capacity preflight
        provider, selected_profile_name = self.check_capacity_preflight(
            project_id, provider, role, run_id=run_id, workflow=workflow
        )
        from minime.mcp.runtime import MCPRuntimeProfileResolver

        mcp_profile = (
            MCPRuntimeProfileResolver.agent_profile(run_id)
            if run_id and role in {"implementer", "execution"}
            else None
        )
        if mcp_profile and provider.lower() not in {"codex", "agy", "antigravity"}:
            MCPRuntimeProfileResolver.close_active(run_id)
            return AgentExecutionResult(
                exit_code=-2,
                timed_out=False,
                stdout=[],
                stderr=[
                    "The selected agent CLI has no supported ephemeral MCP stdio configuration."
                ],
                duration_ms=0,
                environment_error=True,
            )
        invocation_profile = self._profile_for(role, provider, profile_name=selected_profile_name)
        provider_evidence = (
            (invocation_profile.canonical_provider_id or provider)
            if selected_profile_name and invocation_profile
            else (provider if selected_profile_name else None)
        )
        model_evidence = (
            invocation_profile.model if selected_profile_name and invocation_profile else None
        )
        if execution_identity_observer is not None:
            execution_identity_observer(
                {
                    "provider_id": provider_evidence,
                    "model_id": model_evidence,
                    "profile_used": selected_profile_name,
                }
            )
        if selected_profile_name == "fallback" and workflow is not None:
            workflow = self.resolve_workflow(
                worktree_path=worktree_path,
                provider=provider,
                operation=workflow.operation,
                change_name=workflow.change_name,
            )

        # 2. Confinement check
        confinement = AgentProcessConfinement(allowed_worktree_path=str(worktree_path))
        preflight_check = confinement.validate_command_preflight(cwd=str(worktree_path))
        if preflight_check.outcome != ExternalOutcome.SUCCESS:
            if mcp_profile and run_id:
                MCPRuntimeProfileResolver.close_active(run_id)
            env_err = confinement.is_local_environment_preflight_error(
                preflight_check.error_message
            )
            return AgentExecutionResult(
                exit_code=-2,
                timed_out=False,
                stdout=[],
                stderr=[f"Preflight validation failed: {preflight_check.error_message}"],
                duration_ms=0,
                preflight_error=preflight_check.error_message,
                environment_error=env_err,
                workflow=workflow,
                provider_used=provider_evidence,
                profile_used=selected_profile_name,
                model_used=model_evidence,
            )

        if provider.lower() == "opencode":
            import subprocess

            from minime.config import OpenCodeCapabilityConfig
            from minime.services.opencode_adapter import (
                OpenCodeAdapter,
                OpenCodeRequest,
                _git_head,
            )

            app_cfg = load_config()
            proj_id = project_id or "default"
            proj_cfg = app_cfg.projects.get(proj_id) if hasattr(app_cfg, "projects") else None
            opencode_cfg = proj_cfg.opencode if proj_cfg else OpenCodeCapabilityConfig()

            if role in ("thinker", "thinking"):
                opencode_role = "thinking"
            elif role in ("reviewer", "independent_review"):
                opencode_role = "independent_review"
            elif role in ("implementer", "execution"):
                opencode_role = "execution"
            else:
                return AgentExecutionResult(
                    exit_code=-2,
                    timed_out=False,
                    stdout=[],
                    stderr=[
                        f"OpenCode is not authorized for role '{role}' "
                        "(supports thinking, execution, and independent_review only)."
                    ],
                    duration_ms=0,
                    environment_error=True,
                    workflow=workflow,
                )

            if selected_profile_name == "fallback" or not opencode_cfg.enabled:
                if opencode_role == "thinking":
                    profile_key = "thinking"
                elif opencode_role == "independent_review":
                    profile_key = "independent_review"
                else:
                    profile_key = selected_profile_name or "execution"
                p = (
                    invocation_profile
                    if selected_profile_name == "fallback"
                    else (
                        self.profiles.get((profile_key, "opencode"))
                        if hasattr(self, "profiles") and self.profiles
                        else None
                    )
                )
                if selected_profile_name == "fallback" and p is None:
                    return AgentExecutionResult(
                        exit_code=-2,
                        timed_out=False,
                        stdout=[],
                        stderr=["The configured fallback profile is unavailable for OpenCode."],
                        duration_ms=0,
                        environment_error=True,
                        workflow=workflow,
                        provider_used=provider_evidence,
                        profile_used=selected_profile_name,
                        model_used=model_evidence,
                    )
                eligibility_identity = getattr(stage_eligibility, "identity", None)
                if p or (
                    selected_profile_name != "fallback"
                    and eligibility_identity is not None
                    and getattr(eligibility_identity, "canonical_model", None)
                    and getattr(eligibility_identity, "billing_provider", None)
                ):
                    if p:
                        # Canonical OpenCode model identity, e.g. deepseek/deepseek-v4-pro
                        # or openrouter/deepseek/...; legacy bare ids are normalized below.
                        model_val = p.model or "deepseek/deepseek-flash"
                        canonical_provider = (p.canonical_provider_id or "").strip()
                        if not canonical_provider:
                            canonical_provider = model_val.split("/", 1)[0]
                        executable_val = p.executable or opencode_cfg.executable or "opencode"
                    else:
                        model_val = str(eligibility_identity.canonical_model).strip()
                        canonical_provider = str(eligibility_identity.billing_provider).strip()
                        executable_val = opencode_cfg.executable or "opencode"
                    try:
                        from minime.adapters.provider_adapter import get_provider_adapter

                        route_adapter = get_provider_adapter(canonical_provider, app_cfg)
                    except ValueError:
                        return AgentExecutionResult(
                            exit_code=-2,
                            timed_out=False,
                            stdout=[],
                            stderr=[
                                f"No registered OpenCode route for provider '{canonical_provider}'."
                            ],
                            duration_ms=0,
                            environment_error=True,
                            workflow=workflow,
                        )
                    if not getattr(route_adapter, "api_base_url", None):
                        return AgentExecutionResult(
                            exit_code=-2,
                            timed_out=False,
                            stdout=[],
                            stderr=[
                                f"Provider '{canonical_provider}' has no configured OpenCode API endpoint."
                            ],
                            duration_ms=0,
                            environment_error=True,
                            workflow=workflow,
                        )
                    opencode_cfg = OpenCodeCapabilityConfig(
                        enabled=True,
                        executable=executable_val,
                        provider=canonical_provider,
                        model=model_val,
                        api_key_env=getattr(route_adapter, "api_key_env", None),
                        roles=(
                            opencode_cfg.roles
                            if opencode_cfg.enabled
                            else ["thinking", "execution", "independent_review"]
                        ),
                        args=opencode_cfg.args if opencode_cfg.enabled else [],
                        timeout_seconds=opencode_cfg.timeout_seconds,
                    )

            # Pass the resolved operation through unchanged so the adapter's
            # SUPPORTED_OPERATIONS guard fails closed on sync/archive/continue
            # instead of silently rewriting them to apply.
            operation = (
                workflow.operation
                if workflow and workflow.operation
                else (
                    "propose"
                    if opencode_role == "thinking"
                    else ("verify" if opencode_role == "independent_review" else "apply")
                )
            )
            candidate_sha = _git_head(Path(worktree_path)) or ""

            verified_candidate_author = candidate_author
            if verified_candidate_author is None:
                try:
                    res_author = subprocess.run(
                        ["git", "-C", str(worktree_path), "log", "-1", "--format=%an <%ae>"],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    verified_candidate_author = res_author.stdout.strip() or "candidate-author"
                except Exception:
                    verified_candidate_author = "candidate-author"

            verified_reviewer_identity = reviewer_identity
            if verified_reviewer_identity is None and opencode_role == "independent_review":
                rev_id = f"opencode:{opencode_cfg.provider or 'reviewer'}"
                if rev_id == verified_candidate_author:
                    rev_id = f"{rev_id}-independent"
                verified_reviewer_identity = rev_id

            adapter = OpenCodeAdapter(
                opencode_cfg,
                project_id=proj_id,
                managed_worktree_path=worktree_path,
            )
            runtime_identity_observer = None
            if execution_identity_observer is not None:
                def runtime_identity_observer(identity: dict[str, Any]) -> None:
                    execution_identity_observer(
                        {**identity, "profile_used": selected_profile_name}
                    )

            if provider_base_url is None:
                from minime.adapters.provider_adapter import get_provider_adapter

                try:
                    provider_base_url = get_provider_adapter(
                        opencode_cfg.provider or "", app_cfg
                    ).api_base_url
                except ValueError:
                    provider_base_url = None
            request = OpenCodeRequest(
                project_id=proj_id,
                role=opencode_role,
                operation=operation,
                worktree_path=Path(worktree_path),
                candidate_sha=candidate_sha,
                candidate_author=verified_candidate_author,
                reviewer_identity=verified_reviewer_identity,
                prompt=prompt_context,
                process_start_observer=process_start_observer,
                run_id=run_id,
                stage_budget=stage_budget,
                stage_eligibility=stage_eligibility,
                provider_base_url=provider_base_url,
                allow_insecure_local_provider=allow_insecure_local_provider,
                durable_budget_reserver=durable_budget_reserver,
                execution_identity_observer=runtime_identity_observer,
                approved_account_fingerprint=(
                    (
                        approved_account_fingerprint
                        if approved_account_fingerprint is not None
                        else (invocation_profile.account_fingerprint if invocation_profile else "")
                    )
                    if opencode_role == "execution"
                    and (
                        execution_identity_observer is not None
                        or approved_account_fingerprint is not None
                        or bool(getattr(invocation_profile, "account_fingerprint", None))
                    )
                    else None
                ),
            )
            outcome = await adapter.dispatch(request)

            candidate_json = None
            if outcome.evidence.stdout:
                text_block = "\n".join(outcome.evidence.stdout).strip()
                import re

                candidate_json = text_block
                if "```json" in candidate_json:
                    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", candidate_json, re.DOTALL)
                    if m:
                        candidate_json = m.group(1).strip()
                elif "```" in candidate_json:
                    m = re.search(r"```\s*(\{.*?\})\s*```", candidate_json, re.DOTALL)
                    if m:
                        candidate_json = m.group(1).strip()
                elif "{" in candidate_json and "}" in candidate_json:
                    s = candidate_json.find("{")
                    e = candidate_json.rfind("}")
                    if s != -1 and e != -1 and e > s:
                        candidate_json = candidate_json[s : e + 1].strip()
                else:
                    candidate_json = outcome.evidence.stdout[-1]

                if output_last_message_path:
                    output_path = Path(output_last_message_path)
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_text(candidate_json, encoding="utf-8")

            return AgentExecutionResult(
                exit_code=outcome.evidence.exit_code
                if outcome.evidence.exit_code is not None
                else (0 if outcome.accepted else -1),
                timed_out=outcome.evidence.timed_out,
                stdout=list(outcome.evidence.stdout),
                stderr=list(outcome.evidence.stderr),
                duration_ms=0,
                preflight_error=outcome.evidence.failure_reason if not outcome.accepted else None,
                workflow=workflow,
                final_response=candidate_json
                if candidate_json
                else (outcome.evidence.stdout[-1] if outcome.evidence.stdout else None),
                final_response_status="COMPLETE" if outcome.accepted else "MISSING",
                final_response_source="structured_file" if output_last_message_path else "stdout",
                provider_used=provider_evidence,
                profile_used=selected_profile_name,
                model_used=model_evidence,
                observed_cost_usd=getattr(outcome.evidence, "observed_cost_usd", None),
                usage_identity=getattr(outcome.evidence, "usage_identity", None),
                observed_at=getattr(outcome.evidence, "observed_at", None),
                cost_source=getattr(outcome.evidence, "cost_source", None),
                cost_model=getattr(outcome.evidence, "cost_model", None) or model_evidence,
                cost_provider=getattr(outcome.evidence, "cost_provider", None) or provider_evidence,
                prompt_tokens=getattr(outcome.evidence, "input_tokens", None),
                completion_tokens=getattr(outcome.evidence, "output_tokens", None),
                total_tokens=getattr(outcome.evidence, "total_tokens", None),
                cache_read_input_tokens=getattr(outcome.evidence, "cache_read_input_tokens", None),
                cache_miss_input_tokens=getattr(outcome.evidence, "cache_miss_input_tokens", None),
                cache_creation_input_tokens=getattr(outcome.evidence, "cache_creation_input_tokens", None),
            )

        profile = self._profile_for(role, provider, profile_name=selected_profile_name)
        if profile is None:
            return AgentExecutionResult(
                exit_code=-1,
                timed_out=False,
                stdout=[],
                stderr=[
                    f"No verified executor configured for role '{role}' and provider '{provider}'."
                ],
                duration_ms=0,
                preflight_error="missing_verified_executor",
                workflow=workflow,
                provider_used=provider_evidence,
                profile_used=selected_profile_name,
                model_used=model_evidence,
            )

        response_path = (
            Path(output_last_message_path).resolve() if output_last_message_path else None
        )
        schema_path = response_path.with_name("response.schema.json") if response_path else None
        if response_path:
            root = Path(worktree_path).resolve(strict=True)
            try:
                response_path.relative_to(root)
            except ValueError as exc:
                raise ValueError(
                    "Structured response path must remain inside the authorized worktree."
                ) from exc
            relative_parts = response_path.relative_to(root).parts
            cursor = root
            for part in relative_parts[:-1]:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise ValueError("Structured response path cannot traverse a symlink.")
            if response_path.exists() or (schema_path and schema_path.exists()):
                raise ValueError("Structured response paths must be fresh for the current attempt.")
            response_path.parent.mkdir(parents=True, exist_ok=True)
            if output_schema is None:
                raise ValueError("An output schema is required with --output-last-message.")
            schema_path.write_text(json.dumps(output_schema, sort_keys=True), encoding="utf-8")

        def cleanup_structured_output() -> None:
            if response_path:
                response_path.unlink(missing_ok=True)
            if schema_path:
                schema_path.unlink(missing_ok=True)

        # Native OpenSpec artifacts and CLI status/validation are authoritative for
        # planning completion. A model-authored handoff token is optional context,
        # never a prerequisite for dispatch or completion.
        handoff_required = False
        cmd = self._command_for_prompt(prompt_context, profile)
        if not cmd:
            if mcp_profile and run_id:
                MCPRuntimeProfileResolver.close_active(run_id)
            cleanup_structured_output()
            return AgentExecutionResult(
                exit_code=-1,
                timed_out=False,
                stdout=[],
                stderr=["No executable command configured for agent."],
                duration_ms=0,
                workflow=workflow,
            )

        antigravity_mcp_config = None
        if mcp_profile and provider.lower() in {"agy", "antigravity"}:
            antigravity_mcp_config = self._antigravity_mcp_config(
                mcp_profile.relay_path, mcp_profile.working_directory
            )
        elif mcp_profile:
            try:
                cmd = self._configure_mcp_command(
                    cmd, provider, mcp_profile.relay_path, mcp_profile.working_directory
                )
            except ValueError as exc:
                MCPRuntimeProfileResolver.close_active(run_id)
                return AgentExecutionResult(
                    exit_code=-2,
                    timed_out=False,
                    stdout=[],
                    stderr=[str(exc)],
                    duration_ms=0,
                    environment_error=True,
                    workflow=workflow,
                    provider_used=provider_evidence,
                    profile_used=selected_profile_name,
                    model_used=model_evidence,
                )

        start = asyncio.get_running_loop().time()
        is_stdin = profile.prompt_transport == "stdin"
        stdin_data = prompt_context.encode("utf-8") if is_stdin else None
        env = os.environ.copy()
        env["TERM"] = "dumb"

        normalized_provider = provider.lower()
        if normalized_provider == "agy":
            normalized_provider = "antigravity"

        try:
            if response_path and schema_path and normalized_provider == "codex":
                validate_openai_strict_schema(output_schema)
                cmd.extend(
                    [
                        "--output-schema",
                        str(schema_path),
                        "--output-last-message",
                        str(response_path),
                    ]
                )
            auth_kwargs: dict[str, str] = {}
            if normalized_provider == "codex":
                codex_auth_path = confinement.codex_auth_source(env)
                auth_kwargs["codex_auth_source"] = codex_auth_path
                codex_auth_err = (
                    await self._ensure_fresh_codex_auth(codex_auth_path)
                    if codex_auth_path
                    else None
                )
                if codex_auth_err:
                    cleanup_structured_output()
                    duration_ms = int((asyncio.get_running_loop().time() - start) * 1000)
                    return AgentExecutionResult(
                        exit_code=-2,
                        timed_out=False,
                        stdout=[],
                        stderr=[redact_secrets(codex_auth_err)],
                        duration_ms=duration_ms,
                        preflight_error="codex_auth_expired",
                        environment_error=True,
                        workflow=workflow,
                    )
            elif normalized_provider == "antigravity":
                auth_kwargs["antigravity_auth_source"] = confinement.antigravity_auth_source(env)
            result = await confinement.run_confined_async_subprocess(
                cmd,
                cwd=str(worktree_path),
                input_bytes=stdin_data,
                timeout_seconds=timeout_seconds,
                env=env,
                antigravity_mcp_config=antigravity_mcp_config,
                **auth_kwargs,
                process_start_observer=process_start_observer,
            )
        except AgentConfinementError as exc:
            cleanup_structured_output()
            duration_ms = int((asyncio.get_running_loop().time() - start) * 1000)
            return AgentExecutionResult(
                exit_code=-2,
                timed_out=False,
                stdout=[],
                stderr=[redact_secrets(str(exc))],
                duration_ms=duration_ms,
                preflight_error=str(exc),
                environment_error=exc.environment_unavailable,
                workflow=workflow,
            )
        except OSError as exc:
            cleanup_structured_output()
            duration_ms = int((asyncio.get_running_loop().time() - start) * 1000)
            return AgentExecutionResult(
                exit_code=-1,
                timed_out=False,
                stdout=[],
                stderr=[redact_secrets(f"Confined subprocess start failed: {exc}")],
                duration_ms=duration_ms,
                environment_error=True,
                workflow=workflow,
            )

        finally:
            if mcp_profile and run_id:
                MCPRuntimeProfileResolver.close_active(run_id)

        raw_stdout_lines = result.stdout.decode("utf-8", errors="replace").splitlines()
        raw_stderr_lines = result.stderr.decode("utf-8", errors="replace").splitlines()
        output_truncated = (
            len(raw_stdout_lines) > self.MAX_OUTPUT_LINES
            or len(raw_stderr_lines) > self.MAX_OUTPUT_LINES
            or any(len(line) > self.MAX_LINE_CHARS for line in raw_stdout_lines + raw_stderr_lines)
            or getattr(result, "stdout_capture_truncated", False)
            or getattr(result, "stderr_capture_truncated", False)
        )
        stdout_lines = [redact_secrets(line[: self.MAX_LINE_CHARS]) for line in raw_stdout_lines][
            : self.MAX_OUTPUT_LINES
        ]
        stderr_lines = [redact_secrets(line[: self.MAX_LINE_CHARS]) for line in raw_stderr_lines][
            : self.MAX_OUTPUT_LINES
        ]
        usage = extract_execution_usage(
            tuple(raw_stdout_lines),
            provider=normalized_provider,
            model=model_evidence,
            identity_parts=(str(project_id or ""), role, str(run_id or "")),
        )
        if response_path and not response_path.is_file():
            # For non-Codex agents (such as Antigravity), structured output is emitted to stdout.
            # Extract final response from stdout and materialize response_path if valid JSON.
            extracted, ext_status, _ = self._extract_final_response(
                result.stdout,
                provider,
                captured_incompletely=getattr(result, "stdout_capture_truncated", False),
            )
            if extracted and ext_status == "COMPLETE":
                candidate_text = extracted.strip()
                import re

                if "```json" in candidate_text:
                    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", candidate_text, re.DOTALL)
                    if m:
                        candidate_text = m.group(1).strip()
                elif "```" in candidate_text:
                    m = re.search(r"```\s*(\{.*?\})\s*```", candidate_text, re.DOTALL)
                    if m:
                        candidate_text = m.group(1).strip()
                elif "{" in candidate_text and "}" in candidate_text:
                    start_idx = candidate_text.find("{")
                    end_idx = candidate_text.rfind("}")
                    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                        candidate_text = candidate_text[start_idx : end_idx + 1].strip()

                try:
                    parsed = json.loads(candidate_text)
                    if isinstance(parsed, dict):
                        response_path.write_text(json.dumps(parsed), encoding="utf-8")
                except Exception as exc:
                    import logging

                    logging.getLogger(__name__).warning(
                        f"Failed to materialize response_path: {exc}"
                    )

        structured_output_missing = bool(response_path and not response_path.is_file())
        structured_output_too_large = False
        structured_output: list[str] | None = [] if response_path else None
        final_response: str | None = None
        final_response_status = "MISSING"
        final_response_source = "structured_file" if response_path else "stdout"
        if response_path and response_path.is_file():
            if response_path.stat().st_size > self.MAX_STRUCTURED_OUTPUT_BYTES:
                structured_output_too_large = True
                final_response_status = "TRUNCATED"
            else:
                try:
                    # Structured final responses are bounded and read without
                    # UTF-8 replacement, independently from diagnostic output.
                    original_response = response_path.read_text(encoding="utf-8")
                except UnicodeError:
                    final_response_status = "TRUNCATED"
                else:
                    final_response = redact_secrets(original_response)
                    structured_output = [final_response]
                    final_response_status = "COMPLETE" if final_response.strip() else "MISSING"
                    if final_response_status != "COMPLETE":
                        final_response = None
        if not response_path:
            final_response, final_response_status, final_response_source = (
                self._extract_final_response(
                    result.stdout,
                    provider,
                    captured_incompletely=getattr(result, "stdout_capture_truncated", False),
                )
            )
        if structured_output_missing:
            stdout_lines = []
        rotation_error = (
            "credential_rotation_not_persisted"
            if result.credential_rotation_detected and not result.credential_access_refresh_only
            else None
        )
        if (
            rotation_error is None
            and normalized_provider == "codex"
            and result.returncode != 0
            and any(
                marker in "\n".join(stderr_lines)
                for marker in (
                    "refresh_token_reused",
                    "token_expired",
                    "Your refresh token has already been used",
                )
            )
        ):
            rotation_error = "codex_auth_expired"
        try:
            return AgentExecutionResult(
                exit_code=result.returncode,
                timed_out=result.timed_out,
                stdout=stdout_lines,
                stderr=stderr_lines,
                duration_ms=int((asyncio.get_running_loop().time() - start) * 1000),
                preflight_error=rotation_error,
                workflow=workflow,
                structured_output=structured_output,
                diagnostic_output=[
                    *[redact_secrets(line[: self.MAX_LINE_CHARS]) for line in raw_stdout_lines][
                        : self.MAX_OUTPUT_LINES
                    ],
                    *stderr_lines,
                ],
                output_truncated=output_truncated,
                structured_output_missing=structured_output_missing,
                structured_output_too_large=structured_output_too_large,
                final_response=final_response,
                final_response_status=final_response_status,
                final_response_source=final_response_source,
                workflow_handoff=(
                    parse_agent_workflow_handoff(final_response or "")
                    if (
                        workflow is not None
                        and workflow.operation in {"propose", "continue", "sync", "archive"}
                        and final_response_status == "COMPLETE"
                    )
                    else None
                ),
                workflow_handoff_required=handoff_required,
                provider_used=provider_evidence,
                profile_used=selected_profile_name,
                model_used=model_evidence,
                observed_cost_usd=usage["observed_cost_usd"],
                usage_identity=usage["usage_identity"],
                observed_at=usage["observed_at"],
                cost_source=usage["cost_source"],
                cost_model=usage["cost_model"] or model_evidence,
                cost_provider=usage["cost_provider"] or provider_evidence,
                prompt_tokens=usage["input_tokens"],
                completion_tokens=usage["output_tokens"],
                total_tokens=usage["total_tokens"],
                cache_read_input_tokens=usage.get("cache_read_input_tokens"),
                cache_miss_input_tokens=usage.get("cache_miss_input_tokens"),
                cache_creation_input_tokens=usage.get("cache_creation_input_tokens"),
            )
        finally:
            cleanup_structured_output()

    @staticmethod
    def _decode_jwt_payload(token: str) -> dict[str, Any]:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
            payload = json.loads(decoded.decode("utf-8"))
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    @classmethod
    async def _ensure_fresh_codex_auth(cls, auth_source: str | None) -> str | None:
        """Refresh expiring Codex OAuth tokens on the host before entering bwrap."""
        if not auth_source:
            return None
        path = Path(auth_source)
        if not path.is_file() or path.is_symlink():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict):
            return None
        tokens = raw.get("tokens")
        if not isinstance(tokens, dict):
            return None
        access_token = tokens.get("access_token")
        refresh_token = tokens.get("refresh_token")
        if (
            not isinstance(access_token, str)
            or not isinstance(refresh_token, str)
            or not refresh_token
        ):
            return None
        jwt_payload = cls._decode_jwt_payload(access_token)
        exp = jwt_payload.get("exp")
        if isinstance(exp, (int, float)) and exp > time.time() + 1800:
            return None

        aud = jwt_payload.get("aud")
        client_id = (
            aud[0]
            if isinstance(aud, list) and aud and isinstance(aud[0], str)
            else (aud if isinstance(aud, str) and aud else "app_EMoamEEZ73f0CkXaXp7hrann")
        )
        try:
            import httpx

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://auth.openai.com/oauth/token",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "client_id": client_id,
                    },
                )
        except Exception as exc:
            logger.warning("Codex host preflight token refresh failed transiently: %s", exc)
            return None

        if resp.status_code in (400, 401, 403):
            body_text = resp.text[:400]
            if any(
                marker in body_text
                for marker in ("refresh_token_reused", "token_expired", "invalid_grant")
            ):
                return (
                    "Codex OAuth refresh token expired or reused; "
                    "re-authenticate via 'codex login --device-auth'."
                )
            return None
        if resp.status_code != 200:
            return None

        try:
            data = resp.json()
        except ValueError:
            return None
        new_access = data.get("access_token")
        if not isinstance(new_access, str) or not new_access:
            return None
        tokens["access_token"] = new_access
        if isinstance(data.get("refresh_token"), str) and data["refresh_token"]:
            tokens["refresh_token"] = data["refresh_token"]
        if isinstance(data.get("id_token"), str) and data["id_token"]:
            tokens["id_token"] = data["id_token"]
        raw["last_refresh"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        fd, tmp_name = tempfile.mkstemp(prefix=".auth.", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(raw, handle, indent=2)
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, path)
        except OSError as exc:
            logger.warning("Unable to persist refreshed Codex auth.json: %s", exc)
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        return None


def validate_openai_strict_schema(schema: dict[str, Any], path: str = "root") -> None:
    """Validate that a JSON schema strictly adheres to OpenAI Structured Outputs rules.

    Rules enforced:
    - Every object schema with 'properties' must specify 'additionalProperties': False.
    - Every object schema with 'properties' must have 'required' listing ALL property keys.
    - Recursively validates nested objects, array items, and union schemas.
    """
    if not isinstance(schema, dict):
        return
    schema_type = schema.get("type")
    if schema_type == "object" or (isinstance(schema_type, list) and "object" in schema_type):
        if "properties" in schema:
            if schema.get("additionalProperties") is not False:
                raise ValueError(
                    f"Strict schema violation at {path}: 'additionalProperties' must be explicitly False."
                )
            properties = schema["properties"]
            required = schema.get("required") or []
            if not isinstance(required, list):
                raise ValueError(f"Strict schema violation at {path}: 'required' must be an array.")
            missing = set(properties.keys()) - set(required)
            if missing:
                raise ValueError(
                    f"Strict schema violation at {path}: every key in 'properties' must be listed in 'required'. "
                    f"Missing: {sorted(missing)}."
                )
            for prop_name, prop_schema in properties.items():
                if isinstance(prop_schema, dict):
                    validate_openai_strict_schema(
                        prop_schema, path=f"{path}.properties['{prop_name}']"
                    )

    if "items" in schema and isinstance(schema["items"], dict):
        validate_openai_strict_schema(schema["items"], path=f"{path}.items")

    for union_key in ("anyOf", "oneOf", "allOf"):
        if union_key in schema and isinstance(schema[union_key], list):
            for idx, sub_schema in enumerate(schema[union_key]):
                if isinstance(sub_schema, dict):
                    validate_openai_strict_schema(sub_schema, path=f"{path}.{union_key}[{idx}]")

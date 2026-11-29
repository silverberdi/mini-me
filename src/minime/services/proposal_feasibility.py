"""Evidence collection and structural validation for proposal executability."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from minime.services.agent_runner import NativeOpenSpecWorkflowUnavailable
from minime.services.openspec_tasks import OpenSpecTaskTracker


class ProposalFeasibilityEvaluator:
    """Read current capability evidence and validate a thinking-agent report."""

    CANONICAL_UPDATE_OPTION = (
        "Actualizar la solicitud mediante el flujo nativo OpenSpec Update y validarla de nuevo"
    )
    CANONICAL_OVERRIDE_OPTION = (
        "Proceder a la implementación bajo autorización del operador e ignorar advertencias heurísticas"
    )
    _CORRECTABLE_BLOCKER = re.compile(
        r"(?:"
        r"assessment omitted the OpenSpec task inventory|"
        r"assessment omitted acceptance-scenario coverage|"
        r"assessment contains a malformed task entry|"
        r"assessment contains malformed scenario coverage|"
        r"assessment task IDs do not exactly cover native tasks|"
        r"assessment scenario IDs do not exactly cover native scenarios|"
        r"task entry has unknown or duplicate ID: .+|"
        r"task .+ has an unknown or missing execution stage|"
        r"task .+ names an unsupported responsible actor|"
        r"task .+ has no structured precondition assessment|"
        r"task .+ has a malformed precondition assessment|"
        r"task .+ has a precondition with an unknown required stage|"
        r"task .+ has a dependency scheduled after its execution stage|"
        r"task .+ repeats a task dependency|"
        r"task .+ depends on an unknown or self-referential task|"
        r"scenario entry has unknown or duplicate ID: .+|"
        r"scenario .+ has an unknown or missing evidence stage|"
        r"scenario .+ maps to no known OpenSpec task|"
        r"scenario .+ claims evidence before its mapped task stage"
        r"|scenario .+ has an unknown or missing verification mode"
        r"|scenario .+ marks browser-reproducible work outside executor Apply/Verify"
        r"|scenario .+ requires operator-controlled human validation"
        r")"
    )

    STAGE_ORDER = {
        "apply": 0,
        "verify": 1,
        "pre_pr": 2,
        "post_merge": 3,
        "human_validation": 4,
    }

    _TASK_STATUS_TAG = re.compile(r"^\[(?:DIFERIDA|DEFERRED|OPTIONAL)\](?:\s+|$)", re.IGNORECASE)

    _AFFIRMATIVE_ACTIONS = {
        "ack",
        "acknowledge",
        "continue",
        "confirm",
        "confirmar",
        "continuar",
        "proceder",
        "proceed",
        "aprobar",
        "approve",
        "yes",
        "sí",
        "si",
    }

    @classmethod
    def classify_task_discrepancy(
        cls,
        *,
        stage: str,
        candidate_sha: str,
        saved_tasks: Any,
        current_tasks: Any,
        saved_scenarios: Any,
        current_scenarios: Any,
        active_options: Any,
    ) -> dict[str, Any]:
        """Classify a post-assessment task change without interpreting prose semantically.

        Only a changed description of an already completed task is eligible. Every
        structural mismatch, missing fact, or non-affirmative option remains
        blocking so this helper cannot become an authorization substitute.
        """
        result: dict[str, Any] = {
            "classification": "NOT_DETERMINABLE",
            "eligible": False,
            "stage": stage,
            "candidate_sha": candidate_sha,
            "affected_items": [],
            "reason": "La evidencia de factibilidad no permite demostrar un refinamiento descriptivo seguro.",
        }
        if stage != "verify" or not re.fullmatch(r"[0-9a-f]{40,64}", candidate_sha or "", re.I):
            result["reason"] = "La transición o identidad del candidato no es elegible para avance autónomo."
            return result
        if not isinstance(saved_tasks, (list, tuple)) or not isinstance(current_tasks, (list, tuple)):
            return result
        if not isinstance(saved_scenarios, (list, tuple)) or not isinstance(current_scenarios, (list, tuple)):
            return result

        saved_by_id = {
            str(row.get("task_id")): row for row in saved_tasks
            if isinstance(row, dict) and str(row.get("task_id") or "")
        }
        current_by_id = {
            str(row.get("task_id")): row for row in current_tasks
            if isinstance(row, dict) and str(row.get("task_id") or "")
        }
        if len(saved_by_id) != len(saved_tasks) or len(current_by_id) != len(current_tasks):
            result["reason"] = "El inventario de tareas contiene entradas ausentes, duplicadas o malformadas."
            return result
        if set(saved_by_id) != set(current_by_id):
            result["classification"] = "SUBSTANTIVE_DIVERGENCE"
            result["reason"] = "Cambió el inventario o los IDs de tareas del Change."
            result["affected_items"] = sorted(set(saved_by_id) ^ set(current_by_id))
            return result
        if not current_by_id or not all(row.get("complete") is True for row in current_by_id.values()):
            result["classification"] = "SUBSTANTIVE_DIVERGENCE"
            result["reason"] = "Existe al menos una tarea pendiente; Verify no puede avanzar autónomamente."
            result["affected_items"] = sorted(
                task_id for task_id, row in current_by_id.items() if row.get("complete") is not True
            )
            return result

        saved_scenario_ids = {
            str(row.get("scenario_id")): row for row in saved_scenarios
            if isinstance(row, dict) and str(row.get("scenario_id") or "")
        }
        current_scenario_ids = {
            str(row.get("scenario_id")): row for row in current_scenarios
            if isinstance(row, dict) and str(row.get("scenario_id") or "")
        }
        if len(saved_scenario_ids) != len(saved_scenarios) or len(current_scenario_ids) != len(current_scenarios):
            return result
        if set(saved_scenario_ids) != set(current_scenario_ids):
            result["classification"] = "SUBSTANTIVE_DIVERGENCE"
            result["reason"] = "Cambió el inventario de escenarios de aceptación."
            result["affected_items"] = sorted(set(saved_scenario_ids) ^ set(current_scenario_ids))
            return result
        changed_scenarios = []
        for scenario_id, saved in saved_scenario_ids.items():
            before = str(saved.get("source_text_sha256") or "")
            current_text = str(current_scenario_ids[scenario_id].get("text") or "")
            after = hashlib.sha256(current_text.encode("utf-8")).hexdigest()
            if not before or before != after:
                changed_scenarios.append(scenario_id)
        if changed_scenarios:
            result["classification"] = "SUBSTANTIVE_DIVERGENCE"
            result["reason"] = "Cambió el contenido de uno o más escenarios de aceptación."
            result["affected_items"] = sorted(changed_scenarios)
            return result

        changed_tasks = []
        for task_id, saved in saved_by_id.items():
            current = current_by_id[task_id]
            saved_canonical = str(saved.get("canonical_text_sha256") or "")
            saved_source = str(saved.get("source_text_sha256") or "")
            current_text = str(current.get("text") or "")
            current_source = hashlib.sha256(current_text.encode("utf-8")).hexdigest()
            after = cls.canonical_task_text_sha256(task_id, str(current.get("text") or ""))
            before = saved_canonical or saved_source
            matches_saved = (
                (bool(saved_canonical) and saved_canonical == after)
                or (not saved_canonical and saved_source in {current_source, after})
            )
            if before and not matches_saved:
                changed_tasks.append({
                    "id": task_id,
                    "before_sha256": before,
                    "after_sha256": after,
                })
            structural_keys = (
                "actor", "execution_stage", "depends_on_task_ids", "preconditions",
                "capability_evidence_refs", "completion_evidence", "fallback_assessment",
            )
            for key in structural_keys:
                if key in current and key in saved and current[key] != saved[key]:
                    result["classification"] = "SUBSTANTIVE_DIVERGENCE"
                    result["reason"] = f"Cambió el campo estructural de tarea {task_id}: {key}."
                    result["affected_items"] = [task_id]
                    return result
        if not changed_tasks:
            result["classification"] = "NO_DISCREPANCY"
            result["eligible"] = False
            result["reason"] = "No se observó una discrepancia de tareas que clasificar."
            return result

        options = active_options if isinstance(active_options, (list, tuple)) else []
        normalized_options = []
        for option in options:
            value = option.get("id") or option.get("label") or option.get("response_text") if isinstance(option, dict) else option
            normalized_options.append(re.sub(r"[^a-záéíóúüñ ]", " ", str(value or "").lower()).strip())
        affirmative_only = bool(normalized_options) and all(
            any(token in cls._AFFIRMATIVE_ACTIONS for token in value.split())
            and not any(term in value for term in ("update", "actualizar", "evidencia", "scope", "spec", "diseño", "diseño"))
            for value in normalized_options
        )
        if not affirmative_only:
            result["reason"] = "La acción disponible no es únicamente un acuse afirmativo."
            result["affected_items"] = changed_tasks
            return result
        result.update({
            "classification": "DESCRIPTIVE_REFINEMENT",
            "eligible": True,
            "affected_items": changed_tasks,
            "reason": "Solo cambió la descripción de tareas ya completadas; no cambiaron inventarios ni escenarios.",
        })
        return result

    def __init__(self, openspec_adapter: Any, agent_runner: Any) -> None:
        self.openspec_adapter = openspec_adapter
        self.agent_runner = agent_runner

    @classmethod
    def canonical_task_text(cls, task_id: str, text: str) -> str:
        """Normalize only task formatting and the explicitly supported status tags."""
        value = " ".join(str(text or "").split())
        task_prefix = re.match(rf"^{re.escape(task_id)}(?:\s+|$)", value)
        if task_prefix:
            value = value[task_prefix.end():]
            value = cls._TASK_STATUS_TAG.sub("", value, count=1)
        return " ".join(value.split())

    @classmethod
    def canonical_task_text_sha256(cls, task_id: str, text: str) -> str:
        canonical = cls.canonical_task_text(task_id, text)
        # Include the canonical ID in the digest as well as the inventory key.
        # This allows safe comparison with legacy raw hashes when their source
        # description was already canonically formatted.
        canonical_task = f"{task_id} {canonical}".strip()
        return hashlib.sha256(canonical_task.encode("utf-8")).hexdigest()

    def collect_inputs(
        self,
        *,
        worktree_path: Path,
        change_name: str,
        project: Any,
        candidate_sha: str,
        candidate_clean: bool,
        preview_sessions: Any,
        thinker_provider: str,
        implementer_provider: str,
        mcp_capabilities: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Collect task/scenario facts and capabilities observable for this candidate."""
        if not re.fullmatch(r"[0-9a-f]{40,64}", candidate_sha, re.IGNORECASE):
            return {"status": "UNKNOWN", "reason": "candidate SHA is unavailable or malformed"}
        openspec_path = str(getattr(project, "openspec_path", "openspec") or "openspec")
        tasks = OpenSpecTaskTracker(worktree_path).parse_tasks(openspec_path, change_name)
        show_change = getattr(self.openspec_adapter, "show_change", None)
        native_change = show_change(change_name, worktree_path) if callable(show_change) else None
        if not isinstance(native_change, dict):
            return {"status": "UNKNOWN", "reason": "native OpenSpec show could not read the Change"}

        scenarios: list[dict[str, str]] = []
        deltas = native_change.get("deltas")
        if not isinstance(deltas, list) or not deltas:
            return {"status": "UNKNOWN", "reason": "native OpenSpec show returned no validated deltas"}
        spec_requirement_counters: dict[str, int] = {}
        for delta in deltas:
            if not isinstance(delta, dict):
                continue
            spec_name = str(delta.get("spec") or "").strip()
            requirements = delta.get("requirements")
            if not spec_name or not isinstance(requirements, list):
                continue
            for requirement in requirements:
                if not isinstance(requirement, dict):
                    continue
                raw_id = requirement.get("id")
                if raw_id is not None and str(raw_id).strip():
                    requirement_id = str(raw_id).strip()
                else:
                    spec_requirement_counters[spec_name] = (
                        spec_requirement_counters.get(spec_name, 0) + 1
                    )
                    requirement_id = str(spec_requirement_counters[spec_name])
                for scenario_index, scenario in enumerate(requirement.get("scenarios") or (), start=1):
                    if isinstance(scenario, dict) and isinstance(scenario.get("rawText"), str):
                        scenarios.append(
                            {
                                "scenario_id": f"{spec_name}:{requirement_id}:{scenario_index}",
                                "text": scenario["rawText"],
                            }
                        )
        if not tasks or not scenarios:
            return {
                "status": "UNKNOWN",
                "reason": "native task or acceptance-scenario inventory is incomplete",
                "task_ids": [task.task_id for task in tasks],
                "scenario_ids": [scenario["scenario_id"] for scenario in scenarios],
            }

        from minime.services.candidate_test_resolver import CandidateTestResolver

        test_tooling = CandidateTestResolver.inspect_tooling(
            worktree_path,
            project_checks=getattr(project, "checks", None),
        )
        test_database = getattr(project, "test_database", None)
        if hasattr(test_database, "model_dump"):
            test_database = test_database.model_dump(mode="json")
        if isinstance(test_database, dict):
            test_tooling["project_test_database"] = {
                key: test_database.get(key)
                for key in (
                    "host", "port", "database_name", "production_database_names", "url_env"
                )
            }
        else:
            test_tooling["project_test_database"] = None
        database_checks = [
            check for check in (getattr(project, "checks", None) or ())
            if isinstance(check, dict) and check.get("uses_test_database") is True
        ]
        if database_checks and test_database is None:
            test_tooling["database_configuration_blocker"] = (
                "Database-backed project checks are configured without an isolated project test_database profile."
            )
        capabilities: list[dict[str, Any]] = []
        capabilities.extend(
            item for item in (mcp_capabilities or [])
            if isinstance(item, dict) and item.get("available") is True
        )
        capabilities.append(
            {
                "ref": "project:test_database",
                "kind": "project_test_database_profile",
                "available": isinstance(test_database, dict),
            }
        )
        for check in test_tooling.get("configured_checks", []):
            check_name = str(check.get("pr_ci_check_name") or "").strip()
            if check_name:
                capabilities.append(
                    {
                        "ref": f"project:ci_check:{check_name}",
                        "kind": "project_ci_check",
                        "available": (
                            not check.get("uses_test_database") or isinstance(test_database, dict)
                        ),
                        "check_name": check_name,
                    }
                )
        profiles = getattr(project, "agent_profiles", {}) if project else {}
        if not isinstance(profiles, dict):
            profiles = {}
        role_provider = {"thinking": thinker_provider, "execution": implementer_provider}
        for role, operation in (
            ("thinking", "propose"),
            ("execution", "apply"),
            ("execution", "verify"),
        ):
            raw_profile = profiles.get(role)
            if hasattr(raw_profile, "model_dump"):
                raw_profile = raw_profile.model_dump()
            profile_present = isinstance(raw_profile, dict) and bool(
                str(raw_profile.get("agent_id") or raw_profile.get("harness_id") or "").strip()
            )
            provider = (
                str(raw_profile.get("agent_id") or raw_profile.get("harness_id") or "").strip()
                if profile_present
                else ""
            )
            capabilities.append(
                {
                    "ref": f"profile:{role}",
                    "kind": "configured_profile",
                    "available": profile_present,
                    "agent_id": provider if profile_present else None,
                    "provider_id": str(raw_profile.get("provider_id") or "") if profile_present else None,
                    "model_id": str(raw_profile.get("model_id") or "") if profile_present else None,
                }
            )
            selected_provider = str(role_provider.get(role) or "").strip().lower()
            configured_provider = provider.lower()
            selected_provider = "antigravity" if selected_provider == "agy" else selected_provider
            configured_provider = "antigravity" if configured_provider == "agy" else configured_provider
            workflow_available = False
            if provider and selected_provider == configured_provider:
                try:
                    self.agent_runner.resolve_workflow(
                        worktree_path=worktree_path,
                        provider=provider,
                        operation=operation,
                        change_name=change_name,
                    )
                    workflow_available = True
                except (NativeOpenSpecWorkflowUnavailable, OSError, ValueError):
                    workflow_available = False
            capabilities.append(
                {
                    "ref": f"workflow:{role}:{operation}",
                    "kind": "installed_native_workflow",
                    "available": workflow_available,
                }
            )

        # The single-operator installation can present a human gate. This does
        # not claim that an external participant has been recruited or that
        # human validation has already happened.
        capabilities.append(
            {
                "ref": "operator:confirmed",
                "kind": "operator_interaction",
                "available": True,
            }
        )

        planning_status = getattr(self.openspec_adapter, "planning_status", None)
        planning_res = planning_status(change_name, worktree_path) if callable(planning_status) else None
        planning_complete = isinstance(planning_res, dict) and planning_res.get("status") == "PASS"
        capabilities.append(
            {
                "ref": "openspec:status:planning_complete",
                "kind": "openspec_planning_status",
                "available": planning_complete,
            }
        )

        validate_strict = getattr(self.openspec_adapter, "validate_change_strict", None)
        val_res = validate_strict(change_name, worktree_path) if callable(validate_strict) else None
        validation_valid = isinstance(val_res, dict) and val_res.get("status") == "PASS"
        capabilities.append(
            {
                "ref": "openspec:validate:valid",
                "kind": "openspec_validation_status",
                "available": validation_valid,
            }
        )

        preview = None
        if preview_sessions:
            try:
                preview = preview_sessions.get_latest_for_candidate(
                    str(getattr(project, "project_id", "")), change_name, candidate_sha
                )
            except Exception:
                preview = None
        preview_status = getattr(getattr(preview, "status", None), "value", getattr(preview, "status", None))
        preview_ready = bool(
            preview
            and candidate_clean
            and str(getattr(preview, "head_sha", "")).lower() == candidate_sha.lower()
            and str(preview_status).upper() in {"READY", "RUNNING"}
            and getattr(preview, "preview_url", None)
        )
        if preview is not None:
            capabilities.append(
                {
                    "ref": f"preview:{candidate_sha}",
                    "kind": "candidate_sha_matched_preview",
                    "available": preview_ready,
                    "preview_id": getattr(preview, "preview_id", None) if preview_ready else None,
                    "candidate_clean": candidate_clean,
                }
            )
        available = {
            str(item.get("ref"))
            for item in capabilities
            if isinstance(item, dict) and item.get("available") is True
        }
        mandatory_blockers = [
            f"Required capability {ref} is unavailable in this project/worktree."
            for ref in (
                "profile:thinking",
                "workflow:thinking:propose",
                "profile:execution",
                "workflow:execution:apply",
                "workflow:execution:verify",
            )
            if ref not in available
        ]
        if database_checks and not isinstance(test_database, dict):
            mandatory_blockers.append(
                "Database-backed project checks have no isolated test_database profile."
            )
        return {
            "status": "READY",
            "candidate_sha": candidate_sha,
            "change_name": change_name,
            "openspec_path": openspec_path,
            "tasks": [
                {"task_id": task.task_id, "text": task.text, "complete": task.complete}
                for task in tasks
            ],
            "scenarios": scenarios,
            "test_tooling": test_tooling,
            "capabilities": capabilities,
            "mandatory_blockers": mandatory_blockers,
        }

    @classmethod
    def verified_evidence_refs(
        cls,
        refs: list[str],
        available_refs: set[str],
        worktree_path: Path,
        *,
        openspec_path: str = "openspec",
        change_name: str = "",
    ) -> tuple[set[str], set[str]]:
        verified = set(refs) & available_refs
        unknown = set(refs) - available_refs
        resolved_root = worktree_path.resolve()
        for ref in tuple(unknown):
            if ref.startswith("path:"):
                relative = Path(ref[5:].strip())
                if relative.is_absolute() or ".." in relative.parts:
                    continue
                candidate_paths = [worktree_path / relative]
                if change_name:
                    candidate_paths.append(
                        worktree_path / openspec_path / "changes" / change_name / relative
                    )
                if openspec_path:
                    candidate_paths.append(worktree_path / openspec_path / relative)

                file_found = False
                for p in candidate_paths:
                    try:
                        candidate_path = p.resolve()
                        candidate_path.relative_to(resolved_root)
                    except (ValueError, RuntimeError):
                        continue
                    try:
                        rel_to_wt = candidate_path.relative_to(resolved_root)
                        has_symlink = any(
                            (resolved_root / Path(*rel_to_wt.parts[:index])).is_symlink()
                            for index in range(1, len(rel_to_wt.parts) + 1)
                        )
                    except Exception:
                        has_symlink = True
                    if not has_symlink and candidate_path.exists():
                        file_found = True
                        break

                if file_found:
                    verified.add(ref)
                    unknown.remove(ref)
            elif re.fullmatch(
                r"^openspec(?:\s+|:)\s*status(?:\s*:\s*|\s+)(?:planning[\s_]+(?:artifacts[\s_]+)?complete)$",
                ref.strip(),
                re.IGNORECASE,
            ):
                if "openspec:status:planning_complete" in available_refs:
                    verified.add(ref)
                    unknown.remove(ref)
            elif re.fullmatch(
                r"^openspec(?:\s+|:)\s*validate(?:\s*:\s*|\s+)(?:(?:change[\s_]+is[\s_]+)?valid)$",
                ref.strip(),
                re.IGNORECASE,
            ):
                if "openspec:validate:valid" in available_refs:
                    verified.add(ref)
                    unknown.remove(ref)
        return verified, unknown

    @classmethod
    def validate_report(
        cls, report: Any, inputs: dict[str, Any], worktree_path: Path
    ) -> tuple[str, tuple[dict[str, Any], ...], tuple[dict[str, Any], ...], tuple[str, ...], tuple[str, ...]]:
        if not isinstance(report, dict) or inputs.get("status") != "READY":
            return "BLOCKED", (), (), (str(inputs.get("reason") or "feasibility evidence unavailable"),), ()
        blockers = [
            str(item)[:500]
            for item in inputs.get("mandatory_blockers", [])
            if isinstance(item, str) and item.strip()
        ]
        available_refs = {
            str(item.get("ref"))
            for item in inputs.get("capabilities", [])
            if isinstance(item, dict) and item.get("available") is True
        }
        known_refs = {
            str(item.get("ref"))
            for item in inputs.get("capabilities", [])
            if isinstance(item, dict)
        }
        expected_tasks = {str(item["task_id"]) for item in inputs.get("tasks", [])}
        expected_scenarios = {str(item["scenario_id"]) for item in inputs.get("scenarios", [])}
        openspec_path = str(inputs.get("openspec_path") or "openspec")
        change_name = str(inputs.get("change_name") or "")
        task_rows = report.get("tasks") if isinstance(report.get("tasks"), list) else []
        scenario_rows = report.get("scenario_coverage") if isinstance(report.get("scenario_coverage"), list) else []
        if not isinstance(report.get("tasks"), list):
            blockers.append("assessment omitted the OpenSpec task inventory")
        if not isinstance(report.get("scenario_coverage"), list):
            blockers.append("assessment omitted acceptance-scenario coverage")
        role_refs = {
            "thinking": {"profile:thinking", "workflow:thinking:propose"},
            "execution": {"profile:execution", "workflow:execution:apply"},
            "operator": {"operator:confirmed"},
            "project_ci_cd": set(),
            "external": {"external:confirmed"},
        }
        seen_tasks: set[str] = set()
        validated_tasks: list[dict[str, Any]] = []
        for item in task_rows:
            if not isinstance(item, dict):
                blockers.append("assessment contains a malformed task entry")
                continue
            task_id = str(item.get("task_id") or "")
            if not task_id or task_id not in expected_tasks or task_id in seen_tasks:
                blockers.append(f"task entry has unknown or duplicate ID: {task_id or '(empty)'}")
                continue
            seen_tasks.add(task_id)
            actor = str(item.get("actor") or "")
            execution_stage = str(item.get("execution_stage") or "")
            if execution_stage not in cls.STAGE_ORDER:
                blockers.append(f"task {task_id} has an unknown or missing execution stage")
            is_apply_task = execution_stage == "apply"
            refs = [str(ref) for ref in item.get("capability_evidence_refs", [])] if isinstance(item.get("capability_evidence_refs"), list) else []
            task_capability_refs = list(refs)
            verified_refs, unknown_refs = cls.verified_evidence_refs(refs, available_refs, worktree_path)
            # A known capability that is not available yet may belong to a
            # later stage. Unknown references and invalid paths remain blockers.
            unregistered_refs = {ref for ref in unknown_refs if ref not in known_refs}
            if actor not in role_refs:
                blockers.append(f"task {task_id} names an unsupported responsible actor")
            elif actor == "project_ci_cd":
                workflow_paths = {
                    ref for ref in verified_refs
                    if ref.startswith("path:.github/workflows/")
                }
                ci_checks = {
                    ref for ref in refs if ref.startswith("project:ci_check:")
                }
                requires_ci_check_mapping = (
                    execution_stage == "pre_pr" or "project:test_database" in refs
                )
                if is_apply_task:
                    blockers.append(f"task {task_id} assigns Apply work to project CI/CD")
                elif not workflow_paths:
                    blockers.append(f"task {task_id} has no verified project CI/CD workflow path")
                elif requires_ci_check_mapping and (
                    not ci_checks or not ci_checks.issubset(verified_refs)
                ):
                    blockers.append(f"task {task_id} has no verified exact project CI check mapping")
                elif "project:test_database" in refs and "project:test_database" not in verified_refs:
                    blockers.append(f"task {task_id} has no verified isolated test database profile")
            elif actor == "external":
                if not role_refs[actor].issubset(set(refs)) or not role_refs[actor].issubset(verified_refs):
                    blockers.append(f"task {task_id} has no confirmed external participant or capability path")
            elif is_apply_task:
                if unknown_refs:
                    blockers.append(f"task {task_id} cites unavailable capability evidence: {', '.join(sorted(unknown_refs))}")
                required_task_refs = (
                    {"workflow:execution:apply"}
                    if actor == "execution"
                    else role_refs[actor]
                )
                required_capabilities = (
                    role_refs["execution"]
                    if actor == "execution"
                    else required_task_refs
                )
                if not required_capabilities.issubset(available_refs):
                    blockers.append(f"task {task_id} lacks the required verified capability for actor {actor}")
                if not required_task_refs.issubset(verified_refs):
                    blockers.append(f"task {task_id} lacks the required verified capability for actor {actor}")
            elif actor in {"thinking", "execution", "operator"}:
                if not role_refs[actor].issubset(available_refs):
                    blockers.append(f"task {task_id} has no authorized capability path for actor {actor}")
                if unregistered_refs:
                    blockers.append(f"task {task_id} cites unknown capability evidence: {', '.join(sorted(unregistered_refs))}")
            preconditions = item.get("preconditions")
            if not isinstance(preconditions, list):
                blockers.append(f"task {task_id} has no structured precondition assessment")
                preconditions = []
            validated_preconditions: list[dict[str, Any]] = []
            for precondition in preconditions:
                if not isinstance(precondition, dict):
                    blockers.append(f"task {task_id} has a malformed precondition assessment")
                    continue
                required_before_stage = str(precondition.get("required_before_stage") or "")
                if required_before_stage not in cls.STAGE_ORDER:
                    blockers.append(f"task {task_id} has a precondition with an unknown required stage")
                    continue
                if execution_stage in cls.STAGE_ORDER and cls.STAGE_ORDER[required_before_stage] > cls.STAGE_ORDER[execution_stage]:
                    blockers.append(f"task {task_id} has a dependency scheduled after its execution stage")
                required_before_apply = cls.STAGE_ORDER[required_before_stage] <= cls.STAGE_ORDER["apply"]
                satisfied = precondition.get("satisfied") is True
                evidence_refs = [str(ref) for ref in precondition.get("evidence_refs", [])] if isinstance(precondition.get("evidence_refs"), list) else []
                verified_evidence, unknown_evidence = cls.verified_evidence_refs(
                    evidence_refs,
                    available_refs,
                    worktree_path,
                    openspec_path=openspec_path,
                    change_name=change_name,
                )
                if required_before_apply and not satisfied:
                    blockers.append(f"task {task_id} has an unmet or unknown precondition required before Apply")
                if required_before_apply and (not evidence_refs or unknown_evidence):
                    details = f": {', '.join(sorted(unknown_evidence))}" if unknown_evidence else ""
                    blockers.append(f"task {task_id} has unverified precondition evidence required before Apply{details}")
                validated_preconditions.append(
                    {
                        "required_before_stage": required_before_stage,
                        "satisfied": satisfied if required_before_apply else False,
                        "status": (
                            "SATISFIED"
                            if required_before_apply and satisfied and not unknown_evidence
                            else "PENDING"
                        ),
                        "evidence_refs": sorted(evidence_refs),
                    }
                )
            completion_evidence = str(item.get("completion_evidence") or "")
            if not completion_evidence.strip():
                blockers.append(f"task {task_id} has no observable completion evidence")
            fallback_assessment = item.get("fallback_assessment")
            validated_fallback: dict[str, Any] | None = None
            if fallback_assessment is not None:
                if not isinstance(fallback_assessment, dict):
                    blockers.append(f"task {task_id} has a malformed fallback assessment")
                else:
                    fallback_status = str(fallback_assessment.get("status") or "")
                    fallback_blocking = fallback_assessment.get("blocking")
                    fallback_explanation = str(fallback_assessment.get("explanation") or "").strip()
                    fallback_refs = (
                        [str(ref) for ref in fallback_assessment.get("evidence_refs", [])]
                        if isinstance(fallback_assessment.get("evidence_refs"), list)
                        else []
                    )
                    verification_scenario_id = str(
                        fallback_assessment.get("verification_scenario_id") or ""
                    )
                    scenario = next(
                        (
                            row for row in scenario_rows
                            if isinstance(row, dict)
                            and str(row.get("scenario_id") or "") == verification_scenario_id
                        ),
                        None,
                    )
                    scenario_tasks = (
                        {str(value) for value in scenario.get("task_ids", [])}
                        if isinstance(scenario, dict) and isinstance(scenario.get("task_ids"), list)
                        else set()
                    )
                    if fallback_status != "fallback_applied":
                        blockers.append(f"task {task_id} has an unsupported fallback status")
                    if fallback_blocking is not False:
                        blockers.append(f"task {task_id} fallback is still blocking or has unknown status")
                    if not fallback_explanation:
                        blockers.append(f"task {task_id} fallback assessment has no functional explanation")
                    if not fallback_refs or any(not ref.startswith("path:") for ref in fallback_refs):
                        blockers.append(f"task {task_id} fallback lacks local path evidence")
                    verified_fallback, unknown_fallback = cls.verified_evidence_refs(
                        fallback_refs,
                        available_refs,
                        worktree_path,
                        openspec_path=openspec_path,
                        change_name=change_name,
                    )
                    if unknown_fallback or verified_fallback != set(fallback_refs):
                        blockers.append(f"task {task_id} fallback path evidence is missing or invalid")
                    if (
                        not scenario
                        or task_id not in scenario_tasks
                        or scenario.get("evidence_stage") not in {"apply", "verify"}
                        or scenario.get("verification_mode") not in {"browser", "other"}
                        or actor != "execution"
                        or execution_stage not in {"apply", "verify"}
                    ):
                        blockers.append(f"task {task_id} fallback has no mapped executor verification scenario")
                    validated_fallback = {
                        "status": fallback_status,
                        "blocking": fallback_blocking,
                        "explanation": fallback_explanation,
                        "evidence_refs": fallback_refs,
                        "verification_scenario_id": verification_scenario_id,
                    }
            validated_tasks.append(
                {
                    "task_id": task_id,
                    "source_text_sha256": hashlib.sha256(
                        str(next(
                            task.get("text", "")
                            for task in inputs.get("tasks", [])
                            if str(task.get("task_id")) == task_id
                        )).encode("utf-8")
                    ).hexdigest(),
                    "canonical_text_sha256": cls.canonical_task_text_sha256(
                        task_id,
                        str(next(
                            task.get("text", "")
                            for task in inputs.get("tasks", [])
                            if str(task.get("task_id")) == task_id
                        )),
                    ),
                    "actor": actor,
                    "execution_stage": execution_stage,
                    "capability_evidence_refs": task_capability_refs,
                    "depends_on_task_ids": [str(value) for value in item.get("depends_on_task_ids", [])]
                    if isinstance(item.get("depends_on_task_ids"), list) else [],
                    "preconditions": validated_preconditions,
                    "completion_evidence": completion_evidence,
                    "fallback_assessment": validated_fallback,
                }
            )
        if seen_tasks != expected_tasks:
            blockers.append("assessment task IDs do not exactly cover native tasks")
        task_stages = {
            str(item.get("task_id")): str(item.get("execution_stage"))
            for item in validated_tasks
        }
        for item in validated_tasks:
            task_id = str(item.get("task_id"))
            dependencies = item.get("depends_on_task_ids", [])
            if len(dependencies) != len(set(dependencies)):
                blockers.append(f"task {task_id} repeats a task dependency")
            for dependency_id in dependencies:
                dependency_stage = task_stages.get(dependency_id)
                if dependency_id == task_id or dependency_stage is None:
                    blockers.append(f"task {task_id} depends on an unknown or self-referential task")
                elif (
                    dependency_stage in cls.STAGE_ORDER
                    and item.get("execution_stage") in cls.STAGE_ORDER
                    and cls.STAGE_ORDER[dependency_stage] > cls.STAGE_ORDER[item["execution_stage"]]
                ):
                    blockers.append(f"task {task_id} depends on work scheduled for a later stage")

        seen_scenarios: set[str] = set()
        validated_scenarios: list[dict[str, Any]] = []
        for item in scenario_rows:
            if not isinstance(item, dict):
                blockers.append("assessment contains malformed scenario coverage")
                continue
            scenario_id = str(item.get("scenario_id") or "")
            task_ids = [str(task_id) for task_id in item.get("task_ids", [])] if isinstance(item.get("task_ids"), list) else []
            evidence_stage = str(item.get("evidence_stage") or "")
            verification_mode = str(item.get("verification_mode") or "")
            if not scenario_id or scenario_id not in expected_scenarios or scenario_id in seen_scenarios:
                blockers.append(f"scenario entry has unknown or duplicate ID: {scenario_id or '(empty)'}")
                continue
            seen_scenarios.add(scenario_id)
            if evidence_stage not in cls.STAGE_ORDER:
                blockers.append(f"scenario {scenario_id} has an unknown or missing evidence stage")
            if verification_mode not in {"browser", "physical_device", "human_decision", "other"}:
                blockers.append(f"scenario {scenario_id} has an unknown or missing verification mode")
            if not task_ids or not set(task_ids).issubset(expected_tasks):
                blockers.append(f"scenario {scenario_id} maps to no known OpenSpec task")
            else:
                if evidence_stage in cls.STAGE_ORDER and any(
                    task_stages.get(task_id) in cls.STAGE_ORDER
                    and cls.STAGE_ORDER[task_stages[task_id]] > cls.STAGE_ORDER[evidence_stage]
                    for task_id in task_ids
                ):
                    evidence_stage = max(
                        (task_stages[t] for t in task_ids if task_stages.get(t) in cls.STAGE_ORDER),
                        key=lambda s: cls.STAGE_ORDER[s],
                        default=evidence_stage,
                    )
                if verification_mode == "browser" and (
                    evidence_stage not in {"apply", "verify"}
                    or any(
                        task_stages.get(task_id) not in {"apply", "verify"}
                        or next((task.get("actor") for task in validated_tasks if task.get("task_id") == task_id), None) != "execution"
                        for task_id in task_ids
                    )
                ):
                    blockers.append(
                        f"scenario {scenario_id} marks browser-reproducible work outside executor Apply/Verify"
                    )
                elif verification_mode in {"physical_device", "human_decision"} and (
                    evidence_stage != "human_validation"
                    or any(
                        task_stages.get(task_id) != "human_validation"
                        or next((task.get("actor") for task in validated_tasks if task.get("task_id") == task_id), None) != "operator"
                        for task_id in task_ids
                    )
                ):
                    blockers.append(
                        f"scenario {scenario_id} requires operator-controlled human validation"
                    )
            validated_scenarios.append(
                {
                    "scenario_id": scenario_id,
                    "source_text_sha256": hashlib.sha256(
                        str(next(
                            scenario.get("text", "")
                            for scenario in inputs.get("scenarios", [])
                            if str(scenario.get("scenario_id")) == scenario_id
                        )).encode("utf-8")
                    ).hexdigest(),
                    "task_ids": task_ids,
                    "evidence_stage": evidence_stage,
                    "verification_mode": verification_mode,
                }
            )
        if seen_scenarios != expected_scenarios:
            blockers.append("assessment scenario IDs do not exactly cover native scenarios")
        for reported in report.get("blockers", []) if isinstance(report.get("blockers"), list) else []:
            if isinstance(reported, str) and reported.strip():
                blockers.append(reported.strip()[:500])
        actions = report.get("resolution_options")
        validated_actions = tuple(
            action.strip()[:300]
            for action in actions[:5]
            if isinstance(action, str) and action.strip()
        ) if isinstance(actions, list) else ()
        if blockers:
            if cls.CANONICAL_OVERRIDE_OPTION not in validated_actions:
                validated_actions = (cls.CANONICAL_OVERRIDE_OPTION,) + validated_actions
            if cls.CANONICAL_UPDATE_OPTION not in validated_actions:
                validated_actions += (cls.CANONICAL_UPDATE_OPTION,)
        return (
            "EXECUTABLE" if not blockers else "BLOCKED",
            tuple(validated_tasks),
            tuple(validated_scenarios),
            tuple(dict.fromkeys(blockers)),
            validated_actions,
        )

    @classmethod
    def only_correctable_structure_blockers(cls, blockers: tuple[str, ...] | list[str]) -> bool:
        """Retry only when every blocker is a recognized report-structure defect."""
        return bool(blockers) and all(
            isinstance(blocker, str) and cls._CORRECTABLE_BLOCKER.fullmatch(blocker)
            for blocker in blockers
        )

    @classmethod
    def blockers_before_stage(
        cls,
        task_feasibility: list[dict[str, Any]] | tuple[dict[str, Any], ...],
        *,
        stage: str,
        inputs: dict[str, Any],
        worktree_path: Path,
    ) -> tuple[str, ...]:
        """Check only the deferred prerequisites consumed by this stage."""
        if stage not in cls.STAGE_ORDER or inputs.get("status") != "READY":
            return (str(inputs.get("reason") or f"capability evidence for {stage} is unavailable"),)
        available_refs = {
            str(item.get("ref"))
            for item in inputs.get("capabilities", [])
            if isinstance(item, dict) and item.get("available") is True
        }
        has_preview_capability = any(
            str(item.get("ref", "")).startswith("preview:")
            for item in inputs.get("capabilities", [])
            if isinstance(item, dict)
        )
        current_preview = next(
            (ref for ref in available_refs if ref.startswith("preview:")), None
        )
        openspec_path = str(inputs.get("openspec_path") or "openspec")
        change_name = str(inputs.get("change_name") or "")
        blockers: list[str] = []
        for task in task_feasibility:
            task_id = str(task.get("task_id") or "unknown")
            actor = str(task.get("actor") or "unknown")
            if task.get("execution_stage") == stage:
                capability_refs = [
                    str(ref) for ref in task.get("capability_evidence_refs", [])
                ]
                verified_capabilities, unknown_capabilities = cls.verified_evidence_refs(
                    capability_refs,
                    available_refs,
                    worktree_path,
                    openspec_path=openspec_path,
                    change_name=change_name,
                )
                missing_capabilities = unknown_capabilities | (
                    set(capability_refs) - verified_capabilities
                )
                if missing_capabilities:
                    blockers.append(
                        f"task {task_id} (actor {actor}) lacks verified stage capability before {stage}: "
                        + ", ".join(sorted(missing_capabilities))
                    )
            for precondition in task.get("preconditions", []):
                if not isinstance(precondition, dict) or precondition.get("required_before_stage") != stage:
                    continue
                refs = [str(ref) for ref in precondition.get("evidence_refs", [])]
                if not refs:
                    # An empty list declares no evidence-backed dependency for
                    # this stage; it is not evidence of a missing dependency.
                    continue
                stage_refs: list[str] = []
                for ref in refs:
                    # Ignore phantom preview preconditions if the project has no preview capability at all
                    if ref.startswith("preview:") and not has_preview_capability:
                        continue
                    # Preview evidence is candidate-specific. The initial
                    # assessment may contain the pre-Apply SHA; resolve the
                    # same capability kind against the candidate at this stage.
                    stage_refs.append(current_preview if ref.startswith("preview:") and current_preview else ref)
                if not stage_refs:
                    continue
                verified, unknown = cls.verified_evidence_refs(
                    stage_refs,
                    available_refs,
                    worktree_path,
                    openspec_path=openspec_path,
                    change_name=change_name,
                )
                if unknown or len(verified) != len(set(stage_refs)):
                    blockers.append(
                        f"task {task_id} (actor {actor}) still lacks "
                        f"verified evidence required before {stage}: "
                        + ", ".join(sorted(unknown or (set(stage_refs) - verified)))
                    )
        return tuple(dict.fromkeys(blockers))

    @staticmethod
    def output_schema() -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "complexity": {"type": ["string", "null"], "enum": ["low", "moderate", "high", None]},
                "evidence": {"type": "string", "minLength": 1},
                "feasibility": {
                    "type": "object",
                    "properties": {
                        "tasks": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "task_id": {"type": "string"},
                                    "actor": {"type": "string", "enum": ["thinking", "execution", "operator", "project_ci_cd", "external"]},
                                    "execution_stage": {"type": "string", "enum": list(ProposalFeasibilityEvaluator.STAGE_ORDER)},
                                    "fallback_assessment": {
                                        "type": ["object", "null"],
                                        "description": "Include only when a locally evidenced contingency replaces an unavailable integration. `fallback_applied` with `blocking: false` requires existing local path evidence and a mapped Apply/Verify scenario.",
                                        "properties": {
                                            "status": {"type": "string", "enum": ["fallback_applied"]},
                                            "blocking": {"type": "boolean"},
                                            "explanation": {"type": "string", "minLength": 1},
                                            "evidence_refs": {"type": "array", "items": {"type": "string"}},
                                            "verification_scenario_id": {"type": "string"},
                                        },
                                        "required": ["status", "blocking", "explanation", "evidence_refs", "verification_scenario_id"],
                                        "additionalProperties": False,
                                    },
                                    "capability_evidence_refs": {
                                        "type": "array",
                                        "description": "Exact ref values from the supplied capabilities inventory; do not use descriptive prose or unprefixed paths.",
                                        "items": {"type": "string"},
                                    },
                                    "depends_on_task_ids": {"type": "array", "items": {"type": "string"}},
                                    "preconditions": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "required_before_stage": {"type": "string", "enum": list(ProposalFeasibilityEvaluator.STAGE_ORDER)},
                                                "satisfied": {"type": "boolean"},
                                                "evidence_refs": {
                                                    "type": "array",
                                                    "description": "Use exact capability refs from the supplied inventory or path:<repo-relative-path> for an existing candidate file. Never cite outputs created by Apply as preconditions.",
                                                    "items": {"type": "string"},
                                                },
                                            },
                                            "required": ["required_before_stage", "satisfied", "evidence_refs"],
                                            "additionalProperties": False,
                                        },
                                    },
                                    "completion_evidence": {"type": "string"},
                                },
                                "required": ["task_id", "actor", "execution_stage", "fallback_assessment", "capability_evidence_refs", "depends_on_task_ids", "preconditions", "completion_evidence"],
                                "additionalProperties": False,
                            },
                        },
                        "scenario_coverage": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "scenario_id": {"type": "string"},
                                    "task_ids": {"type": "array", "items": {"type": "string"}},
                                    "evidence_stage": {"type": "string", "enum": list(ProposalFeasibilityEvaluator.STAGE_ORDER)},
                                    "verification_mode": {
                                        "type": "string",
                                        "enum": ["browser", "physical_device", "human_decision", "other"],
                                        "description": "Classify how this scenario is verified; browser-reproducible UI must map to executor Apply/Verify.",
                                    },
                                },
                                "required": ["scenario_id", "task_ids", "evidence_stage", "verification_mode"],
                                "additionalProperties": False,
                            },
                        },
                        "blockers": {"type": "array", "items": {"type": "string"}},
                        "resolution_options": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["tasks", "scenario_coverage", "blockers", "resolution_options"],
                    "additionalProperties": False,
                },
            },
            "required": ["complexity", "evidence", "feasibility"],
            "additionalProperties": False,
        }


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
    # If it is an object with properties
    if schema_type == "object" or (isinstance(schema_type, list) and "object" in schema_type):
        if "properties" in schema:
            if schema.get("additionalProperties") is not False:
                raise ValueError(
                    f"Strict schema violation at {path}: 'additionalProperties' must be explicitly False."
                )
            properties = schema["properties"]
            required = schema.get("required") or []
            if not isinstance(required, list):
                raise ValueError(
                    f"Strict schema violation at {path}: 'required' must be an array."
                )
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

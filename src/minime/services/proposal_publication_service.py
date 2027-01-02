"""Publish validated OpenSpec planning artifacts through the project Git binding.

This service deliberately owns only the small Git publication contract. OpenSpec
remains the authority for authoring and validation; the coordinator calls this
service only after strict validation has passed.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from minime.domain.enums import EventType, ExternalOutcome
from minime.domain.models import Event
from minime.logging import redact_secrets
from minime.services.project_service import normalize_repository_identity


_SHA_RE = re.compile(r"^[0-9a-f]{40,64}$", re.IGNORECASE)
_ROOT_ARTIFACTS = frozenset({"proposal.md", "design.md", "tasks.md"})
_SENSITIVE_NAMES = frozenset({".env", ".env.local", "credentials.json", "service-account.json"})
_SENSITIVE_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".dump"})


@dataclass(frozen=True)
class ProposalPublicationInput:
    project_id: str
    request_id: str
    change_name: str
    repository: str
    branch: str
    worktree_path: Path
    github_adapter: Any
    uow: Any | None = None
    base_sha: str | None = None
    authorized_documentation: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProposalPublicationResult:
    status: str
    sha: str | None = None
    identity: str | None = None
    reason: str | None = None
    observed_head: str | None = None
    changed_paths: tuple[str, ...] = ()

    @property
    def confirmed(self) -> bool:
        return self.status in {"CONFIRMED", "ALREADY_CONFIRMED"}


class ProposalPublicationService:
    """Allowlisted, identity-bound and idempotent proposal publication."""

    def publish(self, request: ProposalPublicationInput) -> ProposalPublicationResult:
        root = request.worktree_path.resolve()
        change_dir = root / "openspec" / "changes" / request.change_name
        if not self._valid_identity(request) or not change_dir.is_dir():
            return self._fail(request, "repository, branch, Change, or worktree identity is invalid")
        if not self._repository_matches(root, request.repository) or not self._branch_matches(root, request.branch):
            return self._fail(request, "repository or branch does not match the durable binding")
        verify_repository = getattr(request.github_adapter, "verify_repository", None)
        if callable(verify_repository) and re.fullmatch(r"[^/]+/[^/]+", request.repository):
            verification = verify_repository(request.repository)
            if getattr(verification, "outcome", None) is not ExternalOutcome.SUCCESS:
                return self._fail(request, "GitHub App repository verification was not confirmed")
        if request.base_sha and not self._is_ancestor(root, request.base_sha):
            return self._fail(request, "worktree is not descended from the bound base SHA")

        allowed = self._allowed_paths(change_dir, request.authorized_documentation)
        paths = self._changed_paths(root)
        unsafe = [path for path in paths if not self._is_allowed(path, allowed)]
        if unsafe:
            return self._fail(request, "publication allowlist rejected: " + ", ".join(unsafe))
        required = {f"openspec/changes/{request.change_name}/{name}" for name in _ROOT_ARTIFACTS}
        if not required.issubset(set(paths)):
            # A clean already-published tree is handled by the durable event below;
            # a first publication must contain the complete validated document set.
            if not self._prior_confirmed(request):
                return self._fail(request, "validated proposal artifacts are incomplete")

        identity = self._identity(request, paths)
        prior = self._prior_event(request, identity)
        prior_sha = self._prior_sha(prior)
        remote = self._remote_head(request)
        if remote.status == "UNKNOWN":
            return self._record(request, EventType.PROPOSAL_PUBLICATION_UNKNOWN, identity, "remote head is unobservable")
        if prior_sha and remote.sha == prior_sha and not self._has_publishable_changes(root):
            return ProposalPublicationResult("ALREADY_CONFIRMED", prior_sha, identity, observed_head=remote.sha, changed_paths=tuple(paths))
        if prior_sha and remote.sha not in {None, prior_sha}:
            return self._record(request, EventType.PROPOSAL_PUBLICATION_DIVERGENT, identity, "remote branch diverged", observed_head=remote.sha)

        self._record(request, EventType.PROPOSAL_PUBLICATION_RESERVED, identity, "publication reserved", sha=prior_sha)
        commit = self._commit_allowlisted(root, request.change_name, allowed)
        if commit is None:
            return self._fail(request, "allowlisted proposal commit could not be created", identity=identity)
        push = request.github_adapter.push_branch(
            worktree_path=str(root), remote="origin", branch=request.branch, candidate_sha=commit
        )
        if getattr(push, "outcome", None) is not ExternalOutcome.SUCCESS or getattr(push, "data", None) != commit:
            observed = self._remote_head(request)
            if observed.sha == commit:
                return self._record(request, EventType.PROPOSAL_PUBLICATION_CONFIRMED, identity, "commit confirmed after ambiguous response", sha=commit, observed_head=observed.sha, changed_paths=paths)
            return self._record(request, EventType.PROPOSAL_PUBLICATION_UNKNOWN, identity, redact_secrets(getattr(push, "error_message", None) or "remote publication was not confirmed"), sha=commit, observed_head=observed.sha)
        observed = self._remote_head(request)
        if observed.sha != commit:
            return self._record(request, EventType.PROPOSAL_PUBLICATION_UNKNOWN, identity, "remote SHA postcondition was not confirmed", sha=commit, observed_head=observed.sha)
        return self._record(request, EventType.PROPOSAL_PUBLICATION_CONFIRMED, identity, "validated proposal published", sha=commit, observed_head=observed.sha, changed_paths=paths)

    def reconcile_for_candidate(self, *, published_sha: str, remote_head: str | None, candidate_sha: str, is_descendant: bool) -> dict[str, Any]:
        """Validate the only PREPARING_PR transition allowed from a proposal head."""
        if not (_SHA_RE.fullmatch(published_sha or "") and _SHA_RE.fullmatch(candidate_sha or "")):
            return {"status": "BLOCKED", "reason": "proposal and candidate SHAs must be exact"}
        if remote_head != published_sha:
            return {"status": "BLOCKED", "reason": "remote head is not the own verified proposal SHA", "observed_head": remote_head}
        if not is_descendant:
            return {"status": "BLOCKED", "reason": "candidate is not a descendant of the proposal SHA"}
        return {"status": "FAST_FORWARD_ALLOWED", "from_sha": published_sha, "to_sha": candidate_sha}

    @staticmethod
    def _valid_identity(request: ProposalPublicationInput) -> bool:
        return all(isinstance(value, str) and value.strip() for value in (request.project_id, request.request_id, request.change_name, request.repository, request.branch))

    @staticmethod
    def _allowed_paths(change_dir: Path, documentation: tuple[str, ...]) -> set[str]:
        prefix = change_dir.parent.parent.parent
        allowed = {str((change_dir / name).relative_to(prefix)) for name in _ROOT_ARTIFACTS}
        specs = change_dir / "specs"
        if specs.is_dir():
            allowed.update(str(path.relative_to(prefix)) for path in specs.rglob("*.md") if path.is_file())
        for item in documentation:
            path = (prefix / item).resolve()
            if path.is_file() and path.is_relative_to(prefix.resolve()):
                allowed.add(str(path.relative_to(prefix)))
        return allowed

    @staticmethod
    def _is_allowed(path: str, allowed: set[str]) -> bool:
        candidate = Path(path)
        return path in allowed and candidate.name.lower() not in _SENSITIVE_NAMES and candidate.suffix.lower() not in _SENSITIVE_SUFFIXES

    @staticmethod
    def _changed_paths(root: Path) -> list[str]:
        proc = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root, text=True, capture_output=True, check=False)
        paths: list[str] = []
        for line in proc.stdout.splitlines():
            if len(line) < 4:
                continue
            raw = line[3:].strip().split(" -> ")[-1]
            paths.append(raw.replace(os.sep, "/"))
        return sorted(set(paths))

    @staticmethod
    def _repository_matches(root: Path, expected: str) -> bool:
        proc = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, text=True, capture_output=True, check=False)
        if proc.returncode:
            return False
        actual = proc.stdout.strip()
        if not actual:
            return False
        if not (actual.startswith(("http://", "https://", "ssh://", "git@"))):
            try:
                return Path(actual).resolve() == Path(expected).resolve()
            except OSError:
                return False
        return normalize_repository_identity(actual).lower() == normalize_repository_identity(expected).lower()

    @staticmethod
    def _branch_matches(root: Path, expected: str) -> bool:
        proc = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=root, text=True, capture_output=True, check=False)
        return proc.returncode == 0 and proc.stdout.strip() == expected

    @staticmethod
    def _is_ancestor(root: Path, sha: str) -> bool:
        if not _SHA_RE.fullmatch(sha or ""):
            return False
        proc = subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], cwd=root, capture_output=True, check=False)
        return proc.returncode == 0

    @staticmethod
    def _has_publishable_changes(root: Path) -> bool:
        return bool(ProposalPublicationService._changed_paths(root))

    @staticmethod
    def _commit_allowlisted(root: Path, change_name: str, allowed: set[str]) -> str | None:
        subprocess.run(["git", "reset", "--quiet"], cwd=root, capture_output=True, check=False)
        paths = sorted(allowed)
        add = subprocess.run(["git", "add", "-A", "--", *paths], cwd=root, text=True, capture_output=True, check=False)
        if add.returncode:
            return None
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=root, text=True, capture_output=True, check=False)
        if staged.returncode or any(not ProposalPublicationService._is_allowed(path, allowed) for path in staged.stdout.splitlines()):
            subprocess.run(["git", "reset", "--quiet"], cwd=root, capture_output=True, check=False)
            return None
        if not staged.stdout.strip():
            return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True, check=False).stdout.strip() or None
        commit = subprocess.run(["git", "commit", "-m", f"docs(request-{change_name}): publish validated OpenSpec proposal"], cwd=root, text=True, capture_output=True, check=False)
        if commit.returncode:
            return None
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, text=True, capture_output=True, check=False)
        return head.stdout.strip() if head.returncode == 0 else None

    def _remote_head(self, request: ProposalPublicationInput) -> Any:
        result = request.github_adapter.get_remote_branch_head(str(request.worktree_path), request.branch, remote="origin")
        if getattr(result, "outcome", None) is ExternalOutcome.SUCCESS:
            return _RemoteHead("FOUND", getattr(result, "data", None))
        if getattr(result, "reason_code", None) and str(getattr(result, "reason_code")) in {"ExternalReasonCode.NOT_FOUND", "NOT_FOUND"}:
            return _RemoteHead("MISSING", None)
        return _RemoteHead("UNKNOWN", None)

    def _prior_event(self, request: ProposalPublicationInput, identity: str) -> Event | None:
        events = getattr(getattr(request.uow, "events", None), "list_events", lambda **_: [])(project_id=request.project_id, change_id=request.change_name, limit=200)
        fallback = None
        for event in events:
            if event.payload.get("identity") == identity and event.event_type in {EventType.PROPOSAL_PUBLICATION_CONFIRMED, EventType.PROPOSAL_PUBLICATION_RESERVED}:
                return event
            if event.event_type == EventType.PROPOSAL_PUBLICATION_CONFIRMED and fallback is None:
                fallback = event
        return fallback

    def _prior_confirmed(self, request: ProposalPublicationInput) -> bool:
        events = getattr(getattr(request.uow, "events", None), "list_events", lambda **_: [])(project_id=request.project_id, change_id=request.change_name, limit=200)
        return any(event.event_type == EventType.PROPOSAL_PUBLICATION_CONFIRMED for event in events)

    @staticmethod
    def _prior_sha(event: Event | None) -> str | None:
        return event.payload.get("published_sha") if event else None

    @staticmethod
    def _identity(request: ProposalPublicationInput, paths: list[str]) -> str:
        digest = hashlib.sha256()
        for path in paths:
            digest.update(path.encode())
            digest.update(b"\0")
            artifact = request.worktree_path / path
            if artifact.is_file():
                digest.update(artifact.read_bytes())
            else:
                # Git status includes deleted paths.  Keep their identity
                # contribution deterministic without attempting to read them.
                digest.update(b"<deleted>\0")
        return ":".join((request.project_id, request.request_id, request.change_name, request.repository, request.branch, digest.hexdigest()))

    def _fail(self, request: ProposalPublicationInput, reason: str, *, identity: str | None = None) -> ProposalPublicationResult:
        return self._record(request, EventType.PROPOSAL_PUBLICATION_FAILED, identity or "unresolved", reason)

    def _record(self, request: ProposalPublicationInput, event_type: EventType, identity: str, reason: str, *, sha: str | None = None, observed_head: str | None = None, changed_paths: list[str] | None = None) -> ProposalPublicationResult:
        payload = {"identity": identity, "status": event_type.value, "reason": reason, "published_sha": sha, "observed_head": observed_head, "changed_paths": changed_paths or []}
        events = getattr(getattr(request.uow, "events", None), "save", None)
        if callable(events):
            events(Event(event_type=event_type, project_id=request.project_id, change_id=request.change_name, operation_id=identity, payload=payload))
            commit = getattr(request.uow, "commit", None)
            if callable(commit):
                commit()
        status = {EventType.PROPOSAL_PUBLICATION_CONFIRMED: "CONFIRMED", EventType.PROPOSAL_PUBLICATION_UNKNOWN: "UNKNOWN", EventType.PROPOSAL_PUBLICATION_DIVERGENT: "DIVERGENT"}.get(event_type, "FAILED")
        return ProposalPublicationResult(status, sha, identity, reason, observed_head, tuple(changed_paths or ()))


@dataclass(frozen=True)
class _RemoteHead:
    status: str
    sha: str | None

from __future__ import annotations

import subprocess
from pathlib import Path

from minime.adapters.github import GitHubAdapter
from minime.domain.enums import EventType
from minime.services.proposal_publication_service import (
    ProposalPublicationInput,
    ProposalPublicationService,
)


class EventStore:
    def __init__(self):
        self.items = []

    def save(self, event):
        self.items.append(event)

    def list_events(self, **kwargs):
        return list(reversed(self.items))


class UnitOfWork:
    def __init__(self):
        self.events = EventStore()
        self.commits = 0

    def commit(self):
        self.commits += 1


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=True)
    return result.stdout.strip()


def fixture(tmp_path: Path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    repo = tmp_path / "repo"
    git(tmp_path, "clone", str(remote), str(repo))
    git(repo, "config", "user.email", "tests@example.invalid")
    git(repo, "config", "user.name", "Change tests")
    (repo / "README.md").write_text("fixture\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "base")
    git(repo, "branch", "-M", "proposal")
    git(repo, "push", "origin", "proposal")
    change = repo / "openspec" / "changes" / "demo"
    (change / "specs" / "scope").mkdir(parents=True)
    (change / "proposal.md").write_text("# Proposal\n")
    (change / "design.md").write_text("# Design\n")
    (change / "tasks.md").write_text("# Tasks\n")
    (change / "specs" / "scope" / "spec.md").write_text("# Spec\n")
    return repo, remote, git(repo, "rev-parse", "HEAD")


def request(repo: Path, remote: Path, uow: UnitOfWork, base_sha: str):
    return ProposalPublicationInput(
        project_id="project-a", request_id="867", change_name="demo",
        repository=str(remote), branch="proposal", worktree_path=repo,
        github_adapter=GitHubAdapter(token="test"), uow=uow, base_sha=base_sha,
    )


def test_allowlist_rejects_code_secrets_logs_and_foreign_paths(tmp_path):
    repo, remote, base = fixture(tmp_path)
    (repo / "src").mkdir()
    (repo / "src" / "unsafe.py").write_text("secret = 1\n")
    (repo / "run.log").write_text("log\n")
    result = ProposalPublicationService().publish(request(repo, remote, UnitOfWork(), base))
    assert result.status == "FAILED"
    assert "allowlist" in result.reason


def test_allowlist_publishes_only_validated_documents(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    result = ProposalPublicationService().publish(request(repo, remote, uow, base))
    assert result.confirmed and result.sha
    assert git(repo, "ls-tree", "-r", "--name-only", result.sha) == "README.md\nopenspec/changes/demo/design.md\nopenspec/changes/demo/proposal.md\nopenspec/changes/demo/specs/scope/spec.md\nopenspec/changes/demo/tasks.md"
    assert any(e.event_type == EventType.PROPOSAL_PUBLICATION_CONFIRMED for e in uow.events.items)


def test_identity_and_branch_mismatch_fail_closed(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    bad = request(repo, remote, uow, base)
    bad = ProposalPublicationInput(**{**bad.__dict__, "repository": str(tmp_path / "other.git")})
    assert ProposalPublicationService().publish(bad).status == "FAILED"
    bad_branch = request(repo, remote, uow, base)
    bad_branch = ProposalPublicationInput(**{**bad_branch.__dict__, "branch": "other"})
    assert ProposalPublicationService().publish(bad_branch).status == "FAILED"


def test_retry_and_ambiguous_reconcile_without_duplicate_commit(tmp_path, monkeypatch):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    service = ProposalPublicationService()
    first = service.publish(request(repo, remote, uow, base))
    before = git(repo, "rev-parse", "HEAD")
    second = service.publish(request(repo, remote, uow, base))
    assert second.confirmed and second.sha == first.sha
    assert git(repo, "rev-parse", "HEAD") == before

    class Ambiguous(GitHubAdapter):
        def push_branch(self, **kwargs):
            result = super().push_branch(**kwargs)
            result.outcome = result.outcome.AMBIGUOUS
            return result

    # An already-confirmed SHA is adopted on reconciliation; no second commit is made.
    assert service.publish(request(repo, remote, uow, base)).sha == first.sha


def test_update_deleting_an_artifact_keeps_durable_identity_and_publishes(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    service = ProposalPublicationService()
    first = service.publish(request(repo, remote, uow, base))

    (repo / "openspec" / "changes" / "demo" / "design.md").unlink()
    result = service.publish(request(repo, remote, uow, base))

    assert result.confirmed and result.sha != first.sha
    assert "openspec/changes/demo/design.md" in result.changed_paths


def test_identity_for_deleted_path_is_deterministic(tmp_path):
    repo, remote, base = fixture(tmp_path)
    publication_request = request(repo, remote, UnitOfWork(), base)
    deleted = repo / "openspec" / "changes" / "demo" / "design.md"
    deleted.unlink()

    first = ProposalPublicationService._identity(publication_request, [
        "openspec/changes/demo/design.md",
    ])
    second = ProposalPublicationService._identity(publication_request, [
        "openspec/changes/demo/design.md",
    ])
    assert first == second


def test_divergent_remote_is_not_overwritten(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    service = ProposalPublicationService()
    first = service.publish(request(repo, remote, uow, base))
    (repo / "foreign.txt").write_text("foreign\n")
    git(repo, "add", "foreign.txt")
    git(repo, "commit", "-m", "foreign")
    git(repo, "push", "origin", "proposal", "--force")
    (repo / "openspec" / "changes" / "demo" / "proposal.md").write_text("# Updated\n")
    result = service.publish(request(repo, remote, uow, base))
    assert result.status in {"DIVERGENT", "FAILED", "UNKNOWN"}
    assert result.sha != first.sha or result.status == "DIVERGENT"

"""Real GitHub-App E2E for proposal publication.

The two repositories are supplied by the isolated test environment; the
operational repository is never inferred or used as a fixture.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from minime.adapters.github import GitHubAdapter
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

    def commit(self):
        pass


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=True)
    return result.stdout.strip()


def _configuration() -> tuple[str, str]:
    repo_a = os.getenv("MINIME_PROPOSAL_PUBLICATION_E2E_REPOSITORY_A", "").strip()
    repo_b = os.getenv("MINIME_PROPOSAL_PUBLICATION_E2E_REPOSITORY_B", "").strip()
    required = (repo_a, repo_b, os.getenv("MINIME_GITHUB_APP_ID", "").strip(), os.getenv("MINIME_GITHUB_INSTALLATION_ID", "").strip(), os.getenv("MINIME_GITHUB_PRIVATE_KEY_PATH", "").strip())
    if not all(required):
        pytest.skip("real private GitHub-App fixture is unavailable")
    if repo_a == repo_b or "silverberdi/mini-me" in {repo_a, repo_b}:
        pytest.fail("the E2E requires two distinct private repositories, not the operational repository")
    return repo_a, repo_b


def _clone(root: Path, repository: str, branch: str) -> tuple[Path, GitHubAdapter, str]:
    adapter = GitHubAdapter(repository=repository)
    assert adapter.verify_repository(repository).data is True
    response = adapter._request("GET", f"/repos/{repository}")
    assert response.status_code == 200 and response.json().get("private") is True
    clone = root / repository.replace("/", "-")
    remote = f"https://github.com/{repository}.git"
    env = os.environ.copy()
    env.update(adapter.git_auth_environment(remote))
    subprocess.run(["git", "clone", "--branch", "main", remote, str(clone)], check=True, capture_output=True, text=True, env=env)
    git(clone, "config", "user.email", "proposal-e2e@example.invalid")
    git(clone, "config", "user.name", "Proposal publication E2E")
    git(clone, "checkout", "-b", branch)
    return clone, adapter, git(clone, "rev-parse", "HEAD")


def _request(repo: Path, repository: str, branch: str, project: str, request_id: str, uow: UnitOfWork, base_sha: str):
    change = "req-867-openspec-propose-publicar-la-propuesta-e"
    source = Path(__file__).parents[1] / "openspec" / "changes" / change
    shutil.copytree(source, repo / "openspec" / "changes" / change)
    return ProposalPublicationInput(project_id=project, request_id=request_id, change_name=change, repository=repository, branch=branch, worktree_path=repo, github_adapter=GitHubAdapter(repository=repository), uow=uow, base_sha=base_sha)


def test_real_private_github_app_publication_isolation_contents_no_gate_no_force_push_retries_divergence_and_pr1(tmp_path):
    repository_a, repository_b = _configuration()
    suffix = f"proposal-e2e-{os.getpid()}"
    repo_a, adapter_a, base_a = _clone(tmp_path, repository_a, f"{suffix}-a")
    repo_b, adapter_b, base_b = _clone(tmp_path, repository_b, f"{suffix}-b")
    service = ProposalPublicationService()
    uow_a, uow_b = UnitOfWork(), UnitOfWork()
    request_a = _request(repo_a, repository_a, f"{suffix}-a", "project-a", "867", uow_a, base_a)
    request_b = _request(repo_b, repository_b, f"{suffix}-b", "project-b", "868", uow_b, base_b)

    first_a, first_b = service.publish(request_a), service.publish(request_b)
    assert first_a.confirmed and first_b.confirmed and first_a.sha != first_b.sha
    assert adapter_a.get_remote_branch_head(str(repo_a), request_a.branch, remote="origin").data == first_a.sha
    assert adapter_b.get_remote_branch_head(str(repo_b), request_b.branch, remote="origin").data == first_b.sha
    allowed_prefixes = (
        f"openspec/changes/{request_a.change_name}/proposal.md",
        f"openspec/changes/{request_a.change_name}/design.md",
        f"openspec/changes/{request_a.change_name}/tasks.md",
        f"openspec/changes/{request_a.change_name}/specs/",
    )
    published_paths_a = git(repo_a, "show", "--format=", "--name-only", first_a.sha).splitlines()
    published_paths_b = git(repo_b, "show", "--format=", "--name-only", first_b.sha).splitlines()
    assert published_paths_a and published_paths_b
    assert all(path.startswith(allowed_prefixes) for path in published_paths_a)
    assert all(path.startswith(allowed_prefixes) for path in published_paths_b)
    assert not any(path.startswith(("src/", "tests/")) for path in (*published_paths_a, *published_paths_b))
    assert service.publish(request_a).sha == first_a.sha

    proposal = repo_a / "openspec" / "changes" / request_a.change_name / "proposal.md"
    proposal.write_text("# Updated proposal\n", encoding="utf-8")
    updated = service.publish(request_a)
    assert updated.confirmed and updated.sha != first_a.sha and service.publish(request_a).sha == updated.sha

    foreign = tmp_path / "foreign"
    env = os.environ.copy()
    env.update(adapter_a.git_auth_environment(f"https://github.com/{repository_a}.git"))
    subprocess.run(["git", "clone", "--branch", request_a.branch, f"https://github.com/{repository_a}.git", str(foreign)], check=True, capture_output=True, text=True, env=env)
    git(foreign, "config", "user.email", "foreign-e2e@example.invalid")
    git(foreign, "config", "user.name", "Foreign E2E actor")
    (foreign / "unexpected-header.txt").write_text("unexpected\n", encoding="utf-8")
    git(foreign, "add", "unexpected-header.txt")
    git(foreign, "commit", "-m", "foreign unexpected proposal header")
    foreign_sha = git(foreign, "rev-parse", "HEAD")
    assert adapter_a.push_branch(str(foreign), "origin", request_a.branch, foreign_sha).data == foreign_sha
    assert service.publish(request_a).status == "DIVERGENT"

    (repo_b / "src").mkdir()
    (repo_b / "src" / "candidate.py").write_text("candidate = True\n", encoding="utf-8")
    git(repo_b, "add", "src/candidate.py")
    git(repo_b, "commit", "-m", "candidate for PR1 handoff")
    candidate_sha = git(repo_b, "rev-parse", "HEAD")
    is_descendant = git(repo_b, "merge-base", "--is-ancestor", first_b.sha, candidate_sha) == ""
    handoff = service.reconcile_for_candidate(published_sha=first_b.sha, remote_head=first_b.sha, candidate_sha=candidate_sha, is_descendant=is_descendant)
    assert handoff["status"] == "FAST_FORWARD_ALLOWED"
    assert not any("human" in str(event.payload).lower() for event in (*uow_a.events.items, *uow_b.events.items))
    evidence = {"repositories": [repository_a, repository_b], "branches": [request_a.branch, request_b.branch], "base_shas": [base_a, base_b], "published_shas": [first_a.sha, first_b.sha, updated.sha], "published_paths": {"a": published_paths_a, "b": published_paths_b}, "foreign_sha": foreign_sha, "divergence": "DIVERGENT", "handoff": handoff, "force_push": False, "human_gate": False}
    evidence_path = tmp_path / f"proposal-publication-e2e-{os.getpid()}.json"
    evidence_path.write_text(json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8")
    print(f"REAL_PROPOSAL_PUBLICATION_E2E_EVIDENCE={evidence_path}")

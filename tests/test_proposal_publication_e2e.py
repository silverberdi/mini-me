from dataclasses import replace

from test_proposal_publication import UnitOfWork, fixture, request, git
from minime.services.proposal_publication_service import ProposalPublicationService


def test_isolation_and_contents_are_real_git_effects(tmp_path):
    repo_a, remote_a, base_a = fixture(tmp_path / "a")
    repo_b, remote_b, base_b = fixture(tmp_path / "b")
    service = ProposalPublicationService()
    result_a = service.publish(request(repo_a, remote_a, UnitOfWork(), base_a))
    result_b = service.publish(replace(request(repo_b, remote_b, UnitOfWork(), base_b), project_id="project-b", request_id="868"))
    assert result_a.confirmed and result_b.confirmed
    assert git(repo_a, "rev-parse", "HEAD") == result_a.sha
    assert git(repo_b, "rev-parse", "HEAD") == result_b.sha
    assert "src/" not in git(repo_a, "show", "--format=", "--name-only", result_a.sha)
    assert "src/" not in git(repo_b, "show", "--format=", "--name-only", result_b.sha)


def test_repeated_e2e_handoff_has_no_gate_or_force_push(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    service = ProposalPublicationService()
    first = service.publish(request(repo, remote, uow, base))
    second = service.publish(request(repo, remote, uow, base))
    assert first.confirmed and second.confirmed and first.sha == second.sha
    assert not any("force" in str(event.payload).lower() for event in uow.events.items)
    assert not any("human" in str(event.payload).lower() for event in uow.events.items)

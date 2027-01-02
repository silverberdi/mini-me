from test_proposal_publication import UnitOfWork, fixture, request, git
from minime.services.proposal_publication_service import ProposalPublicationService


def test_event_ledger_preserves_sha_across_service_restart(tmp_path):
    repo, remote, base = fixture(tmp_path)
    uow = UnitOfWork()
    first = ProposalPublicationService().publish(request(repo, remote, uow, base))
    restarted = ProposalPublicationService().publish(request(repo, remote, uow, base))
    assert first.sha == restarted.sha
    assert git(repo, "rev-parse", "HEAD") == first.sha
    assert uow.commits >= 1


def test_unobservable_result_is_not_marked_confirmed(tmp_path):
    repo, remote, base = fixture(tmp_path)
    class Unobservable:
        def get_remote_branch_head(self, *args, **kwargs):
            from types import SimpleNamespace
            return SimpleNamespace(outcome="UNKNOWN", reason_code="UNOBSERVABLE", data=None)
        def push_branch(self, **kwargs):
            from types import SimpleNamespace
            return SimpleNamespace(outcome="UNKNOWN", reason_code="UNOBSERVABLE", data=None, error_message="network")
    result = ProposalPublicationService().publish(request(repo, remote, UnitOfWork(), base).__class__(**{**request(repo, remote, UnitOfWork(), base).__dict__, "github_adapter": Unobservable() }))
    assert result.status in {"UNKNOWN", "FAILED"}
    assert not result.confirmed

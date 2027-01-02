from minime.services.proposal_publication_service import ProposalPublicationService


def sha(ch):
    return ch * 40


def test_own_proposal_head_allows_fast_forward():
    result = ProposalPublicationService().reconcile_for_candidate(
        published_sha=sha("a"), remote_head=sha("a"), candidate_sha=sha("b"), is_descendant=True
    )
    assert result["status"] == "FAST_FORWARD_ALLOWED"


def test_foreign_or_non_descendant_head_fails_closed():
    service = ProposalPublicationService()
    assert service.reconcile_for_candidate(published_sha=sha("a"), remote_head=sha("c"), candidate_sha=sha("b"), is_descendant=True)["status"] == "BLOCKED"
    assert service.reconcile_for_candidate(published_sha=sha("a"), remote_head=sha("a"), candidate_sha=sha("b"), is_descendant=False)["status"] == "BLOCKED"

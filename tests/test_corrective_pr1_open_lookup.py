"""Focused tests for #707: corrective PR1 creation must not reuse prior merged PR1."""

from __future__ import annotations

from unittest.mock import MagicMock

from minime.adapters.github import GitHubAdapter
from minime.domain.enums import ExternalOutcome, ExternalReasonCode


def _resp(status_code: int, payload: object) -> MagicMock:
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = payload
    r.text = str(payload)
    return r


def test_create_pull_request_open_only_skips_prior_merged_pr_and_creates_new() -> None:
    adapter = GitHubAdapter(token="fake-token")
    calls: list[tuple[str, str, dict | None]] = []

    def fake_request(method: str, path: str, **kwargs: object) -> MagicMock:
        calls.append((method, path, kwargs.get("params")))  # type: ignore[arg-type]
        if method == "GET" and path.endswith("/pulls"):
            # state="open" -> no open PR on this branch (previous PR #213 was merged)
            assert kwargs["params"]["state"] == "open"  # type: ignore[index]
            return _resp(200, [])
        if method == "POST" and path.endswith("/pulls"):
            return _resp(
                201,
                {
                    "number": 215,
                    "html_url": "https://github.com/Pilopia/multiplo/pull/215",
                    "state": "open",
                    "head": {"ref": "request-152", "sha": "0a9538b4653c033453f5f050ee6cc107fcc56012"},
                    "base": {"ref": "main"},
                },
            )
        raise AssertionError(f"Unexpected request: {method} {path}")

    adapter._request = fake_request  # type: ignore[method-assign]
    res = adapter.create_pull_request(
        repository="Pilopia/multiplo",
        branch="request-152",
        base="main",
        title="fix(request-152): corrective",
        body="Addresses #152",
        head_sha="0a9538b4653c033453f5f050ee6cc107fcc56012",
        draft=False,
        include_closed=False,
    )
    assert res.outcome == ExternalOutcome.SUCCESS
    assert res.reason_code == ExternalReasonCode.EXECUTION_SUCCESS
    assert res.data["number"] == 215
    assert [c[0] for c in calls] == ["GET", "POST"]


def test_create_pull_request_open_only_reuses_existing_open_pr() -> None:
    adapter = GitHubAdapter(token="fake-token")
    calls: list[str] = []

    def fake_request(method: str, path: str, **kwargs: object) -> MagicMock:
        calls.append(method)
        assert method == "GET"
        return _resp(
            200,
            [
                {
                    "number": 215,
                    "html_url": "https://github.com/Pilopia/multiplo/pull/215",
                    "state": "open",
                    "merged_at": None,
                    "head": {"ref": "request-152", "sha": "0a9538b4653c033453f5f050ee6cc107fcc56012"},
                    "base": {"ref": "main"},
                }
            ],
        )

    adapter._request = fake_request  # type: ignore[method-assign]
    res = adapter.create_pull_request(
        repository="Pilopia/multiplo",
        branch="request-152",
        base="main",
        title="fix(request-152): corrective",
        body="Addresses #152",
        head_sha="0a9538b4653c033453f5f050ee6cc107fcc56012",
        draft=False,
        include_closed=False,
    )
    assert res.outcome == ExternalOutcome.SUCCESS
    assert res.reason_code == ExternalReasonCode.REUSED_EXISTING
    assert res.data["number"] == 215
    assert calls == ["GET"]

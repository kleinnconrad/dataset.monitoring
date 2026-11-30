"""Tests of the GitHub API client with a mocked transport."""

import httpx
import pytest

from github_api import GitHubApiError, GitHubClient, parse_runs

RUN = {
    "id": 7,
    "display_title": "Pipeline (normal)",
    "event": "schedule",
    "status": "completed",
    "conclusion": "success",
    "created_at": "2026-11-27T09:37:33Z",
    "run_started_at": "2026-11-27T09:37:33Z",
    "updated_at": "2026-11-27T09:53:20Z",
    "html_url": "https://github.com/owner/repo/actions/runs/7",
}


def test_parse_runs_sorts_newest_first() -> None:
    older = {**RUN, "id": 6, "run_started_at": "2026-11-24T10:50:37Z"}
    runs = parse_runs({"workflow_runs": [older, RUN]})
    assert [r.run_id for r in runs] == [7, 6]
    assert runs[0].updated_at.isoformat() == "2026-11-27T09:53:20+00:00"


def test_parse_runs_rejects_unexpected_payload() -> None:
    with pytest.raises(GitHubApiError):
        parse_runs({"workflow_runs": [{"id": 1}]})


def test_rejected_token_falls_back_to_anonymous_request() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("Authorization"))
        if request.headers.get("Authorization"):
            return httpx.Response(403, json={"message": "Resource not accessible by integration"})
        assert request.url.params["branch"] == "main"
        assert request.headers["User-Agent"] == "dataset-monitoring"
        return httpx.Response(200, json={"workflow_runs": [RUN]})

    client = GitHubClient("token", transport=httpx.MockTransport(handler))
    runs = client.workflow_runs("owner/repo", "pipeline.yml", "main")
    client.close()
    assert [r.run_id for r in runs] == [7]
    assert seen == ["Bearer token", None]


def test_http_error_is_reported() -> None:
    client = GitHubClient(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(GitHubApiError, match="HTTP 404"):
        client.workflow_runs("owner/repo", "missing.yml", "main")
    client.close()

"""Read access to the workflow runs of the dataset repositories via the GitHub REST API."""

import logging
from dataclasses import dataclass
from datetime import datetime

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
# A generic client name; no personal data is sent to the API
USER_AGENT = "dataset-monitoring"
TIMEOUT_SECONDS = 30.0
RUNS_PER_REQUEST = 30


class GitHubApiError(RuntimeError):
    """Raised when the GitHub API cannot be reached or returns an error."""


@dataclass(frozen=True)
class WorkflowRun:
    """One run of a workflow.

    Attributes:
        run_id (int): Id of the run.
        title (str): Title of the run as shown on GitHub.
        event (str): Trigger, e.g. "schedule" or "workflow_dispatch".
        status (str): "completed", "in_progress", "queued" and others.
        conclusion (str | None): "success", "failure", "cancelled" and others; None
            while the run is not completed.
        started_at (datetime): Start of the run.
        updated_at (datetime): Last update; the end of a completed run.
        url (str): Page of the run on GitHub.
    """

    run_id: int
    title: str
    event: str
    status: str
    conclusion: str | None
    started_at: datetime
    updated_at: datetime
    url: str


def _parse_time(value: str) -> datetime:
    """Parse a timestamp of the GitHub API.

    Args:
        value (str): ISO 8601 timestamp such as 2026-11-27T09:37:33Z.

    Returns:
        datetime: The timezone-aware timestamp.
    """
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_runs(payload: dict) -> list[WorkflowRun]:
    """Convert the response of the workflow runs endpoint.

    Args:
        payload (dict): JSON response with the key "workflow_runs".

    Returns:
        list[WorkflowRun]: The runs, newest first.

    Raises:
        GitHubApiError: If the response does not have the expected fields.
    """
    try:
        runs = [
            WorkflowRun(
                run_id=item["id"],
                title=item.get("display_title") or item.get("name") or "",
                event=item["event"],
                status=item["status"],
                conclusion=item.get("conclusion"),
                started_at=_parse_time(item.get("run_started_at") or item["created_at"]),
                updated_at=_parse_time(item["updated_at"]),
                url=item["html_url"],
            )
            for item in payload["workflow_runs"]
        ]
    except (KeyError, TypeError, ValueError) as e:
        raise GitHubApiError(f"Unexpected response of the workflow runs endpoint: {e}") from e
    return sorted(runs, key=lambda r: r.started_at, reverse=True)


class GitHubClient:
    """Client for the public read endpoints of the GitHub API.

    Args:
        token (str | None): Token that raises the rate limit; the endpoints used here also
            work without one for public repositories.
        base_url (str): Base URL of the API.
        transport (httpx.BaseTransport | None): HTTP transport; tests pass a mock.
    """

    def __init__(
        self,
        token: str | None = None,
        base_url: str = API_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        }
        self._anonymous = httpx.Client(
            base_url=base_url, headers=headers, timeout=TIMEOUT_SECONDS, transport=transport
        )
        self._authenticated = None
        if token:
            self._authenticated = httpx.Client(
                base_url=base_url,
                headers={**headers, "Authorization": f"Bearer {token}"},
                timeout=TIMEOUT_SECONDS,
                transport=transport,
            )

    def close(self) -> None:
        """Close the HTTP connections."""
        self._anonymous.close()
        if self._authenticated is not None:
            self._authenticated.close()

    def _get(self, path: str, params: dict) -> dict:
        """Send a GET request and return the JSON body.

        A token that is not accepted for another repository (HTTP 401 or 403) is dropped
        and the request is repeated without it.

        Args:
            path (str): API path.
            params (dict): Query parameters.

        Returns:
            dict: The JSON body.

        Raises:
            GitHubApiError: If the request fails.
        """
        clients = [c for c in (self._authenticated, self._anonymous) if c is not None]
        for client in clients:
            try:
                response = client.get(path, params=params)
            except httpx.HTTPError as e:
                raise GitHubApiError(f"GET {path} failed: {e}") from e
            if response.status_code in (401, 403) and client is not self._anonymous:
                logger.warning("Token rejected for %s (HTTP %s); retrying without it",
                               path, response.status_code)
                continue
            if response.status_code != 200:
                raise GitHubApiError(f"GET {path} returned HTTP {response.status_code}")
            try:
                return response.json()
            except ValueError as e:
                raise GitHubApiError(f"GET {path} returned invalid JSON: {e}") from e
        raise GitHubApiError(f"GET {path} was not answered")

    def workflow_runs(self, repository: str, workflow: str, branch: str) -> list[WorkflowRun]:
        """Return the latest runs of a workflow on a branch.

        Args:
            repository (str): Repository as owner/name.
            workflow (str): File name of the workflow.
            branch (str): Branch of the runs.

        Returns:
            list[WorkflowRun]: Up to 30 runs, newest first.

        Raises:
            GitHubApiError: If the runs cannot be read.
        """
        payload = self._get(
            f"/repos/{repository}/actions/workflows/{workflow}/runs",
            {"branch": branch, "per_page": RUNS_PER_REQUEST},
        )
        return parse_runs(payload)

"""Shared fixtures: local git repositories that stand in for the dataset repositories."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest


def _git(cwd: Path, *args: str) -> None:
    """Run a git command in a test repository.

    Args:
        cwd (Path): Repository folder.
        *args (str): Arguments after `git`.
    """
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def make_repository(tmp_path: Path) -> Callable[[str, dict[str, object]], str]:
    """Return a factory for local repositories that can be cloned like GitHub ones.

    The factory takes a repository name (owner/name) and a mapping of paths to contents
    (JSON-serializable values, or strings written as they are), commits them on the
    branch main and returns the base URL to pass as `git_base_url`.

    Args:
        tmp_path (Path): Temporary folder of the test.

    Returns:
        Callable[[str, dict[str, object]], str]: The factory.
    """
    server = tmp_path / "server"

    def factory(repository: str, files: dict[str, object]) -> str:
        root = server / f"{repository}.git"
        root.mkdir(parents=True)
        _git(root, "init", "--quiet", "--initial-branch=main")
        _git(root, "config", "user.email", "test@example.com")
        _git(root, "config", "user.name", "Test")
        # Partial clones need the filter and the lazy fetch of single blobs
        _git(root, "config", "uploadpack.allowFilter", "true")
        _git(root, "config", "uploadpack.allowAnySHA1InWant", "true")
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            text = content if isinstance(content, str) else json.dumps(content)
            target.write_text(text, encoding="utf-8")
        _git(root, "add", "--all")
        _git(root, "commit", "--quiet", "-m", "data")
        return server.as_uri()

    return factory

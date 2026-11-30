"""Partial clones of the dataset repositories and the selection of their data files.

The build never downloads a complete repository. It clones the newest commit without file
contents (a blobless, shallow clone), lists the files of the data folder, selects the files
of the window and the state files, and checks out only those. Git fetches the contents of
the selected files in one batch during the checkout.
"""

import logging
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

GITHUB_URL = "https://github.com"
STATE_FILES = (
    "data/state/run_log.jsonl",
    "data/state/collectors.json",
    "data/state/sources.json",
)
GIT_TIMEOUT_SECONDS = 600


class RepositoryError(RuntimeError):
    """Raised when a git command on a dataset repository fails."""


@dataclass(frozen=True)
class DataFile:
    """A data file of a dataset repository.

    Attributes:
        path (str): Path relative to the repository root.
        table (str): Table the file belongs to.
        day (date): Date in the file name, the day of the pipeline run that wrote it.
    """

    path: str
    table: str
    day: date


@dataclass(frozen=True)
class TableSelection:
    """Files of one table selected for the build.

    Attributes:
        table (str): Table name.
        mode (str): "window" for the files of the window, "full" for all files.
        files (tuple[DataFile, ...]): Files to load, ordered by date.
        schema_only (bool): True if the window holds no file of the table; then `files`
            holds the newest file, which is read only for the columns.
        newest_day (date): Date of the newest file of the table in the repository.
        files_in_repository (int): Number of files of the table in the repository.
    """

    table: str
    mode: str
    files: tuple[DataFile, ...]
    schema_only: bool
    newest_day: date
    files_in_repository: int


@dataclass(frozen=True)
class Commit:
    """Commit of a dataset repository that the build read.

    Attributes:
        sha (str): Full commit hash.
        committed_at (datetime): Commit time.
    """

    sha: str
    committed_at: datetime


def parse_data_files(paths: Iterable[str], pattern: re.Pattern[str]) -> list[DataFile]:
    """Match repository paths against the file pattern of a dataset.

    Args:
        paths (Iterable[str]): Paths relative to the repository root.
        pattern (re.Pattern[str]): Pattern with the groups "table" and "date".

    Returns:
        list[DataFile]: The matching files; paths with an invalid date are skipped.
    """
    files = []
    for path in paths:
        match = pattern.match(path)
        if not match:
            continue
        try:
            day = date.fromisoformat(match.group("date"))
        except ValueError:
            logger.warning("Skipping %s: invalid date in file name", path)
            continue
        files.append(DataFile(path=path, table=match.group("table"), day=day))
    return files


def select_tables(
    files: Iterable[DataFile], window_start: date, full_tables: frozenset[str]
) -> list[TableSelection]:
    """Select the files to load per table.

    Window tables get the files dated on or after `window_start`. Full tables get all
    files. A window table without files in the window gets its newest file as a schema
    source, so that its columns are known and an empty table can be published.

    Args:
        files (Iterable[DataFile]): All data files of the repository.
        window_start (date): First day of the window.
        full_tables (frozenset[str]): Tables loaded with all files.

    Returns:
        list[TableSelection]: One selection per table, ordered by table name.
    """
    by_table: dict[str, list[DataFile]] = defaultdict(list)
    for f in files:
        by_table[f.table].append(f)

    selections = []
    for table in sorted(by_table):
        table_files = sorted(by_table[table], key=lambda f: (f.day, f.path))
        newest = table_files[-1]
        if table in full_tables:
            mode, chosen, schema_only = "full", table_files, False
        else:
            mode = "window"
            chosen = [f for f in table_files if f.day >= window_start]
            schema_only = not chosen
            if schema_only:
                chosen = [newest]
        selections.append(
            TableSelection(
                table=table,
                mode=mode,
                files=tuple(chosen),
                schema_only=schema_only,
                newest_day=newest.day,
                files_in_repository=len(table_files),
            )
        )
    return selections


def _git(args: list[str], cwd: Path | None = None, stdin: str | None = None) -> str:
    """Run a git command and return its standard output.

    Args:
        args (list[str]): Arguments after `git`.
        cwd (Path | None): Working directory.
        stdin (str | None): Text passed to the standard input.

    Returns:
        str: The standard output.

    Raises:
        RepositoryError: If git is missing, times out or exits with an error.
    """
    command = ["git", *args]
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as e:
        raise RepositoryError("git is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise RepositoryError(f"git {args[0]} timed out after {GIT_TIMEOUT_SECONDS} s") from e
    except subprocess.CalledProcessError as e:
        message = (e.stderr or e.stdout or "").strip().splitlines()
        detail = message[-1] if message else f"exit code {e.returncode}"
        raise RepositoryError(f"git {args[0]} failed: {detail}") from e
    return result.stdout


class RepositoryCheckout:
    """A partial clone of one dataset repository.

    Args:
        repository (str): Repository as owner/name.
        branch (str): Branch to clone.
        target (Path): Folder of the clone; it must not exist yet.
        base_url (str): Base URL of the git server; tests pass a local folder URL.
    """

    def __init__(
        self, repository: str, branch: str, target: Path, base_url: str = GITHUB_URL
    ) -> None:
        self.repository = repository
        self.branch = branch
        self.target = target
        self.url = f"{base_url.rstrip('/')}/{repository}.git"

    def clone(self) -> None:
        """Clone the newest commit of the branch without file contents.

        Raises:
            RepositoryError: If the clone fails.
        """
        logger.info("Cloning %s (%s) without file contents", self.repository, self.branch)
        self.target.parent.mkdir(parents=True, exist_ok=True)
        _git(
            [
                "clone",
                "--quiet",
                "--depth=1",
                "--filter=blob:none",
                "--no-checkout",
                "--single-branch",
                f"--branch={self.branch}",
                self.url,
                str(self.target),
            ]
        )

    def list_files(self, folder: str = "data") -> list[str]:
        """List the files of a folder in the cloned commit.

        Args:
            folder (str): Folder relative to the repository root.

        Returns:
            list[str]: Paths relative to the repository root.
        """
        output = _git(["ls-tree", "-r", "--name-only", "HEAD", "--", folder], cwd=self.target)
        return [line for line in output.splitlines() if line]

    def checkout(self, paths: Iterable[str]) -> None:
        """Check out only the given files; git fetches their contents in one batch.

        Args:
            paths (Iterable[str]): Paths relative to the repository root.

        Raises:
            RepositoryError: If the checkout fails.
        """
        # Patterns of a non-cone sparse checkout follow .gitignore rules; a leading slash
        # anchors each path at the root, and special characters are escaped
        patterns = "\n".join("/" + re.sub(r"([\\*?\[!#])", r"\\\1", p) for p in paths)
        _git(["sparse-checkout", "set", "--no-cone", "--stdin"], cwd=self.target, stdin=patterns)
        _git(["checkout", "--quiet", self.branch], cwd=self.target)

    def head(self) -> Commit:
        """Return the cloned commit.

        Returns:
            Commit: Hash and commit time.
        """
        sha, committed = _git(["log", "-1", "--format=%H %cI"], cwd=self.target).split()
        return Commit(sha=sha, committed_at=datetime.fromisoformat(committed))

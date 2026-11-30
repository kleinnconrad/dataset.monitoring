"""Weekly build of the monitoring site.

For each configured dataset repository the build

1. clones the newest commit without file contents and lists the data files,
2. checks out the files of the window (and all files of the full tables) and the state
   files,
3. converts each table into a Parquet file,
4. evaluates the health from the state files, the data dates and the pipeline runs.

The result is a static site in the output folder: the pages of web/, the Parquet files in
data/<dataset>/<table>.parquet and data/status.json.

Usage:
    uv run python src/main.py [--output build/site] [--datasets politics,technology]
"""

import argparse
import logging
import os
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from config import ROOT, Config, ConfigError, DatasetConfig, load_config
from github_api import GitHubApiError, GitHubClient
from health import Check, check_data_age, check_pipeline_runs, check_state, overall_status
from publish import prepare_site, write_status
from repository import (
    GITHUB_URL,
    STATE_FILES,
    RepositoryCheckout,
    RepositoryError,
    parse_data_files,
    select_tables,
)
from tables import TableInfo, write_table

logger = logging.getLogger("monitoring")


def build_dataset(
    dataset: DatasetConfig,
    window_start: date,
    now: datetime,
    work_dir: Path,
    site_root: Path,
    client: GitHubClient | None,
    git_base_url: str = GITHUB_URL,
) -> dict:
    """Collect the tables and evaluate the health of one dataset.

    Errors of the collection are reported as checks, so that the site is still built
    with the other datasets.

    Args:
        dataset (DatasetConfig): The dataset.
        window_start (date): First day of the window.
        now (datetime): Time of the build (UTC).
        work_dir (Path): Folder for the partial clones.
        site_root (Path): Site folder.
        client (GitHubClient | None): API client; None skips the check of the runs.
        git_base_url (str): Base URL of the git server.

    Returns:
        dict: Report of the dataset with its tables and checks.
    """
    logger.info("Dataset %s (%s)", dataset.id, dataset.repository)
    problems: list[Check] = []
    state_checks: list[Check] = []
    tables: list[TableInfo] = []
    commit = None
    newest_day = None

    target = work_dir / dataset.id
    if target.exists():
        shutil.rmtree(target)
    checkout = RepositoryCheckout(dataset.repository, dataset.branch, target, git_base_url)
    try:
        checkout.clone()
        paths = checkout.list_files()
        selections = select_tables(
            parse_data_files(paths, dataset.file_pattern), window_start, dataset.full_tables
        )
        existing = set(paths)
        state_files = [p for p in STATE_FILES if p in existing]
        files = [f.path for s in selections for f in s.files]
        logger.info("Checking out %d data files and %d state files", len(files), len(state_files))
        checkout.checkout(files + state_files)
        commit = checkout.head()
    except RepositoryError as e:
        logger.error("Collection of %s failed: %s", dataset.id, e)
        problems.append(Check("collection", "error", "Data could not be collected", str(e)))
        selections = []

    con = duckdb.connect()
    try:
        for selection in selections:
            try:
                tables.append(write_table(con, selection, target, site_root,
                                          f"data/{dataset.id}/{selection.table}.parquet"))
            except duckdb.Error as e:
                logger.error("Table %s.%s failed: %s", dataset.id, selection.table, e)
                problems.append(Check("table", "warning",
                                      f"Table '{selection.table}' could not be converted", str(e)))
    finally:
        con.close()

    if selections:
        newest_day = max(s.newest_day for s in selections)
        state_checks = check_state(dataset.state_format, target / "data" / "state")
        data_check = [check_data_age(newest_day, now.date(), dataset.max_age_days)]
    else:
        data_check = []

    workflow_url = f"{dataset.url}/actions/workflows/{dataset.workflow}"
    runs, run_error = None, "Skipped: no API client"
    if client is not None:
        try:
            runs = client.workflow_runs(dataset.repository, dataset.workflow, dataset.branch)
            run_error = None
        except GitHubApiError as e:
            logger.error("Runs of %s could not be read: %s", dataset.id, e)
            run_error = str(e)
    run_checks = check_pipeline_runs(runs, run_error, now, dataset.max_age_days, workflow_url)

    checks = problems + run_checks + data_check + state_checks
    status = overall_status(checks)
    logger.info("Dataset %s: %s, %d tables", dataset.id, status, len(tables))
    completed = [r for r in runs or [] if r.status == "completed"]
    return {
        "id": dataset.id,
        "title": dataset.title,
        "repository": dataset.repository,
        "url": dataset.url,
        "workflow_url": workflow_url,
        "schedule": dataset.schedule,
        "max_age_days": dataset.max_age_days,
        "commit": commit,
        "status": status,
        "checks": checks,
        "last_run": completed[0] if completed else None,
        "last_success": next((r for r in completed if r.conclusion == "success"), None),
        "newest_data_day": newest_day,
        "tables": tables,
    }


def build_site(
    config: Config,
    output: Path,
    work_dir: Path,
    now: datetime,
    client: GitHubClient | None,
    dataset_ids: set[str] | None = None,
    git_base_url: str = GITHUB_URL,
) -> dict:
    """Build the complete site.

    Args:
        config (Config): Configuration.
        output (Path): Site folder; it is replaced.
        work_dir (Path): Folder for the partial clones.
        now (datetime): Time of the build (UTC).
        client (GitHubClient | None): API client; None skips the check of the runs.
        dataset_ids (set[str] | None): Datasets to build; None builds all.
        git_base_url (str): Base URL of the git server.

    Returns:
        dict: The status written to data/status.json.
    """
    window_start = now.date() - timedelta(days=config.window_days - 1)
    prepare_site(output)
    datasets = [d for d in config.datasets if dataset_ids is None or d.id in dataset_ids]
    reports = [
        build_dataset(d, window_start, now, work_dir, output, client, git_base_url)
        for d in datasets
    ]
    status = {
        "generated_at": now,
        "window_days": config.window_days,
        "window_start": window_start,
        "run_url": _run_url(),
        "datasets": reports,
    }
    write_status(output, status)
    return status


def _run_url() -> str | None:
    """Return the page of the current GitHub Actions run, if the build runs there.

    Returns:
        str | None: URL of the run; None outside GitHub Actions.
    """
    server = os.environ.get("GITHUB_SERVER_URL")
    repository = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repository and run_id:
        return f"{server}/{repository}/actions/runs/{run_id}"
    return None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv (list[str] | None): Arguments; None reads sys.argv.

    Returns:
        argparse.Namespace: The parsed arguments.
    """
    parser = argparse.ArgumentParser(description="Build the dataset monitoring site.")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "datasets.toml",
                        help="Configuration file")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "site",
                        help="Site folder; it is replaced")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build" / "work",
                        help="Folder for the partial clones of the dataset repositories")
    parser.add_argument("--datasets", default="",
                        help="Comma-separated dataset ids; empty builds all")
    parser.add_argument("--skip-runs", action="store_true",
                        help="Do not read the pipeline runs from the GitHub API")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the build.

    Args:
        argv (list[str] | None): Command line arguments; None reads sys.argv.

    Returns:
        int: Exit code; 0 also if datasets are unhealthy, since the site reports them.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as e:
        logger.error("%s", e)
        return 2

    dataset_ids = {d.strip() for d in args.datasets.split(",") if d.strip()} or None
    if dataset_ids:
        unknown = dataset_ids - {d.id for d in config.datasets}
        if unknown:
            logger.error("Unknown dataset ids: %s", ", ".join(sorted(unknown)))
            return 2

    client = None if args.skip_runs else GitHubClient(os.environ.get("GITHUB_TOKEN"))
    try:
        status = build_site(config, args.output, args.work_dir, datetime.now(timezone.utc),
                            client, dataset_ids)
    finally:
        if client is not None:
            client.close()

    for report in status["datasets"]:
        logger.info("%-20s %s", report["id"], report["status"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Health evaluation of a dataset repository.

A dataset is evaluated with a list of checks. Each check has a level:

- ok: the check passed.
- info: a note that does not change the status, e.g. the source counts.
- warning: the data still arrives, but a part of the pipeline needs attention.
- error: the pipeline fails or the data is out of date.

The status of a dataset is the highest level of its checks ("info" counts as "ok").
"""

import json
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from github_api import WorkflowRun

logger = logging.getLogger(__name__)

LEVEL_ORDER = {"ok": 0, "info": 0, "warning": 1, "error": 2}
FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
FAILING_COLLECTOR_STATUSES = frozenset({"failed", "skipped", "blocked"})
# A collector that appears in none of the newest run log entries is no longer scheduled; its
# entry in collectors.json is kept by the pipeline but does not describe the current state.
# Three entries cover pipelines whose runs alternate between collector sets.
RECENT_RUNS = 3


@dataclass(frozen=True)
class Check:
    """Result of one health check.

    Attributes:
        key (str): Group of the check, e.g. "pipeline" or "collector".
        level (str): "ok", "info", "warning" or "error".
        title (str): Short result.
        detail (str): Additional explanation; empty if none.
        url (str | None): Link to the evidence, e.g. a workflow run.
    """

    key: str
    level: str
    title: str
    detail: str = ""
    url: str | None = None


def overall_status(checks: list[Check]) -> str:
    """Return the status of a dataset from its checks.

    Args:
        checks (list[Check]): All checks of the dataset.

    Returns:
        str: "ok", "warning" or "error"; "error" if there are no checks.
    """
    if not checks:
        return "error"
    worst = max(LEVEL_ORDER[c.level] for c in checks)
    return {0: "ok", 1: "warning", 2: "error"}[worst]


def _format_time(value: datetime) -> str:
    """Format a timestamp in UTC for check texts.

    Args:
        value (datetime): Timezone-aware timestamp.

    Returns:
        str: E.g. "2026-11-27 09:53 UTC".
    """
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _format_state_time(value: object) -> str:
    """Format a timestamp from a state file in UTC; other values are returned as text.

    Args:
        value (object): ISO 8601 timestamp, e.g. 2026-11-27T09:36:48+00:00 or ...Z.

    Returns:
        str: E.g. "2026-11-27 09:36 UTC", or the value itself if it is not a timestamp
            with a time zone.
    """
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        return text
    return _format_time(parsed)


def _days(delta: timedelta) -> float:
    """Convert a time span into days.

    Args:
        delta (timedelta): The time span.

    Returns:
        float: Days with fraction.
    """
    return delta.total_seconds() / 86400


def check_pipeline_runs(
    runs: list[WorkflowRun] | None,
    error: str | None,
    now: datetime,
    max_age_days: float,
    workflow_url: str,
) -> list[Check]:
    """Check the latest run and the last successful run of the pipeline workflow.

    Args:
        runs (list[WorkflowRun] | None): Runs of the workflow, newest first; None if they
            could not be read.
        error (str | None): Error message if the runs could not be read.
        now (datetime): Time of the evaluation.
        max_age_days (float): Maximum age of the last successful run.
        workflow_url (str): Page of the workflow on GitHub.

    Returns:
        list[Check]: Checks with the keys "pipeline" and "freshness".
    """
    if runs is None:
        return [Check("pipeline", "warning", "Pipeline runs could not be read", error or "",
                      workflow_url)]

    checks = []
    completed = [r for r in runs if r.status == "completed"]
    running = [r for r in runs if r.status != "completed"]
    if running:
        checks.append(Check("pipeline", "info", "A pipeline run is in progress",
                            f"Started {_format_time(running[0].started_at)}", running[0].url))

    if not completed:
        checks.append(Check("pipeline", "error", "No completed pipeline run found",
                            "", workflow_url))
        return checks

    latest = completed[0]
    detail = f"{latest.title}, {latest.event}, finished {_format_time(latest.updated_at)}"
    if latest.conclusion == "success":
        checks.append(Check("pipeline", "ok", "Last pipeline run succeeded", detail, latest.url))
    elif latest.conclusion in FAILED_CONCLUSIONS:
        checks.append(Check("pipeline", "error", "Last pipeline run failed", detail, latest.url))
    else:
        checks.append(Check("pipeline", "warning",
                            f"Last pipeline run ended with '{latest.conclusion}'", detail,
                            latest.url))

    success = next((r for r in completed if r.conclusion == "success"), None)
    if success is None:
        checks.append(Check("freshness", "error",
                            f"No successful run among the last {len(completed)} runs",
                            "", workflow_url))
        return checks
    age = _days(now - success.updated_at)
    detail = f"Finished {_format_time(success.updated_at)}; limit {max_age_days:g} days"
    if age > max_age_days:
        checks.append(Check("freshness", "error",
                            f"Last successful run is {age:.1f} days old", detail, success.url))
    else:
        checks.append(Check("freshness", "ok",
                            f"Last successful run {age:.1f} days ago", detail, success.url))
    return checks


def check_data_age(newest_day: date | None, today: date, max_age_days: float) -> Check:
    """Check the date of the newest data file of the dataset.

    Args:
        newest_day (date | None): Date of the newest data file; None if there is none.
        today (date): Day of the evaluation.
        max_age_days (float): Maximum age in days.

    Returns:
        Check: Check with the key "data".
    """
    if newest_day is None:
        return Check("data", "error", "No data files found")
    age = (today - newest_day).days
    if age > max_age_days:
        return Check("data", "error", f"No new data for {age} days",
                     f"Newest data file from {newest_day.isoformat()}; limit {max_age_days:g} days")
    return Check("data", "ok", f"Newest data file from {newest_day.isoformat()}")


def read_run_log(path: Path) -> list[dict]:
    """Read a run log with one JSON object per line.

    Args:
        path (Path): Path of run_log.jsonl.

    Returns:
        list[dict]: The entries in file order; an empty list if the file does not exist.
            Lines that are not valid JSON objects are skipped.
    """
    if not path.exists():
        return []
    entries = []
    with path.open(encoding="utf-8") as f:
        for number, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as e:
                logger.warning("Skipping line %d of %s: %s", number, path, e)
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    return entries


def read_state(path: Path) -> dict | None:
    """Read a JSON state file.

    Args:
        path (Path): Path of the file.

    Returns:
        dict | None: The content; None if the file does not exist or is not a JSON object.
    """
    if not path.exists():
        return None
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Cannot read %s: %s", path, e)
        return None
    return content if isinstance(content, dict) else None


def _status_summary(statuses: Counter) -> str:
    """Format status counts such as "5 ok, 2 not due".

    Args:
        statuses (Counter): Count per status.

    Returns:
        str: The counts, largest first.
    """
    return ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in statuses.most_common())


def check_collectors(run_log: list[dict], collectors: dict | None) -> list[Check]:
    """Check the collectors of a pipeline with the state format "collectors".

    The status of each collector is taken from the newest entry of the run log; failing
    collectors are explained with their entry in collectors.json. Collectors that appear
    in none of the newest RECENT_RUNS entries of the run log are no longer scheduled; their
    failures in collectors.json are noted, not counted.

    Args:
        run_log (list[dict]): Entries of data/state/run_log.jsonl.
        collectors (dict | None): Content of data/state/collectors.json.

    Returns:
        list[Check]: A summary with the key "collectors" and one check with the key
            "collector" per failing or no longer scheduled collector.
    """
    states = (collectors or {}).get("collectors", {})
    runs = [e for e in run_log if isinstance(e.get("collectors"), dict)]
    latest = runs[-1] if runs else None
    if latest is None and not states:
        return [Check("collectors", "warning", "No collector state found",
                      "data/state/run_log.jsonl and collectors.json are missing or empty")]

    outcomes = latest["collectors"] if latest else {}
    statuses = Counter(str(o.get("status")) for o in outcomes.values() if isinstance(o, dict))
    failing = {
        name for name, o in outcomes.items()
        if isinstance(o, dict) and o.get("status") in FAILING_COLLECTOR_STATUSES
    }
    if runs:
        scheduled = {name for entry in runs[-RECENT_RUNS:] for name in entry["collectors"]}
        unscheduled = sorted(name for name in states if name not in scheduled)
    else:
        scheduled, unscheduled = set(states), []
    failing |= {
        name for name, s in states.items()
        if name in scheduled and isinstance(s, dict) and (s.get("consecutive_failures") or 0) > 0
    }

    total = len(set(outcomes) | (set(states) & scheduled))
    run_detail = ""
    if latest:
        started = _format_state_time(latest.get("started", "unknown"))
        run_detail = f"Run started {started}: {_status_summary(statuses)}"
    checks = [Check(
        "collectors",
        "warning" if failing else "ok",
        f"{total - len(failing)} of {total} collectors without errors",
        run_detail,
    )]

    for name in sorted(failing):
        state = states.get(name, {})
        outcome = outcomes.get(name, {})
        parts = []
        if outcome.get("status"):
            parts.append(f"status in the last run: {outcome['status']}")
        failures = state.get("consecutive_failures")
        if failures:
            parts.append(f"{failures} consecutive failure{'' if failures == 1 else 's'}")
        if state.get("last_success"):
            parts.append(f"last success {_format_state_time(state['last_success'])}")
        message = state.get("last_error") or outcome.get("error")
        detail = "; ".join(parts) + (f". {message}" if message else "")
        checks.append(Check("collector", "warning", f"Collector '{name}' is failing", detail))

    partial = sorted(n for n, o in outcomes.items()
                     if isinstance(o, dict) and o.get("status") == "partial")
    if partial:
        checks.append(Check("collector", "info",
                            f"Stopped early at a deadline or quota: {', '.join(partial)}"))
    if unscheduled:
        last_runs = []
        for name in unscheduled:
            last_run = states[name].get("last_run") if isinstance(states.get(name), dict) else None
            last_runs.append(f"{name} last ran {_format_state_time(last_run)}" if last_run else f"{name} never ran")
        checks.append(Check(
            "collector", "info",
            f"Collector{'s' if len(unscheduled) > 1 else ''} no longer run: {', '.join(unscheduled)}",
            f"Not in the last {RECENT_RUNS} runs ({'; '.join(last_runs)}). The names are collectors, not "
            "tables; their entries are kept in collectors.json and not counted as failing.",
        ))
    return checks


def check_fashion_run(run_log: list[dict]) -> list[Check]:
    """Check the newest normal run of a pipeline with the state format "fashion".

    Args:
        run_log (list[dict]): Entries of data/state/run_log.jsonl.

    Returns:
        list[Check]: Checks with the key "run".
    """
    latest = next((e for e in reversed(run_log) if e.get("mode") == "normal"), None)
    if latest is None:
        return [Check("run", "warning", "No normal run in the run log")]

    when = _format_state_time(latest.get("finished_at") or latest.get("date") or "unknown")
    checks = []
    if latest.get("fatal"):
        checks.append(Check("run", "error", "Last run ended with a fatal error",
                            f"Finished {when}"))
    else:
        outfits = latest.get("outfits")
        posts = latest.get("posts_selected")
        checks.append(Check("run", "ok", "Last run completed",
                            f"Finished {when}: {outfits} outfits from {posts} posts"))
    if latest.get("stopped_early"):
        checks.append(Check("run", "info", "Last run stopped early",
                            str(latest["stopped_early"])))
    failed = latest.get("feeds_failed") or 0
    if failed:
        total = failed + (latest.get("feeds_ok") or 0)
        checks.append(Check("run", "info", f"{failed} of {total} feeds failed in the last run"))
    return checks


def check_sources(sources: dict | None) -> list[Check]:
    """Summarize the status of the news, press or blog sources.

    The counts are informational: blocked and broken sources are part of the normal
    source life cycle of the pipelines and do not change the status.

    Args:
        sources (dict | None): Content of data/state/sources.json.

    Returns:
        list[Check]: One check with the key "sources", or none without a sources file.
    """
    entries = (sources or {}).get("sources")
    if not isinstance(entries, dict) or not entries:
        return []
    statuses = Counter(str(s.get("status")) for s in entries.values() if isinstance(s, dict))
    return [Check("sources", "info", f"{len(entries)} sources", _status_summary(statuses))]


def check_state(state_format: str, state_dir: Path) -> list[Check]:
    """Run the checks of the pipeline state files.

    Args:
        state_format (str): "collectors" or "fashion".
        state_dir (Path): Folder data/state of the checked out repository.

    Returns:
        list[Check]: The checks of the run log, the collectors and the sources.
    """
    run_log = read_run_log(state_dir / "run_log.jsonl")
    if state_format == "fashion":
        checks = check_fashion_run(run_log)
    else:
        checks = check_collectors(run_log, read_state(state_dir / "collectors.json"))
    return checks + check_sources(read_state(state_dir / "sources.json"))

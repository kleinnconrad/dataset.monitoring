"""Tests of the health checks."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from github_api import WorkflowRun
from health import (
    Check,
    check_collectors,
    check_data_age,
    check_fashion_run,
    check_pipeline_runs,
    check_sources,
    check_state,
    overall_status,
    read_run_log,
)

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
URL = "https://github.com/owner/repo/actions/workflows/pipeline.yml"


def run(days_ago: float, conclusion: str | None = "success", status: str = "completed") -> WorkflowRun:
    when = NOW - timedelta(days=days_ago)
    return WorkflowRun(
        run_id=1, title="Pipeline (normal)", event="schedule", status=status,
        conclusion=conclusion, started_at=when - timedelta(minutes=10), updated_at=when,
        url="https://github.com/owner/repo/actions/runs/1",
    )


def levels(checks: list[Check]) -> dict[str, str]:
    return {c.key: c.level for c in checks}


def test_overall_status_is_the_worst_level() -> None:
    assert overall_status([Check("a", "ok", ""), Check("b", "info", "")]) == "ok"
    assert overall_status([Check("a", "ok", ""), Check("b", "warning", "")]) == "warning"
    assert overall_status([Check("a", "warning", ""), Check("b", "error", "")]) == "error"
    assert overall_status([]) == "error"


def test_recent_successful_run_passes() -> None:
    checks = check_pipeline_runs([run(2)], None, NOW, 5, URL)
    assert levels(checks) == {"pipeline": "ok", "freshness": "ok"}


def test_failed_latest_run_is_an_error() -> None:
    checks = check_pipeline_runs([run(1, "failure"), run(4)], None, NOW, 5, URL)
    assert levels(checks) == {"pipeline": "error", "freshness": "ok"}


def test_cancelled_latest_run_is_a_warning() -> None:
    checks = check_pipeline_runs([run(1, "cancelled"), run(4)], None, NOW, 5, URL)
    assert levels(checks)["pipeline"] == "warning"


def test_old_successful_run_is_an_error() -> None:
    checks = check_pipeline_runs([run(6)], None, NOW, 5, URL)
    assert levels(checks)["freshness"] == "error"


def test_no_successful_run_is_an_error() -> None:
    checks = check_pipeline_runs([run(1, "failure"), run(3, "failure")], None, NOW, 5, URL)
    assert levels(checks)["freshness"] == "error"


def test_run_in_progress_is_a_note() -> None:
    checks = check_pipeline_runs([run(0, None, "in_progress"), run(3)], None, NOW, 5, URL)
    assert [c.level for c in checks] == ["info", "ok", "ok"]


def test_unreadable_runs_are_a_warning() -> None:
    checks = check_pipeline_runs(None, "HTTP 500", NOW, 5, URL)
    assert levels(checks) == {"pipeline": "warning"}
    assert checks[0].detail == "HTTP 500"


def test_data_age() -> None:
    assert check_data_age(date(2026, 11, 27), date(2026, 11, 30), 5).level == "ok"
    assert check_data_age(date(2026, 11, 20), date(2026, 11, 30), 5).level == "error"
    assert check_data_age(None, date(2026, 11, 30), 5).level == "error"


def test_failing_and_partial_collectors() -> None:
    run_log = [
        {"started": "2026-11-24T09:00:00+00:00",
         "collectors": {"polls": {"status": "failed"}, "votes": {"status": "failed"}}},
        {
            "started": "2026-11-27T09:36:48+00:00",
            "collectors": {
                "polls": {"status": "ok"},
                "politicians": {"status": "blocked", "error": "blocked (HTTP 403)"},
                "downloads": {"status": "partial"},
                "pageviews": {"status": "not_due"},
            },
        },
    ]
    collectors = {"collectors": {
        "polls": {"consecutive_failures": 0},
        "politicians": {"consecutive_failures": 2, "last_success": "2026-11-17T09:04:03Z",
                        "last_error": "BlockedError: blocked (HTTP 403)"},
        "votes": {"consecutive_failures": 1, "last_error": "timeout"},
    }}
    checks = check_collectors(run_log, collectors)

    summary = checks[0]
    assert summary.key == "collectors"
    assert summary.level == "warning"
    assert summary.title == "3 of 5 collectors without errors"
    assert "2026-11-27 09:36 UTC" in summary.detail
    failing = [c for c in checks if c.key == "collector" and c.level == "warning"]
    assert [c.title for c in failing] == [
        "Collector 'politicians' is failing", "Collector 'votes' is failing",
    ]
    assert "last success 2026-11-17 09:04 UTC" in failing[0].detail
    assert "BlockedError" in failing[0].detail
    partial = [c for c in checks if c.level == "info"]
    assert partial and "downloads" in partial[0].title


def test_collectors_that_left_the_schedule_are_not_failing() -> None:
    run_log = [
        {"started": "2026-11-20T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}, "old": {"status": "ok"}}},
        {"started": "2026-11-24T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}, "old": {"status": "failed"}}},
        {"started": "2026-11-24T12:00:00+00:00", "collectors": {"polls": {"status": "ok"}}},
        {"started": "2026-11-27T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}}},
        {"started": "2026-11-28T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}}},
    ]
    collectors = {"collectors": {"polls": {"consecutive_failures": 0},
                                 "old": {"consecutive_failures": 1, "last_error": "blocked",
                                         "last_run": "2026-11-24T09:00:00Z"}}}
    checks = check_collectors(run_log, collectors)
    assert checks[0].level == "ok"
    assert checks[0].title == "1 of 1 collectors without errors"
    assert [(c.level, c.title) for c in checks[1:]] == [("info", "Collector no longer run: old")]
    assert checks[1].detail.startswith("Not in the last 3 runs (old last ran 2026-11-24 09:00 UTC).")


def test_alternating_runs_keep_their_collectors_scheduled() -> None:
    # A full run followed by runs of the feeds only, as in the sociodemographics pipeline
    run_log = [
        {"started": "2026-11-25T09:00:00+00:00", "collectors": {"feeds": {"status": "ok"}, "ecb": {"status": "failed"}}},
        {"started": "2026-11-28T09:00:00+00:00", "collectors": {"feeds": {"status": "ok"}}},
    ]
    collectors = {"collectors": {"feeds": {"consecutive_failures": 0},
                                 "ecb": {"consecutive_failures": 1, "last_error": "HTTP 500"}}}
    checks = check_collectors(run_log, collectors)
    assert checks[0].level == "warning"
    assert [c.title for c in checks if c.key == "collector"] == ["Collector 'ecb' is failing"]


def test_healthy_collectors() -> None:
    run_log = [{"started": "2026-11-27T09:36:48+00:00", "collectors": {"polls": {"status": "ok"}}}]
    checks = check_collectors(run_log, {"collectors": {"polls": {"consecutive_failures": 0}}})
    assert [c.level for c in checks] == ["ok"]


def test_missing_collector_state_is_a_warning() -> None:
    assert check_collectors([], None)[0].level == "warning"


def test_fashion_run() -> None:
    ok = {"mode": "normal", "fatal": False, "finished_at": "2026-11-27T09:53:12+00:00",
          "outfits": 75, "posts_selected": 40, "feeds_ok": 52, "feeds_failed": 1}
    maintenance = {"mode": "maintenance", "date": "2026-11-29"}
    checks = check_fashion_run([ok, maintenance])
    assert [c.level for c in checks] == ["ok", "info"]
    assert "75 outfits from 40 posts" in checks[0].detail
    assert check_fashion_run([{**ok, "fatal": True}])[0].level == "error"
    assert check_fashion_run([maintenance])[0].level == "warning"


def test_sources_are_informational() -> None:
    sources = {"sources": {"a": {"status": "active"}, "b": {"status": "blocked"},
                           "c": {"status": "active"}}}
    checks = check_sources(sources)
    assert len(checks) == 1
    assert checks[0].level == "info"
    assert checks[0].detail == "2 active, 1 blocked"
    assert check_sources(None) == []


def test_read_run_log_skips_invalid_lines(tmp_path: Path) -> None:
    path = tmp_path / "run_log.jsonl"
    path.write_text('{"mode": "normal"}\nnot json\n\n[1, 2]\n{"mode": "backfill"}\n', encoding="utf-8")
    assert read_run_log(path) == [{"mode": "normal"}, {"mode": "backfill"}]
    assert read_run_log(tmp_path / "missing.jsonl") == []


def test_check_state_reads_the_state_folder(tmp_path: Path) -> None:
    (tmp_path / "run_log.jsonl").write_text(
        json.dumps({"started": "2026-11-27T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}}}) + "\n",
        encoding="utf-8")
    (tmp_path / "collectors.json").write_text(
        json.dumps({"collectors": {"polls": {"consecutive_failures": 0}}}), encoding="utf-8")
    (tmp_path / "sources.json").write_text(
        json.dumps({"sources": {"a": {"status": "active"}}}), encoding="utf-8")
    checks = check_state("collectors", tmp_path)
    assert [c.key for c in checks] == ["collectors", "sources"]

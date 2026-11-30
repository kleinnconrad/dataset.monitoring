"""End-to-end test of the build with local repositories and without the GitHub API."""

import json
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from config import Config, DatasetConfig
from main import build_site

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
PATTERN = re.compile(
    r"^data/(?P<table>[a-z0-9_]+)/year=\d{4}/month=\d{2}/(?P=table)_(?P<date>\d{4}-\d{2}-\d{2})\.json$"
)


def dataset(dataset_id: str, repository: str) -> DatasetConfig:
    return DatasetConfig(
        id=dataset_id, title=dataset_id.title(), repository=repository, branch="main",
        workflow="pipeline.yml", schedule="Tuesdays and Fridays", max_age_days=5,
        state_format="collectors", file_pattern=PATTERN, full_tables=frozenset({"registry"}),
    )


def test_build_site(tmp_path: Path, make_repository: Callable[[str, dict[str, object]], str]) -> None:
    base_url = make_repository("owner/data", {
        "data/polls/year=2026/month=11/polls_2026-11-27.json": [{"record_id": "a", "value": 1}],
        "data/polls/year=2026/month=10/polls_2026-10-30.json": [{"record_id": "old", "value": 0}],
        "data/registry/year=2026/month=10/registry_2026-10-01.json": [{"id": "x"}],
        "data/state/run_log.jsonl": json.dumps(
            {"started": "2026-11-27T09:00:00+00:00", "collectors": {"polls": {"status": "ok"}}}) + "\n",
        "data/state/collectors.json": {"collectors": {"polls": {"consecutive_failures": 0}}},
    })
    config = Config(window_days=14, datasets=(dataset("sample", "owner/data"), dataset("gone", "owner/missing")))
    output = tmp_path / "site"

    status = build_site(config, output, tmp_path / "work", NOW, client=None, git_base_url=base_url)

    written = json.loads((output / "data/status.json").read_text(encoding="utf-8"))
    assert written["window_start"] == "2026-11-17"
    assert [d["id"] for d in written["datasets"]] == ["sample", "gone"]

    sample = written["datasets"][0]
    tables = {t["table"]: t for t in sample["tables"]}
    assert tables["polls"]["rows"] == 1
    assert tables["polls"]["files_in_repository"] == 2
    assert tables["registry"]["mode"] == "full"
    assert tables["registry"]["rows"] == 1
    assert (output / "data/sample/polls.parquet").exists()
    assert sample["newest_data_day"] == "2026-11-27"
    # Without an API client the runs cannot be checked, which is a warning
    assert sample["status"] == "warning"
    assert {c["key"]: c["level"] for c in sample["checks"]}["data"] == "ok"

    gone = status["datasets"][1]
    assert gone["status"] == "error"
    assert gone["checks"][0].key == "collection"
    assert gone["tables"] == []

    # The web assets are copied next to the data
    assert (output / "index.html").exists()
    assert (output / "assets/sql.js").exists()

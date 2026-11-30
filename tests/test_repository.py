"""Tests of the file selection and the partial clones."""

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from repository import (
    DataFile,
    RepositoryCheckout,
    RepositoryError,
    parse_data_files,
    select_tables,
)

PATTERN = re.compile(
    r"^data/(?P<table>[a-z0-9_]+)/year=\d{4}/month=\d{2}/(?P=table)_(?P<date>\d{4}-\d{2}-\d{2})\.json$"
)


def path(table: str, day: str) -> str:
    return f"data/{table}/year={day[:4]}/month={day[5:7]}/{table}_{day}.json"


def test_parse_data_files_keeps_matching_paths() -> None:
    paths = [
        path("polls", "2026-11-20"),
        "data/state/run_log.jsonl",
        "data/polls/year=2026/month=11/polls_2026-11-31.json",  # invalid date
        "README.md",
    ]
    files = parse_data_files(paths, PATTERN)
    assert files == [DataFile(path=paths[0], table="polls", day=date(2026, 11, 20))]


def test_select_tables_uses_window_full_tables_and_schema_files() -> None:
    files = parse_data_files(
        [
            path("polls", "2026-11-01"),
            path("polls", "2026-11-20"),
            path("polls", "2026-11-27"),
            path("registry", "2026-10-01"),
            path("registry", "2026-11-01"),
            path("monthly", "2026-10-25"),
            path("monthly", "2026-09-25"),
        ],
        PATTERN,
    )
    selections = {s.table: s for s in select_tables(files, date(2026, 11, 17), frozenset({"registry"}))}

    polls = selections["polls"]
    assert polls.mode == "window"
    assert [f.day.isoformat() for f in polls.files] == ["2026-11-20", "2026-11-27"]
    assert not polls.schema_only
    assert polls.files_in_repository == 3

    registry = selections["registry"]
    assert registry.mode == "full"
    assert len(registry.files) == 2

    monthly = selections["monthly"]
    assert monthly.schema_only
    assert [f.day.isoformat() for f in monthly.files] == ["2026-10-25"]
    assert monthly.newest_day == date(2026, 10, 25)


def test_checkout_fetches_only_the_selected_files(
    tmp_path: Path, make_repository: Callable[[str, dict[str, object]], str]
) -> None:
    base_url = make_repository("owner/data", {
        path("polls", "2026-11-20"): [{"a": 1}],
        path("polls", "2026-10-01"): [{"a": 0}],
        "data/state/run_log.jsonl": "{}\n",
        "README.md": "readme",
    })
    checkout = RepositoryCheckout("owner/data", "main", tmp_path / "clone", base_url)
    checkout.clone()
    listed = checkout.list_files()
    assert sorted(listed) == sorted([
        path("polls", "2026-11-20"), path("polls", "2026-10-01"), "data/state/run_log.jsonl",
    ])

    checkout.checkout([path("polls", "2026-11-20"), "data/state/run_log.jsonl"])
    assert (tmp_path / "clone" / path("polls", "2026-11-20")).exists()
    assert (tmp_path / "clone" / "data/state/run_log.jsonl").exists()
    assert not (tmp_path / "clone" / path("polls", "2026-10-01")).exists()
    assert not (tmp_path / "clone" / "README.md").exists()
    assert len(checkout.head().sha) == 40


def test_clone_of_missing_repository_raises(tmp_path: Path) -> None:
    checkout = RepositoryCheckout("owner/missing", "main", tmp_path / "clone",
                                  (tmp_path / "server").as_uri())
    with pytest.raises(RepositoryError, match="git clone failed"):
        checkout.clone()

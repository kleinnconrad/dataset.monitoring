"""Tests of the conversion of JSON data files into Parquet tables."""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from repository import DataFile, TableSelection
from tables import FILE_DATE_COLUMN, write_table


def write_files(root: Path, table: str, contents: dict[str, list[dict]]) -> list[DataFile]:
    files = []
    for day, records in contents.items():
        rel = f"data/{table}/year={day[:4]}/month={day[5:7]}/{table}_{day}.json"
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(records), encoding="utf-8")
        files.append(DataFile(path=rel, table=table, day=date.fromisoformat(day)))
    return files


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    yield connection
    connection.close()


def test_files_with_different_columns_are_combined(tmp_path: Path, con: duckdb.DuckDBPyConnection) -> None:
    repo, site = tmp_path / "repo", tmp_path / "site"
    files = write_files(repo, "polls", {
        "2026-11-20": [{"record_id": "a", "value": 1}],
        "2026-11-27": [{"record_id": "b", "value": 2, "note": "new", "tags": ["x"]},
                       {"record_id": "c", "value": 3, "nested": {"k": 1}}],
    })
    selection = TableSelection("polls", "window", tuple(files), False, date(2026, 11, 27), 2)

    info = write_table(con, selection, repo, site, "data/test/polls.parquet")

    assert info.rows == 3
    assert info.files == 2
    assert (info.first_day, info.last_day) == (date(2026, 11, 20), date(2026, 11, 27))
    names = [c.name for c in info.columns]
    assert names[-1] == FILE_DATE_COLUMN
    assert {"record_id", "value", "note", "tags", "nested"} <= set(names)
    # Folder names such as year=2026 must not become columns
    assert "year" not in names and "month" not in names
    assert not info.raw_json
    assert info.size_bytes == (site / "data/test/polls.parquet").stat().st_size

    rows = con.execute(
        f"SELECT record_id, {FILE_DATE_COLUMN} FROM read_parquet('{site / 'data/test/polls.parquet'}')"
        " ORDER BY record_id"
    ).fetchall()
    assert rows == [("a", date(2026, 11, 20)), ("b", date(2026, 11, 27)), ("c", date(2026, 11, 27))]


def test_schema_only_selection_writes_columns_without_rows(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    repo, site = tmp_path / "repo", tmp_path / "site"
    files = write_files(repo, "monthly", {"2026-10-25": [{"record_id": "a", "value": 1.5}]})
    selection = TableSelection("monthly", "window", tuple(files), True, date(2026, 10, 25), 1)

    info = write_table(con, selection, repo, site, "data/test/monthly.parquet")

    assert info.rows == 0
    assert info.files == 0
    assert info.first_day is None
    assert {"record_id", "value", FILE_DATE_COLUMN} <= {c.name for c in info.columns}

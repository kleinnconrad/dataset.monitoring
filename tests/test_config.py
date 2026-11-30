"""Tests of the configuration file and its validation."""

from pathlib import Path

import pytest

from config import ConfigError, load_config


def test_repository_config_is_valid() -> None:
    config = load_config()
    assert config.window_days >= 1
    assert [d.id for d in config.datasets] == [
        "economics", "fashion", "politics", "popculture", "sociodemographics", "technology",
    ]


@pytest.mark.parametrize(
    ("dataset_id", "path", "table", "day"),
    [
        ("fashion", "data/2026/11/fashion_analytics_2026-11-27.json", "fashion_analytics", "2026-11-27"),
        ("politics", "data/news_items/year=2026/month=11/news_items_2026-11-27.json", "news_items", "2026-11-27"),
        ("technology", "data/llm_prices/year=2026/month=10/llm_prices_2026-10-30.json", "llm_prices", "2026-10-30"),
        ("economics", "data/economic_series/year=2026/month=11/economic_series_2026-11-27.json",
         "economic_series", "2026-11-27"),
    ],
)
def test_file_patterns_match_the_repository_layouts(
    dataset_id: str, path: str, table: str, day: str
) -> None:
    dataset = next(d for d in load_config().datasets if d.id == dataset_id)
    match = dataset.file_pattern.match(path)
    assert match is not None
    assert match.group("table") == table
    assert match.group("date") == day


@pytest.mark.parametrize(
    "path",
    [
        "data/state/run_log.jsonl",
        "data/news_items/year=2026/month=11/press_releases_2026-11-27.json",
        "data/LICENSE.md",
    ],
)
def test_file_pattern_rejects_other_files(path: str) -> None:
    dataset = next(d for d in load_config().datasets if d.id == "politics")
    assert dataset.file_pattern.match(path) is None


VALID_ENTRY = """
[[datasets]]
id = "{id}"
title = "Test"
repository = "owner/repo"
branch = "main"
workflow = "pipeline.yml"
schedule = "Daily"
max_age_days = 2
state_format = "collectors"
file_pattern = '{pattern}'
full_tables = []
"""
PATTERN = r"^data/(?P<table>\w+)_(?P<date>\d{4}-\d{2}-\d{2})\.json$"


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "datasets.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_minimal_config(tmp_path: Path) -> None:
    text = "[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="test", pattern=PATTERN)
    config = load_config(write_config(tmp_path, text))
    assert config.window_days == 7
    assert config.datasets[0].max_age_days == 2.0
    assert config.datasets[0].url == "https://github.com/owner/repo"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[build]\nwindow_days = 7\n", "No [[datasets]]"),
        ("[build]\nwindow_days = 0\n" + VALID_ENTRY.format(id="test", pattern=PATTERN), "window_days"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="Test", pattern=PATTERN), "id"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="test", pattern=r"^data/(?P<table>\w+)\.json$"),
         "groups"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="test", pattern="(") , "invalid file_pattern"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="a", pattern=PATTERN)
         + VALID_ENTRY.format(id="a", pattern=PATTERN), "Duplicate"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="test", pattern=PATTERN).replace(
            'state_format = "collectors"', 'state_format = "other"'), "state_format"),
        ("[build]\nwindow_days = 7\n" + VALID_ENTRY.format(id="test", pattern=PATTERN).replace(
            'title = "Test"\n', ""), "missing field 'title'"),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message.replace("[", r"\[").replace("]", r"\]")):
        load_config(write_config(tmp_path, text))


def test_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Cannot read"):
        load_config(tmp_path / "missing.toml")

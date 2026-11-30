"""Loading and validation of the dataset configuration in config/datasets.toml."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "datasets.toml"

STATE_FORMATS = frozenset({"collectors", "fashion"})
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
WORKFLOW_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+\.ya?ml$")


class ConfigError(ValueError):
    """Raised when the configuration file is missing a field or has an invalid value."""


@dataclass(frozen=True)
class DatasetConfig:
    """Configuration of one monitored dataset repository.

    Attributes:
        id (str): Permanent id; the SQL schema name and the folder of the Parquet files.
        title (str): Name shown on the site.
        repository (str): GitHub repository as owner/name.
        branch (str): Branch that holds the data.
        workflow (str): File name of the pipeline workflow whose runs are checked.
        schedule (str): Schedule of the pipeline, shown on the dashboard.
        max_age_days (float): Maximum age of the last successful run and of the newest data.
        state_format (str): Layout of data/state, "collectors" or "fashion".
        file_pattern (re.Pattern[str]): Pattern of the data files with the groups
            "table" and "date".
        full_tables (frozenset[str]): Tables loaded with all files instead of the window.
    """

    id: str
    title: str
    repository: str
    branch: str
    workflow: str
    schedule: str
    max_age_days: float
    state_format: str
    file_pattern: re.Pattern[str]
    full_tables: frozenset[str]

    @property
    def url(self) -> str:
        """URL of the repository on GitHub."""
        return f"https://github.com/{self.repository}"


@dataclass(frozen=True)
class Config:
    """Complete configuration of the build.

    Attributes:
        window_days (int): Days of data loaded per table, including the day of the build.
        datasets (tuple[DatasetConfig, ...]): Monitored datasets in display order.
    """

    window_days: int
    datasets: tuple[DatasetConfig, ...]


def _require(entry: dict, key: str, kind: type, context: str) -> object:
    """Return a required field of a configuration table and check its type.

    Args:
        entry (dict): Configuration table.
        key (str): Field name.
        kind (type): Expected Python type.
        context (str): Description of the table for error messages.

    Returns:
        object: The value of the field.

    Raises:
        ConfigError: If the field is missing or has another type.
    """
    if key not in entry:
        raise ConfigError(f"{context}: missing field '{key}'")
    value = entry[key]
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        value = float(value)
    if not isinstance(value, kind) or isinstance(value, bool) and kind is not bool:
        raise ConfigError(f"{context}: field '{key}' must be of type {kind.__name__}")
    return value


def _parse_dataset(entry: dict, index: int) -> DatasetConfig:
    """Validate one [[datasets]] entry.

    Args:
        entry (dict): The entry as read from TOML.
        index (int): Position of the entry, for error messages.

    Returns:
        DatasetConfig: The validated dataset configuration.

    Raises:
        ConfigError: If a field is missing or invalid.
    """
    context = f"datasets[{index}]"
    dataset_id = _require(entry, "id", str, context)
    if not ID_PATTERN.match(dataset_id):
        raise ConfigError(f"{context}: id '{dataset_id}' must match {ID_PATTERN.pattern}")
    context = f"dataset '{dataset_id}'"

    repository = _require(entry, "repository", str, context)
    if not REPOSITORY_PATTERN.match(repository):
        raise ConfigError(f"{context}: repository must have the form owner/name")
    workflow = _require(entry, "workflow", str, context)
    if not WORKFLOW_PATTERN.match(workflow):
        raise ConfigError(f"{context}: workflow must be a file name ending in .yml or .yaml")
    state_format = _require(entry, "state_format", str, context)
    if state_format not in STATE_FORMATS:
        raise ConfigError(f"{context}: state_format must be one of {sorted(STATE_FORMATS)}")
    max_age_days = _require(entry, "max_age_days", float, context)
    if max_age_days <= 0:
        raise ConfigError(f"{context}: max_age_days must be positive")

    pattern_text = _require(entry, "file_pattern", str, context)
    try:
        file_pattern = re.compile(pattern_text)
    except re.error as e:
        raise ConfigError(f"{context}: invalid file_pattern: {e}") from e
    if not {"table", "date"} <= set(file_pattern.groupindex):
        raise ConfigError(f"{context}: file_pattern needs the groups 'table' and 'date'")

    full_tables = _require(entry, "full_tables", list, context)
    if not all(isinstance(t, str) for t in full_tables):
        raise ConfigError(f"{context}: full_tables must be a list of table names")

    return DatasetConfig(
        id=dataset_id,
        title=_require(entry, "title", str, context),
        repository=repository,
        branch=_require(entry, "branch", str, context),
        workflow=workflow,
        schedule=_require(entry, "schedule", str, context),
        max_age_days=max_age_days,
        state_format=state_format,
        file_pattern=file_pattern,
        full_tables=frozenset(full_tables),
    )


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    """Read and validate the configuration file.

    Args:
        path (Path): Path of the TOML file.

    Returns:
        Config: The validated configuration.

    Raises:
        ConfigError: If the file cannot be read or is invalid.
    """
    try:
        with path.open("rb") as f:
            raw = tomllib.load(f)
    except OSError as e:
        raise ConfigError(f"Cannot read {path}: {e}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"Invalid TOML in {path}: {e}") from e

    build = raw.get("build", {})
    window_days = _require(build, "window_days", int, "build")
    if window_days < 1:
        raise ConfigError("build: window_days must be at least 1")

    entries = raw.get("datasets", [])
    if not entries:
        raise ConfigError("No [[datasets]] entries configured")
    datasets = tuple(_parse_dataset(entry, i) for i, entry in enumerate(entries))
    ids = [d.id for d in datasets]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ConfigError(f"Duplicate dataset ids: {', '.join(duplicates)}")
    return Config(window_days=window_days, datasets=datasets)

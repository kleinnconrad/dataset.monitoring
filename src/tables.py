"""Conversion of the JSON data files of a table into one Parquet file per table."""

import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb

from repository import TableSelection

logger = logging.getLogger(__name__)

# Column added to every table: the date in the name of the file a record was read from,
# i.e. the day of the pipeline run that wrote it
FILE_DATE_COLUMN = "_file_date"
SOURCE_FILE_COLUMN = "_source_file"
# Largest JSON value accepted by the reader; the default of 16 MB is too small for
# files whose records are read as one array
MAXIMUM_OBJECT_SIZE = 512 * 1024 * 1024
FILE_DATE_EXPRESSION = (
    f"CAST(regexp_extract({SOURCE_FILE_COLUMN}, '(\\d{{4}}-\\d{{2}}-\\d{{2}})\\.json$', 1) AS DATE)"
)


@dataclass(frozen=True)
class Column:
    """Column of a published table.

    Attributes:
        name (str): Column name.
        type (str): DuckDB type.
    """

    name: str
    type: str


@dataclass(frozen=True)
class TableInfo:
    """Description of a published table.

    Attributes:
        table (str): Table name.
        mode (str): "window" or "full", see `repository.TableSelection`.
        rows (int): Number of records in the Parquet file.
        files (int): Number of data files loaded (0 if only the schema was read).
        first_day (date | None): Date of the oldest loaded file.
        last_day (date | None): Date of the newest loaded file.
        newest_day (date): Date of the newest file of the table in the repository.
        files_in_repository (int): Number of files of the table in the repository.
        columns (tuple[Column, ...]): Columns of the table.
        path (str): Path of the Parquet file relative to the site root.
        size_bytes (int): Size of the Parquet file.
        raw_json (bool): True if the columns could not be inferred and the records are
            published as one JSON column.
    """

    table: str
    mode: str
    rows: int
    files: int
    first_day: date | None
    last_day: date | None
    newest_day: date
    files_in_repository: int
    columns: tuple[Column, ...]
    path: str
    size_bytes: int
    raw_json: bool


def _sql_string(value: str) -> str:
    """Quote a value as a SQL string literal.

    Args:
        value (str): The value.

    Returns:
        str: The quoted literal.
    """
    return "'" + value.replace("'", "''") + "'"


def _file_list(paths: list[Path]) -> str:
    """Format file paths as a SQL list literal.

    Args:
        paths (list[Path]): The files.

    Returns:
        str: A list literal such as ['a.json', 'b.json'].
    """
    return "[" + ", ".join(_sql_string(p.as_posix()) for p in paths) + "]"


def _copy_statement(source: str, destination: Path, schema_only: bool) -> str:
    """Build the COPY statement that writes a table as Parquet.

    Args:
        source (str): Table function that reads the JSON files and adds the column
            `_source_file`.
        destination (Path): Parquet file to write.
        schema_only (bool): Write the columns without rows.

    Returns:
        str: The SQL statement.
    """
    limit = " LIMIT 0" if schema_only else ""
    return (
        f"COPY (SELECT * EXCLUDE ({SOURCE_FILE_COLUMN}), {FILE_DATE_EXPRESSION} AS {FILE_DATE_COLUMN}"
        f" FROM {source} ORDER BY {FILE_DATE_COLUMN}{limit})"
        f" TO {_sql_string(destination.as_posix())} (FORMAT parquet, COMPRESSION zstd)"
    )


def write_table(
    con: duckdb.DuckDBPyConnection,
    selection: TableSelection,
    repository_root: Path,
    site_root: Path,
    relative_path: str,
) -> TableInfo:
    """Convert the selected JSON files of a table into a Parquet file.

    The columns are inferred from all records of all files, and files with different
    columns are combined by name. Folder names such as year=2026 are not read as columns. If the inference fails, for example because a field has
    incompatible types in different files, each record is published as one JSON value in
    the column `json`.

    Args:
        con (duckdb.DuckDBPyConnection): DuckDB connection.
        selection (TableSelection): Files of the table.
        repository_root (Path): Root of the checked out repository.
        site_root (Path): Root folder of the site.
        relative_path (str): Path of the Parquet file relative to the site root.

    Returns:
        TableInfo: Description of the written table.

    Raises:
        duckdb.Error: If the files cannot be read at all.
    """
    paths = [repository_root / f.path for f in selection.files]
    destination = site_root / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    files = _file_list(paths)

    typed_source = (
        f"read_json({files}, format='array', union_by_name=true, sample_size=-1,"
        f" hive_partitioning=false, filename={_sql_string(SOURCE_FILE_COLUMN)},"
        f" maximum_object_size={MAXIMUM_OBJECT_SIZE})"
    )
    raw_json = False
    try:
        con.execute(_copy_statement(typed_source, destination, selection.schema_only))
    except duckdb.Error as e:
        logger.warning(
            "Columns of %s could not be inferred (%s); publishing the records as JSON",
            selection.table,
            e,
        )
        raw_source = (
            f"read_json_objects({files}, format='array', hive_partitioning=false,"
            f" filename={_sql_string(SOURCE_FILE_COLUMN)}, maximum_object_size={MAXIMUM_OBJECT_SIZE})"
        )
        con.execute(_copy_statement(raw_source, destination, selection.schema_only))
        raw_json = True

    parquet = f"read_parquet({_sql_string(destination.as_posix())})"
    rows = con.execute(f"SELECT count(*) FROM {parquet}").fetchone()[0]
    columns = tuple(
        Column(name=row[0], type=row[1])
        for row in con.execute(f"DESCRIBE SELECT * FROM {parquet}").fetchall()
    )
    loaded = [] if selection.schema_only else selection.files
    return TableInfo(
        table=selection.table,
        mode=selection.mode,
        rows=rows,
        files=len(loaded),
        first_day=loaded[0].day if loaded else None,
        last_day=loaded[-1].day if loaded else None,
        newest_day=selection.newest_day,
        files_in_repository=selection.files_in_repository,
        columns=columns,
        path=relative_path,
        size_bytes=destination.stat().st_size,
        raw_json=raw_json,
    )

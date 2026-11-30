"""Assembly of the static site: the web assets and the status file read by the pages."""

import json
import logging
import shutil
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path

from config import ROOT

logger = logging.getLogger(__name__)

WEB_DIR = ROOT / "web"
STATUS_PATH = "data/status.json"


def prepare_site(output: Path, web_dir: Path = WEB_DIR) -> None:
    """Create an empty site folder with the web assets.

    Args:
        output (Path): Site folder; an existing folder is replaced.
        web_dir (Path): Folder of the HTML, CSS and JavaScript files.

    Raises:
        FileNotFoundError: If the web folder does not exist.
    """
    if not web_dir.is_dir():
        raise FileNotFoundError(f"Web assets not found: {web_dir}")
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(web_dir, output)
    (output / "data").mkdir(exist_ok=True)


def to_json_value(value: object) -> object:
    """Convert dataclasses, dates and timestamps into JSON-compatible values.

    Args:
        value (object): Value to convert.

    Returns:
        object: The converted value.
    """
    if is_dataclass(value) and not isinstance(value, type):
        return to_json_value(asdict(value))
    if isinstance(value, dict):
        return {str(k): to_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_value(v) for v in value]
    if isinstance(value, (frozenset, set)):
        return sorted(to_json_value(v) for v in value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def write_status(output: Path, status: dict) -> Path:
    """Write the status file that the pages of the site read.

    Args:
        output (Path): Site folder.
        status (dict): Build status with the datasets, their tables and checks.

    Returns:
        Path: Path of the written file.
    """
    path = output / STATUS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(to_json_value(status), indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    logger.info("Wrote %s", path)
    return path

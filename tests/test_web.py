"""Consistency checks of the static web assets."""

import re
from pathlib import Path

import pytest

from publish import WEB_DIR

PAGES = sorted(WEB_DIR.glob("*.html"))


def test_pages_exist() -> None:
    assert [p.name for p in PAGES] == ["index.html", "sql.html", "tables.html"]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_local_references_exist(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    references = re.findall(r'(?:src|href)="([^"#:]+)"', html)
    assert references
    for reference in references:
        assert (WEB_DIR / reference).exists(), f"{page.name} references missing {reference}"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_pages_share_the_navigation(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    for target in ("index.html", "tables.html", "sql.html"):
        assert f'href="{target}" data-page=' in html


def test_imported_modules_exist() -> None:
    for script in (WEB_DIR / "assets").glob("*.js"):
        for module in re.findall(r"from '(\./[^']+)'", script.read_text(encoding="utf-8")):
            assert (script.parent / module).exists(), f"{script.name} imports missing {module}"


def test_duckdb_wasm_version_is_pinned() -> None:
    source = (WEB_DIR / "assets" / "sql.js").read_text(encoding="utf-8")
    assert re.search(r"cdn\.jsdelivr\.net/npm/@duckdb/duckdb-wasm@\d+\.\d+\.\d+/\+esm", source)

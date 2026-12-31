"""The site's links into this repository lead to pages and headings that exist."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
REPO = "https://github.com/redcode333/orbit"


def _anchors(page: Path) -> set[str]:
    """The names GitHub gives to a page's headings."""
    heads = re.findall(r"^#+ (.+)$", page.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def test_every_link_into_the_repository_leads_somewhere() -> None:
    seen = 0
    for name in ("index.html", "panel.html"):
        text = (ROOT / "orbit/static" / name).read_text(encoding="utf-8")
        for link in re.findall(rf'href="{REPO}([^"]*)"', text):
            path, _, anchor = link.partition("#")
            page = ROOT / (path.removeprefix("/blob/main/") or "README.md")
            assert page.is_file(), link
            assert not anchor or anchor in _anchors(page), link
            seen += 1
    assert seen >= 8


def test_the_front_page_and_the_panel_link_to_the_docs_and_the_code() -> None:
    for name in ("index.html", "panel.html"):
        text = (ROOT / "orbit/static" / name).read_text(encoding="utf-8")
        assert f'href="{REPO}#docs"' in text and f'href="{REPO}"' in text

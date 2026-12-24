"""GitHub Pages is now a compatibility layer for existing bookmarks."""

import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Redirect(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.targets = []
        self.feed(page.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "link" and attrs.get("rel") == "canonical":
            self.targets.append(attrs["href"])
        if tag == "meta" and attrs.get("http-equiv") == "refresh":
            self.targets.append(attrs["content"].removeprefix("0;url="))
        if tag == "a":
            self.targets.append(attrs["href"])


def test_pages_forwards_each_html_page_and_keeps_direct_downloads(tmp_path):
    site = tmp_path / "_site"
    routes = {
        "index.html": "",
        "docs/index.html": "docs/",
        "docs/coming-from-rhino/index.html": "docs/coming-from-rhino/",
        "docs/reference/file-formats/index.html": "docs/reference/file-formats/",
        "docs/drafting-vision.html": "docs/drafting-vision.html",
    }
    for name in (*routes, "docs/sitemap.xml", "docs/sitemap.xml.gz",
                 "docs/404.html", "samples/vase.serp", "img/ui-ai.jpg"):
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original")

    subprocess.run([sys.executable, ROOT / "packaging/website/redirect_pages.py"],
                   cwd=tmp_path, check=True)
    for name, path in routes.items():
        page = site / name
        assert Redirect(page).targets == ["https://serpentine3d.com/" + path] * 3
        text = page.read_text(encoding="utf-8")
        assert "location.search" in text and "location.hash" in text
    assert not list(site.rglob("sitemap.xml*"))
    assert not (site / "docs/404.html").exists()
    assert (site / "samples/vase.serp").read_bytes() == b"original"
    assert (site / "img/ui-ai.jpg").read_bytes() == b"original"


def test_public_links_use_the_primary_domain():
    for name in ("pyproject.toml", "README.md", "mkdocs.yml", "website/index.html",
                 "serpentine3d/launcher.py", "serpentine3d/ui/welcome.py",
                 "serpentine3d/media/endcard.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "chisomobanzi.github.io" not in text, name
        assert "serpentine3d.com" in text, name

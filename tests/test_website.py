"""Verify the static site's links without a browser, network, or MkDocs installation."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.links = []
        self.samples = set()
        self.ids = set()
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            self.ids.add(data["id"])
        for attr in ("src", "href", "poster"):
            if attr in data and data.get("rel") != "canonical":
                self.links.append(data[attr])
        if "download" in data:
            self.samples.add(Path(data["href"]).name)


def test_marketing_links_and_fragments_work_below_a_project_path():
    pages = {path: Page(path) for path in SITE.rglob("index.html")}
    for path, page in pages.items():
        for href in page.links:
            url = urlsplit(href)
            if url.scheme:
                assert url.scheme in ("https", "mailto")
                continue
            assert not href.startswith("/"), (path, href)
            target = (path.parent / url.path).resolve() if url.path else path
            relative = target.relative_to(SITE)
            if relative.parts[:1] == ("docs",):
                source = ROOT / relative
                target = source.with_suffix(".md") if source != ROOT / "docs" else source / "index.md"
            elif target.is_dir():
                target /= "index.html"
            assert target.is_file(), (path, href)
            if url.fragment and target in pages:
                assert url.fragment in pages[target].ids, (path, href)


def test_gallery_offers_all_editable_models():
    models = {file.name for file in (SITE / "samples").glob("*.serp")}
    assert models
    assert Page(SITE / "gallery/index.html").samples == models

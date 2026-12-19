"""Assemble the static marketing pages and manual for the configured Pages URL."""

import argparse
from pathlib import Path
import shutil
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from mkdocs.commands.build import build
from mkdocs.config import load_config

ROOT = Path(__file__).resolve().parents[2]
PAGES = "https://chisomobanzi.github.io/Serpentine3D/"


def assemble(output: Path, base: str) -> None:
    # Keep website/ directly usable by a static server. Only the absolute
    # metadata and the documentation config depend on the published origin.
    base = base.rstrip("/") + "/"
    site = ROOT / "website"
    shutil.copytree(site, output, dirs_exist_ok=True)
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for page in sorted(site.rglob("index.html")):
        relative = page.relative_to(site)
        html = page.read_text(encoding="utf-8").replace(PAGES, base)
        (output / relative).write_text(html, encoding="utf-8")
        url = base + relative.as_posix().removesuffix("index.html")
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url
    ET.ElementTree(sitemap).write(output / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (output / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\nSitemap: {base}docs/sitemap.xml\n",
        encoding="utf-8",
    )
    config = load_config(
        config_file=str(ROOT / "mkdocs.yml"),
        site_dir=str(output / "docs"),
        site_url=base + "docs/",
        strict=True,
    )
    for social in config.extra["social"]:
        if social["link"] == PAGES:
            social["link"] = base
    build(config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=PAGES)
    parser.add_argument("--output", type=Path, default=ROOT / "build/website")
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.scheme not in ("http", "https") or not url.netloc or url.query or url.fragment:
        parser.error("--base-url must be an absolute HTTP(S) URL without query or fragment")
    assemble(args.output.resolve(), args.base_url)

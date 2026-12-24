"""Turn the staged GitHub Pages HTML into redirects, leaving asset URLs intact."""

from pathlib import Path
from urllib.parse import quote

SITE = Path("_site")
DESTINATION = "https://serpentine3d.com/"


def redirect(page: Path) -> None:
    path = page.relative_to(SITE).as_posix()
    if page.name == "index.html":
        path = path.removesuffix("index.html")
    url = DESTINATION + quote(path)
    # Pages serves static files. Preserve query strings and section bookmarks
    # in browsers, with an immediate refresh and a link for scriptless clients.
    page.write_text(f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Serpentine3D has moved</title>
<link rel="canonical" href="{url}">
<script>location.replace(document.querySelector('link[rel=canonical]').href + location.search + location.hash)</script>
<meta http-equiv="refresh" content="0;url={url}">
</head>
<body><p>Serpentine3D has moved to <a href="{url}">{url}</a>.</p></body>
</html>
""", encoding="utf-8")


if __name__ == "__main__":
    if not (SITE / "index.html").is_file() or not (SITE / "docs/index.html").is_file():
        raise SystemExit("Build the website and manual in _site first")
    # Let Pages return a real 404 for unknown paths. Only the new site
    # should publish sitemaps and a searchable copy of the manual.
    for name in ("docs/404.html", "docs/sitemap.xml", "docs/sitemap.xml.gz",
                 "docs/search/search_index.json", "sitemap.xml", "sitemap.xml.gz"):
        (SITE / name).unlink(missing_ok=True)
    for page in SITE.rglob("*.html"):
        redirect(page)

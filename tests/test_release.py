"""One version number, written in nine places.

Nothing computes the version from `__version__`: the macOS PyInstaller
spec, the dmg builder and three sets of download links each carry their own
copy, because none of them can import Python at the time they need it. (The
Windows build is the exception: its exe takes the version from
pyproject.toml and the Inno script reads it back out of that exe.) So a
release is a hand edit across nine files, and the ones
that go wrong are the quiet ones — a splash screen still claiming the last
version, or a download link pointing at a `.dmg` the new release does not
contain, which reads as a 404 to whoever clicks it.

This test does not check that the version is *right*. It checks that every
copy says the same thing, which is the part a person doing it by hand gets
wrong.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Each file with the pattern that finds its version strings. Every pattern
# must match at least once — a file that gets restructured out from under
# one of these should fail the test, not silently stop being checked.
V = r"(\d+(?:\.\d+)+)"          # never trailing punctuation: "0.5.3." is prose

DECLARED = {
    "pyproject.toml": rf'^version = "{V}"',
    "serpentine3d/__init__.py": rf'^__version__ = "{V}"',
    "serpentine3d/ui/splash.py": rf'version: str = "{V}"',
    "packaging/macos/serp3d.spec":
        rf'(?:^\s*version|CFBundleShortVersionString"|CFBundleVersion")'
        rf'\s*[=:]\s*"{V}"',
    "packaging/macos/build-dmg.sh": rf'^VERSION="{V}"',
    # the lock pins the project's own version alongside its dependencies,
    # and CI installs with --locked, so a bump that skips it fails the
    # build rather than shipping something wrong — but it fails it on the
    # release commit, which is the worst moment to find out
    "uv.lock": rf'name = "serpentine3d"\nversion = "{V}"',
    # the download links have the version baked into the file name, so they
    # rot into 404s rather than into a stale-but-working page
    "README.md": rf'Serpentine3D-{V}-arm64\.dmg',
    "docs/getstarted/install.md": rf'Serpentine3D-{V}-arm64\.dmg',
    "website/index.html":
        rf'Serpentine3D-{V}-arm64\.dmg|version&nbsp;{V}',
}


def _found(rel: str, pattern: str) -> list[str]:
    text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
    hits = re.findall(pattern, text, re.MULTILINE)
    # alternation groups come back as tuples; keep whichever branch matched
    flat = []
    for h in hits:
        flat.extend([p for p in ([h] if isinstance(h, str) else h) if p])
    return flat


def test_every_file_that_names_the_version_agrees():
    from serpentine3d import __version__
    wrong = {}
    for rel, pattern in DECLARED.items():
        hits = _found(rel, pattern)
        assert hits, (
            f"{rel}: nothing matched /{pattern}/ — either the version moved "
            f"or this file stopped being checked. Fix the pattern.")
        odd = sorted({h for h in hits if h != __version__})
        if odd:
            wrong[rel] = odd
    assert not wrong, (
        f"serpentine3d.__version__ is {__version__!r}, but:\n"
        + "\n".join(f"  {rel}: {v}" for rel, v in sorted(wrong.items()))
        + "\n\nEvery copy has to move together, including the .dmg download "
          "links — a link naming a file the release does not contain is a "
          "404 for whoever clicks it.")


def test_the_changelog_leads_with_the_version_being_shipped():
    """The top section is either the release itself or work queued behind
    it; either way an entry for a version we are past is a mistake."""
    from serpentine3d import __version__
    heads = [ln.strip() for ln in
             open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8")
             if ln.startswith("## ")]
    assert heads, "the changelog has no version headings at all"
    top = heads[0]
    assert __version__ in top or "Unreleased" in top, (
        f"the changelog opens with {top!r}, which is neither "
        f"{__version__!r} nor an Unreleased section")


METAINFO = "packaging/linux/io.github.chisomobanzi.Serpentine3D.metainfo.xml"


def test_the_store_listing_offers_the_version_being_shipped():
    """Linux app stores (the Snap Store behind Ubuntu's App Center, and
    Flathub) take the release list from the AppStream metainfo, newest
    first. It is the one place a release has to *add* a line rather than
    change one, so a bump that skips it leaves the store page offering the
    previous version, under the previous date."""
    import xml.etree.ElementTree as ET
    from serpentine3d import __version__
    releases = ET.parse(os.path.join(ROOT, METAINFO)).findall(
        "releases/release")
    assert releases, f"{METAINFO} lists no releases"
    newest = releases[0]
    assert newest.get("version") == __version__, (
        f"{METAINFO} opens its releases with {newest.get('version')!r}, "
        f"but this is {__version__!r}: add a <release> line for it at the "
        f"top, dated as the changelog dates it")

    def key(v):
        return tuple(int(p) for p in v.split("."))
    versions = [r.get("version") for r in releases]
    assert versions == sorted(versions, key=key, reverse=True), (
        f"{METAINFO}: releases must run newest first, not {versions}")

    dated = dict(re.findall(r"^## (\d+(?:\.\d+)+) \((\d{4}-\d\d-\d\d)\)",
                            open(os.path.join(ROOT, "CHANGELOG.md"),
                                 encoding="utf-8").read(), re.M))
    wrong = {r.get("version"): (r.get("date"), dated[r.get("version")])
             for r in releases
             if r.get("version") in dated
             and r.get("date") != dated[r.get("version")]}
    assert not wrong, (
        "metainfo dates that disagree with the changelog's: "
        + ", ".join(f"{v} says {m}, changelog {c}"
                    for v, (m, c) in sorted(wrong.items())))

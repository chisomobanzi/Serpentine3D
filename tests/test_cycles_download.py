"""The Cycles renderer as a download: found, fetched, checked and unpacked.

Raytraced mode loads serpcycles from outside the wheel. These tests stand a
small fake build in for the real 80 MB one and serve it from a local HTTP
server, so they hold `serpentine3d.raytrace.download` to its promises with
no network: only the pinned file is ever unpacked, a stopped download picks
up where it left off, a damaged one is thrown away, a new version goes in
beside the old one and replaces it only when complete, and every refusal is
a sentence a person can act on.
"""
from __future__ import annotations

import hashlib
import importlib.machinery
import io
import json
import os
import sys
import tarfile
import threading
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from serpentine3d import raytrace
from serpentine3d.raytrace import download as dl

HERE_PY = f"{sys.version_info.major}.{sys.version_info.minor}"
MODULE = "_serpcycles" + importlib.machinery.EXTENSION_SUFFIXES[0]


def make_build(tmp_path, version="0.1.0", *, pythons=(HERE_PY,),
               manifest=None, extra=(), top=None):
    """A fake serpcycles download: (archive bytes, the Build that pins it).
    ``extra`` adds (name, bytes) members as they are, outside any check."""
    name = top or f"serpcycles-{version}-linux-x86_64"
    files = {
        f"{name}/serpcycles/{MODULE}": b"\x7fELF not really",
        f"{name}/lib/libcycles.so.1": b"cycles",
        f"{name}/README.txt": b"read me",
    }
    info = {"name": "serpcycles", "version": version,
            "platform": "linux-x86_64", "python": list(pythons)}
    info.update(manifest or {})
    files[f"{name}/serpcycles.json"] = json.dumps(info).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tar:
        for path, data in [*files.items(), *extra]:
            member = tarfile.TarInfo(path)
            member.size = len(data)
            member.mode = 0o755 if path.endswith(".so") else 0o644
            tar.addfile(member, io.BytesIO(data))
        link = tarfile.TarInfo(f"{name}/lib/libcycles.so")
        link.type = tarfile.SYMTYPE
        link.linkname = "libcycles.so.1"
        tar.addfile(link)
    data = buf.getvalue()
    build = dl.Build(version=version, platform="linux-x86_64",
                     sha256=hashlib.sha256(data).hexdigest(),
                     size=len(data), unpacked=1 << 20,
                     pythons=tuple(pythons))
    return data, build


Served = namedtuple("Served", "url files requests options")


@pytest.fixture
def server():
    """A local HTTP server for fake downloads. ``files[path] = bytes``;
    ``requests`` logs (path, Range header); ``options["ranges"] = False``
    makes it ignore Range and send the whole file, as some servers do."""
    files: dict = {}
    requests: list = []
    options = {"ranges": True}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            requests.append((self.path, rng))
            body = files.get(self.path)
            if body is None:
                self.send_error(404)
                return
            start = 0
            if rng and options["ranges"]:
                start = int(rng.split("=", 1)[1].split("-", 1)[0])
                self.send_response(206)
                self.send_header("Content-Range",
                                 f"bytes {start}-{len(body) - 1}/{len(body)}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(body) - start))
            self.end_headers()
            self.wfile.write(body[start:])

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever,
                              kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield Served(f"http://127.0.0.1:{httpd.server_port}", files,
                     requests, options)
    finally:
        httpd.shutdown()
        httpd.server_close()


def serve(server, data, build):
    path = f"/v{build.version}/{build.archive}"
    server.files[path] = data
    return server.url + path


# -- where it can go --

def test_linux_x86_64_with_a_new_enough_glibc_has_a_download(monkeypatch):
    monkeypatch.setattr(dl.sys, "platform", "linux")
    monkeypatch.setattr(dl.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(dl, "_glibc", lambda: (2, 39))
    build, why = dl.build_for_here()
    assert why is None
    assert build.platform == "linux-x86_64"
    assert build.archive == f"serpcycles-{build.version}-linux-x86_64.tar.xz"
    assert build.url.startswith(
        "https://github.com/chisomobanzi/serpcycles/releases/download/v")


def windows_build(version="0.2.0"):
    return dl.Build(version=version, platform="windows-x86_64",
                    sha256="ab" * 32, size=90_000_000, unpacked=200_000_000,
                    pythons=("3.10", "3.11", "3.12", "3.13", "3.14"))


def test_windows_x86_64_has_a_download_once_one_is_pinned(monkeypatch):
    monkeypatch.setitem(dl.BUILDS, "windows-x86_64", windows_build())
    monkeypatch.setattr(dl.sys, "platform", "win32")
    monkeypatch.setattr(dl.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(dl, "_python", lambda: "3.12")
    build, why = dl.build_for_here()
    assert why is None
    assert build.platform == "windows-x86_64"
    assert build.archive == "serpcycles-0.2.0-windows-x86_64.tar.xz"


def test_a_windows_python_without_a_module_is_told(monkeypatch):
    monkeypatch.setitem(dl.BUILDS, "windows-x86_64", windows_build())
    monkeypatch.setattr(dl.sys, "platform", "win32")
    monkeypatch.setattr(dl.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(dl, "_python", lambda: "3.9")
    build, why = dl.build_for_here()
    assert build is None
    assert "Python 3.9" in why


@pytest.mark.parametrize("system, machine, glibc, words", [
    ("linux", "aarch64", (2, 39), "Linux on ARM"),
    ("win32", "AMD64", None, "Windows"),
    ("win32", "ARM64", None, "Windows on ARM"),
    ("darwin", "arm64", None, "macOS"),
    ("linux", "x86_64", (2, 17), "glibc 2.28"),
    ("linux", "x86_64", None, "glibc"),
])
def test_where_there_is_no_download_it_says_so(monkeypatch, system, machine,
                                               glibc, words):
    # Windows has none until a build is pinned for it.
    monkeypatch.delitem(dl.BUILDS, "windows-x86_64", raising=False)
    if machine == "ARM64":
        monkeypatch.setitem(dl.BUILDS, "windows-x86_64", windows_build())
    monkeypatch.setattr(dl.sys, "platform", system)
    monkeypatch.setattr(dl.platform, "machine", lambda: machine)
    monkeypatch.setattr(dl, "_glibc", lambda: glibc)
    build, why = dl.build_for_here()
    assert build is None
    assert words in why


def test_a_python_without_a_module_is_told_before_any_download(monkeypatch):
    monkeypatch.setattr(dl.sys, "platform", "linux")
    monkeypatch.setattr(dl.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(dl, "_glibc", lambda: (2, 39))
    monkeypatch.setattr(dl, "_python", lambda: "3.9")
    build, why = dl.build_for_here()
    assert build is None
    assert "Python 3.9" in why


def test_the_pinned_builds_are_whole_pins():
    for build in dl.BUILDS.values():
        assert len(build.sha256) == 64
        assert int(build.sha256, 16) != 0
        assert build.size > 10_000_000
        assert build.unpacked > build.size
        assert HERE_PY in build.pythons or sys.version_info < (3, 10)


# -- whether it is there --

def test_nothing_there_offers_the_download(tmp_path):
    _, build = make_build(tmp_path)
    got = dl.status(tmp_path / "root", build)
    assert got.prefix is None
    assert got.build is build
    assert "download" in got.reason
    assert f"{build.size / 1e6:.0f} MB" in got.reason


def test_an_older_version_offers_the_new_one(tmp_path, server):
    data, old = make_build(tmp_path, "0.0.9")
    dl.install(tmp_path / "root", old, url=serve(server, data, old))
    _, new = make_build(tmp_path, "0.1.0")
    got = dl.status(tmp_path / "root", new)
    assert got.prefix is None
    assert "0.1.0" in got.reason and "0.0.9" in got.reason


# -- fetching it --

def test_download_fetches_checks_and_says_how_far(tmp_path, server):
    data, build = make_build(tmp_path)
    seen: list = []
    path = dl.download(build, tmp_path, url=serve(server, data, build),
                       progress=lambda done, total: seen.append((done, total)),
                       chunk=256)
    with open(path, "rb") as f:
        assert f.read() == data
    assert seen[-1] == (len(data), len(data))
    assert len(seen) > 1
    assert not os.path.exists(path + ".part")


def test_a_damaged_download_is_thrown_away(tmp_path, server):
    data, build = make_build(tmp_path)
    url = serve(server, data[:-1] + bytes([data[-1] ^ 1]), build)
    with pytest.raises(dl.InstallError, match="damaged"):
        dl.download(build, tmp_path, url=url)
    assert os.listdir(tmp_path) == []


def test_a_stopped_download_picks_up_where_it_left_off(tmp_path, server):
    data, build = make_build(tmp_path)
    url = serve(server, data, build)
    stop = threading.Event()

    def progress(done, total):
        if done >= len(data) // 2:
            stop.set()
    with pytest.raises(dl.Cancelled):
        dl.download(build, tmp_path, url=url, progress=progress,
                    cancel=stop, chunk=256)
    kept = os.path.getsize(tmp_path / (build.archive + ".part"))
    assert 0 < kept < len(data)

    path = dl.download(build, tmp_path, url=url, chunk=256)
    with open(path, "rb") as f:
        assert f.read() == data
    assert server.requests[-1][1] == f"bytes={kept}-"


def test_a_server_that_ignores_ranges_starts_again(tmp_path, server):
    data, build = make_build(tmp_path)
    url = serve(server, data, build)
    (tmp_path / (build.archive + ".part")).write_bytes(data[:100])
    server.options["ranges"] = False
    path = dl.download(build, tmp_path, url=url)
    with open(path, "rb") as f:
        assert f.read() == data


def test_a_connection_that_breaks_mid_body_is_picked_up_again(tmp_path,
                                                             monkeypatch):
    """http.client says some breaks with HTTPException (IncompleteRead),
    which is no OSError: those are tried again from where they stopped."""
    import http.client
    data, build = make_build(tmp_path)
    half = len(data) // 2
    asked: list = []

    class Response:
        def __init__(self, status, body, headers, then_break):
            self.status, self._body, self.headers = status, body, headers
            self._then_break = then_break

        def read(self, n):
            if not self._body:
                if self._then_break:
                    raise http.client.IncompleteRead(b"", 1)
                return b""
            out, self._body = self._body[:n], self._body[n:]
            return out

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None):
        rng = request.get_header("Range")
        asked.append(rng)
        if rng is None:
            return Response(200, data[:half], {}, True)
        start = int(rng.split("=")[1].split("-")[0])
        return Response(206, data[start:], {
            "Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}"},
            False)
    monkeypatch.setattr(dl, "urlopen", fake_urlopen)
    monkeypatch.setattr(dl, "_RETRY_PAUSE", 0)
    path = dl.download(build, tmp_path, url="https://example.invalid/x")
    with open(path, "rb") as f:
        assert f.read() == data
    assert asked == [None, f"bytes={half}-"]


def test_a_download_that_is_not_there_says_so(tmp_path, server):
    _, build = make_build(tmp_path)
    with pytest.raises(dl.InstallError, match="404"):
        dl.download(build, tmp_path, url=server.url + "/nothing.tar.xz")


def test_a_server_that_cannot_be_reached_says_so(tmp_path):
    _, build = make_build(tmp_path)
    with pytest.raises(dl.InstallError, match="reach"):
        dl.download(build, tmp_path, url="http://127.0.0.1:9/x.tar.xz",
                    attempts=1)


# -- unpacking it --

def test_unpack_puts_the_build_in_its_own_folder(tmp_path, server):
    data, build = make_build(tmp_path)
    archive = tmp_path / build.archive
    archive.write_bytes(data)
    root = tmp_path / "root"
    prefix = dl.unpack(str(archive), root, build)
    assert prefix == str(root / build.name)
    assert os.path.isfile(os.path.join(prefix, "serpcycles", MODULE))
    assert os.readlink(os.path.join(prefix, "lib", "libcycles.so")) \
        == "libcycles.so.1"
    assert sorted(os.listdir(root)) == [build.name]


@pytest.mark.parametrize("change, words", [
    ({"manifest": {"version": "0.2.0"}}, "0.2.0"),
    ({"manifest": {"platform": "linux-aarch64"}}, "linux-aarch64"),
    ({"pythons": ("3.0",)}, f"Python {HERE_PY}"),
    ({"top": "something-else"}, "something-else"),
])
def test_unpack_refuses_a_build_that_is_not_the_one_asked_for(
        tmp_path, change, words):
    data, build = make_build(tmp_path, **change)
    if "pythons" in change:
        build = build._replace(pythons=(HERE_PY,))
    archive = tmp_path / build.archive
    archive.write_bytes(data)
    root = tmp_path / "root"
    with pytest.raises(dl.InstallError, match=words):
        dl.unpack(str(archive), root, build)
    assert not root.exists() or os.listdir(root) == []


def test_unpack_refuses_paths_outside_its_folder(tmp_path):
    data, build = make_build(
        tmp_path, extra=[("serpcycles-0.1.0-linux-x86_64/../evil", b"x")])
    archive = tmp_path / build.archive
    archive.write_bytes(data)
    root = tmp_path / "root"
    with pytest.raises(dl.InstallError):
        dl.unpack(str(archive), root, build)
    assert not (tmp_path / "evil").exists()
    assert not (root / "evil").exists()
    assert not root.exists() or os.listdir(root) == []


def test_a_broken_earlier_unpack_is_replaced(tmp_path):
    data, build = make_build(tmp_path)
    root = tmp_path / "root"
    (root / build.name / "lib").mkdir(parents=True)     # half there, no json
    archive = tmp_path / build.archive
    archive.write_bytes(data)
    prefix = dl.unpack(str(archive), root, build)
    assert os.path.isfile(os.path.join(prefix, "serpcycles.json"))


def test_an_unpack_cut_short_long_ago_is_cleared_away(tmp_path):
    """Quitting mid-unpack leaves a hidden folder; the next unpack clears
    any older than an hour, and leaves a fresh one (another window may be
    unpacking into it)."""
    data, build = make_build(tmp_path)
    root = tmp_path / "root"
    old, fresh = root / ".unpack-old", root / ".unpack-fresh"
    (old / "lib").mkdir(parents=True)
    fresh.mkdir()
    two_hours_ago = os.path.getmtime(old) - 7200
    os.utime(old, (two_hours_ago, two_hours_ago))
    archive = tmp_path / build.archive
    archive.write_bytes(data)
    dl.unpack(str(archive), root, build)
    assert not old.exists()
    assert fresh.exists()


# -- the whole of it --

def test_install_leaves_the_new_version_alone_and_ready(tmp_path, server):
    data, old = make_build(tmp_path, "0.0.9")
    root = tmp_path / "root"
    dl.install(root, old, url=serve(server, data, old))
    data, new = make_build(tmp_path, "0.1.0")
    stages: list = []
    prefix = dl.install(root, new, url=serve(server, data, new),
                        progress=lambda stage, done, total:
                        stages.append(stage))
    assert prefix == str(root / new.name)
    assert dl.status(root, new).prefix == prefix
    assert sorted(os.listdir(root)) == [new.name]
    assert stages[0] == "download" and stages[-1] == "unpack"


def test_install_says_when_the_disk_is_too_full(tmp_path, server,
                                                monkeypatch):
    data, build = make_build(tmp_path)
    url = serve(server, data, build)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(dl.shutil, "disk_usage",
                        lambda path: usage(10 << 30, 10 << 30, 5 << 20))
    with pytest.raises(dl.InstallError, match="MB free"):
        dl.install(tmp_path / "root", build, url=url)
    assert server.requests == []


# -- what raytraced mode loads --

def _own_build(path):
    (path / "serpcycles").mkdir(parents=True)
    return str(path)


def test_the_env_var_wins_over_everything(tmp_path, monkeypatch, server):
    data, build = make_build(tmp_path)
    root = tmp_path / "root"
    dl.install(root, build, url=serve(server, data, build))
    mine = _own_build(tmp_path / "mine")
    monkeypatch.setattr(dl, "ROOT", str(root))
    monkeypatch.setattr(dl, "build_for_here", lambda: (build, None))
    monkeypatch.setattr(raytrace, "OWN_BUILD_DIR", _own_build(tmp_path / "own"))
    monkeypatch.setenv(raytrace.CYCLES_DIR_ENV, mine)
    assert raytrace.cycles_dir() == mine
    assert raytrace.why_unavailable() is None


def test_an_env_var_pointing_at_nothing_says_where(tmp_path, monkeypatch):
    monkeypatch.setenv(raytrace.CYCLES_DIR_ENV, str(tmp_path / "gone"))
    assert raytrace.cycles_dir() is None
    assert str(tmp_path / "gone") in raytrace.why_unavailable()
    assert not raytrace.offers_download()


def test_the_download_comes_before_a_build_of_your_own(tmp_path, monkeypatch,
                                                      server):
    data, build = make_build(tmp_path)
    root = tmp_path / "root"
    monkeypatch.delenv(raytrace.CYCLES_DIR_ENV, raising=False)
    monkeypatch.setattr(dl, "ROOT", str(root))
    monkeypatch.setattr(dl, "build_for_here", lambda: (build, None))
    own = _own_build(tmp_path / "own")
    monkeypatch.setattr(raytrace, "OWN_BUILD_DIR", own)
    assert raytrace.cycles_dir() == own
    dl.install(root, build, url=serve(server, data, build))
    assert raytrace.cycles_dir() == str(root / build.name)


def test_with_nothing_anywhere_the_download_is_offered(tmp_path, monkeypatch):
    _, build = make_build(tmp_path)
    monkeypatch.delenv(raytrace.CYCLES_DIR_ENV, raising=False)
    monkeypatch.setattr(dl, "ROOT", str(tmp_path / "root"))
    monkeypatch.setattr(dl, "build_for_here", lambda: (build, None))
    monkeypatch.setattr(raytrace, "OWN_BUILD_DIR", str(tmp_path / "own"))
    assert raytrace.cycles_dir() is None
    assert "download" in raytrace.why_unavailable()
    assert raytrace.offers_download()


def test_where_there_is_no_download_nothing_is_offered(tmp_path, monkeypatch):
    monkeypatch.delenv(raytrace.CYCLES_DIR_ENV, raising=False)
    monkeypatch.setattr(dl, "ROOT", str(tmp_path / "root"))
    monkeypatch.setattr(dl, "build_for_here",
                        lambda: (None, "No download for Windows yet."))
    monkeypatch.setattr(raytrace, "OWN_BUILD_DIR", str(tmp_path / "own"))
    assert raytrace.why_unavailable() == "No download for Windows yet."
    assert not raytrace.offers_download()

"""The Cycles renderer as a download: which build, whether it is here, and
fetching it.

Raytraced mode renders with serpcycles (our Cycles binding,
github.com/chisomobanzi/serpcycles), which lives outside the wheel: about
90 MB that only people who use the mode should have to fetch. This version
of Serpentine works with one build of it, pinned below by version and
SHA-256, so the only file it will ever unpack is that one, wherever it came
from (SERP3D_CYCLES_URL fetches it from somewhere else, as QA does).

A download picks up where it stopped, a damaged one is thrown away, and the
archive is unpacked into a hidden folder and moved into place only once its
manifest says it is the build asked for, with a module for this Python.
Nothing here touches Qt: a dialog runs ``install`` on a thread and follows
it through ``progress`` and ``cancel``.
"""
from __future__ import annotations

import hashlib
import http.client
import importlib.machinery
import json
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import time
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPO = "chisomobanzi/serpcycles"
URL_ENV = "SERP3D_CYCLES_URL"
#: Where downloads go, one folder per version.
ROOT = os.path.join(os.path.expanduser("~"), ".serpentine3d", "serpcycles")
#: The oldest glibc the Linux build runs on.
MIN_GLIBC = (2, 28)
# Room to leave once it is unpacked: a download never fills the disk.
_SPARE = 64 << 20
# Seconds between tries of a download that broke off.
_RETRY_PAUSE = 2
# A hidden unpack folder this old was left by a quit, not another window.
_STALE_UNPACK = 3600
# tarfile's own guard against paths and links that leave the folder, where
# this Python has it (3.12, and 3.10.12 and 3.11.4 onwards).
_FILTER = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}


class InstallError(RuntimeError):
    """A download or unpack that failed, said as a sentence for a person."""


class Cancelled(Exception):
    """Stopped on request. What was fetched is kept for next time."""


class Build(NamedTuple):
    """One serpcycles download: its version and platform, the SHA-256 and
    size of the archive, the bytes it takes unpacked, and the Pythons it has
    a module for."""
    version: str
    platform: str
    sha256: str
    size: int
    unpacked: int
    pythons: tuple[str, ...]

    @property
    def name(self) -> str:
        return f"serpcycles-{self.version}-{self.platform}"

    @property
    def archive(self) -> str:
        return f"{self.name}.tar.xz"

    @property
    def url(self) -> str:
        return (os.environ.get(URL_ENV)
                or f"https://github.com/{REPO}/releases/download/"
                   f"v{self.version}/{self.archive}")


#: The builds this version of Serpentine works with, by platform.
BUILDS = {
    "linux-x86_64": Build(
        version="0.2.0", platform="linux-x86_64",
        sha256="89c98de3ebe113a8db8a384fbb9e5585"
               "dccf0be96493dd69e2bf36a61887947c",
        size=91_728_640, unpacked=214_636_272,
        pythons=("3.10", "3.11", "3.12", "3.13", "3.14")),
    "windows-x86_64": Build(
        version="0.2.0", platform="windows-x86_64",
        sha256="26f1391ec04b451361e632ffb04212ed"
               "bb07b2a6f0fa48d7cf2146cb9b0d226a",
        size=83_553_136, unpacked=195_992_222,
        pythons=("3.10", "3.11", "3.12", "3.13", "3.14")),
}


class Status(NamedTuple):
    """What is here. ``prefix``: a build ready to load, or None. ``build``:
    the download for this computer, or None when there is none.
    ``reason``: why there is nothing to load, as a sentence."""
    prefix: str | None
    build: Build | None
    reason: str | None


def _python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def _glibc() -> tuple[int, ...] | None:
    """The C library's version, or None when it is not glibc."""
    lib, version = platform.libc_ver()
    if lib != "glibc" or not version:
        return None
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return None


def build_for_here() -> tuple[Build | None, str | None]:
    """The build for this computer, or None and why there is none."""
    none = "The Cycles renderer has no download for {} yet."
    machine = platform.machine().lower()
    arm = machine in ("aarch64", "arm64")
    x86_64 = machine in ("x86_64", "amd64")
    if sys.platform == "win32":
        if not x86_64:
            return None, none.format(
                "Windows on ARM" if arm else f"Windows on {machine}")
        system = "Windows"
        build = BUILDS.get("windows-x86_64")
    elif sys.platform == "darwin":
        return None, none.format("macOS")
    elif sys.platform.startswith("linux"):
        if arm:
            return None, none.format("Linux on ARM")
        if not x86_64:
            return None, none.format(f"Linux on {machine}")
        glibc = _glibc()
        want = ".".join(map(str, MIN_GLIBC))
        if glibc is None:
            return None, (f"The Cycles renderer needs a Linux with glibc "
                          f"{want} or newer.")
        if glibc < MIN_GLIBC:
            return None, (f"The Cycles renderer needs glibc {want} or newer; "
                          f"this system has {'.'.join(map(str, glibc))}.")
        system = "Linux"
        build = BUILDS.get("linux-x86_64")
    else:
        return None, none.format(sys.platform)
    if build is None:
        return None, none.format(system)
    if _python() not in build.pythons:
        return None, (f"The Cycles renderer has no module for Python "
                      f"{_python()} (it has {build.pythons[0]} to "
                      f"{build.pythons[-1]}).")
    return build, None


def check(prefix: str, build: Build) -> None:
    """InstallError unless ``prefix`` holds ``build`` with a module for
    this Python."""
    try:
        with open(os.path.join(prefix, "serpcycles.json"),
                  encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError) as exc:
        raise InstallError(f"No readable serpcycles.json in {prefix}.") \
            from exc
    want = {"name": "serpcycles", "version": build.version,
            "platform": build.platform}
    for key, value in want.items():
        if info.get(key) != value:
            raise InstallError(f"The Cycles renderer in {prefix} has "
                               f"{key} {info.get(key)!r}, not {value!r}.")
    module = os.path.join(prefix, "serpcycles", "_serpcycles"
                          + importlib.machinery.EXTENSION_SUFFIXES[0])
    if _python() not in info.get("python", ()) or not os.path.isfile(module):
        raise InstallError(f"The Cycles renderer in {prefix} has no module "
                           f"for Python {_python()}.")


def _versions(root: str, platform_tag: str) -> list[str]:
    """The versions unpacked in ``root`` for this platform."""
    head, tail = "serpcycles-", f"-{platform_tag}"
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sorted(n[len(head):-len(tail)] for n in names
                  if n.startswith(head) and n.endswith(tail)
                  and os.path.isdir(os.path.join(root, n)))


def status(root=None, build: Build | None = None) -> Status:
    """Whether the pinned build is unpacked in ``root`` (default ROOT).
    ``build`` stands in for the one for this computer."""
    if build is None:
        build, why = build_for_here()
        if build is None:
            return Status(None, None, why)
    root = os.fspath(root or ROOT)
    prefix = os.path.join(root, build.name)
    try:
        check(prefix, build)
        return Status(prefix, build, None)
    except InstallError:
        pass
    size = f"{build.size / 1e6:.0f} MB"
    older = [v for v in _versions(root, build.platform)
             if v != build.version]
    if older:
        return Status(None, build, (
            f"Raytraced mode needs version {build.version} of the Cycles "
            f"renderer, a {size} download ({', '.join(older)} is here)."))
    return Status(None, build, ("Raytraced mode needs the Cycles renderer, "
                                f"a separate {size} download."))


# -- fetching --

def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class _Again(Exception):
    """A try that broke off and may be picked up again."""


def _fetch(url, part, size, progress, cancel, chunk, timeout):
    """Bring ``part`` up to ``size`` bytes from ``url``, from where it
    stopped when the server allows."""
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > size:
        os.remove(part)
        have = 0
    if have == size:
        return
    headers = {"User-Agent": "Serpentine3D-cycles-download"}
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        resp = urlopen(Request(url, headers=headers),
                       timeout=timeout)
    except HTTPError as exc:
        if exc.code == 416 and have:        # what is kept is no use to it
            os.remove(part)
            raise _Again(f"HTTP {exc.code}") from exc
        if exc.code >= 500:
            raise _Again(f"HTTP {exc.code}") from exc
        raise InstallError(f"The download is not there (HTTP {exc.code}): "
                           f"{url}") from exc
    except (URLError, OSError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        raise _Again(f"could not reach {urlsplit(url).hostname}: {reason}") \
            from exc
    with resp:
        if have and (resp.status != 206 or not resp.headers.get(
                "Content-Range", "").startswith(f"bytes {have}-")):
            have = 0                        # it sent the whole file again
        done = have
        if not have:
            open(part, "wb").close()        # starting over: empty it
        with open(part, "ab") as out:
            if progress is not None:
                progress(done, size)
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                try:
                    data = resp.read(chunk)
                except (OSError, http.client.HTTPException) as exc:
                    raise _Again(f"it broke off: {exc!r}") from exc
                if not data:
                    break
                done += len(data)
                if done > size:
                    out.close()
                    os.remove(part)
                    raise InstallError("The download was damaged (it is "
                                       "bigger than it should be), so it "
                                       "was thrown away. Try again.")
                out.write(data)
                if progress is not None:
                    progress(done, size)
    if done < size:
        raise _Again(f"it stopped at {done} of {size} bytes")


def download(build: Build, folder, *, url: str | None = None, progress=None,
             cancel=None, chunk: int = 1 << 20, attempts: int = 3,
             timeout: float = 30) -> str:
    """Fetch ``build``'s archive into ``folder`` and check it: the path of
    the checked archive. A ``.part`` file left by an earlier try is picked
    up where it stopped, and a break in the middle is tried again
    ``attempts`` times in all. ``progress(done, total)`` hears each chunk;
    ``cancel`` (a threading.Event) stops it with Cancelled, keeping what
    came. InstallError when it cannot be fetched or does not check out."""
    folder = os.fspath(folder)
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, build.archive)
    if os.path.exists(final):
        if _sha256(final) == build.sha256:
            return final                    # fetched before, not unpacked
        os.remove(final)
    part = final + ".part"
    url = url or build.url
    for attempt in range(attempts):
        try:
            _fetch(url, part, build.size, progress, cancel, chunk, timeout)
            break
        except _Again as exc:
            if attempt == attempts - 1:
                raise InstallError(f"The download did not finish: {exc}.") \
                    from exc
            if cancel is not None:
                if cancel.wait(_RETRY_PAUSE):
                    raise Cancelled() from exc
            else:
                time.sleep(_RETRY_PAUSE)
    if _sha256(part) != build.sha256:
        os.remove(part)
        raise InstallError("The download was damaged (its SHA-256 does not "
                           "match), so it was thrown away. Try again.")
    os.replace(part, final)
    return final


# -- unpacking --

class _Counting:
    """A file read through once, telling ``seen`` how far."""

    def __init__(self, f, seen):
        self._f = f
        self._seen = seen
        self.done = 0

    def read(self, n=-1):
        data = self._f.read(n)
        self.done += len(data)
        if self._seen is not None:
            self._seen(self.done)
        return data


def _check_member(member: tarfile.TarInfo, top: str) -> None:
    name = member.name
    parts = name.replace("\\", "/").split("/")
    if name.startswith(("/", "\\")) or ".." in parts or parts[0] != top:
        raise InstallError(f"The download holds {name}, outside {top}.")
    if member.issym():
        target = os.path.normpath(os.path.join(os.path.dirname(name),
                                               member.linkname))
        if (os.path.isabs(member.linkname)
                or not target.startswith(top + os.sep)):
            raise InstallError(f"The download links {name} outside {top}.")
    elif not (member.isfile() or member.isdir()):
        raise InstallError(f"The download holds {name}, which is not a "
                           "file, folder or link.")


def _clear_stale_unpacks(root: str) -> None:
    """Hidden unpack folders left by a quit in the middle (up to 210 MB
    each). A fresh one may be another window's, so only old ones go."""
    now = time.time()
    for name in os.listdir(root):
        path = os.path.join(root, name)
        try:
            stale = (name.startswith(".unpack-") and os.path.isdir(path)
                     and now - os.path.getmtime(path) > _STALE_UNPACK)
        except OSError:
            continue
        if stale:
            shutil.rmtree(path, ignore_errors=True)


def unpack(archive: str, root, build: Build, *, progress=None,
           cancel=None) -> str:
    """Unpack a checked archive into ``root``/``build.name``: the prefix.
    It goes into a hidden folder first and moves into place only once its
    manifest checks out, so a half-unpacked build never looks whole.
    ``progress(done, total)`` counts the archive's bytes read."""
    root = os.fspath(root)
    os.makedirs(root, exist_ok=True)
    _clear_stale_unpacks(root)
    total = os.path.getsize(archive)
    seen = None if progress is None else (lambda done: progress(done, total))
    tmp = tempfile.mkdtemp(prefix=".unpack-", dir=root)
    try:
        with open(archive, "rb") as raw, tarfile.open(
                fileobj=_Counting(raw, seen), mode="r|xz") as tar:
            for member in tar:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                _check_member(member, build.name)
                tar.extract(member, tmp, **_FILTER)
        got = sorted(os.listdir(tmp))
        if got != [build.name]:
            raise InstallError(f"The download holds {', '.join(got)}, not "
                               f"{build.name}.")
        check(os.path.join(tmp, build.name), build)
        dest = os.path.join(root, build.name)
        if os.path.islink(dest):
            os.remove(dest)
        elif os.path.exists(dest):
            shutil.rmtree(dest)             # a broken earlier unpack
        os.replace(os.path.join(tmp, build.name), dest)
        return dest
    except (tarfile.TarError, EOFError) as exc:
        raise InstallError(f"The download could not be unpacked: {exc}") \
            from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(root=None, build: Build | None = None, *, url: str | None = None,
            progress=None, cancel=None) -> str:
    """Download, check and unpack the build for this computer into ``root``
    (default ROOT), then remove its other versions there: the prefix to
    load. ``progress(stage, done, total)`` with stage "download", then
    "unpack"; ``cancel`` as for ``download``."""
    if build is None:
        build, why = build_for_here()
        if build is None:
            raise InstallError(why)
    root = os.fspath(root or ROOT)
    os.makedirs(root, exist_ok=True)
    need = build.size + build.unpacked + _SPARE
    free = shutil.disk_usage(root).free
    if free < need:
        raise InstallError(f"The Cycles renderer needs {need / 1e6:.0f} MB "
                           f"free in {root}; there is {free / 1e6:.0f} MB "
                           "free.")

    def stage(name):
        if progress is None:
            return None
        return lambda done, total: progress(name, done, total)
    archive = download(build, root, url=url, progress=stage("download"),
                       cancel=cancel)
    prefix = unpack(archive, root, build, progress=stage("unpack"),
                    cancel=cancel)
    os.remove(archive)
    for version in _versions(root, build.platform):
        if version != build.version:
            shutil.rmtree(os.path.join(
                root, f"serpcycles-{version}-{build.platform}"),
                ignore_errors=True)
    return prefix

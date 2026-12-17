"""A Windows upgrade starts from an empty bundle, and a failing self-test
stops the Windows build (#261).

0.17.0 installed over 0.16.1 opened and saved no .3dm ("'Layer' object
has no attribute 'IsVisible'"). Inno Setup only adds and overwrites, so the
upgrade kept 0.16.1's files: rhino3dm 8's _rhino3dm.cp312-win_amd64.pyd
stayed beside 9.2.0's _rhino3dm.pyd, Windows Python tries the tagged name
first, and the reader ported to 9 ran on 8. 0.16.1 had worked over 0.16.0
the same way, by luck: there 8's module was the one it wanted.

The build's self-test could not have seen it, since it runs on a fresh
dist folder. Nor did the Windows build check the self-test at all:
PowerShell does not wait for a windowed program, the entry script dropped
main()'s exit code, and the report was read before it was written, so the
installer was compiled whatever the self-test said.
"""

import re
import runpy
from pathlib import Path

import pytest

import serpentine3d.launcher

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = ROOT / "packaging" / "windows"
WORKFLOW = ROOT / ".github" / "workflows" / "build-windows.yml"


def _section(iss: str, name: str) -> list[str]:
    lines, inside = [], False
    for line in iss.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            inside = stripped.lower() == f"[{name.lower()}]"
            continue
        if inside and stripped and not stripped.startswith(";"):
            lines.append(stripped)
    return lines


def test_every_install_clears_the_last_versions_bundle():
    iss = (WINDOWS / "installer.iss").read_text()
    wiped = [line for line in _section(iss, "InstallDelete")
             if re.search(r'Type:\s*filesandordirs;\s*Name:\s*"\{app\}\\_internal"',
                          line, re.IGNORECASE)]
    assert wiped, (
        "installer.iss must delete {app}\\_internal before it installs, or "
        "an upgrade keeps the last version's modules beside the new ones")


@pytest.mark.parametrize("platform", ["windows", "macos"])
def test_the_entry_script_exits_with_mains_code(platform, monkeypatch):
    """--selftest returns 1 when it fails; the bundle has to exit 1."""
    monkeypatch.setattr(serpentine3d.launcher, "main", lambda: 3)
    entry = ROOT / "packaging" / platform / "serp3d_entry.py"
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(entry), run_name="__main__")
    assert exited.value.code == 3


def test_the_windows_build_waits_for_the_selftest_and_reads_its_report():
    build = (WINDOWS / "build-installer.ps1").read_text()
    assert "selftest.ps1" in build, (
        "build-installer.ps1 must run the bundle's self-test through "
        "selftest.ps1")
    check = (WINDOWS / "selftest.ps1").read_text()
    code = "\n".join(line for line in check.splitlines()
                     if not line.lstrip().startswith("#"))
    run = re.search(r"^\$\w+ = Start-Process\b.*$", code, re.MULTILINE)
    assert run and "-Wait" in run.group(0), (
        "a windowed exe run with & is not waited for; Start-Process -Wait is")
    assert -1 < code.find("Remove-Item $report") < run.start(), (
        "the last run's report has to go first, or it can pass for this one")
    assert '"SELFTEST OK"' in code, "the report has to say SELFTEST OK"


def test_the_windows_build_installs_over_the_last_release():
    """The self-test on dist\\ never sees what an upgrade leaves behind."""
    workflow = WORKFLOW.read_text()
    step = workflow.split("- name: Install over the last release", 1)
    assert len(step) == 2, "build-windows.yml has no upgrade step"
    body = step[1].split("\n      - name:", 1)[0]
    assert "gh release download" in body
    assert "/VERYSILENT" in body
    last = body.find(r"$env:RUNNER_TEMP\last\Serpentine3D-Setup-x86_64.exe")
    this = body.find(r"packaging\windows\Output\Serpentine3D-Setup-x86_64.exe")
    assert -1 < last < this, "the last release, then this one over it"
    assert "selftest.ps1" in body, "the installed copy has to be self-tested"
    assert workflow.find("- name: Install over the last release") < \
        workflow.find("- name: Upload installer artifact"), (
        "an installer that fails over the last release must not ship")

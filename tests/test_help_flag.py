"""``--help`` on the entry points people actually run.

It is the first thing anyone types at a command they have just installed,
and each of them used to do something else with it: ``serp3d --help``
opened the whole app, ``serp3d-batch --help`` went looking for a script
called "--help", and ``serp3d-mcp --help`` started the server and sat
waiting for an assistant to talk to it.
"""

import os
import re
import subprocess
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _launch(argv):
    """Run the launcher in its own interpreter, as a real `serp3d` would
    be, and report what it printed and which heavy modules it loaded."""
    code = (
        "import sys, serpentine3d.launcher as L;"
        f"sys.argv = {argv!r};"
        "rc = L.main();"
        "heavy = [m for m in ('PySide6.QtWidgets', 'OCP', 'serpentine3d.app')"
        " if m in sys.modules];"
        "print('rc', rc);"
        "print('heavy', heavy)"
    )
    return subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, timeout=120, check=False)


def test_the_launcher_prints_help_instead_of_opening_the_app():
    out = _launch(["serp3d", "--help"])
    assert out.returncode == 0, out.stderr
    assert "rc 0" in out.stdout
    assert "heavy []" in out.stdout, (
        f"--help loaded the app instead of answering: {out.stdout}")
    assert "usage: serp3d" in out.stdout
    for flag in ("--version", "--mcp", "--selftest", "replay",
                 "serp3d-batch", "serp3d-mcp"):
        assert flag in out.stdout, f"the help never mentions {flag}"


def test_the_short_form_works_too():
    out = _launch(["serp3d", "-h"])
    assert out.returncode == 0, out.stderr
    assert "usage: serp3d" in out.stdout
    assert "heavy []" in out.stdout


def test_replay_keeps_its_own_help():
    """`serp3d replay --help` belongs to replay, which has options of its
    own; the launcher's summary must not answer for it."""
    out = _launch(["serp3d", "replay", "--help"])
    assert out.returncode == 0, out.stderr
    assert "journal" in out.stdout and "--check" in out.stdout
    assert "usage: serp3d [" not in out.stdout


def test_batch_prints_its_usage(capsys):
    from serpentine3d import batch
    assert batch.main(["--help"]) == 0
    assert "serp3d-batch script.py" in capsys.readouterr().out


def test_a_scripts_own_help_flag_reaches_the_script(tmp_path, capsys):
    """After the script's name, arguments are the script's, --help too."""
    from serpentine3d import batch
    script = tmp_path / "s.py"
    script.write_text("print('script got', args)\n")
    assert batch.main([str(script), "--help"]) == 0
    assert "script got ['--help']" in capsys.readouterr().out


def test_the_mcp_server_prints_help_instead_of_serving(capsys, monkeypatch):
    from serpentine3d.mcp_server import server

    def serve():
        raise AssertionError("--help started the MCP server")
    monkeypatch.setattr(server.mcp, "run", serve)
    monkeypatch.setattr(sys, "argv", ["serp3d-mcp", "--help"])
    assert server.main() == 0
    out = capsys.readouterr().out
    assert "usage: serp3d-mcp" in out
    assert "claude mcp add" in out


def test_every_console_script_answers_help():
    """The same rule as --version: a flag that works on some entry points
    and not others can't be trusted on any."""
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        scripts = tomllib.load(fh)["project"]["scripts"]
    modules = {re.sub(r":.*", "", t) for t in scripts.values()}
    for mod in sorted(modules):
        with open(os.path.join(ROOT, mod.replace(".", "/") + ".py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        assert '"--help"' in src, (
            f"{mod} backs a console script but has no --help")

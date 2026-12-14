"""The packaged selftest writes a Rhino file and reads it back (#256).

0.16.0's Windows and macOS installers were built against rhino3dm 9.2.0,
whose API is not 8's, and opened no .3dm at all ("'ObjectAttributes'
object has no attribute 'ActiveSpace'"). Each build runs `--selftest` on
the finished bundle and stops if it fails, but the selftest never touched
a Rhino file, so both installers shipped. Now it does, and a broken reader
fails the build instead.
"""

import tempfile

from serpentine3d import app
from serpentine3d.fileio import rhino


def _report(tmp_path):
    return (tmp_path / "serp3d-selftest.txt").read_text(encoding="utf-8")


def test_the_selftest_round_trips_a_rhino_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert app._selftest() == 0, _report(tmp_path)
    report = _report(tmp_path)
    assert "3dm: rhino3dm " in report
    assert "SELFTEST OK" in report


def test_a_rhino_reader_that_cannot_read_fails_the_selftest(tmp_path,
                                                            monkeypatch):
    """What rhino3dm 9 did to every file: the first object's attributes
    lack something the reader asks for."""
    def no_active_space(attrs):
        raise AttributeError("'rhino3dm._rhino3dm.ObjectAttributes' object "
                             "has no attribute 'ActiveSpace'")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(rhino, "on_a_page", no_active_space)
    assert app._selftest() == 1
    report = _report(tmp_path)
    assert "SELFTEST FAILED" in report
    assert "ActiveSpace" in report

"""When no window can open, say so instead of running unseen.

Qt falls back to its offscreen platform when it cannot use the display:
a missing X11 library, or no DISPLAY at all (over SSH, say). The app then
ran as normal with nothing on screen, and launched from a dock it looked
as if it had never started. The launcher now stops with a message unless
offscreen was asked for, which every headless use of the app does.
"""

from __future__ import annotations

import inspect

from serpentine3d import launcher
from serpentine3d.launcher import _refuse_an_unseen_start


class FakeApp:
    def __init__(self, platform):
        self._platform = platform

    def platformName(self):
        return self._platform


def test_falling_back_to_offscreen_stops_with_a_message(capsys):
    got = _refuse_an_unseen_start(FakeApp("offscreen"),
                                  {"DISPLAY": ":0"}, ["serp3d"])
    assert got == 1
    err = capsys.readouterr().err
    assert "offscreen" in err and "QT_QPA_PLATFORM=offscreen" in err
    assert "libxcb-cursor0" in err


def test_no_display_at_all_is_named(capsys):
    _refuse_an_unseen_start(FakeApp("offscreen"), {}, ["serp3d"])
    assert "DISPLAY" in capsys.readouterr().err


def test_offscreen_asked_for_runs():
    assert _refuse_an_unseen_start(FakeApp("offscreen"),
                                   {"QT_QPA_PLATFORM": "offscreen"},
                                   ["serp3d"]) is None


def test_the_platform_argument_counts_as_asking():
    assert _refuse_an_unseen_start(FakeApp("minimal"), {},
                                   ["serp3d", "-platform", "minimal"]) is None


def test_a_real_display_runs():
    for platform in ("xcb", "wayland"):
        assert _refuse_an_unseen_start(FakeApp(platform), {},
                                       ["serp3d"]) is None


def test_no_display_at_all_stops_before_qt_starts(capsys):
    # Qt's x86_64 build aborts on this instead of falling back, so the
    # launcher asks before there is a QApplication to abort in.
    assert _refuse_an_unseen_start(None, {}, ["serp3d"], "linux") == 1
    assert "DISPLAY nor WAYLAND_DISPLAY" in capsys.readouterr().err


def test_a_display_lets_qt_start():
    for env in ({"DISPLAY": ":0"}, {"WAYLAND_DISPLAY": "wayland-0"},
                {"WAYLAND_SOCKET": "3"}):
        assert _refuse_an_unseen_start(None, env, ["serp3d"], "linux") is None


def test_only_linux_has_display_variables():
    for system in ("darwin", "win32"):
        assert _refuse_an_unseen_start(None, {}, ["serp3d"], system) is None


def test_the_launcher_checks_before_and_as_soon_as_qt_has_chosen():
    src = inspect.getsource(launcher.main)
    made = src.index("QApplication(")
    before = src.index("_refuse_an_unseen_start(None")
    after = src.index("_refuse_an_unseen_start(app")
    assert before < made < after < src.index("match_pyopengl_to_qt()")

"""3Dconnexion SpaceMouse navigation.

Four sources, no third-party dependencies:

1. **spacenavd** (POSIX, preferred): speaks the FreeSpacenav daemon's
   socket protocol directly (``/var/run/spnav.sock``, override with the
   ``SPNAV_SOCKET`` env var). Display-server agnostic — works on X11
   and Wayland — and inherits the daemon's calibration and deadzones.
2. **evdev fallback** (Linux): reads the kernel input device straight
   from ``/dev/input/eventN`` (found via ``/proc/bus/input/devices``)
   using only the stdlib. Needs read access to the device node (usually
   the ``input`` group).
3. **raw USB HID** (Windows, no vendor driver): the bare form Windows
   presents the device in, where neither of the above exists.
   :func:`parse_hid_report` turns one input report -- six axes in one
   report, or three translation and three rotation axes in two -- into
   spacenavd-style motion and
   :meth:`SpaceMouseNavigator.feed_hid_report` applies it. A host
   often offers several devices with that same HID usage and only one
   of them carries the gestures, so this route is a :class:`_HidFanOut`
   over every candidate rather than a bet on the first enumerated.
4. **3Dconnexion SDK** (Windows, 3DxWare installed): the vendor driver
   claims the device for itself, so the HID path above goes silent and
   motion comes back as 3DxWare event buffers instead.
   :func:`parse_sdk_event` turns one buffer into spacenavd-style motion
   and :meth:`SpaceMouseNavigator.feed_sdk_event` applies it.

3 and 4 are mutually exclusive -- which of them carries the gesture is
decided by whether the driver is installed, never by us -- and either
way the view moves exactly as it does on Linux. So on Windows
``_connect`` tries 4 first and falls back to 3, keeps whichever source
answered, and names the route it is on; those sources own their own
delivery and push motion in through :meth:`feed_sdk_event` /
:meth:`feed_hid_report` rather than through the ``QSocketNotifier`` 1
and 2 are read with (on Windows that only works for sockets).

1 and 2 cannot exist on Windows (no ``AF_UNIX`` socket, no
``/dev/input``) and 3 and 4 are never tried off it, so
:meth:`SpaceMouseNavigator.status` advises the route the host could
have. ``PLATFORM`` below is that host.

Mapping (turntable camera — the app has no roll):
  - slide left/right  -> pan X
  - lift up/down      -> pan Y
  - push/pull         -> zoom (push forward = zoom in)
  - tilt (pitch)      -> orbit elevation
  - twist (yaw)       -> orbit azimuth
  - roll              -> ignored
That is the default (DEFAULT_AXIS_MAP); a calibration
(``spacemouse_calibrate``) saves its own as ``spacemouse.axis_map``.
Buttons run commands (config ``spacemouse.buttons``; defaults:
0 = zoomextents, 1 = perspective). In a paper layout, slide pans the
sheet and push/pull zooms it.
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import time

from PySide6.QtCore import QObject, QSocketNotifier, QTimer

# A seam, so either host's advice can be exercised anywhere.
PLATFORM = sys.platform

SPNAV_SOCKET = os.environ.get("SPNAV_SOCKET", "/var/run/spnav.sock")

# spacenavd wire protocol: fixed 32-byte packets of 8 native int32s.
# type 0 = motion: x, y, z, rx, ry, rz, period(ms)
# type 1 = button press, type 2 = button release: data[0] = button no.
_EVENT = struct.Struct("iiiiiiii")
_FULL = 350.0                    # nominal full deflection from spacenavd

# per-event gains at sensitivity 1.0 and full deflection
_PAN_PX = 9.0
_ORBIT_PX = 7.0
_ZOOM_STEPS = 0.22

# The camera actions a SpaceMouse drives, and which incoming axis
# (spacenavd's order: x, y, z, rx, ry, rz) and which way round drives
# each: the camera is handed sign * axis. pan_x/pan_y are Camera.pan's
# dx/dy, zoom is Camera.zoom's steps, orbit_x/orbit_y are Camera.orbit's
# dx/dy. These defaults are the mapping tuned by hand against a Universal
# Receiver through spacenavd; `spacemouse.axis_map` replaces them for a
# device that arrives differently.
DEFAULT_AXIS_MAP = {"pan_x": (0, -1), "pan_y": (1, 1), "zoom": (2, 1),
                    "orbit_x": (4, 1), "orbit_y": (3, -1)}

# Calibration asks for five physical movements of the cap, which nobody
# can get wrong, and records which axis each one moves and which way:
# that is the puck's frame. (gesture, headline, hint) for each.
CALIBRATION_STEPS = (
    ("right", "Push the cap to the RIGHT", "Slide it sideways. Don't tilt it."),
    ("up", "Pull the cap straight UP", "Lift it off its base. Don't tilt it."),
    ("away", "Push the cap AWAY from you", "Slide it towards the screen."),
    ("tilt_away", "Tilt the cap AWAY from you",
     "Lean its top towards the screen."),
    ("twist_cw", "Twist the cap CLOCKWISE",
     "Clockwise as on a clock, looking down on the puck."),
)

# What each camera action follows in camera mode, where the cap flies the
# view: (gesture, sign). Measured on the Camera: pan dx > 0 slides the
# model right and dy > 0 slides it down; zoom > 0 comes closer; orbit
# dx > 0 swings the model's near side right; orbit dy > 0 tips its top
# towards you. So pushing right moves the eye right and the model left;
# pulling up raises the eye; pushing away flies forward; tilting away
# looks down; twisting clockwise turns the eye clockwise round the model.
# Model mode, where the cap holds the model, is every one turned round.
_CAMERA_MODE = {"pan_x": ("right", -1), "pan_y": ("up", 1),
                "zoom": ("away", 1), "orbit_x": ("twist_cw", 1),
                "orbit_y": ("tilt_away", 1)}
_FLIPS = {"pan": ("pan_x", "pan_y"), "zoom": ("zoom",),
          "orbit": ("orbit_x", "orbit_y")}

_GESTURE_MIN = 2 * _FULL     # summed deflection a gesture needs
_GESTURE_SHARE = 0.6         # of the movement of its kind, on its main axis

# A push slides the cap (x, y, z); a tilt or a twist turns it (rx, ry, rz).
# A hand that tilts pushes the cap down as well, by half as much on a real
# puck, so each movement is judged only on the axes of its own kind.
SLIDES, TURNS = (0, 1, 2), (3, 4, 5)
GESTURE_AXES = {"right": SLIDES, "up": SLIDES, "away": SLIDES,
                "tilt_away": TURNS, "twist_cw": TURNS}


def solve_gesture(samples, axes=(0, 1, 2, 3, 4, 5)):
    """The axis a held gesture moved most, and which way: (axis, sign).

    Only ``axes`` are considered. The sign is the summed signed value on
    the winning axis, not the last packet, so the cap springing back past
    centre as it is let go does not flip it. None when there was too
    little movement, or when it was split between axes (a tilt that was
    half a twist).
    """
    mag = {i: sum(abs(s[i]) for s in samples) for i in axes}
    axis = max(mag, key=mag.__getitem__)
    if mag[axis] < _GESTURE_MIN or mag[axis] < _GESTURE_SHARE * sum(mag.values()):
        return None
    return axis, (1 if sum(s[axis] for s in samples) > 0 else -1)


def solve_frame(gestures):
    """{gesture: samples} from a calibration, as (frame, problems).

    The frame is {gesture: (axis, sign)}, what this puck reports for each
    movement. It is None unless every step was clear and no two steps
    moved the same axis; the problems name the steps that were not.
    """
    frame, problems, by_axis = {}, [], {}
    for gesture, _headline, _hint in CALIBRATION_STEPS:
        got = solve_gesture(gestures.get(gesture, []), GESTURE_AXES[gesture])
        if got is None:
            problems.append(f"{gesture}: no clear movement along one axis")
            continue
        frame[gesture] = got
        by_axis.setdefault(got[0], []).append(gesture)
    for gestures_on_axis in by_axis.values():
        if len(gestures_on_axis) > 1:
            problems.append(
                f"{' and '.join(gestures_on_axis)} moved the same axis")
    return (None if problems else frame), problems


def mapping_for(frame, mode="camera", flip=()):
    """The axis map for a puck's frame: the cap flies the camera or holds
    the model (``mode``), and any of "pan", "zoom", "orbit" in ``flip``
    turned round on top."""
    out = {}
    for action, (gesture, sign) in _CAMERA_MODE.items():
        axis, moved = frame[gesture]
        k = sign * moved * (-1 if mode == "model" else 1)
        if any(action in _FLIPS[f] for f in flip):
            k = -k
        out[action] = (axis, k)
    return out


_DIAL_TIMEOUT = 0.5   # seconds; a daemon that is there answers at once

# Raw device axis order/signs -> spacenavd's (x, y, z, rx, ry, rz).
# Calibrated against real hardware; shared by the evdev and the Windows
# HID readers, which both see the same raw axes.
_RAW_ORDER = (0, 2, 1, 3, 5, 4)
_RAW_SIGN = (1, -1, -1, 1, -1, -1)

# A SpaceMouse USB HID input report: ID byte then int16 LE axes, either
# three of them (7 bytes) or six (13 bytes). Those axes already deflect
# to about +-_FULL, so unlike the evdev ones (+-500) they need no
# rescaling.
_HID_REPORT3 = struct.Struct("<Bhhh")
_HID_REPORT6 = struct.Struct("<Bhhhhhh")
# Split form: which raw axis report ID 1 and ID 2 each start at.
_HID_AXIS_BASE = {1: 0, 2: 3}


def _hid_report_form(data: bytes):
    """The layout of one HID input report as (struct, first raw axis).

    None for anything that is not motion (a button or feature report,
    or a runt). The device decides this, not us; the two forms are:

    - **combined**: report ID 1, 13 bytes -- all six raw axes at once.
      Many devices send only this, the Universal Receiver among them.
    - **split**: report ID 1, 7 bytes -- raw axes 0-2 (translation);
      report ID 2, 7 bytes -- raw axes 3-5 (rotation).

    Report ID 1 serves both, so its form follows the report's length.
    """
    if len(data) >= _HID_REPORT6.size and data[0] == 1:
        return _HID_REPORT6, 0
    if len(data) >= _HID_REPORT3.size and data[0] in _HID_AXIS_BASE:
        return _HID_REPORT3, _HID_AXIS_BASE[data[0]]
    return None


def parse_hid_report(data: bytes) -> list[float] | None:
    """One raw USB HID input report as spacenavd-style motion, or None.

    Pure and platform-independent: no device, no Windows calls. None for
    a runt report or anything that is not motion (see
    :func:`_hid_report_form`).
    """
    form = _hid_report_form(data)
    if form is None:
        return None
    report, first_axis = form
    motion = [0.0] * 6
    for offset, value in enumerate(report.unpack_from(data)[1:]):
        raw = first_axis + offset
        motion[_RAW_ORDER[raw]] = value * _RAW_SIGN[raw]
    return motion


# A 3Dconnexion SDK (3DxWare) event buffer: signed native int32 words,
# word 0 the event type (2 = motion, other types carry no motion) and
# words 5..10 the six axes TX, TY, TZ, RX, RY, RZ, which begin at byte
# offset 20. Measured on a Universal Receiver; every other word is an
# unrelated field. The axes are in the same right-handed frame
# spacenavd reports in, so they are already its (x, y, z, rx, ry, rz) --
# no reordering, no sign changes, no rescaling here.
_SDK_MOTION = 2
_SDK_TYPE = struct.Struct("i")
_SDK_AXES = struct.Struct("6i")
_SDK_AXES_OFF = 5 * _SDK_TYPE.size      # word 5 -> byte 20


def parse_sdk_event(data: bytes) -> list[float] | None:
    """One 3Dconnexion SDK event buffer as spacenavd-style motion, or None.

    Pure and platform-independent: no device, no siappdll, no Windows
    calls. None for a runt buffer or any event that is not motion.
    """
    if len(data) < _SDK_AXES_OFF + _SDK_AXES.size:
        return None
    if _SDK_TYPE.unpack_from(data)[0] != _SDK_MOTION:
        return None
    return [float(v) for v in _SDK_AXES.unpack_from(data, _SDK_AXES_OFF)]


def _dial_spacenavd(path: str):
    """A connected, non-blocking socket to spacenavd, or None.

    A daemon that is running but wedged, its listen queue full and nothing
    being accepted, makes a plain blocking connect wait for ever. That
    froze the whole program at launch, and again on every retry, for
    anyone whose daemon got into that state. So the connect is given a
    moment and then given up, and the program carries on without the
    SpaceMouse until the next retry.
    """
    if not hasattr(socket, "AF_UNIX") or not os.path.exists(path):
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(_DIAL_TIMEOUT)
        s.connect(path)
        s.setblocking(False)
        return s
    except OSError:                  # refused, gone, or timed out
        s.close()
        return None


def _close_hid_candidate(cand):
    """Hand one candidate's device back, whatever state it is in.

    Closing is housekeeping on a device that may already be gone --
    unplugged under us, or a handle its driver has given up on -- and a
    failure there must not strand the candidates beside it, each of
    which is an OS handle and a reader thread.
    """
    try:
        cand.close()
    except Exception:
        pass


class _HidFanOut:
    """Every SpaceMouse look-alike on the host, listened to at once.

    A Windows machine routinely offers several devices with the same HID
    usage and report length -- a Universal Receiver and the puck on its
    cable, say -- and only one of them carries the gestures. Which one
    cannot be told apart before it delivers, so the route starts them
    all and lets whichever is alive speak. Each candidate pushes only
    its own device's reports, so a report still arrives exactly once.
    """

    name = "raw HID"

    def __init__(self, nav, candidates):
        self.candidates = []
        for cand in candidates:
            try:
                cand.start(nav)
            except Exception:
                # One device that will not start -- gone, or claimed by
                # something else -- may not keep its neighbours shut:
                # it is handed back and the rest still start.
                _close_hid_candidate(cand)
                continue
            self.candidates.append(cand)

    def close(self):
        for cand in self.candidates:
            _close_hid_candidate(cand)
        self.candidates = []


class SpaceMouseNavigator(QObject):
    """Owns the event source and drives the active viewport's camera."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.cfg = window.cfg
        self.sock = None
        self._notifier = None
        self._buf = b""
        # "spacenavd" | "evdev" | "3DxWare SDK" | "raw HID" | None
        self.source = None
        self._win_source = None       # a Windows route's live source
        self.diag_until = 0.0
        self._diag_last = 0.0
        # set by a calibration while it listens: it is handed every
        # motion as [x, y, z, rx, ry, rz], and nothing else happens
        self.capture = None
        # quiet retry so plugging in later just works
        self._retry = QTimer(self)
        self._retry.setInterval(5000)
        self._retry.timeout.connect(self._connect)
        self._connect()
        if self.source is None:
            self._retry.start()

    # ------------------------------------------------------------ wiring

    def _connect(self):
        if self.source is not None:
            return
        fd = self._connect_posix()
        if fd is not None:
            # A POSIX source is a file descriptor: Qt watches it and
            # calls _read when there is something to read.
            self._notifier = QSocketNotifier(fd, QSocketNotifier.Type.Read,
                                             self)
            self._notifier.activated.connect(self._read)
        elif PLATFORM.startswith("win"):
            # A Windows source owns its own delivery instead and pushes
            # motion in through feed_sdk_event / feed_hid_report.
            self._connect_windows()
        if self.source is not None:
            self._retry.stop()

    def _connect_posix(self):
        """A readable fd for a POSIX source, or None if there is none.

        Names the route it took in ``self.source``: the daemon first,
        then the kernel device it speaks for.
        """
        s = _dial_spacenavd(SPNAV_SOCKET)
        if s is not None:
            self.sock = s
            self.source = "spacenavd"
            return s.fileno()
        fd = self._open_evdev()
        if fd is not None:
            self.source = "evdev"
        return fd

    def _connect_windows(self):
        """Look for the device on Windows; True once a route is live.

        The two routes are mutually exclusive, so the preferred one (the
        vendor SDK, which claims the device whenever 3DxWare is
        installed) is tried first and the fallback is left untouched
        when it answers. Neither is given to the QSocketNotifier above:
        each source owns its delivery and pushes motion in through
        feed_sdk_event / feed_hid_report.
        """
        for name, open_route in (("3DxWare SDK", self._open_sdk),
                                 ("raw HID", self._open_hid)):
            src = open_route()
            if src is not None:
                self._win_source = src     # keep it alive and delivering
                self.source = name
                return True
        return False

    def _open_sdk(self):
        """A live 3Dconnexion SDK source, or None without 3DxWare."""
        return self._open_win_route("open_sdk")

    def _open_hid(self):
        """A live raw USB HID source, or None if there is no such device."""
        candidates = self._hid_candidates()
        if not candidates:
            return None
        fan = _HidFanOut(self, candidates)
        if not fan.candidates:
            # None of them would start, so there is no route here. Held
            # as a live source anyway it would stop the retry timer and
            # leave the session on a dead route.
            return None
        return fan

    def _hid_candidates(self):
        """Every look-alike on this host, unopened, in enumeration order.

        The seam the raw HID route is built on: enumerating real devices
        is Win32/ctypes work, so it lives in ``spacemouse_win`` and
        nothing above here touches a handle.
        """
        return self._open_win_route("hid_candidates") or []

    def _open_win_route(self, func):
        """One of ``spacemouse_win``'s openers, or None if it cannot run.

        Everything behind these two names is a vendor DLL or a real
        device node, so a failure is a thing in the world and not a bug
        to raise through: a missing 3DxWare, a puck someone unplugged
        mid-enumeration, a driver in a mood. None of that may stop the
        app from starting, so the route simply reports itself
        unavailable and the retry timer tries again later.
        """
        if not PLATFORM.startswith("win"):
            return None
        try:
            from . import spacemouse_win
            return getattr(spacemouse_win, func)(self)
        except Exception:
            return None

    def _open_evdev(self):
        try:
            with open("/proc/bus/input/devices", encoding="utf-8") as f:
                block_name, node = "", None
                for line in f:
                    if line.startswith("N: Name="):
                        block_name = line.lower()
                    elif line.startswith("H: Handlers=") and (
                            "3dconnexion" in block_name
                            or "spacemouse" in block_name
                            or "spacenavigator" in block_name):
                        for tok in line.split("=", 1)[1].split():
                            if tok.startswith("event"):
                                node = "/dev/input/" + tok
                        if node:
                            break
            if node is None:
                return None
            self._evdev_fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
            return self._evdev_fd
        except OSError:
            return None

    def attach_socket(self, sock):
        """Test hook: drive the navigator from an existing socket."""
        self._retry.stop()
        self.sock = sock
        sock.setblocking(False)
        self.source = "spacenavd"
        self._notifier = QSocketNotifier(sock.fileno(),
                                         QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._read)

    def feed_hid_report(self, data: bytes):
        """Hook for a Windows HID source: one raw input report."""
        motion = parse_hid_report(data)
        if motion is not None:
            self._apply(motion, [])

    def feed_sdk_event(self, data: bytes, scale: float = 1.0):
        """Hook for a 3Dconnexion SDK source: one event buffer.

        3DxWare's numbers run several times larger than spacenavd's
        nominal full deflection, so a live source passes the ratio as
        ``scale`` to arrive at the same speed as the POSIX routes. The
        default of 1.0 takes the buffer's axes exactly as they are.
        """
        motion = parse_sdk_event(data)
        if motion is not None:
            if scale != 1.0:
                motion = [v * scale for v in motion]
            self._apply(motion, [])

    def status(self) -> str:
        """Where motion comes from, or how to get it on this host."""
        if self.source is not None:
            return f"connected via {self.source}"
        # Same opening either way, then only the route this host has.
        if PLATFORM.startswith("win"):
            advice = ("install 3Dconnexion's 3DxWare driver, or plug the "
                      "device in and Windows will offer it as a generic "
                      "HID device.")
        else:
            advice = ("is spacenavd running? "
                      f"(looked for {SPNAV_SOCKET} and /dev/input)")
        return f"no SpaceMouse source — {advice}"

    # ------------------------------------------------------------ events

    def _read(self):
        if self.source == "spacenavd":
            try:
                while True:
                    chunk = self.sock.recv(4096)
                    if not chunk:
                        self._disconnect()
                        return
                    self._buf += chunk
            except BlockingIOError:
                pass
            except OSError:
                self._disconnect()
                return
            motion = [0.0] * 6
            buttons = []
            while len(self._buf) >= 32:
                ev = _EVENT.unpack(self._buf[:32])
                self._buf = self._buf[32:]
                if ev[0] == 0:
                    for i in range(6):
                        motion[i] += ev[1 + i]
                elif ev[0] in (1, 2):
                    buttons.append((ev[1], ev[0] == 1))
            self._apply(motion, buttons)
        else:
            self._read_evdev()

    def _read_evdev(self):
        # struct input_event on 64-bit: 2 longs (timeval) + H type +
        # H code + i value = 24 bytes; raw axes span roughly +-500
        motion = [0.0] * 6
        buttons = []
        try:
            while True:
                data = os.read(self._evdev_fd, 24 * 64)
                if not data:
                    break
                for off in range(0, len(data) - 23, 24):
                    _, _, etype, code, value = struct.unpack_from(
                        "qqHHi", data, off)
                    if etype == 3 and code < 6:          # EV_ABS
                        # raw kernel axes: X, Y(fwd/back), Z(up/down)
                        i = _RAW_ORDER[code]
                        motion[i] += (value * _RAW_SIGN[code]
                                      * (_FULL / 500.0))
                    elif etype == 1 and value in (0, 1):  # EV_KEY
                        buttons.append((code - 0x100, value == 1))
        except BlockingIOError:
            pass
        except OSError:
            self._disconnect()
            return
        self._apply(motion, buttons)

    def _disconnect(self):
        """Drop whatever route we were on and go back to retrying.

        The one teardown path, so it lets go of every route a connect
        can take -- a Windows source as well as a watched fd. Only the
        notifier-driven reads reach it today, but a retry timer running
        behind a source still held here would be a live-source leak.
        """
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier = None
        self.sock = None
        if self._win_source is not None:
            close = getattr(self._win_source, "close", None)
            if close is not None:
                try:
                    close()           # hands back the DLL handle or the
                except Exception:     # device, and stops its reader
                    pass
            self._win_source = None
        self.source = None
        self._retry.start()

    # ------------------------------------------------------------ mapping

    def _apply(self, m, buttons):
        if self.capture is not None:
            # a calibration is listening, even with navigation switched
            # off: it gets the motion, the view stays put, buttons run
            # nothing
            if any(m):
                self.capture(list(m))
            return
        cfg = self.cfg
        if not cfg.get("spacemouse", "enabled", default=True):
            return
        for num, pressed in buttons:
            if pressed:
                self._button(num)
        if not any(m):
            return
        sens = float(cfg.get("spacemouse", "sensitivity", default=1.0))
        x, y, z, rx, ry, rz = (v / _FULL for v in m)
        if time.time() < self.diag_until:
            now = time.time()
            if now - self._diag_last > 0.25:
                self._diag_last = now
                self.window.ctx.echo(
                    f"[spacemouse] slide {x:+.2f},{y:+.2f} push {z:+.2f} "
                    f"tilt {rx:+.2f} twist {ry:+.2f} roll {rz:+.2f}")
        s_pan = -1.0 if cfg.get("spacemouse", "invert_pan",
                                default=False) else 1.0
        s_zoom = -1.0 if cfg.get("spacemouse", "invert_zoom",
                                 default=False) else 1.0
        s_orb = -1.0 if cfg.get("spacemouse", "invert_orbit",
                                default=False) else 1.0

        # which movement does what: the calibrated mapping, or the one
        # tuned by hand (see DEFAULT_AXIS_MAP)
        axes = (x, y, z, rx, ry, rz)
        act = {a: sign * axes[axis]
               for a, (axis, sign) in self._axis_map().items()}
        pan_x, pan_y, zoom = act["pan_x"], act["pan_y"], act["zoom"]
        orbit_x, orbit_y = act["orbit_x"], act["orbit_y"]

        vp = self.window.active_viewport
        if vp.space != "model":
            lv = vp.layout_view
            k = _PAN_PX * sens / max(lv.px_per_mm, 1e-6)
            lv.pan[0] -= s_pan * pan_x * k
            lv.pan[1] -= s_pan * pan_y * k
            if abs(zoom) > 1e-3:
                lv.wheel(s_zoom * zoom * _ZOOM_STEPS * sens * 4,
                         vp.width() / 2, vp.height() / 2)
            vp.update()
            return

        cam = vp.camera
        if abs(pan_x) > 1e-3 or abs(pan_y) > 1e-3:
            cam.pan(s_pan * pan_x * _PAN_PX * sens,
                    s_pan * pan_y * _PAN_PX * sens, vp.height())
        if abs(zoom) > 1e-3:
            cam.zoom(s_zoom * zoom * _ZOOM_STEPS * sens)
        if abs(orbit_x) > 1e-3 or abs(orbit_y) > 1e-3:
            cam.orbit(s_orb * orbit_x * _ORBIT_PX * sens,
                      s_orb * orbit_y * _ORBIT_PX * sens)
        vp.update()

    def open_calibration(self, parent=None):
        """Open the calibration window and return it.

        ``parent`` is what it opens over; a modal Settings has to be its
        parent, or it would block the window from taking any input.
        """
        from .spacemouse_calibrate import SpaceMouseCalibrationDialog
        dlg = SpaceMouseCalibrationDialog(self.window, parent=parent)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def reset_mapping(self):
        """Forget a calibration: back to the mapping tuned by hand."""
        self.cfg.set("spacemouse", "axis_map", None)

    def _axis_map(self):
        """The calibrated mapping, or the defaults when there is none.

        A damaged one (a missing action, an axis outside 0..5, a sign that
        is not +-1) also gives the defaults: a bad settings file must not
        leave the SpaceMouse doing nothing, or doing something wild.
        """
        saved = self.cfg.get("spacemouse", "axis_map", default=None)
        try:
            out = {}
            for action in DEFAULT_AXIS_MAP:
                axis, sign = (int(v) for v in saved[action])
                if not 0 <= axis < 6 or sign not in (1, -1):
                    raise ValueError(action)
                out[action] = (axis, sign)
            return out
        except (TypeError, KeyError, ValueError):
            return DEFAULT_AXIS_MAP

    def _button(self, num):
        cmds = self.cfg.get("spacemouse", "buttons",
                            default={"0": "zoomextents",
                                     "1": "perspective"}) or {}
        cmd = cmds.get(str(num))
        if cmd and not self.window.processor.busy:
            self.window.run_command(cmd)

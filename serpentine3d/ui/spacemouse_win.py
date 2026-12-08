"""Windows SpaceMouse plumbing: the two routes, bound with ctypes only.

Which route works is decided by whether 3Dconnexion's driver package is
installed, and the two are mutually exclusive. Measured on a Universal
Receiver (VID 256F, PID C652) on a 3DxWare machine:

* **3DxWare installed** -> :func:`open_sdk`. The device binds to
  3Dconnexion's own kernel service (``3dxhid``) rather than Windows'
  generic HID stack, so the HID route below opens its interface happily
  and then never receives a single input report. Motion instead comes
  from their SDK, ``siappdll.dll``, which posts a privately registered
  window message; ``SiGetEvent`` turns that into an event buffer.
* **3DxWare absent** -> :func:`hid_candidates`. The device falls back
  to the generic HID stack and its input reports can be read directly.
  Every interface that looks like one is handed up as an unread
  :class:`HidCandidate`; the navigator says which of them to read, and
  the reading itself is :class:`HidSource`, one thread per device.

Both routes hand buffers to the navigator's ``feed_sdk_event`` /
``feed_hid_report``, which do the decoding; nothing here parses motion.

Nothing in this module is exercised by the test suite: it loads a vendor
DLL and enumerates real hardware, so it is verified by running the app
with a device attached. Keep it thin for that reason -- anything with
logic in it belongs in ``spacemouse.py``, where it can be tested.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import struct
import threading

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

# ----------------------------------------------------------------- SDK route

_SI_ANY_DEVICE = -1          # NOT 0: with 0, SiOpen succeeds and then
                             # delivers nothing at all, which is a silent
                             # and very expensive way to be wrong
_SI_EVENT = 0x0001
_SI_AVERAGE_EVENTS = 1
_SI_BUF = 2048               # SiOpenWinInit/SiGetEventWinInit fill these;
                             # generous so struct growth cannot overrun

# 3DxWare hands out much larger numbers than spacenavd's nominal full
# deflection of 350 -- a held gesture averaged about 1500 per sample on the
# measured receiver. That ratio brings the SDK route to the same speed as
# the POSIX ones; it is nominal, because 3DxWare applies its own sensitivity
# on top, and `spacemouse.sensitivity` is the knob for taste.
SDK_FULL = 1500.0


def _load_siapp():
    try:
        si = ctypes.WinDLL("siappdll")
    except OSError:
        return None                      # 3DxWare not installed
    si.SiInitialize.restype = ctypes.c_int
    si.SiOpenWinInit.argtypes = [ctypes.c_void_p, w.HANDLE]
    si.SiOpen.restype = ctypes.c_void_p
    si.SiOpen.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p,
                          ctypes.c_int, ctypes.c_void_p]
    si.SiGetEventWinInit.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                     ctypes.c_void_p, ctypes.c_void_p]
    si.SiGetEvent.restype = ctypes.c_int
    si.SiGetEvent.argtypes = [ctypes.c_void_p, ctypes.c_int,
                              ctypes.c_void_p, ctypes.c_void_p]
    si.SiClose.argtypes = [ctypes.c_void_p]
    return si


class _SdkFilter(QAbstractNativeEventFilter):
    """Hands every window message to the SDK and forwards what it claims.

    The message id 3DxWare posts is a ``RegisterWindowMessage`` value, so
    it differs between sessions and must never be hardcoded: the only
    correct test of "is this ours" is to let ``SiGetEvent`` say so.
    """

    def __init__(self, source):
        super().__init__()
        self.source = source

    def nativeEventFilter(self, etype, message):
        src = self.source
        if etype != b"windows_generic_MSG" or src.hdl is None:
            return False, 0
        msg = ctypes.cast(int(message), ctypes.POINTER(w.MSG)).contents
        si = src.si
        si.SiGetEventWinInit(src.gdata, msg.message,
                             ctypes.c_void_p(msg.wParam),
                             ctypes.c_void_p(msg.lParam))
        ctypes.memset(src.evbuf, 0, _SI_BUF)
        if si.SiGetEvent(src.hdl, _SI_AVERAGE_EVENTS, src.gdata, src.evbuf):
            src.nav.feed_sdk_event(src.evbuf.raw, scale=src.scale)
        return False, 0           # never swallow: Qt still needs the message


class SdkSource:
    """A live 3DxWare connection, pushing into ``nav.feed_sdk_event``."""

    name = "3DxWare SDK"

    def __init__(self, nav, si, hdl, odata):
        self.nav, self.si, self.hdl = nav, si, hdl
        # Held for the life of the connection on purpose: SiOpen is not
        # documented to copy what it is given, and a buffer freed under
        # the DLL is the kind of bug that looks like "no events".
        self._odata = odata
        self.scale = 350.0 / SDK_FULL
        self.evbuf = ctypes.create_string_buffer(_SI_BUF)
        self.gdata = ctypes.create_string_buffer(_SI_BUF)
        self._filter = _SdkFilter(self)
        QCoreApplication.instance().installNativeEventFilter(self._filter)

    def close(self):
        app = QCoreApplication.instance()
        if app is not None and self._filter is not None:
            app.removeNativeEventFilter(self._filter)
        self._filter = None
        if self.hdl is not None:
            self.si.SiClose(self.hdl)
            self.hdl = None


def open_sdk(nav):
    """Connect through 3Dconnexion's SDK, or None if it cannot be had."""
    si = _load_siapp()
    if si is None:
        return None
    win = getattr(nav, "window", None)
    if win is None or not win.isVisible():
        # 3DxWare routes to a window, and the navigator is built inside
        # MainWindow.__init__, before show(). Opening against a window
        # that is not on screen yet still hands back a handle, so it
        # would latch a route that never delivers; declining lets the
        # retry timer pick it up once the window is really up.
        return None
    hwnd = int(win.winId())
    if not hwnd:
        return None                      # no native window yet
    if si.SiInitialize() != 0:
        return None
    odata = ctypes.create_string_buffer(_SI_BUF)
    si.SiOpenWinInit(odata, hwnd)
    hdl = si.SiOpen(b"Serpentine3D", _SI_ANY_DEVICE, None, _SI_EVENT, odata)
    if not hdl:
        return None                      # driver there, no device paired
    return SdkSource(nav, si, hdl, odata)


# ----------------------------------------------------------------- HID route

_VENDORS = (0x256F, 0x046D)       # 3Dconnexion, and Logitech's older pucks
_USAGE_PAGE, _USAGE = 0x01, 0x08  # Multi-axis Controller. Essential, not
                                  # cosmetic: VID 046D alone also matches
                                  # ordinary Logitech keyboards and mice.
_GENERIC_READ = 0x80000000
_SHARE_RW = 0x03
_OPEN_EXISTING = 3
_FILE_FLAG_OVERLAPPED = 0x40000000
_ERROR_IO_PENDING = 997
_WAIT_TIMEOUT = 0x102
_INVALID = w.HANDLE(-1).value


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort),
                ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]


class _DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("guid", _GUID), ("flags", w.DWORD),
                ("reserved", ctypes.POINTER(ctypes.c_ulonglong))]


class _HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", w.ULONG), ("VendorID", w.USHORT),
                ("ProductID", w.USHORT), ("VersionNumber", w.USHORT)]


class _HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", w.USHORT), ("UsagePage", w.USHORT),
                ("InputReportByteLength", w.USHORT),
                ("OutputReportByteLength", w.USHORT),
                ("FeatureReportByteLength", w.USHORT),
                ("Reserved", w.USHORT * 17),
                ("NumberLinkCollectionNodes", w.USHORT),
                ("NumberInputButtonCaps", w.USHORT),
                ("NumberInputValueCaps", w.USHORT),
                ("NumberInputDataIndices", w.USHORT),
                ("NumberOutputButtonCaps", w.USHORT),
                ("NumberOutputValueCaps", w.USHORT),
                ("NumberOutputDataIndices", w.USHORT),
                ("NumberFeatureButtonCaps", w.USHORT),
                ("NumberFeatureValueCaps", w.USHORT),
                ("NumberFeatureDataIndices", w.USHORT)]


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", w.DWORD), ("OffsetHigh", w.DWORD),
                ("hEvent", w.HANDLE)]


def _win32():
    """setupapi/hid/kernel32 with argtypes set.

    Every handle-returning call needs an explicit ``restype``: ctypes
    defaults to C ``int``, which truncates a 64-bit HANDLE and turns a
    perfectly good device into a mystery failure.
    """
    su, hid, k32 = (ctypes.WinDLL("setupapi"), ctypes.WinDLL("hid"),
                    ctypes.WinDLL("kernel32"))
    su.SetupDiGetClassDevsW.restype = w.HANDLE
    su.SetupDiEnumDeviceInterfaces.argtypes = [
        w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]
    su.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, w.DWORD,
        ctypes.c_void_p, ctypes.c_void_p]
    su.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]
    hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.c_void_p]
    hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.c_void_p]
    hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.CreateFileW.restype = w.HANDLE
    k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p,
                                w.DWORD, w.DWORD, w.HANDLE]
    k32.CreateEventW.restype = w.HANDLE
    k32.CreateEventW.argtypes = [ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
    k32.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD,
                             ctypes.c_void_p, ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k32.GetOverlappedResult.argtypes = [w.HANDLE, ctypes.c_void_p,
                                        ctypes.c_void_p, w.BOOL]
    k32.CancelIo.argtypes = [w.HANDLE]
    k32.CloseHandle.argtypes = [w.HANDLE]
    k32.SetEvent.argtypes = [w.HANDLE]
    k32.ResetEvent.argtypes = [w.HANDLE]
    return su, hid, k32


def _find_devices(su, hid, k32):
    """(handle, report length) for every multi-axis controller found.

    All of them, not the first: several interfaces on one machine look
    exactly alike and only one of them carries the gestures.
    """
    guid = _GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    dev = su.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)
    found, i = [], 0
    try:
        while True:
            did = _DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(did)
            if not su.SetupDiEnumDeviceInterfaces(dev, None,
                                                  ctypes.byref(guid), i,
                                                  ctypes.byref(did)):
                break
            i += 1
            need = w.DWORD()
            su.SetupDiGetDeviceInterfaceDetailW(dev, ctypes.byref(did), None,
                                                0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            # cbSize of the detail struct is 8 on 64-bit, and the path
            # starts right after its leading DWORD
            ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = 8
            if not su.SetupDiGetDeviceInterfaceDetailW(
                    dev, ctypes.byref(did), buf, need.value, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf)
                                     + ctypes.sizeof(w.DWORD))
            handle = k32.CreateFileW(path, _GENERIC_READ, _SHARE_RW, None,
                                     _OPEN_EXISTING, _FILE_FLAG_OVERLAPPED,
                                     None)
            if handle == _INVALID:
                continue
            attrs = _HIDD_ATTRIBUTES()
            attrs.Size = ctypes.sizeof(attrs)
            caps, pre = _HIDP_CAPS(), ctypes.c_void_p()
            ok = (hid.HidD_GetAttributes(handle, ctypes.byref(attrs))
                  and attrs.VendorID in _VENDORS
                  and hid.HidD_GetPreparsedData(handle, ctypes.byref(pre)))
            if ok:
                hid.HidP_GetCaps(pre, ctypes.byref(caps))
                hid.HidD_FreePreparsedData(pre)
                if (caps.UsagePage == _USAGE_PAGE and caps.Usage == _USAGE
                        and caps.InputReportByteLength > 0):
                    found.append((handle, caps.InputReportByteLength))
                    continue
            k32.CloseHandle(handle)
    finally:
        su.SetupDiDestroyDeviceInfoList(dev)
    return found


class _Pump(QObject):
    """Carries reports from the reader thread onto the GUI thread.

    A queued signal is how this crosses threads: the camera and the
    viewport may only be touched from the GUI thread, and
    ``QSocketNotifier`` is no help here because on Windows it accepts
    sockets only, never a device handle.
    """

    report = Signal(bytes)


class HidSource:
    """A live generic-HID connection, pushing into ``nav.feed_hid_report``."""

    name = "raw HID"

    def __init__(self, nav, k32, handle, length):
        self.nav, self.k32 = nav, k32
        self.handle, self.length = handle, length
        self._stop = k32.CreateEventW(None, True, False, None)
        self._pump = _Pump()
        self._pump.report.connect(nav.feed_hid_report)
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="spacemouse-hid")
        self._thread.start()

    def _run(self):
        k32 = self.k32
        ev = k32.CreateEventW(None, True, False, None)
        buf = ctypes.create_string_buffer(self.length)
        got = w.DWORD()
        try:
            while k32.WaitForSingleObject(self._stop, 0) == _WAIT_TIMEOUT:
                ovl = _OVERLAPPED()
                ovl.hEvent = ev
                k32.ResetEvent(ev)
                if not k32.ReadFile(self.handle, buf, self.length,
                                    ctypes.byref(got), ctypes.byref(ovl)):
                    if k32.GetLastError() != _ERROR_IO_PENDING:
                        break
                    if k32.WaitForSingleObject(ev, 200) == _WAIT_TIMEOUT:
                        k32.CancelIo(self.handle)
                        continue
                    if not k32.GetOverlappedResult(self.handle,
                                                   ctypes.byref(ovl),
                                                   ctypes.byref(got), False):
                        break
                if got.value:
                    self._pump.report.emit(buf.raw[:got.value])
        finally:
            k32.CloseHandle(ev)

    def close(self):
        self.k32.SetEvent(self._stop)
        self.k32.CancelIo(self.handle)
        self._thread.join(timeout=1.0)
        self.k32.CloseHandle(self.handle)
        self.k32.CloseHandle(self._stop)


class HidCandidate:
    """One opened look-alike interface, not yet being read.

    The navigator decides what to do with the list of these; all this
    holds is the handle, so that an unstarted or closed candidate costs
    no thread.
    """

    def __init__(self, k32, handle, length):
        self.k32, self.handle, self.length = k32, handle, length
        self._source = None

    def start(self, nav):
        if self._source is None:
            self._source = HidSource(nav, self.k32, self.handle, self.length)

    def close(self):
        if self._source is not None:
            self._source.close()         # joins its thread, frees the handle
            self._source = None
        elif self.handle is not None:
            self.k32.CloseHandle(self.handle)
        self.handle = None


def hid_candidates(nav):
    """Every device on this host that looks like a SpaceMouse, unopened.

    Declines outright when 3DxWare is installed. The interfaces would
    open there and simply never deliver a report, and an opened-but-
    silent device is worse than none: the navigator would count it as
    connected, stop retrying, and sit on a dead route for the rest of
    the session. Better to report nothing and let the SDK route keep
    being retried.
    """
    if _load_siapp() is not None:
        return []
    try:
        su, hid, k32 = _win32()
    except OSError:
        return []
    return [HidCandidate(k32, handle, length)
            for handle, length in _find_devices(su, hid, k32)]

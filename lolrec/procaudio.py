"""The sound of one program (and the programs it starts), nothing else: Windows' "process loopback" (Windows 10 version 2004
and newer). Only ctypes - there is no ready-made Python package for it, so the few COM calls are made by hand.

    s = ProcessSound(pid)
    s.start(on_data)     # raises OSError if Windows cannot do it; then calls on_data(bytes, when) from its own thread:
                         # 32-bit float stereo 48000 Hz, only while the program plays something (Windows sends nothing
    s.stop()             # in silence). when: the moment of the piece's first frame, as time.monotonic() tells time.

when is Windows' own time stamp of the piece (None if it gave none): the place a piece belongs is known exactly, however
late it is read - after the capture was opened anew, after a piece was lost, when lolrec was busy (see capture._audio_loop).
The thread that reads runs at the highest priority short of real time. It does very little, but Windows keeps only 0.2 s
of sound for it: at normal priority, on a busy PC (the tests running in parallel, Dec 2026), it read pieces up to 0.2 s
late, now and then too late, and a capture opened anew while it waited left a hole too long to smooth over.

Float, not 16-bit: it is what Windows mixes in, so nothing is converted and loud moments are not clipped. (The full-scale
noise that 16-bit recordings had now and then was the breaking up described at RENEW_AFTER, which opening the capture anew
prevents.) A piece with values no sound can have (beyond +-GARBLED_LIMIT) is replaced with silence and counted (.garbled),
as is every piece Windows marks as a gap or a clock error (.flagged).

The steps (all of them are COM interfaces, called through their function tables):
  ActivateAudioInterfaceAsync("VAD\\Process_Loopback", target = this program)  ->  an IAudioClient
  IAudioClient.Initialize(shared, loopback, 48000 Hz 32-bit float stereo)  ->  GetService  ->  an IAudioCaptureClient
  then GetBuffer / ReleaseBuffer whenever Windows signals that sound is waiting."""
from __future__ import annotations

import array
import ctypes
import math
import sys
import time
import threading
import uuid
from collections import deque
from ctypes import POINTER, byref, c_long, c_uint32, c_ulong, c_ulonglong, c_ushort, c_void_p, wintypes

RATE, CHANNELS, BYTES_PER_FRAME = 48000, 2, 8      # float32 stereo
# Windows' capture of one program runs on the PC's clock, the program's sound on the clock of the device it plays through,
# and the two are never quite the same. Once they have drifted apart by the capture's slack (~30 ms), it loses pieces and
# repeats old ones, and stays 200 ms behind (found Dec 2026 with a test tone: after 6 minutes on a headset whose clock is 105
# parts in a million off; OBS, recording the whole headset, never does this). Neither reading later nor another buffer size
# helps. A new capture has all its slack again, so it is opened anew long before any device could get there: every 20 s, a
# device would have to be more than 10 times as far off as that headset.
RENEW_AFTER = 20.0
GARBLED_LIMIT = 16.0     # = +24 dB above full scale: no real sound gets there, random bits read as floats nearly always do
# Windows stamps each piece with the performance counter in 100 ns units: time.monotonic()'s clock (Python 3.11 and newer)
_STAMPS = "QueryPerformanceCounter" in time.get_clock_info("monotonic").implementation
_TIME_CRITICAL = 15      # THREAD_PRIORITY_TIME_CRITICAL: above every normal thread, below real time (Windows' own audio)

_HANDLERS = deque(maxlen=16)     # kept a while: Windows may still call one after its capture is open
S_OK, E_NOINTERFACE = 0, -2147467262
_LOOPBACK, _EVENTCALLBACK = 0x00020000, 0x00040000
_AUTOCONVERT, _SRC_QUALITY = 0x80000000, 0x08000000   # Windows converts to our format if the program's own differs
_BUFFER_DISCONTINUITY, _BUFFER_SILENT, _BUFFER_TIMESTAMP_ERROR = 0x1, 0x2, 0x4


class GUID(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]


def _guid(text: str) -> GUID:
    g = GUID()
    ctypes.memmove(byref(g), uuid.UUID(text).bytes_le, 16)
    return g


IID_IUnknown = _guid("00000000-0000-0000-C000-000000000046")
IID_IAgileObject = _guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")
IID_CompletionHandler = _guid("41d949ab-9862-444a-80f6-c261334da5eb")
IID_IAudioClient = _guid("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
IID_IAudioCaptureClient = _guid("c8adbd64-e71e-48a0-a4de-185c395cd317")


def _same(a, b) -> bool:
    return bytes(a.bytes) == bytes(b.bytes)


class _Blob(ctypes.Structure):
    _fields_ = [("cbSize", c_ulong), ("pBlobData", c_void_p)]


class _PropVariant(ctypes.Structure):          # a PROPVARIANT holding a BLOB (VT_BLOB = 65)
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("blob", _Blob)]


class _ActivationParams(ctypes.Structure):     # AUDIOCLIENT_ACTIVATION_PARAMS, process loopback
    _fields_ = [("ActivationType", c_ulong),   # 1 = PROCESS_LOOPBACK
                ("TargetProcessId", c_ulong),
                ("ProcessLoopbackMode", c_ulong)]   # 0 = include the program and what it starts


class _WaveFormat(ctypes.Structure):
    _fields_ = [("wFormatTag", c_ushort), ("nChannels", c_ushort), ("nSamplesPerSec", c_ulong),
                ("nAvgBytesPerSec", c_ulong), ("nBlockAlign", c_ushort), ("wBitsPerSample", c_ushort), ("cbSize", c_ushort)]


def _call(obj, index, *argtypes_and_args):
    """Call method number `index` of the COM object `obj` (a pointer to a pointer to a function table)."""
    argtypes = [t for t, _ in argtypes_and_args]
    args = [a for _, a in argtypes_and_args]
    table = ctypes.cast(obj, POINTER(c_void_p))[0]
    fn = ctypes.cast(table, POINTER(c_void_p))[index]
    return ctypes.WINFUNCTYPE(c_long, c_void_p, *argtypes)(fn)(obj, *args)


def _check(hr: int, what: str) -> None:
    if hr < 0:
        raise OSError(f"{what} failed (Windows error 0x{hr & 0xFFFFFFFF:08X})")


def _release(obj) -> None:
    if obj:
        try:
            table = ctypes.cast(obj, POINTER(c_void_p))[0]
            fn = ctypes.cast(table, POINTER(c_void_p))[2]
            ctypes.WINFUNCTYPE(c_ulong, c_void_p)(fn)(obj)
        except Exception:
            pass


class _Handler:
    """Our side of IActivateAudioInterfaceCompletionHandler: Windows calls ActivateCompleted when the audio client is ready.
    It must also answer "are you free-threaded" (IAgileObject), or Windows refuses to call it."""

    def __init__(self):
        self.done = threading.Event()
        QI = ctypes.WINFUNCTYPE(c_long, c_void_p, POINTER(GUID), POINTER(c_void_p))
        REF = ctypes.WINFUNCTYPE(c_ulong, c_void_p)
        DONE = ctypes.WINFUNCTYPE(c_long, c_void_p, c_void_p)
        self._fns = (QI(self._query), REF(lambda _: 1), REF(lambda _: 1), DONE(self._completed))
        self._table = (c_void_p * 4)(*[ctypes.cast(f, c_void_p) for f in self._fns])
        self._object = c_void_p(ctypes.addressof(self._table))     # a COM object is a pointer to its function table
        self.pointer = ctypes.addressof(self._object)

    def _query(self, this, iid, out):
        g = iid.contents
        if _same(g, IID_IUnknown) or _same(g, IID_IAgileObject) or _same(g, IID_CompletionHandler):
            out[0] = this
            return S_OK
        out[0] = None
        return E_NOINTERFACE

    def _completed(self, this, operation):
        self.done.set()
        return S_OK


def _garbled(chunk: bytes) -> bool:
    """True if this piece holds values no sound can have, or NaN/infinity (which min/max skip, the sum does not). About
    40 us per 10 ms piece (0.4% of one core)."""
    v = array.array("f")
    v.frombytes(chunk[:len(chunk) // 4 * 4])
    total = sum(v)
    return not (total == total and abs(total) != math.inf and -GARBLED_LIMIT <= min(v) and max(v) <= GARBLED_LIMIT)


class ProcessSound:
    renew_after = RENEW_AFTER        # seconds; 0 = never

    def __init__(self, pid: int):
        self.pid = int(pid)
        self._stop = threading.Event()
        self._renew = threading.Event()
        self.renewals = 0
        self.reopened = deque(maxlen=16)     # [asked, done]: when it was being opened anew lately (time.monotonic())
        self.renew_problem = None    # why it could not be opened anew, the last time that happened
        self.raised = None           # the reading thread got its priority (False: it reads at normal priority)
        self._thread = None
        self._opened = threading.Event()
        self._error = None
        self.lost = None             # why the sound stopped arriving in the middle, if it did
        self.garbled = 0             # pieces that were not sound (replaced with silence), and when the first one came
        self.garbled_ms = 0.0
        self.first_garbled = None    # time.monotonic()
        self.flagged = {"gap": 0, "clock error": 0, "silent piece": 0}     # pieces Windows marked (see the flags below)

    def start(self, on_data, timeout: float = 10.0) -> None:
        if sys.platform != "win32":
            raise OSError("only on Windows")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = kernel32.OpenProcess(0x1000, False, self.pid)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            raise OSError(f"the program (process {self.pid}) is not running")   # (Windows itself would just send silence)
        kernel32.CloseHandle(h)
        self._thread = threading.Thread(target=self._run, args=(on_data,), name="process-sound", daemon=True)
        self._thread.start()
        if not self._opened.wait(timeout):
            self._stop.set()
            raise OSError("Windows did not answer in time")
        if self._error:
            raise self._error

    def renew(self) -> None:
        """Open the capture anew as soon as possible."""
        self._renew.set()

    def reopening_within(self, a: float, b: float) -> bool:
        """Whether the capture was being opened anew at some moment from a to b (time.monotonic()): sound that is missing
        then went missing in the switch (it is not a silence of the game's)."""
        return any(asked <= b and (done is None or a <= done) for asked, done in list(self.reopened))

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(5)

    # ---- the thread: open, then read until stopped

    def _run(self, on_data) -> None:
        ole32 = ctypes.WinDLL("ole32")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.CreateEventW.argtypes = [c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.GetCurrentThread.restype = wintypes.HANDLE
        kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        self.raised = bool(kernel32.SetThreadPriority(kernel32.GetCurrentThread(), _TIME_CRITICAL))   # (see the top)
        ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx(None, 0)                 # COINIT_MULTITHREADED
        stream = None
        try:
            try:
                stream = self._begin(kernel32)
            except OSError as e:
                self._error = e
                return
            finally:
                self._opened.set()
            opened = time.monotonic()
            while not self._stop.is_set():
                if self.renew_after and (self._renew.is_set() or time.monotonic() - opened >= self.renew_after):
                    self._renew.clear()
                    stream = self._reopen(kernel32, stream, on_data)
                    opened = time.monotonic()
                    continue
                _, capture, event = stream
                kernel32.WaitForSingleObject(event, 50)
                self._read(capture, on_data)
        finally:
            if stream:
                self._end(kernel32, stream)
            ole32.CoUninitialize()

    def _read(self, capture, on_data) -> None:
        """Hand on all the sound that is waiting, each piece with the moment Windows recorded it."""
        while not self._stop.is_set():
            n = c_uint32()
            hr = _call(capture, 5, (POINTER(c_uint32), byref(n)))
            if hr < 0:
                self.lost = f"Windows error 0x{hr & 0xFFFFFFFF:08X}"
                return
            if n.value == 0:
                return
            data, frames, flags, stamp = c_void_p(), c_uint32(), c_ulong(), c_ulonglong()
            if _call(capture, 3, (POINTER(c_void_p), byref(data)), (POINTER(c_uint32), byref(frames)),
                     (POINTER(c_ulong), byref(flags)), (c_void_p, None), (POINTER(c_ulonglong), byref(stamp))) < 0:
                return
            size = frames.value * BYTES_PER_FRAME
            chunk = bytes(size) if flags.value & _BUFFER_SILENT or not data.value else ctypes.string_at(data.value, size)
            _call(capture, 4, (c_uint32, frames.value))
            when = stamp.value / 1e7 if _STAMPS and stamp.value and not flags.value & _BUFFER_TIMESTAMP_ERROR else None
            self.lost = None
            if flags.value & _BUFFER_DISCONTINUITY:
                self.flagged["gap"] += 1
            if flags.value & _BUFFER_TIMESTAMP_ERROR:
                self.flagged["clock error"] += 1
            if flags.value & _BUFFER_SILENT:
                self.flagged["silent piece"] += 1
            if chunk and not flags.value & _BUFFER_SILENT and _garbled(chunk):
                chunk = bytes(size)
                self.garbled += 1
                self.garbled_ms += frames.value * 1000 / RATE
                if self.first_garbled is None:
                    self.first_garbled = time.monotonic()
            if chunk:
                on_data(chunk, when)

    def _reopen(self, kernel32, stream, on_data):
        """Replace the running capture by a new one, losing as little sound as possible, and return it (None: we are being
        stopped). Windows can take a while to get the new one ready, so it is asked first and the old one is read until it is.
        Only then comes the switch - Windows will not start the new one before the old one is gone - a few calls, for which
        lolrec's other threads are made to hand over quickly: waiting for them made the gap ten times as long. The new
        capture's first pieces say by their time stamps how long the switch took (and Windows hands over ~30 ms of silence
        first): the recorder puts them in their place, and the gap is smoothed over (soundfix), also when Windows was slow
        to start the new one (.reopened says when this went on). Windows will not even get the new one ready (Initialize)
        while the old one runs, so that cannot be done ahead either (tried, Dec 2026)."""
        capture = stream[1]
        window = [time.monotonic(), None]        # (asked; done - None while this goes on: Windows can lose sound already
        self.reopened.append(window)             # while it gets the new one ready)
        try:
            try:
                client = self._activate(lambda: self._read(capture, on_data))
            except OSError as e:
                self.renew_problem = str(e)          # (the old capture goes on, and it is tried again later)
                return stream
            self._read(capture, on_data)
            self.renewals += 1
            usual = sys.getswitchinterval()
            sys.setswitchinterval(0.0002)
            try:
                self._end(kernel32, stream)
                stream = self._begin(kernel32, client)
            except OSError as e:
                self.renew_problem = self.lost = str(e)
                stream = None
            finally:
                sys.setswitchinterval(usual)
            while stream is None and not self._stop.is_set():
                self._stop.wait(1)
                try:
                    stream = self._begin(kernel32)
                    self.lost = None
                except OSError as e:
                    self.lost = str(e)
            return stream
        finally:
            window[1] = time.monotonic()

    def _begin(self, kernel32, client=None):
        """Open a capture (with this audio client, or a new one) and start it: (the audio client, its capture part, the event
        Windows sets when sound is waiting)."""
        capture = event = None
        try:
            client = client or self._activate()
            event = kernel32.CreateEventW(None, False, False, None)
            fmt = _WaveFormat(3, CHANNELS, RATE, RATE * BYTES_PER_FRAME, BYTES_PER_FRAME, 32, 0)   # 3 = IEEE float
            _check(_call(client, 3, (c_long, 0), (c_ulong, _LOOPBACK | _EVENTCALLBACK | _AUTOCONVERT | _SRC_QUALITY),
                         (ctypes.c_longlong, 2_000_000), (ctypes.c_longlong, 0), (POINTER(_WaveFormat), byref(fmt)),
                         (c_void_p, None)), "setting up the sound capture")
            _check(_call(client, 13, (wintypes.HANDLE, event)), "setting up the sound capture")
            out = c_void_p()
            _check(_call(client, 14, (POINTER(GUID), byref(IID_IAudioCaptureClient)), (POINTER(c_void_p), byref(out))),
                   "setting up the sound capture")
            capture = out
            _check(_call(client, 10), "starting the sound capture")
        except OSError:
            self._end(kernel32, (client, capture, event))
            raise
        return client, capture, event

    @staticmethod
    def _end(kernel32, stream) -> None:
        client, capture, event = stream
        if client:
            _call(client, 11)                       # Stop
        _release(capture)
        _release(client)
        if event:
            kernel32.CloseHandle(event)

    def _activate(self, meanwhile=None):
        """The IAudioClient that hears only this program. `meanwhile` is called again and again while Windows gets it ready."""
        mmdevapi = ctypes.WinDLL("mmdevapi")
        mmdevapi.ActivateAudioInterfaceAsync.restype = c_long
        mmdevapi.ActivateAudioInterfaceAsync.argtypes = [wintypes.LPCWSTR, POINTER(GUID), POINTER(_PropVariant), c_void_p,
                                                         POINTER(c_void_p)]
        params = _ActivationParams(1, self.pid, 0)
        prop = _PropVariant(65, 0, 0, 0, _Blob(ctypes.sizeof(params), ctypes.cast(byref(params), c_void_p)))
        handler = _Handler()
        _HANDLERS.append(handler)
        operation = c_void_p()
        _check(mmdevapi.ActivateAudioInterfaceAsync("VAD\\Process_Loopback", byref(IID_IAudioClient), byref(prop),
                                                    handler.pointer, byref(operation)), "asking Windows for the program's sound")
        try:
            deadline = time.monotonic() + 10
            while not handler.done.wait(0.005 if meanwhile else 10):
                if time.monotonic() >= deadline:
                    raise OSError("Windows did not answer in time")
                if meanwhile:
                    meanwhile()
            result, unknown = c_long(), c_void_p()
            _check(_call(operation, 3, (POINTER(c_long), byref(result)), (POINTER(c_void_p), byref(unknown))),
                   "asking Windows for the program's sound")
            _check(result.value, "getting the program's sound (is the program running, and Windows 10 version 2004 or newer?)")
            client = c_void_p()
            hr = _call(unknown, 0, (POINTER(GUID), byref(IID_IAudioClient)), (POINTER(c_void_p), byref(client)))
            _release(unknown)
            _check(hr, "getting the program's sound")
            return client
        finally:
            _release(operation)

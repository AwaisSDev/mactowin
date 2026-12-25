"""Pseudo-terminals on Windows: the pseudo consoles Windows makes for terminal programs, with a master and a slave as Unix has them.

The master is the pipes a pseudo console is read and written through. The slave is the console itself, which only exists for the programs
started in it: a forked child that becomes a program with the slave as its standard files gets the console (see spawn in process.py), and
finds it by itself when it starts (attach)."""

from __future__ import annotations

import io
import os
import struct
import subprocess
import sys
import threading
import time
from typing import Dict, List, Optional

ATTACH = "MACTOWIN_CONSOLE"                                   # in the environment of a program started in one: the terminal's name


def _kernel():
    import ctypes
    from ctypes import wintypes as W

    k = ctypes.WinDLL("kernel32", use_last_error=True)        # type: ignore[attr-defined]
    k.CreatePseudoConsole.argtypes = [ctypes.c_uint32, W.HANDLE, W.HANDLE, W.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    k.ClosePseudoConsole.argtypes = [ctypes.c_void_p]
    k.ClosePseudoConsole.restype = None
    k.CreatePipe.argtypes = [ctypes.POINTER(W.HANDLE), ctypes.POINTER(W.HANDLE), ctypes.c_void_p, W.DWORD]
    k.GetCurrentProcess.restype = W.HANDLE
    k.DuplicateHandle.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE, ctypes.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD]
    k.GetStdHandle.restype = W.HANDLE
    k.GetStdHandle.argtypes = [W.DWORD]
    k.SetStdHandle.argtypes = [W.DWORD, W.HANDLE]
    k.CloseHandle.argtypes = [W.HANDLE]
    k.WriteFile.argtypes = [W.HANDLE, ctypes.c_char_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p]
    k.OpenProcess.restype = W.HANDLE
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    k.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
    k.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    k.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                            ctypes.c_void_p]
    return k


def duplicate(handle: int, process: Optional[int] = None) -> int:
    """Another handle of the same thing, here or in another process (by the handle of that process)."""
    import ctypes
    from ctypes import wintypes as W

    k, out = _kernel(), W.HANDLE()
    me = k.GetCurrentProcess()
    if not k.DuplicateHandle(me, handle, process or me, ctypes.byref(out), 0, False, 2):
        raise ctypes.WinError(ctypes.get_last_error())        # type: ignore[attr-defined]
    return int(out.value or 0)


def _pipe():
    import ctypes
    from ctypes import wintypes as W

    r, w = W.HANDLE(), W.HANDLE()
    if not _kernel().CreatePipe(ctypes.byref(r), ctypes.byref(w), None, 1 << 16):
        raise ctypes.WinError(ctypes.get_last_error())        # type: ignore[attr-defined]
    return int(r.value or 0), int(w.value or 0)


class Console:
    """A pseudo console, in the process that made it."""

    def __init__(self, cols: int, rows: int):
        import ctypes

        self.k, self.console = _kernel(), ctypes.c_void_p()
        (their_in, self.input), (self.output, their_out) = _pipe(), _pipe()
        error = self.k.CreatePseudoConsole(struct.unpack("<I", struct.pack("<HH", cols, rows))[0], their_in, their_out, 0,
                                           ctypes.byref(self.console))
        self.back = 0
        if error:
            for h in (their_in, self.input, self.output, their_out):
                self.k.CloseHandle(h)
            raise OSError(6, "Device not configured")
        self.k.CloseHandle(their_in)
        self.back = their_out                                 # what a slave writes before there is a program in the console
        # {what tells the console of a new size, what keeps it, its process}: the first works in other processes as well
        members = ctypes.cast(self.console, ctypes.POINTER(ctypes.c_size_t))
        self.signal, self.host = duplicate(members[0]), duplicate(members[2])
        self.lock, self.programs, self.held, self.closed = threading.Lock(), 0, True, False

    def write_back(self, data: bytes) -> None:
        import ctypes
        from ctypes import wintypes as W

        n = W.DWORD()
        if self.back:
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            self.k.WriteFile(self.back, data, len(data), ctypes.byref(n), None)

    def drop_back(self) -> None:
        if self.back:
            self.k.CloseHandle(self.back)
            self.back = 0

    def let_go(self) -> None:
        """The slave is closed here."""
        self.held = False
        self.drop_back()
        self._end_if_over()

    def _end_if_over(self) -> None:
        with self.lock:
            over = not self.closed and not self.held and self.programs == 0
            self.closed = self.closed or over
        if over:
            threading.Thread(target=self._end, daemon=True).start()

    def _end(self) -> None:
        """The console ends when nobody can tell it of a new size any more; but masters in other programs still could. So it is
        ended here, when it has had time to write what is left."""
        ending = threading.Thread(target=self.k.ClosePseudoConsole, args=(self.console,), daemon=True)
        ending.start()
        if self.k.WaitForSingleObject(self.host, 300):
            self.k.TerminateProcess(self.host, 0)
        self.k.CloseHandle(self.host)

    def start(self, cmd: List[str], env: Dict[str, str], cwd: Optional[str], handles: List[int]) -> "Program":
        import ctypes
        from ctypes import wintypes as W

        class Info(ctypes.Structure):
            _fields_ = [("cb", W.DWORD), ("a", W.LPWSTR), ("b", W.LPWSTR), ("c", W.LPWSTR)] + [(f"d{i}", W.DWORD) for i in range(8)] + [
                ("show", W.WORD), ("r2", W.WORD), ("r3", ctypes.c_void_p), ("i", W.HANDLE), ("o", W.HANDLE), ("e", W.HANDLE),
                ("attributes", ctypes.c_void_p)]

        class Started(ctypes.Structure):
            _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]

        k, count, size = self.k, 2 if handles else 1, ctypes.c_size_t()
        k.InitializeProcThreadAttributeList(None, count, 0, ctypes.byref(size))
        room = ctypes.create_string_buffer(size.value)
        k.InitializeProcThreadAttributeList(room, count, 0, ctypes.byref(size))
        k.UpdateProcThreadAttribute(room, 0, 0x20016, self.console, 8, None, None)               # ..._PSEUDOCONSOLE
        passed = (W.HANDLE * len(handles))(*handles)
        if handles:
            for h in handles:
                os.set_handle_inheritable(h, True)            # type: ignore[attr-defined]
            k.UpdateProcThreadAttribute(room, 0, 0x20002, passed, ctypes.sizeof(passed), None, None)     # ..._HANDLE_LIST
        info, started = Info(cb=ctypes.sizeof(Info), attributes=ctypes.addressof(room)), Started()
        block = ctypes.create_unicode_buffer("".join(f"{a}={b}\0" for a, b in sorted(env.items(), key=lambda kv: kv[0].upper())) + "\0")
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        own = [k.GetStdHandle(n) for n in (0xFFFFFFF6, 0xFFFFFFF5, 0xFFFFFFF4)]
        for n in (0xFFFFFFF6, 0xFFFFFFF5, 0xFFFFFFF4):        # (it would get this process's instead of the console's)
            k.SetStdHandle(n, None)
        try:
            ok = k.CreateProcessW(None, line, None, None, bool(handles), 0x80000 | 0x400, block, cwd, ctypes.byref(info),
                                  ctypes.byref(started))      # EXTENDED_STARTUPINFO_PRESENT, CREATE_UNICODE_ENVIRONMENT
            error = ctypes.get_last_error()                   # type: ignore[attr-defined]
        finally:
            for n, h in zip((0xFFFFFFF6, 0xFFFFFFF5, 0xFFFFFFF4), own):
                k.SetStdHandle(n, h)
        if not ok:
            raise ctypes.WinError(error)                      # type: ignore[attr-defined]
        k.CloseHandle(started.thread)
        self.programs += 1
        self.drop_back()
        return Program(self, started.process, started.pid)


class Program:
    """A program in a pseudo console, as subprocess.Popen shows one."""

    def __init__(self, console: Console, handle: int, pid: int):
        self.console, self.handle, self.pid = console, handle, pid
        self.returncode: Optional[int] = None
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        self.wait()
        self.console.programs -= 1
        self.console._end_if_over()

    def poll(self) -> Optional[int]:
        return self._look(0)

    def _look(self, ms: int) -> Optional[int]:
        import ctypes
        from ctypes import wintypes as W

        if self.returncode is None and self.console.k.WaitForSingleObject(self.handle, ms) == 0:
            code = W.DWORD()
            self.console.k.GetExitCodeProcess(self.handle, ctypes.byref(code))
            self.returncode = code.value
        return self.returncode

    def wait(self, timeout: Optional[float] = None) -> int:
        end = None if timeout is None else time.monotonic() + timeout
        while self._look(50) is None:
            if end is not None and time.monotonic() > end:
                raise subprocess.TimeoutExpired("program", timeout or 0)
        return self.returncode or 0

    def terminate(self) -> None:
        self.console.k.TerminateProcess(self.handle, 1)

    kill = terminate

    def send_signal(self, _n) -> None:
        self.terminate()


# ======================================================================= the two ends, as files

class Master(io.RawIOBase):
    """Reads what the programs in the console show, writes what is typed."""

    def __init__(self, read: int, write: int, signal: int, size=(80, 24), name: str = ""):
        import msvcrt

        self.handles = (read, write, signal)
        self.r = msvcrt.open_osfhandle(read, os.O_RDONLY)     # type: ignore[attr-defined]
        self.w = msvcrt.open_osfhandle(write, 0)              # type: ignore[attr-defined]
        self.size, self.tty = tuple(size), name
        self.console: Optional[Console] = None                # (where it was made)

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return self.r

    def read(self, n: int = -1) -> bytes:
        try:
            return os.read(self.r, n if n > 0 else 65536)
        except OSError:                                       # the console is gone: the end
            return b""

    read1 = read

    def write(self, data) -> int:
        os.write(self.w, bytes(data).replace(b"\n", b"\r"))   # (a line ends with what the Return key sends)
        return len(data)

    def resize(self, cols: int, rows: int) -> None:
        import ctypes
        from ctypes import wintypes as W

        self.size = (cols, rows)
        if self.console is not None and not self.console.closed:
            size = struct.unpack("<I", struct.pack("<HH", cols, rows))[0]
            self.console.k.ResizePseudoConsole(self.console.console, ctypes.c_uint32(size))
            return
        # in another program than the console's own: what that function sends to the console
        n, packet = W.DWORD(), struct.pack("<3H", 8, cols, rows)
        _kernel().WriteFile(self.handles[2], packet, len(packet), ctypes.byref(n), None)

    def close(self) -> None:
        if not self.closed:
            super().close()
            for fd in (self.r, self.w):
                try:
                    os.close(fd)
                except OSError:
                    pass
            _kernel().CloseHandle(self.handles[2])


class Slave(io.RawIOBase):
    def __init__(self, console: Console, master: Master):
        self.console, self.master, self.tty = console, master, master.tty

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        return b""

    def write(self, data) -> int:
        self.console.write_back(bytes(data))
        return len(data)

    @property
    def size(self):
        return self.master.size

    def resize(self, cols: int, rows: int) -> None:
        self.master.resize(cols, rows)

    def close(self) -> None:
        if not self.closed:
            super().close()
            self.console.let_go()


_made = 0


def pair(cols: int, rows: int):
    """(master, slave)"""
    global _made
    console = Console(cols or 80, rows or 24)
    name = f"/dev/ttys{(os.getpid() // 4 + _made) % 1000:03d}"
    _made += 1
    master = Master(console.output, console.input, console.signal, (cols or 80, rows or 24), name)
    slave = Slave(console, master)
    master.console = console
    return master, slave


# ======================================================================= in a program started in one

def attach() -> None:
    """The console this program was started in becomes its standard files."""
    name = os.environ.get(ATTACH)
    if os.name != "nt" or name is None:
        return
    import ctypes
    import msvcrt

    os.environ.pop(ATTACH)
    os.environ["MACTOWIN_TTY"] = name
    k = _kernel()
    try:
        ends = [os.open("CONIN$", os.O_RDWR | os.O_BINARY), os.open("CONOUT$", os.O_RDWR | os.O_BINARY)]      # type: ignore[attr-defined]
    except OSError:
        return
    for n, fd, std in ((0, ends[0], 0xFFFFFFF6), (1, ends[1], 0xFFFFFFF5), (2, ends[1], 0xFFFFFFF4)):
        os.dup2(fd, n, True)
        k.SetStdHandle(std, msvcrt.get_osfhandle(n))          # type: ignore[attr-defined]
    for fd in ends:
        if fd > 2:
            os.close(fd)
    mode, out = ctypes.c_uint32(), ctypes.c_void_p(msvcrt.get_osfhandle(1))      # type: ignore[attr-defined]
    if k.GetConsoleMode(out, ctypes.byref(mode)):
        k.SetConsoleMode(out, mode.value | 1 | 2 | 4)         # (4: it obeys escape sequences, as a Mac's terminals do)
    k.SetConsoleOutputCP(65001)
    k.SetConsoleCP(65001)
    sys.stdin = io.TextIOWrapper(open(0, "rb", closefd=False), encoding="utf-8", errors="replace")
    sys.stdout = io.TextIOWrapper(open(1, "wb", closefd=False), encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr = io.TextIOWrapper(open(2, "wb", closefd=False), encoding="utf-8", errors="replace", line_buffering=True)

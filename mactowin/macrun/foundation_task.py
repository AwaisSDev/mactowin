"""NSTask, NSPipe, NSFileHandle, NSStream and NSHost.

A file handle is one of the program's file descriptors (the same table read() and write() use), so
handles, pipes and C code mix. Reading a pipe goes through a host thread that collects what arrives:
the program's thread waits in the scheduler, not in the host's read(), and its other threads go on.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from typing import Optional

from .filelocks import share_open
from .foundation import _dict, new_array, new_string, py_str
from .foundation_collections import _cls_new, _items, _new, _raise, new_dictionary
from .foundation_extras import _set_error, data_bytes, new_data, url_path
from .libsystem import GuestFile
from .objc import Runtime, block_release, call_block, host_class

for _n, _s in (("NSTask", "NSObject"), ("NSPipe", "NSObject"), ("NSFileHandle", "NSObject"), ("NSStream", "NSObject"),
               ("NSInputStream", "NSStream"), ("NSOutputStream", "NSStream"), ("NSHost", "NSObject")):
    host_class(_n, _s)

POLL = 0.01                                          # seconds between looks at a process or a pipe


def _post(R: Runtime, name: str, obj: int, info=None) -> None:
    center = R.send(R.host("NSNotificationCenter").addr, "defaultCenter")
    R.send(center, "postNotificationName:object:userInfo:", new_string(R, name), obj,
           new_dictionary(R, info) if info else 0)


def _nap(R: Runtime) -> None:
    """Let other threads run, then retry the current call."""
    R.m.sched.block(time.time() + POLL)


def _path_or_url(R: Runtime, obj: int) -> str:
    return url_path(R, obj) if R.is_kind(obj, "NSURL") else py_str(R, obj)


# ======================================================================= NSFileHandle

class PipeReader:
    """Collects a pipe's data on a host thread."""

    def __init__(self, fh):
        self.fh, self.data, self.eof = fh, bytearray(), False
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                chunk = os.read(self.fh.fileno(), 65536)
            except (OSError, ValueError):
                chunk = b""
            with self.lock:
                self.data += chunk
                self.eof = not chunk
            if not chunk:
                return

    def take(self, n: int = -1) -> bytes:
        with self.lock:
            n = len(self.data) if n < 0 else min(n, len(self.data))
            out = bytes(self.data[:n])
            del self.data[:n]
            return out


class Handle:
    """An NSFileHandle's state."""

    def __init__(self, fd: int):
        self.fd = fd
        self.readable = self.writeable = 0           # handler blocks
        self.watching = False


def _libc(R: Runtime):
    return R.m.libc


def new_handle(R: Runtime, fd: int, obj: int = 0) -> int:
    obj = obj or R.alloc(R.host("NSFileHandle"))
    R.state[obj] = Handle(fd)
    return obj


def _handle(R: Runtime, obj: int) -> Handle:
    st = R.state.get(obj)
    return st if isinstance(st, Handle) else Handle(-1)


def _file(R: Runtime, obj: int) -> Optional[GuestFile]:
    return _libc(R).fds.get(_handle(R, obj).fd)


def _bad(R: Runtime, obj: int, sel: str) -> None:
    _raise(R, "NSFileHandleOperationException", f"*** -[NSConcreteFileHandle {sel}]: Bad file descriptor")


def _reader(f: GuestFile) -> Optional[PipeReader]:
    """The collector of a pipe-like file (None for a regular file)."""
    if not f.stream:
        return None
    r = getattr(f, "reader", None)
    if r is None:
        r = f.reader = PipeReader(f.fh)
    return r


def open_file(R: Runtime, path: str, mode: str) -> int:
    """Open a macOS path; the new descriptor, or -1."""
    L = _libc(R)
    try:
        flags = {"rb": os.O_RDONLY, "r+b": os.O_RDWR, "wb": os.O_WRONLY | os.O_CREAT | os.O_TRUNC, "ab": os.O_WRONLY | os.O_CREAT | os.O_APPEND}[mode]
        fh = open(share_open(R.m.map_path(path), flags), mode, buffering=0)      # (while open it can be renamed and removed)
    except OSError:
        return -1
    fd = L._next_fd()
    L.fds[fd] = GuestFile(fh, path, "r" in mode or "+" in mode, "r" not in mode or "+" in mode, fd)
    return fd


_MODES = {"Reading": "rb", "Writing": "r+b", "Updating": "r+b"}


@_cls_new("NSFileHandle", "fileHandleForReadingAtPath:", "fileHandleForWritingAtPath:", "fileHandleForUpdatingAtPath:",
          "fileHandleForReadingFromURL:error:", "fileHandleForWritingToURL:error:", "fileHandleForUpdatingURL:error:")
def _fh_open(R, cls, sel):
    path = _path_or_url(R, R.x(2)) if R.x(2) else ""
    fd = open_file(R, path, next(m for k, m in _MODES.items() if k in sel)) if path else -1
    if fd < 0:
        if sel.endswith("error:"):
            _set_error(R, R.x(3), f"The file “{os.path.basename(path)}” couldn’t be opened.", 260 if path else 4)
        return R.ret(0)
    R.ret(new_handle(R, fd))


@_cls_new("NSFileHandle", "fileHandleWithStandardInput", "fileHandleWithStandardOutput", "fileHandleWithStandardError")
def _fh_standard(R, cls, sel):
    kept = R.data_cells.setdefault("standard_handles", {})
    if sel not in kept:
        kept[sel] = new_handle(R, 0 if "Input" in sel else 1 if "Output" in sel else 2)
    R.ret(kept[sel])


@_cls_new("NSFileHandle", "fileHandleWithNullDevice")
def _fh_null(R, cls, sel):
    L = _libc(R)
    fd = L._next_fd()
    L.fds[fd] = GuestFile(open(os.devnull, "r+b", buffering=0), "/dev/null", True, True, fd)
    R.ret(new_handle(R, fd))


@_new("NSFileHandle", "initWithFileDescriptor:", "initWithFileDescriptor:closeOnDealloc:")
def _fh_init(R, obj, sel):
    R.ret(new_handle(R, R.x(2) & 0xFFFFFFFF, obj))


@_new("NSFileHandle", "fileDescriptor")
def _fh_fd(R, obj, sel):
    R.ret(_handle(R, obj).fd & 0xFFFFFFFF)


def _read(R: Runtime, f: GuestFile, want: int) -> Optional[bytes]:
    """want bytes (-1: up to the end; 0: whatever is there); None after parking the thread to wait."""
    r = _reader(f)
    if r is None:
        try:
            return f.fh.read(want if want > 0 else -1) or b""
        except (OSError, ValueError):
            return b""
    if r.eof or (want == 0 and r.data) or (want > 0 and len(r.data) >= want):
        return r.take(want if want > 0 else -1)
    _nap(R)
    return None


@_new("NSFileHandle", "readDataToEndOfFile", "availableData", "readDataOfLength:", "readDataUpToLength:error:",
      "readDataToEndOfFileAndReturnError:")
def _fh_read(R, obj, sel):
    f = _file(R, obj)
    if f is None:
        if sel.endswith("rror:"):
            _set_error(R, R.x(3) if "Length" in sel else R.x(2), "Bad file descriptor", 256)
            return R.ret(0)
        return _bad(R, obj, sel)
    want = R.x(2) if "Length" in sel else 0 if sel == "availableData" else -1
    if "Length" in sel and want == 0:
        return R.ret(new_data(R, b""))
    if want >> 62 and want > 0:                      # NSUIntegerMax, NSIntegerMax: everything
        want = -1
    data = _read(R, f, want)
    if data is not None:
        R.ret(new_data(R, data))


@_new("NSFileHandle", "writeData:", "writeData:error:")
def _fh_write(R, obj, sel):
    f = _file(R, obj)
    try:
        if f is None:
            raise OSError("Bad file descriptor")
        data = data_bytes(R, R.x(2))
        if f.fh is None or f.fd in (1, 2) and not getattr(f, "stream", False):
            _libc(R).flush_all()
        while data:
            n = f.fh.write(data)
            data = data[n:] if n is not None else data
        f.fh.flush()
    except (OSError, ValueError) as e:
        if sel == "writeData:error:":
            _set_error(R, R.x(3), str(e), 512)
            return R.ret(0)
        return _raise(R, "NSFileHandleOperationException", f"*** -[NSConcreteFileHandle writeData:]: {e}")
    R.ret(1)


@_new("NSFileHandle", "offsetInFile", "getOffset:error:", "seekToEndOfFile", "seekToEndReturningOffset:error:",
      "seekToFileOffset:", "seekToOffset:error:", "truncateFileAtOffset:", "truncateAtOffset:error:")
def _fh_seek(R, obj, sel):
    f = _file(R, obj)
    try:
        if f is None:
            raise OSError("Bad file descriptor")
        if "End" in sel:
            f.fh.seek(0, 2)
        elif sel.startswith("seek"):
            f.fh.seek(R.x(2))
        elif sel.startswith("truncate"):
            f.fh.truncate(R.x(2))
            f.fh.seek(R.x(2))
        at = f.fh.tell()
    except (OSError, ValueError) as e:
        if sel.endswith("error:"):
            _set_error(R, R.x(3), str(e), 256)
            return R.ret(0)
        return _raise(R, "NSFileHandleOperationException", f"*** -[NSConcreteFileHandle {sel}]: {e}")
    if sel in ("getOffset:error:", "seekToEndReturningOffset:error:"):
        if R.x(2):
            R.m.put_u64(R.x(2), at)
        at = 1
    R.ret(1 if sel in ("seekToOffset:error:", "truncateAtOffset:error:") else at)


@_new("NSFileHandle", "synchronizeFile", "synchronizeAndReturnError:")
def _fh_sync(R, obj, sel):
    R.ret(1)                                         # (writes here are unbuffered already)


def close_fd(R: Runtime, fd: int) -> None:
    L = _libc(R)
    f = L.fds.get(fd)
    if f is None or fd < 3:
        return
    del L.fds[fd]
    if not any(o is f for o in L.fds.values()):
        try:
            f.fh.close()
        except OSError:
            pass


@_new("NSFileHandle", "closeFile", "closeAndReturnError:")
def _fh_close(R, obj, sel):
    st = _handle(R, obj)
    close_fd(R, st.fd)
    st.fd, st.readable, st.writeable = -1, 0, 0
    R.ret(1)


@_new("NSFileHandle", "setReadabilityHandler:", "setWriteabilityHandler:")
def _fh_set_handler(R, obj, sel):
    st = _handle(R, obj)
    attr = "readable" if sel.startswith("setRead") else "writeable"
    old = getattr(st, attr)
    setattr(st, attr, R.send(R.x(2), "copy") if R.x(2) else 0)
    if old:
        block_release(R, old)
    if not st.watching and (st.readable or st.writeable):
        st.watching = True
        _watch(R, obj, st)


def _watch(R: Runtime, obj: int, st: Handle) -> None:
    """Call the handlers whenever there is something to read (or room to write), until they are gone."""
    from .dispatch import later

    def look():
        f = _file(R, obj)
        if f is None or not (st.readable or st.writeable):
            st.watching = False
            return
        r = _reader(f) if st.readable else None
        if st.readable and (r is None or r.data or r.eof):
            call_block(R, st.readable, obj)
        if st.writeable:
            call_block(R, st.writeable, obj)
        later(R, POLL, look)
    later(R, 0.0, look)


@_new("NSFileHandle", "readabilityHandler", "writeabilityHandler")
def _fh_handler(R, obj, sel):
    R.ret(getattr(_handle(R, obj), "readable" if sel.startswith("read") else "writeable"))


@_new("NSFileHandle", "waitForDataInBackgroundAndNotify", "waitForDataInBackgroundAndNotifyForModes:",
      "readInBackgroundAndNotify", "readInBackgroundAndNotifyForModes:",
      "readToEndOfFileInBackgroundAndNotify", "readToEndOfFileInBackgroundAndNotifyForModes:")
def _fh_background(R, obj, sel):
    from .dispatch import later

    def look():
        f = _file(R, obj)
        if f is None:
            return
        r = _reader(f)
        if r is not None and not r.eof and (sel.startswith("readTo") or not r.data):
            return later(R, POLL, look)
        if sel.startswith("wait"):
            return _post(R, "NSFileHandleDataAvailableNotification", obj)
        data = r.take() if r is not None else (f.fh.read() or b"")
        _post(R, "NSFileHandleReadToEndOfFileCompletionNotification" if sel.startswith("readTo") else
              "NSFileHandleReadCompletionNotification", obj,
              [(new_string(R, "NSFileHandleNotificationDataItem"), new_data(R, data))])
    later(R, 0.0, look)


# ======================================================================= NSPipe

def _pipe(R: Runtime, obj: int) -> list:
    st = R.state.get(obj)
    if not isinstance(st, list) or len(st) != 2:
        L = _libc(R)
        ends = []
        for i, h in enumerate(os.pipe()):
            fd = L._next_fd()
            f = L.fds[fd] = GuestFile(os.fdopen(h, "wb" if i else "rb", 0), "<pipe>", not i, bool(i), fd)
            f.stream = True
            ends.append(new_handle(R, fd))
        st = R.state[obj] = ends
    return st


@_cls_new("NSPipe", "pipe")
def _pipe_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    _pipe(R, obj)
    R.ret(obj)


@_new("NSPipe", "init")
def _pipe_init(R, obj, sel):
    _pipe(R, obj)
    R.ret(obj)


@_new("NSPipe", "fileHandleForReading", "fileHandleForWriting")
def _pipe_end(R, obj, sel):
    R.ret(_pipe(R, obj)[sel.endswith("Writing")])


# ======================================================================= NSTask

class Task:
    def __init__(self):
        self.path = ""
        self.args = 0
        self.env = 0
        self.cwd = ""
        self.io = [0, 0, 0]                          # NSPipe or NSFileHandle for stdin, stdout, stderr
        self.proc = None
        self.pid = 0
        self.handler = 0
        self.told = False


def _task(R: Runtime, obj: int) -> Task:
    st = R.state.get(obj)
    if not isinstance(st, Task):
        st = R.state[obj] = Task()
    return st


@_new("NSTask", "init")
def _task_init(R, obj, sel):
    _task(R, obj)
    R.ret(obj)


@_new("NSTask", "setLaunchPath:", "setExecutableURL:")
def _task_set_path(R, obj, sel):
    _task(R, obj).path = _path_or_url(R, R.x(2)) if R.x(2) else ""


@_new("NSTask", "launchPath")
def _task_path(R, obj, sel):
    R.ret(new_string(R, _task(R, obj).path) if _task(R, obj).path else 0)


@_new("NSTask", "executableURL", "currentDirectoryURL")
def _task_url(R, obj, sel):
    from .foundation_extras import file_url, new_url

    p = _task(R, obj).path if sel == "executableURL" else _cwd(R, obj)
    R.ret(new_url(R, file_url(p)) if p else 0)


@_new("NSTask", "setArguments:")
def _task_set_args(R, obj, sel):
    _task(R, obj).args = R.send(R.x(2), "copy") if R.x(2) else 0


@_new("NSTask", "arguments")
def _task_args(R, obj, sel):
    R.ret(_task(R, obj).args)


@_new("NSTask", "setEnvironment:")
def _task_set_env(R, obj, sel):
    _task(R, obj).env = R.send(R.x(2), "copy") if R.x(2) else 0


@_new("NSTask", "environment")
def _task_env(R, obj, sel):
    R.ret(_task(R, obj).env)


@_new("NSTask", "setCurrentDirectoryPath:", "setCurrentDirectoryURL:")
def _task_set_cwd(R, obj, sel):
    _task(R, obj).cwd = _path_or_url(R, R.x(2)) if R.x(2) else ""


def _cwd(R: Runtime, obj: int) -> str:
    from .libsystem import guest_path_str

    return _task(R, obj).cwd or guest_path_str(os.getcwd())


@_new("NSTask", "currentDirectoryPath")
def _task_cwd(R, obj, sel):
    R.ret(new_string(R, _cwd(R, obj)))


_STREAMS = {"standardInput": 0, "standardOutput": 1, "standardError": 2}


@_new("NSTask", *_STREAMS)
def _task_stream(R, obj, sel):
    st = _task(R, obj)
    i = _STREAMS[sel]
    if not st.io[i]:
        st.io[i] = R.send(R.host("NSFileHandle").addr, "fileHandleWithS" + sel[1:])
    R.ret(st.io[i])


@_new("NSTask", *["setS" + s[1:] + ":" for s in _STREAMS])
def _task_set_stream(R, obj, sel):
    _task(R, obj).io[_STREAMS["s" + sel[4:-1]]] = R.x(2)


@_new("NSTask", "setQualityOfService:", "setStartsNewProcessGroup:", "setPreferredArchitectures:")
def _task_ignored(R, obj, sel):
    pass


def _launch(R: Runtime, obj: int) -> str:
    """Start the task; what went wrong, or ''."""
    from .process import _children, spawn

    st = _task(R, obj)
    if st.proc is not None:
        return "task already launched"
    if not st.path:
        return "launch path not set"
    L = _libc(R)
    env = {py_str(R, k): py_str(R, v) for k, v in _dict(R, st.env).values()} if st.env else \
        dict(getattr(R.m, "env", None) or os.environ)
    actions, ours = [], []
    for i, io in enumerate(st.io):
        if not io:
            continue
        handle = _pipe(R, io)[0 if i == 0 else 1] if R.is_kind(io, "NSPipe") else io
        fd = _handle(R, handle).fd
        if fd not in L.fds:
            return "a standard stream's file handle is closed"
        actions.append(("dup2", fd, i))
        if handle is not io and fd not in ours:
            ours.append(fd)
    if st.cwd:
        actions.append(("chdir", R.m.map_path(st.cwd)))
    argv = [st.path] + [py_str(R, a) for a in _items(R, st.args)]
    pid, err = spawn(L, st.path, argv, env, actions, search=False, more_files=False)
    if pid is None:
        return "launch path not accessible"
    st.pid, st.proc = pid, _children(L).pop(pid)
    for fd in ours:                                  # the child has its ends of the pipes: drop ours
        close_fd(R, fd)
    _follow(R, obj, st)
    return ""


def _follow(R: Runtime, obj: int, st: Task) -> None:
    from .dispatch import later

    def look():
        if st.told:
            return
        if st.proc.poll() is None:
            return later(R, POLL, look)
        _ended(R, obj, st)
    later(R, POLL, look)


def _ended(R: Runtime, obj: int, st: Task) -> None:
    if st.told:
        return
    st.told = True
    if st.handler:
        call_block(R, st.handler, obj)
    else:
        _post(R, "NSTaskDidTerminateNotification", obj)


@_new("NSTask", "launch")
def _task_launch(R, obj, sel):
    problem = _launch(R, obj)
    if problem:
        _raise(R, "NSInvalidArgumentException", problem)


@_new("NSTask", "launchAndReturnError:")
def _task_launch_error(R, obj, sel):
    problem = _launch(R, obj)
    if problem:
        name = os.path.basename(_task(R, obj).path)
        _set_error(R, R.x(2), f"The file “{name}” doesn’t exist." if "accessible" in problem else problem, 4)
    R.ret(0 if problem else 1)


@_cls_new("NSTask", "launchedTaskWithLaunchPath:arguments:", "launchedTaskWithExecutableURL:arguments:error:terminationHandler:")
def _task_launched(R, cls, sel):
    path, args, err, handler = R.x(2), R.x(3), R.x(4), R.x(5)
    obj = R.send(R.send(cls, "alloc"), "init")
    st = _task(R, obj)
    st.path, st.args = _path_or_url(R, path), args
    if sel.endswith("Handler:") and handler:
        st.handler = R.send(handler, "copy")
    problem = _launch(R, obj)
    if problem and sel.endswith("arguments:"):
        return _raise(R, "NSInvalidArgumentException", problem)
    if problem:
        _set_error(R, err, problem, 4)
    R.ret(0 if problem else obj)


@_new("NSTask", "isRunning")
def _task_running(R, obj, sel):
    st = _task(R, obj)
    R.ret(1 if st.proc is not None and st.proc.poll() is None else 0)


@_new("NSTask", "waitUntilExit")
def _task_wait(R, obj, sel):
    st = _task(R, obj)
    if st.proc is not None and st.proc.poll() is None:
        _nap(R)


@_new("NSTask", "terminationStatus", "terminationReason")
def _task_status(R, obj, sel):
    st = _task(R, obj)
    code = st.proc.poll() if st.proc is not None else None
    if code is None:
        return _raise(R, "NSInvalidArgumentException",
                      "task still running" if st.proc is not None else "task not launched")
    if sel == "terminationReason":
        return R.ret(2 if code < 0 else 1)           # an uncaught signal, or exit
    R.ret(abs(code) & 0xFFFFFFFF)


@_new("NSTask", "terminate", "interrupt")
def _task_kill(R, obj, sel):
    st = _task(R, obj)
    if st.proc is not None and st.proc.poll() is None:
        try:
            if sel == "interrupt" and os.name != "nt":
                import signal
                st.proc.send_signal(signal.SIGINT)
            else:
                st.proc.terminate()
        except OSError:
            pass


@_new("NSTask", "suspend", "resume")
def _task_suspend(R, obj, sel):
    st = _task(R, obj)
    if os.name == "nt" or st.proc is None or st.proc.poll() is not None:
        return R.ret(0)
    import signal

    st.proc.send_signal(signal.SIGSTOP if sel == "suspend" else signal.SIGCONT)
    R.ret(1)


@_new("NSTask", "processIdentifier")
def _task_pid(R, obj, sel):
    R.ret(_task(R, obj).pid)


@_new("NSTask", "setTerminationHandler:")
def _task_set_handler(R, obj, sel):
    _task(R, obj).handler = R.send(R.x(2), "copy") if R.x(2) else 0


@_new("NSTask", "terminationHandler")
def _task_handler(R, obj, sel):
    R.ret(_task(R, obj).handler)


# ======================================================================= NSStream

NOT_OPEN, OPEN, AT_END, CLOSED, FAILED = 0, 2, 5, 6, 7
EV_OPENED, EV_BYTES, EV_SPACE, EV_ERROR, EV_END = 1, 2, 4, 8, 16


class StreamState:
    def __init__(self, data: Optional[bytes] = None, path: str = "", append: bool = False):
        self.data, self.path, self.append = data, path, append
        self.at = 0
        self.out: Optional[bytearray] = None         # an output stream to memory
        self.fh = None
        self.status = NOT_OPEN
        self.error = 0
        self.delegate = 0
        self.scheduled = self.ticking = False
        self.told_open = False


def _stream(R: Runtime, obj: int) -> StreamState:
    st = R.state.get(obj)
    if not isinstance(st, StreamState):
        st = R.state[obj] = StreamState()
    return st


@_new("NSInputStream", "initWithData:", "initWithFileAtPath:", "initWithURL:")
def _is_init(R, obj, sel):
    v = R.x(2)
    R.state[obj] = StreamState(data=data_bytes(R, v)) if sel == "initWithData:" else \
        StreamState(path=_path_or_url(R, v) if v else "")
    R.ret(obj)


@_cls_new("NSInputStream", "inputStreamWithData:", "inputStreamWithFileAtPath:", "inputStreamWithURL:")
def _is_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init" + sel[len("inputStream"):], R.x(2)))


@_new("NSOutputStream", "initToMemory", "initToFileAtPath:append:", "initWithURL:append:")
def _os_init(R, obj, sel):
    st = R.state[obj] = StreamState()
    if sel == "initToMemory":
        st.out = bytearray()
    else:
        st.path, st.append = _path_or_url(R, R.x(2)) if R.x(2) else "", bool(R.x(3) & 0xFF)
    R.ret(obj)


@_cls_new("NSOutputStream", "outputStreamToMemory", "outputStreamToFileAtPath:append:", "outputStreamWithURL:append:")
def _os_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init" + sel[len("outputStream"):], *([R.x(2), R.x(3)] if ":" in sel else [])))


@_new("NSStream", "open")
def _st_open(R, obj, sel):
    st = _stream(R, obj)
    if st.status != NOT_OPEN:
        return
    st.status = OPEN
    if st.path:
        try:
            mode = "rb" if R.is_kind(obj, "NSInputStream") else "ab" if st.append else "wb"
            st.fh = open(R.m.map_path(st.path), mode)
        except OSError as e:
            st.status = FAILED
            cell = R.m.alloc_data(8)
            _set_error(R, cell, os.strerror(e.errno or 2), e.errno or 2)
            st.error = R.m.u64(cell)
    elif st.data is None and st.out is None:
        st.status = FAILED
    _tick(R, obj, st)


@_new("NSStream", "close")
def _st_close(R, obj, sel):
    st = _stream(R, obj)
    if st.fh is not None:
        st.fh.close()
        st.fh = None
    st.status = CLOSED


def _peek(st: StreamState) -> bool:
    """Is there more to read?"""
    if st.fh is not None:
        return bool(st.fh.peek(1)) if hasattr(st.fh, "peek") else True
    return st.data is not None and st.at < len(st.data)


@_new("NSInputStream", "read:maxLength:")
def _is_read(R, obj, sel):
    st = _stream(R, obj)
    if st.status == FAILED:
        return R.ret((1 << 64) - 1)
    if st.status not in (OPEN, AT_END):
        return R.ret(0)
    n = R.x(3)
    data = st.fh.read(n) if st.fh is not None else (st.data or b"")[st.at:st.at + n]
    st.at += len(data)
    if data:
        R.m.write(R.x(2), data)
    elif n:
        st.status = AT_END
    R.ret(len(data))


@_new("NSInputStream", "getBuffer:length:")
def _is_buffer(R, obj, sel):
    R.ret(0)


@_new("NSInputStream", "hasBytesAvailable")
def _is_has(R, obj, sel):
    st = _stream(R, obj)
    R.ret(1 if st.status == OPEN and _peek(st) else 0)


@_new("NSOutputStream", "write:maxLength:")
def _os_write(R, obj, sel):
    st = _stream(R, obj)
    if st.status != OPEN:
        return R.ret((1 << 64) - 1)
    data = R.m.read(R.x(2), R.x(3)) if R.x(3) else b""
    if st.out is not None:
        st.out += data
    else:
        st.fh.write(data)
        st.fh.flush()
    R.ret(len(data))


@_new("NSOutputStream", "hasSpaceAvailable")
def _os_has(R, obj, sel):
    R.ret(1 if _stream(R, obj).status == OPEN else 0)


@_new("NSStream", "streamStatus")
def _st_status(R, obj, sel):
    R.ret(_stream(R, obj).status)


@_new("NSStream", "streamError")
def _st_error(R, obj, sel):
    R.ret(_stream(R, obj).error)


@_new("NSStream", "propertyForKey:")
def _st_property(R, obj, sel):
    st, key = _stream(R, obj), py_str(R, R.x(2))
    if "DataWrittenToMemoryStream" in key and st.out is not None:
        return R.ret(new_data(R, bytes(st.out)))
    if "FileCurrentOffset" in key:
        return R.ret(R.send(R.host("NSNumber").addr, "numberWithUnsignedLongLong:", st.fh.tell() if st.fh else st.at))
    R.ret(0)


@_new("NSStream", "setProperty:forKey:")
def _st_set_property(R, obj, sel):
    R.ret(0)


@_new("NSStream", "setDelegate:")
def _st_set_delegate(R, obj, sel):
    _stream(R, obj).delegate = R.x(2)


@_new("NSStream", "delegate")
def _st_delegate(R, obj, sel):
    R.ret(_stream(R, obj).delegate)


@_new("NSStream", "scheduleInRunLoop:forMode:")
def _st_schedule(R, obj, sel):
    st = _stream(R, obj)
    st.scheduled = True
    _tick(R, obj, st)


@_new("NSStream", "removeFromRunLoop:forMode:")
def _st_unschedule(R, obj, sel):
    _stream(R, obj).scheduled = False


def _tick(R: Runtime, obj: int, st: StreamState) -> None:
    """A scheduled, open stream tells its delegate what it can do, once per turn of the run loop."""
    from .dispatch import later

    if not st.scheduled or st.status == NOT_OPEN or st.ticking:
        return
    st.ticking = True

    def turn():
        st.ticking = False
        if not st.scheduled or not st.delegate or st.status in (NOT_OPEN, CLOSED):
            return
        if st.status == FAILED:
            event, st.scheduled = EV_ERROR, False
        elif not st.told_open:
            event, st.told_open = EV_OPENED, True
        elif R.is_kind(obj, "NSInputStream"):
            event = EV_BYTES if _peek(st) else EV_END
            if event == EV_END:
                st.status, st.scheduled = AT_END, False
        else:
            event = EV_SPACE
        if R.responds(st.delegate, "stream:handleEvent:"):
            R.send(st.delegate, "stream:handleEvent:", obj, event)
        _tick(R, obj, st)
    later(R, 0.0, turn)


# ======================================================================= NSHost

@_cls_new("NSHost", "currentHost", "hostWithName:", "hostWithAddress:")
def _host_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = socket.gethostname() if sel == "currentHost" else py_str(R, R.x(2))
    R.ret(obj)


@_new("NSHost", "name", "localizedName")
def _host_name(R, obj, sel):
    name = str(R.state.get(obj, ""))
    R.ret(new_string(R, name if sel == "name" else name.split(".")[0]))


@_new("NSHost", "names")
def _host_names(R, obj, sel):
    R.ret(new_array(R, [new_string(R, str(R.state.get(obj, "")))]))


@_new("NSHost", "address", "addresses")
def _host_addresses(R, obj, sel):
    try:
        found = sorted({a[4][0] for a in socket.getaddrinfo(str(R.state.get(obj, "")), None)})
    except OSError:
        found = ["127.0.0.1"]
    R.ret(new_array(R, [new_string(R, a) for a in found]) if sel == "addresses" else new_string(R, found[0]))


__all__ = ["new_handle", "open_file", "close_fd"]

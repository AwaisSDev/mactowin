"""Core Foundation's streams (the same objects as NSInputStream and NSOutputStream) and CFNetwork's HTTP
messages: requests and responses taken apart and put together."""

from __future__ import annotations

import base64
from typing import List, Optional, Tuple

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, host_class, method


def _R(L) -> Runtime:
    return L.m.objc


# ======================================================================= streams

def _make(R: Runtime, cls: str, sel: str, *args) -> int:
    return R.send(R.send(R.host(cls).addr, "alloc"), sel, *args)


@libc("CFReadStreamCreateWithBytesNoCopy")
def _from_bytes(L):
    # (allocator, bytes, length, deallocator)
    from .foundation_extras import new_data

    data = new_data(_R(L), bytes(L.m.read(L.arg(1), L.arg(2))) if L.arg(2) else b"")
    L.ret(_make(_R(L), "NSInputStream", "initWithData:", data))


@libc("CFReadStreamCreateWithFile")
def _from_file(L):
    L.ret(_make(_R(L), "NSInputStream", "initWithURL:", L.arg(1)))


@libc("CFWriteStreamCreateWithFile")
def _to_file(L):
    L.ret(_make(_R(L), "NSOutputStream", "initWithURL:append:", L.arg(1), 0))


@libc("CFWriteStreamCreateWithAllocatedBuffers")
def _to_memory(L):
    L.ret(_make(_R(L), "NSOutputStream", "initToMemory"))


@libc("CFStreamCreatePairWithSocketToHost", "CFStreamCreatePairWithSocket", "CFStreamCreatePairWithPeerSocketSignature")
def _pair(L):
    # (..., *read, *write): no network streams here
    first = 3 if L.stub_kind.endswith("Host") else 2
    for cell in (L.arg(first), L.arg(first + 1)):
        if cell:
            L.m.put_u64(cell, 0)


@libc("CFReadStreamOpen", "CFWriteStreamOpen")
def _open(L):
    R, s = _R(L), L.arg(0)
    R.send(s, "open")
    L.ret(int(R.send(s, "streamStatus") != 7))            # 7: an error


@libc("CFReadStreamClose", "CFWriteStreamClose")
def _close(L):
    _R(L).send(L.arg(0), "close")


@libc("CFReadStreamRead")
def _read(L):
    L.ret(_R(L).send(L.arg(0), "read:maxLength:", L.arg(1), L.arg(2)))


@libc("CFWriteStreamWrite")
def _write(L):
    L.ret(_R(L).send(L.arg(0), "write:maxLength:", L.arg(1), L.arg(2)))


@libc("CFReadStreamHasBytesAvailable")
def _available(L):
    L.ret(_R(L).send(L.arg(0), "hasBytesAvailable") & 0xFF)


@libc("CFWriteStreamCanAcceptBytes")
def _accepts(L):
    L.ret(_R(L).send(L.arg(0), "hasSpaceAvailable") & 0xFF)


@libc("CFReadStreamGetStatus", "CFWriteStreamGetStatus")
def _status(L):
    n = _R(L).send(L.arg(0), "streamStatus")
    L.ret(0xFFFFFFFFFFFFFFFF if n == 7 else n)            # (CFStream's error is -1)


@libc("CFReadStreamCopyError", "CFWriteStreamCopyError")
def _error(L):
    L.ret(_R(L).send(L.arg(0), "streamError"))


@libc("CFReadStreamGetError", "CFWriteStreamGetError")
def _error_pair(L):
    R = _R(L)
    e = R.send(L.arg(0), "streamError")
    code = R.send(e, "code") if e else 0                  # {domain (1: POSIX), code}
    L.ret(1 if e else 0)
    L.m.set_x(1, code & 0xFFFFFFFF)


@libc("CFReadStreamCopyProperty", "CFWriteStreamCopyProperty")
def _property(L):
    L.ret(_R(L).send(L.arg(0), "propertyForKey:", L.arg(1)))


@libc("CFReadStreamSetProperty", "CFWriteStreamSetProperty")
def _set_property(L):
    L.ret(_R(L).send(L.arg(0), "setProperty:forKey:", L.arg(2), L.arg(1)) & 0xFF)


host_class("__CFStreamClient", "NSObject")


@method("__CFStreamClient", "stream:handleEvent:")
def _client_event(R, obj, sel):
    flags, callback, info = R.state[obj]
    if R.x(3) & flags and callback:
        R.m.call(callback, R.x(2), R.x(3), info)


@libc("CFReadStreamSetClient", "CFWriteStreamSetClient")
def _set_client(L):
    # (stream, events, callback, {version, info, retain, release, description} *)
    R, s, flags, callback, context = _R(L), L.arg(0), L.arg(1), L.arg(2), L.arg(3)
    if not callback:
        R.send(s, "setDelegate:", 0)
        return L.ret(1)
    client = R.alloc(R.host("__CFStreamClient"))
    info, retain = (L.m.u64(context + 8), L.m.u64(context + 16)) if context else (0, 0)
    if info and retain:
        info = L.m.call(retain, info)
    R.state[client] = (flags, callback, info)
    R.state[("stream-client", s)] = client
    R.send(s, "setDelegate:", client)
    L.ret(1)


@libc("CFReadStreamScheduleWithRunLoop", "CFWriteStreamScheduleWithRunLoop")
def _schedule(L):
    _R(L).send(L.arg(0), "scheduleInRunLoop:forMode:", L.arg(1), L.arg(2))


@libc("CFReadStreamUnscheduleFromRunLoop", "CFWriteStreamUnscheduleFromRunLoop")
def _unschedule(L):
    _R(L).send(L.arg(0), "removeFromRunLoop:forMode:", L.arg(1), L.arg(2))


@libc("CFReadStreamSetDispatchQueue", "CFWriteStreamSetDispatchQueue")
def _queue(L):
    R = _R(L)
    loop = R.send(R.host("NSRunLoop").addr, "mainRunLoop")
    R.send(L.arg(0), "scheduleInRunLoop:forMode:" if L.arg(1) else "removeFromRunLoop:forMode:", loop,
           new_string(R, "kCFRunLoopDefaultMode"))


@libc("CFPropertyListWrite")
def _write_plist(L):
    # (plist, stream, format, options, *error) -> how many bytes
    from .foundation_extras import data_bytes

    R, stream = _R(L), L.arg(1)
    data = R.send(R.host("NSPropertyListSerialization").addr, "dataWithPropertyList:format:options:error:",
                  L.arg(0), L.arg(2), L.arg(3), L.arg(4))
    raw = data_bytes(R, data) if data else b""
    if not raw:
        return L.ret(0)
    buffer = L.m.libc.malloc_(len(raw))
    L.m.write(buffer, raw)
    n = R.send(stream, "write:maxLength:", buffer, len(raw))
    L.m.libc.free_(buffer)
    L.ret(n if 0 < n <= len(raw) else 0)


# ======================================================================= HTTP messages

host_class("__CFHTTPMessage", "NSObject")


class Message:
    """A request or a response, whole or still arriving."""

    def __init__(self, request: bool):
        self.request, self.version = request, "HTTP/1.1"
        self.method, self.url = "", ""
        self.status, self.reason = 0, ""
        self.headers: List[Tuple[str, str]] = []
        self.body = b""
        self.waiting: Optional[bytes] = b""               # the head so far; None when it is complete

    def append(self, data: bytes) -> bool:
        if self.waiting is None:
            self.body += data
            return True
        self.waiting += data
        head = self.waiting.lstrip(b"\r\n")
        ends = [(head.index(e), len(e)) for e in (b"\r\n\r\n", b"\n\n") if e in head]
        if not ends:
            return True
        at, n = min(ends)
        self.body, self.waiting = head[at + n:], None
        return self.parse(head[:at].decode("latin-1"))

    def parse(self, head: str) -> bool:
        lines = head.replace("\r\n", "\n").split("\n")
        first = lines[0].split(" ", 2)
        if self.request:
            if len(first) < 2:
                return False
            self.method, self.url = first[0], first[1]
            self.version = first[2].strip() if len(first) > 2 else "HTTP/1.0"
        else:
            if len(first) < 2 or not first[1].isdigit():
                return False
            self.version, self.status = first[0], int(first[1])
            self.reason = first[2] if len(first) > 2 else ""
        for line in lines[1:]:
            if line[:1] in (" ", "\t") and self.headers:  # a value that goes on
                name, value = self.headers[-1]
                self.headers[-1] = (name, f"{value} {line.strip()}")
            elif ":" in line:
                name, value = line.split(":", 1)
                self.headers.append((name.strip(), value.strip()))
        return True

    def value(self, name: str) -> Optional[str]:
        found = [v for n, v in self.headers if n.lower() == name.lower()]
        return ", ".join(found) if found else None

    def set(self, name: str, value: Optional[str]) -> None:
        at = next((i for i, (n, _v) in enumerate(self.headers) if n.lower() == name.lower()), len(self.headers))
        self.headers = [(n, v) for n, v in self.headers if n.lower() != name.lower()]
        if value is not None:
            self.headers.insert(at, (name, value))

    def first_line(self) -> str:
        from urllib.parse import urlsplit

        if not self.request:
            return f"{self.version} {self.status} {self.reason}".rstrip()
        parts = urlsplit(self.url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "") if parts.scheme else self.url
        return f"{self.method} {path} {self.version}"

    def whole(self) -> bytes:
        from urllib.parse import urlsplit

        headers = list(self.headers)
        host = urlsplit(self.url).netloc.rpartition("@")[2] if self.request else ""
        if host and self.value("Host") is None:
            headers.insert(0, ("Host", host))
        head = "\r\n".join([self.first_line()] + [f"{n}: {v}" for n, v in headers])
        return head.encode("latin-1", "replace") + b"\r\n\r\n" + self.body


def _new(R: Runtime, msg: Message) -> int:
    obj = R.alloc(R.host("__CFHTTPMessage"))
    R.state[obj] = msg
    return obj


def _msg(L) -> Message:
    return L.m.objc.state[L.arg(0)]


def _text(L, text: Optional[str]) -> None:
    L.ret(new_string(_R(L), text) if text is not None else 0)


@libc("CFHTTPMessageCreateEmpty")
def _empty(L):
    L.ret(_new(_R(L), Message(bool(L.arg(1) & 0xFF))))


@libc("CFHTTPMessageCreateRequest")
def _request(L):
    # (allocator, method, url, version)
    from .foundation_extras import url_text

    R, msg = _R(L), Message(True)
    msg.method, msg.url, msg.waiting = py_str(R, L.arg(1)), url_text(R, L.arg(2)), None
    msg.version = py_str(R, L.arg(3)) if L.arg(3) else msg.version
    L.ret(_new(R, msg))


@libc("CFHTTPMessageCreateResponse")
def _response(L):
    # (allocator, status, description, version)
    from http.client import responses

    R, msg = _R(L), Message(False)
    msg.status, msg.waiting = L.arg(1), None
    msg.reason = py_str(R, L.arg(2)) if L.arg(2) else responses.get(msg.status, "")
    msg.version = py_str(R, L.arg(3)) if L.arg(3) else msg.version
    L.ret(_new(R, msg))


@libc("CFHTTPMessageCreateCopy")
def _copy(L):
    import copy

    twin = copy.copy(L.m.objc.state[L.arg(1)])
    twin.headers = list(twin.headers)
    L.ret(_new(_R(L), twin))


@libc("CFHTTPMessageAppendBytes")
def _append(L):
    L.ret(int(_msg(L).append(bytes(L.m.read(L.arg(1), L.arg(2))) if L.arg(2) else b"")))


@libc("CFHTTPMessageIsHeaderComplete", "CFHTTPMessageIsRequest", "CFHTTPMessageGetResponseStatusCode")
def _facts(L):
    msg = _msg(L)
    L.ret(int({"CFHTTPMessageIsHeaderComplete": msg.waiting is None, "CFHTTPMessageIsRequest": msg.request}.get(
        L.stub_kind, msg.status)))


@libc("CFHTTPMessageCopyResponseStatusLine", "CFHTTPMessageCopyRequestMethod", "CFHTTPMessageCopyVersion")
def _lines(L):
    msg = _msg(L)
    _text(L, {"CFHTTPMessageCopyResponseStatusLine": None if msg.request else msg.first_line(),
              "CFHTTPMessageCopyRequestMethod": msg.method or None}.get(L.stub_kind, msg.version))


@libc("CFHTTPMessageCopyRequestURL")
def _request_url(L):
    from .foundation_extras import new_url

    url = _msg(L).url
    L.ret(new_url(_R(L), url) if url else 0)


@libc("CFHTTPMessageCopyHeaderFieldValue")
def _header(L):
    _text(L, _msg(L).value(py_str(_R(L), L.arg(1))))


@libc("CFHTTPMessageSetHeaderFieldValue")
def _set_header(L):
    _msg(L).set(py_str(_R(L), L.arg(1)), py_str(_R(L), L.arg(2)) if L.arg(2) else None)


@libc("CFHTTPMessageCopyAllHeaderFields")
def _headers(L):
    from .foundation_collections import new_dictionary

    R, msg = _R(L), _msg(L)
    names = {n.lower(): n for n, _v in reversed(msg.headers)}
    L.ret(new_dictionary(R, [(new_string(R, n), new_string(R, msg.value(n))) for n in reversed(list(names.values()))]))


@libc("CFHTTPMessageSetBody")
def _set_body(L):
    from .foundation_extras import data_bytes

    _msg(L).body = data_bytes(_R(L), L.arg(1)) if L.arg(1) else b""


@libc("CFHTTPMessageCopyBody", "CFHTTPMessageCopySerializedMessage")
def _data(L):
    from .foundation_extras import new_data

    msg = _msg(L)
    L.ret(new_data(_R(L), msg.whole() if L.stub_kind.endswith("Message") else msg.body))


@libc("CFHTTPMessageAddAuthentication")
def _authenticate(L):
    # (message, the refusal, user, password, scheme, for a proxy)
    R = _R(L)
    scheme = py_str(R, L.arg(4)) if L.arg(4) else "Basic"
    if "Basic" not in scheme:
        return L.ret(0)
    word = base64.b64encode(f"{py_str(R, L.arg(2))}:{py_str(R, L.arg(3))}".encode()).decode()
    _msg(L).set("Proxy-Authorization" if L.arg(5) & 0xFF else "Authorization", f"Basic {word}")
    L.ret(1)


@libc("CFNetworkCopyProxiesForURL", "CFNetworkCopyProxiesForAutoConfigurationScript")
def _proxies(L):
    from .foundation_collections import new_dictionary

    R = _R(L)                                             # (the host's own networking looks after proxies)
    L.ret(new_array(R, [new_dictionary(R, [(new_string(R, "kCFProxyTypeKey"), new_string(R, "kCFProxyTypeNone"))])]))

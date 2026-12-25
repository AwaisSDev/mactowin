"""Web sockets (RFC 6455): a client, and NSURLSessionWebSocketTask on it."""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
from typing import List, Optional, Tuple
from urllib.parse import urlsplit

from .foundation import new_string, py_str, to_python
from .foundation_collections import _new
from .foundation_extras import data_bytes, new_data
from .foundation_net import Task, _apply_config, _deliver, _req, _session, _url_error, new_request, new_response, url_text, Response
from .objc import Runtime, call_block, host_class

host_class("NSURLSessionWebSocketTask", "NSURLSessionTask")
host_class("NSURLSessionWebSocketMessage", "NSObject")

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
CONTINUED, TEXT, BINARY, CLOSE, PING, PONG = 0, 1, 2, 8, 9, 10


class WebSocket:
    """A connection, blocking. A closed one raises ConnectionError."""

    def __init__(self, url: str, headers: Optional[dict] = None, protocols: Tuple[str, ...] = (), timeout: float = 30.0):
        u = urlsplit(url)
        secure = u.scheme in ("wss", "https")
        host, port = u.hostname or "", u.port or (443 if secure else 80)
        s = socket.create_connection((host, port), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(s, server_hostname=host) if secure else s
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {u.path or '/'}{'?' + u.query if u.query else ''} HTTP/1.1",
                 f"Host: {host}{'' if port in (80, 443) else f':{port}'}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if protocols:
            lines.append("Sec-WebSocket-Protocol: " + ", ".join(protocols))
        lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace"))
        self.rest = b""
        while b"\r\n\r\n" not in self.rest:
            self._more()
        head, self.rest = self.rest.split(b"\r\n\r\n", 1)
        first, *fields = head.decode("latin-1").split("\r\n")
        self.status = int(first.split(" ")[1])
        self.headers = {k.strip(): v.strip() for k, _s, v in (f.partition(":") for f in fields)}
        low = {k.lower(): v for k, v in self.headers.items()}
        want = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
        if self.status != 101 or low.get("sec-websocket-accept") != want:
            self.sock.close()
            raise ConnectionError(f"There was a bad response from the server. ({self.status})")
        self.protocol = low.get("sec-websocket-protocol", "")
        self.sock.settimeout(None)
        self.lock = threading.Lock()
        self.close_code, self.close_reason = 0, b""
        self.on_pong: List = []

    def _more(self) -> None:
        got = self.sock.recv(65536)
        if not got:
            raise ConnectionError("The network connection was lost.")
        self.rest += got

    def _take(self, n: int) -> bytes:
        while len(self.rest) < n:
            self._more()
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def _send(self, op: int, data: bytes) -> None:
        n, mask = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else b"\xFE" + struct.pack(">H", n) if n < 65536 else b"\xFF" + struct.pack(">Q", n)
        key = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big") if n else b""
        with self.lock:
            self.sock.sendall(bytes([0x80 | op]) + size + mask + body)

    def send(self, message) -> None:
        self._send(TEXT, message.encode()) if isinstance(message, str) else self._send(BINARY, bytes(message))

    def ping(self) -> None:
        self._send(PING, b"")

    def close(self, code: int = 1000, reason: bytes = b"") -> None:
        try:
            self._send(CLOSE, struct.pack(">H", code) + reason[:123])
        except OSError:
            pass
        self.close_code = self.close_code or code
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def receive(self):
        """The next message: str or bytes."""
        kind, parts = 0, []
        while True:
            a, b = self._take(2)
            n = b & 127
            n = struct.unpack(">H", self._take(2))[0] if n == 126 else struct.unpack(">Q", self._take(8))[0] if n == 127 else n
            data = self._take(n)                           # (a server does not mask)
            op = a & 15
            if op == PING:
                self._send(PONG, data)
            elif op == PONG:
                for fn in [self.on_pong.pop(0)] if self.on_pong else []:
                    fn(None)
            elif op == CLOSE:
                self.close_code = struct.unpack(">H", data[:2])[0] if len(data) > 1 else 1005
                self.close_reason = data[2:]
                try:
                    self._send(CLOSE, data[:2])
                finally:
                    self.sock.close()
                raise ConnectionError("Socket is not connected")
            else:
                kind = op or kind
                parts.append(data)
                if a & 0x80:
                    whole = b"".join(parts)
                    return whole.decode("utf-8", "replace") if kind == TEXT else whole


# ======================================================================= NSURLSessionWebSocketTask

class SocketTask(Task):
    def __init__(self, session: int, request: int, protocols: Tuple[str, ...]):
        super().__init__(session, request, 0, False)
        self.protocols = protocols
        self.socket: Optional[WebSocket] = None
        self.arrived: List = []                            # messages nobody asked for yet, or an error at the end
        self.wanted: List[int] = []                        # blocks waiting for one
        self.unsent: List[tuple] = []                      # (message, block) from before the connection
        self.maximum = 1 << 20


def _st(R: Runtime, obj: int) -> SocketTask:
    return R.state[obj]


@_new("NSURLSession", "webSocketTaskWithURL:", "webSocketTaskWithURL:protocols:", "webSocketTaskWithRequest:")
def _socket_task(R, obj, sel):
    request = R.x(2) if sel.endswith("Request:") else new_request(R, url_text(R, R.x(2)))
    names = tuple(str(p) for p in to_python(R, R.x(3)) or ()) if sel.endswith("protocols:") and R.x(3) else ()
    task, s = R.alloc(R.host("NSURLSessionWebSocketTask")), _session(R, obj)
    t = R.state[task] = SocketTask(obj, request, names)
    t.id = s.next_id
    s.next_id += 1
    s.tasks.append(task)
    R.ret(task)


def _on_loop(R: Runtime, inbox: list, obj: int) -> None:
    """Hands what the connection's thread put into inbox to the program, from its event loop."""
    from .dispatch import later

    def look():
        while inbox:
            inbox.pop(0)()
        if _st(R, obj).state == 0:
            later(R, 0.02, look)
    later(R, 0.0, look)


@_new("NSURLSessionWebSocketTask", "resume")
def _socket_resume(R, obj, sel):
    t = _st(R, obj)
    if t.state != 1:
        return
    t.state = 0
    req, inbox = _apply_config(R, t), []

    def work():
        try:
            ws = WebSocket(req.url, req.headers, t.protocols, min(req.timeout or 30, 30))
        except (OSError, ValueError) as e:
            text = str(e)
            return inbox.append(lambda: _ended(R, obj, text))
        inbox.append(lambda: _opened(R, obj, ws))
        try:
            while True:
                message = ws.receive()
                inbox.append(lambda m=message: _arrived(R, obj, m))
        except (OSError, ValueError) as e:
            text = str(e)
            inbox.append(lambda: _ended(R, obj, text))
    threading.Thread(target=work, daemon=True).start()
    _on_loop(R, inbox, obj)


def _tell(R: Runtime, obj: int, sel: str, *args) -> None:
    t = _st(R, obj)
    d = _session(R, t.session).delegate
    if d and R.responds(d, sel):
        R.send(d, sel, t.session, obj, *args)


def _opened(R: Runtime, obj: int, ws: WebSocket) -> None:
    t = _st(R, obj)
    if t.state != 0:
        return ws.close()
    t.socket = ws
    t.response = new_response(R, Response(_req(R, t.request).url, ws.status, ws.headers))
    _tell(R, obj, "URLSession:webSocketTask:didOpenWithProtocol:", new_string(R, ws.protocol) if ws.protocol else 0)
    unsent, t.unsent = t.unsent, []
    for message, block in unsent:
        _send_now(R, obj, message, block)


def _message(R: Runtime, value) -> int:
    obj = R.alloc(R.host("NSURLSessionWebSocketMessage"))
    R.state[obj] = value
    return obj


def _arrived(R: Runtime, obj: int, message) -> None:
    t = _st(R, obj)
    if t.wanted:
        call_block(R, t.wanted.pop(0), _message(R, message), 0)
    else:
        t.arrived.append(message)


def _ended(R: Runtime, obj: int, text: str) -> None:
    t = _st(R, obj)
    if t.state == 3:
        return
    t.state = 3
    closed = t.socket is not None and t.socket.close_code
    t.error = _url_error(R, -1005 if t.socket else -1011 if "bad response" in text else -1004, text, _req(R, t.request).url)
    for block in t.wanted:
        call_block(R, block, 0, t.error)
    for _m, block in t.unsent:
        call_block(R, block, t.error)
    t.wanted, t.unsent = [], []
    if closed:
        ws = t.socket
        _tell(R, obj, "URLSession:webSocketTask:didCloseWithCode:reason:", ws.close_code, new_data(R, ws.close_reason) if ws.close_reason else 0)
    _tell(R, obj, "URLSession:task:didCompleteWithError:", 0 if closed else t.error)


def _send_now(R: Runtime, obj: int, message, block: int) -> None:
    t, err = _st(R, obj), 0
    try:
        t.socket.send(message)                              # type: ignore[union-attr]
    except OSError as e:
        err = _url_error(R, -1005, str(e), _req(R, t.request).url)
    if block:
        _deliver(R, t.session, lambda: call_block(R, block, err))


def _block(R: Runtime, at: int) -> int:
    return R.m.call(R.m.stub_for("__Block_copy"), at) if at else 0


@_new("NSURLSessionWebSocketTask", "sendMessage:completionHandler:")
def _socket_send(R, obj, sel):
    t, message, block = _st(R, obj), R.state[R.x(2)], _block(R, R.x(3))
    if t.state == 3:
        return _deliver(R, t.session, lambda: call_block(R, block, t.error)) if block else None
    if t.socket is None:
        t.unsent.append((message, block))
    else:
        _send_now(R, obj, message, block)


@_new("NSURLSessionWebSocketTask", "receiveMessageWithCompletionHandler:")
def _socket_receive(R, obj, sel):
    t, block = _st(R, obj), _block(R, R.x(2))
    if t.arrived:
        message = t.arrived.pop(0)
        _deliver(R, t.session, lambda: call_block(R, block, _message(R, message), 0))
    elif t.state == 3:
        _deliver(R, t.session, lambda: call_block(R, block, 0, t.error))
    else:
        t.wanted.append(block)


@_new("NSURLSessionWebSocketTask", "sendPingWithPongReceiveHandler:")
def _socket_ping(R, obj, sel):
    t, block = _st(R, obj), _block(R, R.x(2))
    if t.socket is None or t.state == 3:
        return _deliver(R, t.session, lambda: call_block(R, block, t.error))
    from .dispatch import later

    came: list = []
    t.socket.on_pong.append(came.append)
    t.socket.ping()

    def look():
        if came or t.state == 3:
            return call_block(R, block, 0 if came else t.error)
        later(R, 0.02, look)
    later(R, 0.01, look)


@_new("NSURLSessionWebSocketTask", "cancelWithCloseCode:reason:", "cancel")
def _socket_cancel(R, obj, sel):
    t = _st(R, obj)
    if t.state == 3:
        return
    code, reason = (R.x(2), data_bytes(R, R.x(3)) if R.x(3) else b"") if "Code" in sel else (1001, b"")
    if t.socket is not None:
        t.socket.close(code, reason)
    _deliver(R, t.session, lambda: _ended(R, obj, "cancelled"))


@_new("NSURLSessionWebSocketTask", "closeCode", "maximumMessageSize")
def _socket_numbers(R, obj, sel):
    t = _st(R, obj)
    R.ret((t.socket.close_code if t.socket else 0) if sel == "closeCode" else t.maximum)


@_new("NSURLSessionWebSocketTask", "closeReason")
def _socket_reason(R, obj, sel):
    ws = _st(R, obj).socket
    R.ret(new_data(R, ws.close_reason) if ws and ws.close_reason else 0)


@_new("NSURLSessionWebSocketTask", "setMaximumMessageSize:")
def _socket_maximum(R, obj, sel):
    _st(R, obj).maximum = R.x(2)


@_new("NSURLSessionWebSocketMessage", "initWithString:", "initWithData:")
def _message_init(R, obj, sel):
    R.state[obj] = py_str(R, R.x(2)) if sel.endswith("String:") else data_bytes(R, R.x(2))
    R.ret(obj)


@_new("NSURLSessionWebSocketMessage", "type", "string", "data")
def _message_get(R, obj, sel):
    value = R.state[obj]
    text = isinstance(value, str)
    if sel == "type":
        return R.ret(int(text))
    if sel == "string":
        return R.ret(new_string(R, value) if text else 0)
    R.ret(0 if text else new_data(R, value))

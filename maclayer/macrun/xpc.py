"""XPC: values, and connections to services. The services belong to macOS, so a connection ends as one to a service that is not
there does: its handler hears XPC_ERROR_CONNECTION_INVALID."""

from __future__ import annotations

import struct
import time
import uuid
from typing import Callable, Dict, Optional, Tuple

from .dispatch import later
from .libsystem import libc
from .objc import Runtime, _R, call_block, data_provider, host_class

host_class("OS_xpc_object", "NSObject")

TYPES = ("array", "bool", "connection", "data", "date", "dictionary", "double", "endpoint", "error", "fd", "int64", "null", "shmem", "string",
         "uint64", "uuid", "activity")
KEY_DESCRIPTION = b"XPCErrorDescription"


def _cell(R: Runtime, name: str) -> int:
    """An address that stands for a type or an error."""
    cells = R.data_cells.setdefault("xpc-cells", {})
    if name not in cells:
        cells[name] = R.m.alloc_data(64)
    return cells[name]


for _type in TYPES:
    data_provider(f"__xpc_type_{_type}")(lambda R, t=_type: _cell(R, t))


class Value:
    def __init__(self, kind: str, value=None):
        self.kind, self.value = kind, value
        self.text = 0                                     # where its bytes are, once asked for


def make(R: Runtime, kind: str, value=None) -> int:
    obj = R.alloc(R.host("OS_xpc_object"))
    R.state[obj] = Value(kind, value)
    return obj


def _error(R: Runtime, name: str, words: str) -> int:
    known = R.data_cells.setdefault("xpc-errors", {})
    if name not in known:
        known[name] = make(R, "error", {KEY_DESCRIPTION: make(R, "string", words.encode())})
    return known[name]


for _name, _symbol, _words in (("invalid", "connection_invalid", "Connection invalid"),
                               ("interrupted", "connection_interrupted", "Connection interrupted"),
                               ("terminating", "termination_imminent", "Process terminating")):
    data_provider(f"__xpc_error_{_symbol}")(lambda R, n=_name, w=_words: _error(R, n, w))
for _name, _flag in (("true", True), ("false", False)):
    data_provider(f"__xpc_bool_{_name}")(lambda R, v=_flag: make(R, "bool", v))


@data_provider("__xpc_error_key_description")
def _key(R):
    cell = R.m.alloc_data(8 + len(KEY_DESCRIPTION) + 1)
    R.m.write(cell, struct.pack("<Q", cell + 8) + KEY_DESCRIPTION + b"\0")
    return cell


def _of(L, i: int = 0) -> Value:
    v = _R(L).state.get(L.arg(i))
    return v if isinstance(v, Value) else Value("null")


@libc("xpc_get_type")
def _get_type(L):
    L.ret(_cell(_R(L), _of(L).kind))


@libc("xpc_type_get_name")
def _type_name(L):
    cells = _R(L).data_cells.get("xpc-cells", {})
    L.ret(L.new_cstr(next((k for k, v in cells.items() if v == L.arg(0)), "object").encode()))


@libc("xpc_retain", "xpc_copy")
def _same(L):
    L.ret(L.arg(0))


@libc("xpc_release")
def _release(L):
    pass


# --------------------------------------------------------------------------- making and reading values

def _signed(v: int, bits: int = 64) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


_READ: Dict[str, Callable] = {                            # from the argument registers
    "bool": lambda L, i: bool(L.arg(i) & 0xFF), "int64": lambda L, i: _signed(L.arg(i)), "uint64": lambda L, i: L.arg(i),
    "double": lambda L, i: L.m.d(0), "date": lambda L, i: _signed(L.arg(i)), "fd": lambda L, i: L.iarg(i),
    "string": lambda L, i: L.m.cstr(L.arg(i)), "uuid": lambda L, i: L.m.read(L.arg(i), 16),
}


def _give(L, v: Optional[Value], kind: str) -> None:
    """Return a plain value of a kind, or nothing of it."""
    ok = v is not None and v.kind == kind
    if kind == "double":
        return L.m.set_d(0, v.value if ok else float("nan"))
    if kind in ("string", "data", "uuid"):
        if not ok:
            return L.ret(0)
        if not v.text:
            v.text = L.malloc_(len(v.value) + 1)
            L.m.write(v.text, v.value + b"\0")
        return L.ret(v.text)
    L.ret(int(v.value) if ok else 0)


for _kind in _READ:
    @libc(f"xpc_{_kind}_create")
    def _create(L, k=_kind):
        L.ret(make(_R(L), k, _READ[k](L, 0)))

    @libc(f"xpc_{_kind}_get_value" if _kind not in ("string", "uuid") else {"string": "xpc_string_get_string_ptr", "uuid": "xpc_uuid_get_bytes"}[_kind])
    def _value(L, k=_kind):
        _give(L, _of(L), k)

    @libc(f"xpc_dictionary_set_{_kind}")
    def _set(L, k=_kind):
        _put(L, make(_R(L), k, _READ[k](L, 2)))

    @libc(f"xpc_dictionary_get_{_kind}")
    def _get(L, k=_kind):
        _give(L, _R(L).state.get(_entries(L).get(L.m.cstr(L.arg(1)))), k)

    @libc(f"xpc_array_get_{_kind}")
    def _at(L, k=_kind):
        items = _of(L).value or []
        _give(L, _R(L).state.get(items[L.arg(1)]) if isinstance(items, list) and L.arg(1) < len(items) else None, k)


@libc("xpc_date_create_from_current")
def _now(L):
    L.ret(make(_R(L), "date", time.time_ns()))


@libc("xpc_null_create")
def _null(L):
    L.ret(make(_R(L), "null"))


@libc("xpc_data_create")
def _data(L):
    L.ret(make(_R(L), "data", L.m.read(L.arg(0), L.arg(1)) if L.arg(1) else b""))


@libc("xpc_data_get_bytes_ptr")
def _data_ptr(L):
    _give(L, _of(L), "data")


@libc("xpc_data_get_length", "xpc_string_get_length")
def _length(L):
    L.ret(len(_of(L).value or b""))


@libc("xpc_uuid_create_random")
def _uuid(L):
    L.ret(make(_R(L), "uuid", uuid.uuid4().bytes))


@libc("xpc_copy_description")
def _describe(L):
    v = _of(L)
    L.ret(L.new_cstr(f"<{v.kind}: {v.value!r}>".encode("utf-8", "replace")))


@libc("xpc_equal")
def _equal(L):
    a, b = _of(L, 0), _of(L, 1)
    L.ret(int(L.arg(0) == L.arg(1) or a.kind == b.kind and a.value == b.value and not isinstance(a.value, (dict, list))))


# --------------------------------------------------------------------------- dictionaries and arrays

def _entries(L) -> dict:
    v = _of(L).value
    return v if isinstance(v, dict) else {}


def _put(L, obj: int) -> None:
    entries, key = _entries(L), L.m.cstr(L.arg(1))
    if obj:
        entries[key] = obj
    else:
        entries.pop(key, None)


@libc("xpc_dictionary_create", "xpc_dictionary_create_empty")
def _dictionary(L):
    n = L.arg(2) if L.stub_kind == "xpc_dictionary_create" else 0
    pairs = [(L.m.u64(L.arg(0) + 8 * i), L.m.u64(L.arg(1) + 8 * i)) for i in range(n)]
    L.ret(make(_R(L), "dictionary", {L.m.cstr(k): v for k, v in pairs if v}))


@libc("xpc_dictionary_create_reply")
def _reply(L):
    L.ret(make(_R(L), "dictionary", {}))


@libc("xpc_dictionary_set_value")
def _set_value(L):
    _put(L, L.arg(2))


@libc("xpc_dictionary_get_value", "xpc_dictionary_get_dictionary", "xpc_dictionary_get_array")
def _get_value(L):
    L.ret(_entries(L).get(L.m.cstr(L.arg(1)), 0))


@libc("xpc_dictionary_get_count")
def _count(L):
    L.ret(len(_entries(L)))


@libc("xpc_dictionary_set_data")
def _set_data(L):
    _put(L, make(_R(L), "data", L.m.read(L.arg(2), L.arg(3)) if L.arg(3) else b""))


@libc("xpc_dictionary_get_data")
def _get_data(L):
    v = _R(L).state.get(_entries(L).get(L.m.cstr(L.arg(1))))
    if L.arg(2):
        L.m.put_u64(L.arg(2), len(v.value) if isinstance(v, Value) and v.kind == "data" else 0)
    _give(L, v, "data")


@libc("xpc_dictionary_apply")
def _apply(L):
    block, items = L.arg(1), list(_entries(L).items())
    for key, value in items:
        at = L.new_cstr(key)
        go_on = call_block(_R(L), block, at, value)
        L.free_(at)
        if not go_on & 0xFF:
            return L.ret(0)
    L.ret(1)


@libc("xpc_array_create", "xpc_array_create_empty")
def _array(L):
    n = L.arg(1) if L.stub_kind == "xpc_array_create" else 0
    L.ret(make(_R(L), "array", [L.m.u64(L.arg(0) + 8 * i) for i in range(n)]))


@libc("xpc_array_append_value")
def _append(L):
    _of(L).value.append(L.arg(1))


@libc("xpc_array_set_string")
def _array_string(L):
    items, i, obj = _of(L).value, L.arg(1), make(_R(L), "string", L.m.cstr(L.arg(2)))
    if i < len(items):
        items[i] = obj
    else:
        items.append(obj)


@libc("xpc_array_get_count")
def _array_count(L):
    L.ret(len(_of(L).value or []))


@libc("xpc_array_get_value")
def _array_value(L):
    items = _of(L).value or []
    L.ret(items[L.arg(1)] if L.arg(1) < len(items) else 0)


@libc("xpc_array_apply")
def _array_apply(L):
    block, items = L.arg(1), list(_of(L).value or [])
    for i, value in enumerate(items):
        if not call_block(_R(L), block, i, value) & 0xFF:
            return L.ret(0)
    L.ret(1)


# --------------------------------------------------------------------------- connections

class Connection(Value):
    def __init__(self):
        super().__init__("connection")
        self.handler, self.running, self.ended = 0, False, False


@libc("xpc_connection_create", "xpc_connection_create_mach_service", "xpc_connection_create_from_endpoint")
def _connect(L):
    R = _R(L)
    obj = R.alloc(R.host("OS_xpc_object"))
    R.state[obj] = Connection()
    L.ret(obj)


def _connection(L) -> Tuple[Runtime, int, Connection]:
    c = _R(L).state.get(L.arg(0))
    return _R(L), L.arg(0), c if isinstance(c, Connection) else Connection()


def _end(R: Runtime, c: Connection) -> None:
    if not c.ended and c.running:
        c.ended = True
        if c.handler:
            later(R, 0.0, lambda: call_block(R, c.handler, _error(R, "invalid", "Connection invalid")))


@libc("xpc_connection_set_event_handler")
def _set_handler(L):
    R, _obj, c = _connection(L)
    c.handler = R.send(L.arg(1), "copy") if L.arg(1) else 0


@libc("xpc_connection_resume", "xpc_connection_activate")
def _resume(L):
    R, _obj, c = _connection(L)
    c.running = True
    _end(R, c)                                            # (nobody is at the other end)


@libc("xpc_connection_cancel")
def _cancel(L):
    R, _obj, c = _connection(L)
    c.running = True
    _end(R, c)


@libc("xpc_connection_suspend", "xpc_connection_set_target_queue", "xpc_connection_send_message", "xpc_connection_set_context",
      "xpc_connection_set_finalizer_f", "xpc_transaction_begin", "xpc_transaction_end")
def _nothing(L):
    pass


@libc("xpc_connection_send_barrier")
def _barrier(L):
    R, block = _R(L), _R(L).send(L.arg(1), "copy")
    later(R, 0.0, lambda: call_block(R, block))


@libc("xpc_connection_send_message_with_reply")
def _send_with_reply(L):
    R, block = _R(L), _R(L).send(L.arg(3), "copy")
    later(R, 0.0, lambda: call_block(R, block, _error(R, "invalid", "Connection invalid")))


@libc("xpc_connection_send_message_with_reply_sync")
def _send_sync(L):
    L.ret(_error(_R(L), "invalid", "Connection invalid"))


@libc("xpc_connection_get_pid", "xpc_connection_get_euid", "xpc_connection_get_name", "xpc_connection_get_context")
def _peer(L):
    L.ret(0)


@libc("maclayer_xpc_type")
def _type_named(L):
    """For the Swift module (tools/macrun-swift/overlays/XPC)."""
    L.ret(_cell(_R(L), L.m.cstr(L.arg(0)).decode()))

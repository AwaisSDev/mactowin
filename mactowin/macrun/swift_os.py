"""The Swift overlay of the os module (libswiftos): logging. What programs log goes to macOS's log
store, which nothing here reads, so messages end in these functions; the log objects are real."""

from __future__ import annotations

from .libsystem import libc
from .objc import Runtime, _R

LOG_TYPES = {"7default": 0, "4info": 1, "5debug": 2, "5error": 16, "5fault": 17}


def log_object(R: Runtime, subsystem: bytes = b"", category: bytes = b"") -> int:
    """An os_log_t is an Objective-C object; the same names give the same one."""
    logs = R.data_cells.setdefault("os_logs", {})
    key = (subsystem, category)
    if key not in logs:
        logs[key] = R.alloc(R.host("OS_os_log"))
    return logs[key]


for _name, _value in LOG_TYPES.items():
    libc(f"$sSo13os_log_type_ta0A0E{_name}ABvgZ")(lambda L, v=_value: L.ret(v))


@libc("$sSo9OS_os_logC0B0E7defaultABvgZ", "$sSo9OS_os_logC0B0E8disabledABvgZ")
def _default_log(L):
    L.ret(log_object(_R(L)))


@libc("$sSo9OS_os_logC0B0E9subsystem8categoryABSS_SStcfC")
def _new_log(L):
    # the two Swift strings (x0-x3) only tell logs apart, so their words serve as the names
    L.ret(log_object(_R(L), b"%x-%x" % (L.arg(0), L.arg(1)), b"%x-%x" % (L.arg(2), L.arg(3))))


@libc("$s2os0A4_log_3dso0B04type_ys12StaticStringV_SVSgSo03OS_a1_B0CSo0a1_b1_D2_tas7CVarArg_pdtF",
      "$s2os0A4_log_3dso0B0__ySo0a1_B7_type_ta_SVSo03OS_a1_B0Cs12StaticStringVs7CVarArg_pdtF")
def _os_log(L):
    pass


@libc("mactowin_os_log")
def _named_log(L):
    L.ret(log_object(_R(L), L.s(0), L.s(1)))

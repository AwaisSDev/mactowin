"""More Foundation: NSTimer's designated initializer,
NSError's other localized strings, NSDictionaryOfVariableBindings, and the code-signing checks Sparkle makes.
"""

from __future__ import annotations

import time

from .foundation import Timer, error_fields, new_string, py_str
from .foundation_collections import _new
from .foundation_time import date_value, new_date
from .libsystem import libc
from .objc import Runtime, method


# ======================================================================= NSTimer

@_new("NSTimer", "initWithFireDate:interval:target:selector:userInfo:repeats:")
def _timer_init_fire(R, obj, sel):
    t = Timer(max(R.d(0), 0.0001), bool(R.x(6) & 0xFF), R.x(3), R.sel_name(R.x(4)), R.x(5))
    t.first = date_value(R, R.x(2)) - time.time() if R.x(2) else None
    R.state[obj] = t
    R.ret(obj)


@_new("NSTimer", "initWithFireDate:interval:repeats:block:")
def _timer_init_fire_block(R, obj, sel):
    block = R.send(R.x(4), "copy") or R.x(4)
    t = Timer(max(R.d(0), 0.0001), bool(R.x(3) & 0xFF), block=block)
    t.first = date_value(R, R.x(2)) - time.time() if R.x(2) else None
    R.state[obj] = t
    R.ret(obj)


@_new("NSTimer", "fireDate")
def _timer_fire_date(R, obj, sel):
    t = R.state.get(obj)
    first = getattr(t, "first", None) if t else None
    R.ret(new_date(R, time.time() + (first if first is not None else (t.interval if t else 0))))


@_new("NSTimer", "setFireDate:")
def _timer_set_fire_date(R, obj, sel):
    from .foundation import _schedule
    t = R.state.get(obj)
    if not isinstance(t, Timer):
        return
    t.first = date_value(R, R.x(2)) - time.time()
    if t.handle is not None and t.valid:
        from .appkit import gui
        gui(R).cancel(t.handle)
        _schedule(R, obj)


@_new("NSTimer", "timeInterval")
def _timer_interval(R, obj, sel):
    t = R.state.get(obj)
    R.ret_d(t.interval if isinstance(t, Timer) and t.repeats else 0.0)


@_new("NSTimer", "setTolerance:")
def _timer_set_tolerance(R, obj, sel):
    pass


@_new("NSTimer", "tolerance")
def _timer_tolerance(R, obj, sel):
    R.ret_d(0.0)


# ======================================================================= NSError

def _info_string(R: Runtime, err: int, key: str) -> int:
    info = error_fields(R, err)[2]
    d = R.state.get(info) if info else None
    if isinstance(d, dict):
        hit = d.get(("s", key))
        if hit:
            return hit[1]
    return 0


@_new("NSError", "localizedFailureReason")
def _error_reason(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedFailureReason"))


@_new("NSError", "localizedRecoverySuggestion")
def _error_suggestion(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedRecoverySuggestion"))


@_new("NSError", "localizedRecoveryOptions")
def _error_options(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedRecoveryOptions"))


@_new("NSError", "recoveryAttempter", "helpAnchor")
def _error_misc(R, obj, sel):
    R.ret(_info_string(R, obj, "NSRecoveryAttempter" if sel == "recoveryAttempter" else "NSHelpAnchor"))


@_new("NSError", "underlyingErrors")
def _error_underlying(R, obj, sel):
    from .foundation import new_array
    u = _info_string(R, obj, "NSUnderlyingError")
    R.ret(new_array(R, [u] if u else []))


# ======================================================================= NSDictionaryOfVariableBindings

@libc("_NSDictionaryOfVariableBindings")
def _dict_of_bindings(L):
    # (NSString *commaSeparatedKeys, id firstValue, ...): the rest of the values are variadic (stack)
    R = L.m.objc
    names = [n.strip() for n in py_str(R, L.arg(0)).split(",") if n.strip()]
    values = [L.arg(1)] + [L.m.u64(L.m.sp + 8 * i) for i in range(max(0, len(names) - 1))]
    from .foundation_collections import new_dictionary
    L.ret(new_dictionary(R, [(new_string(R, n), v) for n, v in zip(names, values) if v]))


# ======================================================================= code signing (Security), for Sparkle

ERR_SEC_CS_UNSIGNED = -67062 & 0xFFFFFFFF


@libc("SecStaticCodeCreateWithPath", "SecCodeCopySelf", "SecCodeCopyGuestWithAttributes")
def _sec_code_create(L):
    out = L.arg(2) if L.stub_kind == "SecStaticCodeCreateWithPath" else (L.arg(1) if L.stub_kind == "SecCodeCopySelf"
                                                                        else L.arg(3))
    if out:
        L.m.put_u64(out, 0)
    L.ret(ERR_SEC_CS_UNSIGNED)          # mactowin runs programs as unsigned code


@libc("SecCodeCopyDesignatedRequirement", "SecCodeCopySigningInformation", "SecRequirementCopyString",
      "SecRequirementCreateWithString", "SecCodeCopyStaticCode")
def _sec_code_info(L):
    out = {"SecCodeCopyDesignatedRequirement": 2, "SecCodeCopySigningInformation": 2,
           "SecRequirementCopyString": 2, "SecRequirementCreateWithString": 2, "SecCodeCopyStaticCode": 2}[L.stub_kind]
    if L.arg(out):
        L.m.put_u64(L.arg(out), 0)
    L.ret(ERR_SEC_CS_UNSIGNED)


@libc("SecStaticCodeCheckValidity", "SecStaticCodeCheckValidityWithErrors", "SecCodeCheckValidity",
      "SecCodeCheckValidityWithErrors")
def _sec_check(L):
    L.ret(ERR_SEC_CS_UNSIGNED)


# ======================================================================= names from before macOS 10.9

@method("NSData", "initWithBase64Encoding:")
def _data_old_base64(R, obj, sel):
    R.ret(R.send(obj, "initWithBase64EncodedString:options:", R.x(2), 1))


@method("NSData", "base64Encoding")
def _data_old_base64_text(R, obj, sel):
    R.ret(R.send(obj, "base64EncodedStringWithOptions:", 0))


# -allowEvaluation: a securely decoded descriptor or predicate may be used (none is held back here)
for _cls in ("NSSortDescriptor", "NSPredicate", "NSExpression"):
    @method(_cls, "allowEvaluation")
    def _allow_evaluation(R, obj, sel):
        pass

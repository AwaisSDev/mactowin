"""LocalAuthentication: Touch ID and the user's password. A program here cannot ask for either, and hears so, as on a Mac without them:
it then goes on without, or asks for its own password. (Never "yes": it would take that for the user's word.)"""

from __future__ import annotations

from .dispatch import later
from .foundation import fill_error, new_string, py_str, set_error
from .foundation_collections import new_dictionary
from .objc import call_block, host_class, method

host_class("LAContext", "NSObject")
DOMAIN = "com.apple.LocalAuthentication"
NOT_AVAILABLE, INVALID, NO_PASSWORD = -6, -10, -5
WITH_FINGER = 1                                           # LAPolicyDeviceOwnerAuthenticationWithBiometrics; 2: or with the password
TEXTS = ("localizedReason", "localizedFallbackTitle", "localizedCancelTitle")


def _setter(name: str) -> str:
    return f"set{name[0].upper()}{name[1:]}:"


def _state(R, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {}
    return st


@method("LAContext", *map(_setter, TEXTS))
def _set_text(R, obj, sel):
    _state(R, obj)[sel] = py_str(R, R.x(2)) if R.x(2) else None


@method("LAContext", *TEXTS)
def _text(R, obj, sel):
    text = _state(R, obj).get(_setter(sel))
    R.ret(new_string(R, text or "") if text is not None or sel == "localizedReason" else 0)


@method("LAContext", "setInteractionNotAllowed:")
def _set_quiet(R, obj, sel):
    _state(R, obj)["quiet"] = R.x(2) & 0xFF


@method("LAContext", "interactionNotAllowed")
def _quiet(R, obj, sel):
    R.ret(int(bool(_state(R, obj).get("quiet"))))


@method("LAContext", "setTouchIDAuthenticationAllowableReuseDuration:")
def _set_reuse(R, obj, sel):
    _state(R, obj)["reuse"] = R.d(0)


@method("LAContext", "touchIDAuthenticationAllowableReuseDuration")
def _reuse(R, obj, sel):
    R.ret_d(_state(R, obj).get("reuse", 0.0))


@method("LAContext", "invalidate")
def _invalidate(R, obj, sel):
    _state(R, obj)["over"] = True


@method("LAContext", "biometryType", "evaluatedPolicyDomainState", "isCredentialSet:", "setCredential:type:")
def _none(R, obj, sel):
    R.ret(0)


def _why(R, obj: int, policy: int) -> tuple:
    if _state(R, obj).get("over"):
        return INVALID, "The context was invalidated."
    if policy == WITH_FINGER:
        return NOT_AVAILABLE, "Biometry is not available on this device."
    return NO_PASSWORD, "A passcode is not set."


@method("LAContext", "canEvaluatePolicy:error:")
def _can(R, obj, sel):
    set_error(R, R.x(3), DOMAIN, *_why(R, obj, R.x(2)))
    R.ret(0)


@method("LAContext", "evaluatePolicy:localizedReason:reply:", "evaluateAccessControl:operation:localizedReason:reply:")
def _evaluate(R, obj, sel):
    reply, (code, text) = R.x(4 if sel.startswith("evaluateP") else 5), _why(R, obj, R.x(2) if sel.startswith("evaluateP") else 2)
    if not reply:
        return
    reply = R.send(reply, "copy")

    def answer():
        info = new_dictionary(R, [(new_string(R, "NSLocalizedDescription"), new_string(R, text))])
        call_block(R, reply, 0, fill_error(R, R.alloc(R.host("NSError")), new_string(R, DOMAIN), code, info))
        R.send(reply, "release")
    later(R, 0.0, answer)

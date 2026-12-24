"""Authorization Services and privileged helpers: how a macOS program asks to act as administrator.

There is no administrator to become here, so a program can create references and look rights up, and
every request for a right that needs a password is answered as if the user had said no."""

from __future__ import annotations

from .libsystem import libc

DENIED = -60005 & 0xFFFFFFFF                                   # errAuthorizationDenied
BAD_REFERENCE = -60002 & 0xFFFFFFFF                            # errAuthorizationInvalidRef


def _rights(L, items: int) -> list:
    """The names in an AuthorizationRights: {UInt32 count; AuthorizationItem *items}."""
    if not items:
        return []
    count, at = L.m.u32(items), L.m.u64(items + 8)
    return [L.m.cstr(L.m.u64(at + 32 * i)).decode("utf-8", "replace") for i in range(count)]


@libc("AuthorizationCreate")
def _create(L):
    # (rights, environment, flags, &authorization)
    rights, out = L.arg(0), L.arg(3)
    if _rights(L, rights):
        if out:
            L.m.put_u64(out, 0)
        return L.ret(DENIED)
    if out:
        ref = L.malloc_(32)
        L.m.write(ref, b"MTWauth\0" + b"\0" * 24)
        L.m.put_u64(out, ref)
    L.ret(0)


@libc("AuthorizationFree")
def _free(L):
    if L.arg(0):
        L.free_(L.arg(0))
    L.ret(0)


@libc("AuthorizationCopyRights", "AuthorizationCopyPrivilegedReference", "AuthorizationExecuteWithPrivileges")
def _copy_rights(L):
    # (authorization, rights, ...): only a request for nothing succeeds
    L.ret(DENIED if L.stub_kind != "AuthorizationCopyRights" or _rights(L, L.arg(1)) else 0)


@libc("AuthorizationMakeExternalForm")
def _external(L):
    ref, out = L.arg(0), L.arg(1)
    if not ref:
        return L.ret(BAD_REFERENCE)
    L.m.write(out, ref.to_bytes(8, "little") + b"\0" * 24)
    L.ret(0)


@libc("AuthorizationCreateFromExternalForm")
def _from_external(L):
    form, out = L.arg(0), L.arg(1)
    ref = L.malloc_(32)
    L.m.write(ref, L.m.read(form, 32))
    L.m.put_u64(out, ref)
    L.ret(0)


@libc("AuthorizationRightGet", "AuthorizationCopyInfo")
def _right_get(L):
    # (name, &definition): no policy database, so no right is defined
    if L.arg(1) and L.stub_kind == "AuthorizationRightGet":
        L.m.put_u64(L.arg(1), 0)
    L.ret(DENIED)


@libc("AuthorizationRightSet", "AuthorizationRightRemove")
def _right_set(L):
    L.ret(0)


@libc("AuthorizationFreeItemSet")
def _free_items(L):
    L.ret(0)


@libc("SMJobBless", "SMJobSubmit", "SMJobRemove")
def _job(L):
    """Installing a helper that runs as root: refused, with an error where one is asked for."""
    out = L.arg(4 if L.stub_kind == "SMJobRemove" else 3)
    if out:
        from .foundation import fill_error, new_string

        R = L.m.objc
        err = R.alloc(R.host("NSError"))
        fill_error(R, err, new_string(R, "CFErrorDomainLaunchd"), 4, 0)         # kSMErrorAuthorizationFailure
        L.m.put_u64(out, err)
    L.ret(0)


@libc("SMLoginItemSetEnabled")
def _login_item(L):
    L.ret(1)


@libc("SMJobCopyDictionary")
def _job_dictionary(L):
    L.ret(0)

"""OpenDirectory: the accounts of a computer. The user's own can be looked at (name, home, shell); a password cannot be checked here."""

from __future__ import annotations

from .foundation import new_array, new_string, py_str, set_error
from .foundation_collections import _cls_new, _new
from .objc import Runtime, host_class

for _name in ("ODSession", "ODNode", "ODRecord", "ODQuery", "ODConfiguration"):
    host_class(_name, "NSObject")
DOMAIN = "com.apple.OpenDirectory"
NOT_ALLOWED, NO_SUCH = 5000, 4001                         # kODErrorCredentialsInvalid; no such record


@_cls_new("ODSession", "defaultSession", "sessionWithOptions:error:")
def _session(R, cls, sel):
    R.ret(R.data_cells.get("od-session") or R.data_cells.setdefault("od-session", R.alloc(R.by_addr[cls])))


@_new("ODSession", "nodeNamesAndReturnError:")
def _nodes(R, obj, sel):
    R.ret(new_array(R, [new_string(R, "/Local/Default")]))


@_cls_new("ODNode", "nodeWithSession:type:error:", "nodeWithSession:name:error:")
def _node(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


@_new("ODNode", "initWithSession:type:error:", "initWithSession:name:error:")
def _node_init(R, obj, sel):
    R.ret(obj)


@_new("ODNode", "nodeName")
def _node_name(R, obj, sel):
    R.ret(new_string(R, "/Local/Default"))


def _me(R: Runtime) -> dict:
    from .foundation_extras import home

    name = R.m.env.get("USER", "user")
    return {"dsAttrTypeStandard:RecordName": name, "dsAttrTypeStandard:RealName": name, "dsAttrTypeStandard:NFSHomeDirectory": home(R),
            "dsAttrTypeStandard:UserShell": R.m.env.get("SHELL", "/bin/zsh"), "dsAttrTypeStandard:UniqueID": "501",
            "dsAttrTypeStandard:PrimaryGroupID": "20"}


@_new("ODNode", "recordWithRecordType:name:attributes:error:")
def _record(R, obj, sel):
    if R.x(3) and py_str(R, R.x(3)) == _me(R)["dsAttrTypeStandard:RecordName"] and py_str(R, R.x(2)).endswith("Users"):
        record = R.alloc(R.host("ODRecord"))
        R.state[record] = _me(R)
        return R.ret(record)
    set_error(R, R.x(5), DOMAIN, NO_SUCH, "There is no such record.")
    R.ret(0)


@_new("ODRecord", "recordName")
def _record_name(R, obj, sel):
    R.ret(new_string(R, R.state[obj]["dsAttrTypeStandard:RecordName"]))


@_new("ODRecord", "valuesForAttribute:error:")
def _values(R, obj, sel):
    value = R.state[obj].get(py_str(R, R.x(2)))
    R.ret(new_array(R, [new_string(R, value)] if value is not None else []))


@_new("ODRecord", "verifyPassword:error:")
def _verify(R, obj, sel):
    set_error(R, R.x(3), DOMAIN, NOT_ALLOWED, "The password cannot be checked on this computer.")
    R.ret(0)


@_new("ODRecord", "changePassword:toPassword:error:", "setValue:forAttribute:error:", "synchronizeAndReturnError:", "isMemberRecord:error:")
def _refused(R, obj, sel):
    R.ret(0)


@_cls_new("ODQuery", "queryWithNode:forRecordTypes:attribute:matchType:queryValues:returnAttributes:maximumResults:error:")
def _query(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


@_new("ODQuery", "initWithNode:forRecordTypes:attribute:matchType:queryValues:returnAttributes:maximumResults:error:")
def _query_init(R, obj, sel):
    R.ret(obj)


@_new("ODQuery", "resultsAllowingPartial:error:")
def _results(R, obj, sel):
    record = R.alloc(R.host("ODRecord"))
    R.state[record] = _me(R)
    R.ret(new_array(R, [record]))

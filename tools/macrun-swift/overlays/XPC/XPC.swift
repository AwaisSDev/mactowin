// The kinds of XPC values (mactowin/macrun/xpc.py).
import Darwin

@_silgen_name("mactowin_xpc_type")
private func type(_ name: UnsafePointer<CChar>) -> OpaquePointer

public var XPC_TYPE_ARRAY: OpaquePointer { return type("array") }
public var XPC_TYPE_BOOL: OpaquePointer { return type("bool") }
public var XPC_TYPE_CONNECTION: OpaquePointer { return type("connection") }
public var XPC_TYPE_DATA: OpaquePointer { return type("data") }
public var XPC_TYPE_DATE: OpaquePointer { return type("date") }
public var XPC_TYPE_DICTIONARY: OpaquePointer { return type("dictionary") }
public var XPC_TYPE_DOUBLE: OpaquePointer { return type("double") }
public var XPC_TYPE_ENDPOINT: OpaquePointer { return type("endpoint") }
public var XPC_TYPE_ERROR: OpaquePointer { return type("error") }
public var XPC_TYPE_FD: OpaquePointer { return type("fd") }
public var XPC_TYPE_INT64: OpaquePointer { return type("int64") }
public var XPC_TYPE_NULL: OpaquePointer { return type("null") }
public var XPC_TYPE_SHMEM: OpaquePointer { return type("shmem") }
public var XPC_TYPE_STRING: OpaquePointer { return type("string") }
public var XPC_TYPE_UINT64: OpaquePointer { return type("uint64") }
public var XPC_TYPE_UUID: OpaquePointer { return type("uuid") }
public var XPC_TYPE_ACTIVITY: OpaquePointer { return type("activity") }

//
//  WatchedObjects.swift: how the system's Observation module learns who reads the properties of observable objects. (maclayer)
//
//  The module keeps the place where it notes them in a thread-specific slot that macOS has set aside for it.
//

import Darwin

struct _ThreadLocal {
    private static let slot: pthread_key_t = 106

    static var value: UnsafeMutableRawPointer? {
        get { pthread_getspecific(slot) }
        set { pthread_setspecific(slot, newValue) }
    }
}

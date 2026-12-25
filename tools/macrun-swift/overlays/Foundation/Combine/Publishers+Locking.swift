// mactowin: the two locks the publishers use (their API is that of the Swift project's Publishers+Locking.swift).
import Darwin
internal import os

struct Lock {
  private let lock_ = UnsafeMutablePointer<os_unfair_lock_s>.allocate(capacity: 1)
  init() { lock_.initialize(to: os_unfair_lock_s()) }
  func cleanupLock() { lock_.deallocate() }
  func lock() { os_unfair_lock_lock(lock_) }
  func tryLock() -> Bool { return os_unfair_lock_trylock(lock_) }
  func unlock() { os_unfair_lock_unlock(lock_) }
}

struct RecursiveLock {
  private let mutex = UnsafeMutablePointer<pthread_mutex_t>.allocate(capacity: 1)
  init() {
    var attributes = pthread_mutexattr_t()
    pthread_mutexattr_init(&attributes)
    pthread_mutexattr_settype(&attributes, PTHREAD_MUTEX_RECURSIVE)
    pthread_mutex_init(mutex, &attributes)
  }
  func cleanupLock() { pthread_mutex_destroy(mutex); mutex.deallocate() }
  func lock() { pthread_mutex_lock(mutex) }
  func tryLock() -> Bool { return pthread_mutex_trylock(mutex) == 0 }
  func unlock() { pthread_mutex_unlock(mutex) }
}

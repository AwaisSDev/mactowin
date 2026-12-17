/* From the Swift project (stdlib/public/SwiftShims/ObjectiveCOverlayShims.h, release/5.3).
 * Licensed under Apache License v2.0 with Runtime Library Exception. */
#pragma once
static inline void *_swift_objc_autoreleasePoolPush(void) {
  extern void *objc_autoreleasePoolPush(void);
  return objc_autoreleasePoolPush();
}
static inline void _swift_objc_autoreleasePoolPop(void *pool) {
  extern void objc_autoreleasePoolPop(void *);
  objc_autoreleasePoolPop(pool);
}

/* <objc/message.h> for maclayer's Swift SDK. */
#pragma once
#include <objc/objc.h>
#ifdef __cplusplus
extern "C" {
#endif
struct objc_super { __unsafe_unretained id _Nonnull receiver; __unsafe_unretained Class _Nonnull super_class; };
void objc_msgSend(void);
void objc_msgSendSuper(void);
#ifdef __cplusplus
}
#endif

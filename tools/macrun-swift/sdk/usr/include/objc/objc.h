/* The part of Apple's <objc/objc.h> and <objc/runtime.h> that Swift needs, written for maclayer's
 * Swift SDK (declarations match Apple's ABI). */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

typedef struct objc_class *Class;
typedef struct objc_object { Class isa; } *id;
typedef struct objc_selector *SEL;
typedef id (*IMP)(id, SEL, ...);
#ifdef __x86_64__
typedef signed char BOOL;            /* as on an Intel Mac */
#else
typedef bool BOOL;
#endif
#define OBJC_BOOL_IS_BOOL 1
#define YES __objc_yes
#define NO __objc_no
#ifdef __cplusplus
#define nil __null
#define Nil __null
#else
#define nil ((id)0)
#define Nil ((Class)0)
#endif
typedef struct _NSZone NSZone;
/* <objc/NSObjCRuntime.h> */
typedef long NSInteger;
typedef unsigned long NSUInteger;
#ifdef __cplusplus
#define OBJC_EXPORT extern "C"
#else
#define OBJC_EXPORT extern
#endif

#ifdef __cplusplus
extern "C" {
#endif
const char *sel_getName(SEL sel);
SEL sel_registerName(const char *str);
SEL sel_getUid(const char *str);
BOOL sel_isEqual(SEL lhs, SEL rhs);
const char *object_getClassName(id obj);
Class object_getClass(id obj);
const char *class_getName(Class cls);
Class objc_getClass(const char *name);
Class objc_lookUpClass(const char *name);
id objc_retain(id obj);
void objc_release(id obj);
id objc_autorelease(id obj);
void *objc_autoreleasePoolPush(void);
void objc_autoreleasePoolPop(void *pool);
void objc_enumerationMutation(id obj);
typedef enum : uintptr_t {
    OBJC_ASSOCIATION_ASSIGN = 0, OBJC_ASSOCIATION_RETAIN_NONATOMIC = 1, OBJC_ASSOCIATION_COPY_NONATOMIC = 3,
    OBJC_ASSOCIATION_RETAIN = 01401, OBJC_ASSOCIATION_COPY = 01403
} __attribute__((enum_extensibility(open))) objc_AssociationPolicy;
void objc_setAssociatedObject(id _Nonnull object, const void * _Nonnull key, id _Nullable value, objc_AssociationPolicy policy);
id _Nullable objc_getAssociatedObject(id _Nonnull object, const void * _Nonnull key);
typedef struct objc_method *Method;
Method _Nullable class_getInstanceMethod(Class _Nullable cls, SEL _Nonnull name);
Method _Nullable class_getClassMethod(Class _Nullable cls, SEL _Nonnull name);
BOOL class_addMethod(Class _Nullable cls, SEL _Nonnull name, IMP _Nonnull imp, const char * _Nullable types);
IMP _Nonnull method_getImplementation(Method _Nonnull m);
const char * _Nullable method_getTypeEncoding(Method _Nonnull m);
void method_exchangeImplementations(Method _Nonnull m1, Method _Nonnull m2);
#ifdef __cplusplus
}
#endif

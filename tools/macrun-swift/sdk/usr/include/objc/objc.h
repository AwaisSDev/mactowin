/* The part of Apple's <objc/objc.h> and <objc/runtime.h> that Swift needs, written for mactowin's
 * Swift SDK (declarations match Apple's ABI). */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

typedef struct objc_class *Class;
typedef struct objc_object { Class isa; } *id;
typedef struct objc_selector *SEL;
typedef id (*IMP)(id, SEL, ...);
typedef bool BOOL;
#define OBJC_BOOL_IS_BOOL 1
#define YES __objc_yes
#define NO __objc_no
#define nil ((id)0)
#define Nil ((Class)0)
typedef struct _NSZone NSZone;
/* <objc/NSObjCRuntime.h> */
typedef long NSInteger;
typedef unsigned long NSUInteger;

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

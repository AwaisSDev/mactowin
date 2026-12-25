/* <objc/runtime.h> for maclayer's Swift SDK: what is not in objc.h. */
#pragma once
#include <objc/objc.h>
#ifdef __OBJC__
#include <objc/NSObject.h>
#else
typedef struct objc_object Protocol;
#endif
#ifdef __cplusplus
extern "C" {
#endif
typedef struct objc_ivar *Ivar;
typedef struct objc_property *objc_property_t;
Class _Nullable class_getSuperclass(Class _Nullable cls);
BOOL class_isMetaClass(Class _Nullable cls);
size_t class_getInstanceSize(Class _Nullable cls);
BOOL class_respondsToSelector(Class _Nullable cls, SEL _Nonnull sel);
BOOL class_conformsToProtocol(Class _Nullable cls, Protocol * _Nullable protocol);
IMP _Nullable class_getMethodImplementation(Class _Nullable cls, SEL _Nonnull name);
IMP _Nullable class_replaceMethod(Class _Nullable cls, SEL _Nonnull name, IMP _Nonnull imp, const char * _Nullable types);
Ivar _Nullable class_getInstanceVariable(Class _Nullable cls, const char * _Nonnull name);
Ivar _Nonnull * _Nullable class_copyIvarList(Class _Nullable cls, unsigned int * _Nullable outCount);
const char * _Nullable ivar_getTypeEncoding(Ivar _Nonnull v);
const char * _Nullable ivar_getName(Ivar _Nonnull v);
ptrdiff_t ivar_getOffset(Ivar _Nonnull v);
SEL _Nonnull method_getName(Method _Nonnull m);
IMP _Nonnull method_setImplementation(Method _Nonnull m, IMP _Nonnull imp);
Class _Nullable objc_getMetaClass(const char * _Nonnull name);
Class _Nullable objc_allocateClassPair(Class _Nullable superclass, const char * _Nonnull name, size_t extraBytes);
void objc_registerClassPair(Class _Nonnull cls);
Class _Nullable object_setClass(id _Nullable obj, Class _Nonnull cls);
Protocol * _Nullable objc_getProtocol(const char * _Nonnull name);
IMP _Nonnull imp_implementationWithBlock(id _Nonnull block);
id _Nullable class_createInstance(Class _Nullable cls, size_t extraBytes);
#ifdef __cplusplus
}
#endif

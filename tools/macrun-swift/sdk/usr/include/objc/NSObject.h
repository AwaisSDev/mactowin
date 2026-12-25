/* NSObject as declared in Apple's <objc/NSObject.h> (maclayer's Swift SDK). */
#pragma once
#include <objc/objc.h>

@class NSString, NSMethodSignature, NSInvocation, Protocol;

@protocol NSObject
- (BOOL)isEqual:(id)object;
@property (readonly) NSUInteger hash;
@property (readonly) Class superclass;
- (Class)class __attribute__((availability(swift, unavailable, message="use 'type(of:)' instead")));
- (instancetype)self;
- (id)performSelector:(SEL)aSelector;
- (id)performSelector:(SEL)aSelector withObject:(id)object;
- (BOOL)isProxy;
- (BOOL)isKindOfClass:(Class)aClass;
- (BOOL)isMemberOfClass:(Class)aClass;
- (BOOL)conformsToProtocol:(Protocol *)aProtocol;
- (BOOL)respondsToSelector:(SEL)aSelector;
@property (readonly, copy, nonnull) NSString *description;
@optional
@property (readonly, copy, nonnull) NSString *debugDescription;
@end

__attribute__((objc_root_class))
@interface NSObject <NSObject> {
    Class isa __attribute__((deprecated));
}
+ (void)load;
+ (void)initialize;
- (nonnull instancetype)init;
+ (nonnull instancetype)new;
+ (instancetype)allocWithZone:(struct _NSZone *)zone;
+ (nonnull instancetype)alloc;
- (void)dealloc;
- (id)copy;
- (id)mutableCopy;
+ (BOOL)instancesRespondToSelector:(SEL)aSelector;
+ (BOOL)conformsToProtocol:(Protocol *)protocol;
- (IMP)methodForSelector:(SEL)aSelector;
- (void)doesNotRecognizeSelector:(SEL)aSelector;
- (nullable id)forwardingTargetForSelector:(SEL)aSelector;
+ (BOOL)isSubclassOfClass:(Class)aClass;
+ (Class)superclass;
+ (Class)class __attribute__((availability(swift, unavailable, message="use 'self' instead")));
+ (nonnull NSString *)description;
@property (readonly, copy, nonnull) NSString *debugDescription;
@end

/* The C helpers maclayer's Swift Foundation overlay calls: Objective-C methods whose results must stay
 * Objective-C objects (returned as id, so Swift does not turn them into value types).
 * The names follow the Swift project's FoundationOverlayShims.h. */
#pragma once
#include <Foundation/Foundation.h>

#define MTW_SHIM static inline __attribute__((always_inline))
#define MTW_NON_BRIDGED(type) NSObject *

NS_ASSUME_NONNULL_BEGIN

/* maclayer's current objects that follow the system settings are single shared objects. */
MTW_SHIM id __NSCalendarCurrent(void) { return [NSCalendar currentCalendar]; }
MTW_SHIM id __NSCalendarAutoupdating(void) { return [NSCalendar autoupdatingCurrentCalendar]; }
MTW_SHIM BOOL __NSCalendarIsAutoupdating(MTW_NON_BRIDGED(NSCalendar *) calendar) {
    return calendar == (NSObject *)[NSCalendar autoupdatingCurrentCalendar];
}
MTW_SHIM id __attribute__((ns_returns_retained)) __NSCalendarCreate(NSCalendarIdentifier identifier) {
    return [[NSCalendar alloc] initWithCalendarIdentifier:identifier];
}
MTW_SHIM id __NSTimeZoneCurrent(void) { return [NSTimeZone systemTimeZone]; }
MTW_SHIM id __NSTimeZoneAutoupdating(void) { return [NSTimeZone localTimeZone]; }
MTW_SHIM BOOL __NSTimeZoneIsAutoupdating(MTW_NON_BRIDGED(NSTimeZone *) timeZone) {
    return timeZone == (NSObject *)[NSTimeZone localTimeZone];
}

@interface NSIndexSet (NSRanges)
- (NSUInteger)rangeCount;
- (NSRange)rangeAtIndex:(NSUInteger)rangeIndex;
- (NSUInteger)_indexOfRangeContainingIndex:(NSUInteger)value;
@end
MTW_SHIM NSUInteger __NSIndexSetRangeCount(MTW_NON_BRIDGED(NSIndexSet *) set) { return [(NSIndexSet *)set rangeCount]; }
MTW_SHIM void __NSIndexSetRangeAtIndex(MTW_NON_BRIDGED(NSIndexSet *) set, NSUInteger index, NSUInteger *location, NSUInteger *length) {
    NSRange r = [(NSIndexSet *)set rangeAtIndex:index];
    *location = r.location;
    *length = r.length;
}
MTW_SHIM NSUInteger __NSIndexSetIndexOfRangeContainingIndex(MTW_NON_BRIDGED(NSIndexSet *) set, NSUInteger index) {
    return [(NSIndexSet *)set _indexOfRangeContainingIndex:index];
}
MTW_SHIM id __attribute__((ns_returns_retained)) _NSIndexPathCreateFromIndexes(NSUInteger first, NSUInteger second) {
    NSUInteger indexes[2] = {first, second};
    return [[NSIndexPath alloc] initWithIndexes:indexes length:2];
}

MTW_SHIM void __NSUndoManagerRegisterWithTargetHandler(NSUndoManager *manager, id target, void (^handler)(id)) {
    [manager registerUndoWithTarget:target handler:handler];
}

MTW_SHIM _Nullable id __NSCoderDecodeObject(NSCoder *coder, NSError **_Nullable error) {
    return error ? [coder decodeTopLevelObjectAndReturnError:error] : [coder decodeObject];
}
MTW_SHIM _Nullable id __NSCoderDecodeObjectForKey(NSCoder *coder, NSString *key, NSError **_Nullable error) {
    return error ? [coder decodeTopLevelObjectForKey:key error:error] : [coder decodeObjectForKey:key];
}
MTW_SHIM _Nullable id __NSCoderDecodeObjectOfClassForKey(NSCoder *coder, Class cls, NSString *key, NSError **_Nullable error) {
    return error ? [coder decodeTopLevelObjectOfClass:cls forKey:key error:error] : [coder decodeObjectOfClass:cls forKey:key];
}
MTW_SHIM _Nullable id __NSCoderDecodeObjectOfClassesForKey(NSCoder *coder, MTW_NON_BRIDGED(NSSet *) _Nullable classes, NSString *key, NSError **_Nullable error) {
    return error ? [coder decodeTopLevelObjectOfClasses:(NSSet *)classes forKey:key error:error]
                 : [coder decodeObjectOfClasses:(NSSet *)classes forKey:key];
}
MTW_SHIM _Nullable id __NSKeyedUnarchiverUnarchiveObject(id cls, MTW_NON_BRIDGED(NSData *) data, NSError **_Nullable error) {
    return error ? [(Class)cls unarchiveTopLevelObjectWithData:(NSData *)data error:error] : [(Class)cls unarchiveObjectWithData:(NSData *)data];
}
MTW_SHIM _Nullable id __NSKeyedUnarchiverSecureUnarchiveObjectOfClass(Class cls, NSData *data, NSError * _Nullable * _Nullable error) {
    return [NSKeyedUnarchiver unarchivedObjectOfClass:cls fromData:data error:error];
}
MTW_SHIM _Nullable id __NSKeyedUnarchiverSecureUnarchiveObjectOfClasses(MTW_NON_BRIDGED(NSSet *) classes, NSData *data, NSError * _Nullable * _Nullable error) {
    return [NSKeyedUnarchiver unarchivedObjectOfClasses:(NSSet *)classes fromData:data error:error];
}

MTW_SHIM NSURL *_Nullable __NSFileManagerReplaceItemAtURL(NSFileManager *manager, NSURL *original, NSURL *replacement, NSString *_Nullable backup,
                                                          NSFileManagerItemReplacementOptions options, NSError **_Nullable error) {
    NSURL *result = nil;
    return [manager replaceItemAtURL:original withItemAtURL:replacement backupItemName:backup options:options resultingItemURL:&result error:error] ? result : nil;
}
MTW_SHIM NSDirectoryEnumerator<NSURL *> *_Nullable __NSFileManagerEnumeratorAtURL(NSFileManager *manager, NSURL *url, NSArray<NSURLResourceKey> *_Nullable keys,
                                                                                  NSDirectoryEnumerationOptions options, BOOL (^handler)(NSURL *url, NSError *error)) {
    return [manager enumeratorAtURL:url includingPropertiesForKeys:keys options:options errorHandler:handler];
}

NS_ASSUME_NONNULL_END

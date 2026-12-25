/* The slice of Foundation's headers foundationtest uses, written out so it builds without Apple's SDK.
 * Declarations match the SDK's ABI (names, argument and return types). */
#pragma once
typedef signed char BOOL;
#define YES ((BOOL)1)
#define NO ((BOOL)0)
#define nil ((void *)0)
typedef long NSInteger;
typedef unsigned long NSUInteger;
typedef double NSTimeInterval;
typedef struct objc_selector *SEL;
typedef struct objc_object *id;
typedef struct { NSUInteger location, length; } NSRange;
@class NSString, NSArray, NSDate, NSData, NSURL, NSError, NSDictionary;

__attribute__((objc_root_class))
@interface NSObject { Class isa; }
+ (instancetype)alloc;
+ (instancetype)new;
- (instancetype)init;
- (id)valueForKey:(NSString *)k;
- (void)setValue:(id)v forKey:(NSString *)k;
- (id)valueForKeyPath:(NSString *)k;
- (void)setValue:(id)v forKeyPath:(NSString *)k;
+ (Class)class;
- (void)addObserver:(id)o forKeyPath:(NSString *)k options:(NSUInteger)opts context:(void *)c;
- (void)removeObserver:(id)o forKeyPath:(NSString *)k;
- (void)performSelector:(SEL)s withObject:(id)o afterDelay:(NSTimeInterval)d;
- (void)performSelectorOnMainThread:(SEL)s withObject:(id)o waitUntilDone:(BOOL)w;
- (BOOL)isEqual:(id)o;
@end
@protocol NSObject @end

@interface NSString : NSObject
- (NSInteger)compare:(NSString *)s;
+ (instancetype)stringWithFormat:(NSString *)format, ...;
+ (instancetype)stringWithUTF8String:(const char *)s;
+ (instancetype)stringWithContentsOfFile:(NSString *)p encoding:(NSUInteger)e error:(NSError **)err;
- (const char *)UTF8String;
- (NSUInteger)length;
- (BOOL)writeToFile:(NSString *)p atomically:(BOOL)a encoding:(NSUInteger)e error:(NSError **)err;
- (NSData *)dataUsingEncoding:(NSUInteger)e;
- (NSString *)stringByAppendingPathComponent:(NSString *)c;
- (NSString *)stringByAddingPercentEncodingWithAllowedCharacters:(id)set;
- (NSRange)rangeOfCharacterFromSet:(id)set;
@end
@class NSIndexSet, NSSet;
@interface NSArray : NSObject
+ (instancetype)arrayWithObjects:(id)first, ...;
- (NSUInteger)count;
- (id)objectAtIndex:(NSUInteger)i;
- (NSArray *)sortedArrayUsingSelector:(SEL)s;
- (NSArray *)sortedArrayUsingComparator:(NSInteger (^)(id a, id b))cmp;
- (NSArray *)sortedArrayUsingDescriptors:(NSArray *)d;
- (NSArray *)subarrayWithRange:(NSRange)r;
- (NSArray *)arrayByAddingObject:(id)o;
- (NSUInteger)indexOfObjectPassingTest:(BOOL (^)(id o, NSUInteger i, BOOL *stop))test;
- (NSString *)componentsJoinedByString:(NSString *)s;
- (NSArray *)objectsAtIndexes:(NSIndexSet *)s;
- (BOOL)isEqualToArray:(NSArray *)a;
@end
@interface NSMutableArray : NSArray
+ (instancetype)arrayWithCapacity:(NSUInteger)n;
- (void)addObject:(id)o;
- (void)exchangeObjectAtIndex:(NSUInteger)a withObjectAtIndex:(NSUInteger)b;
- (void)removeObjectsAtIndexes:(NSIndexSet *)s;
- (void)sortUsingSelector:(SEL)s;
@end
@interface NSDictionary : NSObject
+ (instancetype)dictionaryWithObjectsAndKeys:(id)first, ...;
+ (instancetype)dictionaryWithObjects:(const id __strong [])o forKeys:(const id __strong [])k count:(NSUInteger)n;
- (NSUInteger)count;
- (id)objectForKey:(id)k;
- (NSArray *)keysSortedByValueUsingSelector:(SEL)s;
- (void)enumerateKeysAndObjectsUsingBlock:(void (^)(id k, id v, BOOL *stop))b;
@end
@interface NSMutableDictionary : NSDictionary
+ (instancetype)dictionaryWithDictionary:(NSDictionary *)d;
- (void)setObject:(id)o forKey:(id)k;
- (void)removeObjectForKey:(id)k;
- (void)addEntriesFromDictionary:(NSDictionary *)d;
@end
@interface NSSet : NSObject
+ (instancetype)setWithObjects:(id)first, ...;
- (NSUInteger)count;
- (BOOL)containsObject:(id)o;
- (BOOL)isSubsetOfSet:(NSSet *)s;
- (NSSet *)setByAddingObject:(id)o;
@end
@interface NSMutableSet : NSSet
+ (instancetype)setWithCapacity:(NSUInteger)n;
- (void)addObject:(id)o;
- (void)minusSet:(NSSet *)s;
@end
@interface NSCountedSet : NSMutableSet
- (NSUInteger)countForObject:(id)o;
@end
@interface NSIndexSet : NSObject
+ (instancetype)indexSetWithIndexesInRange:(NSRange)r;
- (NSUInteger)count;
- (NSUInteger)firstIndex;
- (NSUInteger)indexGreaterThanIndex:(NSUInteger)i;
@end
@interface NSMutableIndexSet : NSIndexSet
- (void)addIndex:(NSUInteger)i;
- (void)removeIndex:(NSUInteger)i;
@end
@interface NSSortDescriptor : NSObject
+ (instancetype)sortDescriptorWithKey:(NSString *)k ascending:(BOOL)a;
@end
@interface NSPropertyListSerialization : NSObject
+ (NSData *)dataWithPropertyList:(id)p format:(NSUInteger)f options:(NSUInteger)o error:(NSError **)e;
+ (id)propertyListWithData:(NSData *)d options:(NSUInteger)o format:(NSUInteger *)f error:(NSError **)e;
@end
@interface NSNumber : NSObject
+ (NSNumber *)numberWithInteger:(NSInteger)v;
+ (NSNumber *)numberWithInt:(int)v;
+ (NSNumber *)numberWithBool:(BOOL)v;
- (NSInteger)compare:(NSNumber *)n;
- (NSInteger)integerValue;
@end
@interface NSDate : NSObject
+ (instancetype)date;
+ (instancetype)dateWithTimeIntervalSince1970:(NSTimeInterval)t;
- (instancetype)dateByAddingTimeInterval:(NSTimeInterval)t;
- (NSTimeInterval)timeIntervalSince1970;
- (NSTimeInterval)timeIntervalSinceDate:(NSDate *)d;
- (NSInteger)compare:(NSDate *)d;
- (NSDate *)laterDate:(NSDate *)d;
@end
@interface NSTimeZone : NSObject
+ (instancetype)timeZoneWithName:(NSString *)n;
+ (instancetype)timeZoneForSecondsFromGMT:(NSInteger)s;
- (NSString *)name;
- (NSInteger)secondsFromGMTForDate:(NSDate *)d;
@end
@interface NSLocale : NSObject
+ (instancetype)localeWithLocaleIdentifier:(NSString *)i;
@end
@interface NSDateComponents : NSObject
@property NSInteger year, month, day, hour, minute, second, weekday;
@end
@interface NSCalendar : NSObject
+ (instancetype)currentCalendar;
@property (copy) NSTimeZone *timeZone;
- (NSDateComponents *)components:(NSUInteger)units fromDate:(NSDate *)d;
- (NSDate *)dateFromComponents:(NSDateComponents *)c;
- (NSDate *)dateByAddingUnit:(NSUInteger)unit value:(NSInteger)v toDate:(NSDate *)d options:(NSUInteger)o;
- (NSDateComponents *)components:(NSUInteger)units fromDate:(NSDate *)a toDate:(NSDate *)b options:(NSUInteger)o;
@end
@interface NSDateFormatter : NSObject
@property (copy) NSString *dateFormat;
@property (copy) NSTimeZone *timeZone;
@property (copy) NSLocale *locale;
@property NSUInteger dateStyle, timeStyle;
- (NSString *)stringFromDate:(NSDate *)d;
- (NSDate *)dateFromString:(NSString *)s;
@end
@interface NSData : NSObject
+ (instancetype)dataWithContentsOfFile:(NSString *)p;
- (NSUInteger)length;
- (const void *)bytes;
@end
@interface NSMutableData : NSData
+ (instancetype)data;
- (void)appendBytes:(const void *)b length:(NSUInteger)n;
- (void)appendData:(NSData *)d;
@end
@interface NSURL : NSObject
+ (instancetype)URLWithString:(NSString *)s;
+ (instancetype)fileURLWithPath:(NSString *)p;
- (NSString *)host;
- (NSString *)path;
- (NSString *)scheme;
- (NSString *)lastPathComponent;
- (NSURL *)URLByAppendingPathComponent:(NSString *)c;
@end
@interface NSFileManager : NSObject
+ (instancetype)defaultManager;
- (BOOL)fileExistsAtPath:(NSString *)p;
- (BOOL)createDirectoryAtPath:(NSString *)p withIntermediateDirectories:(BOOL)i attributes:(NSDictionary *)a error:(NSError **)e;
- (NSArray *)contentsOfDirectoryAtPath:(NSString *)p error:(NSError **)e;
- (BOOL)removeItemAtPath:(NSString *)p error:(NSError **)e;
- (NSString *)currentDirectoryPath;
@end
@interface NSCharacterSet : NSObject
+ (instancetype)URLQueryAllowedCharacterSet;
+ (instancetype)decimalDigitCharacterSet;
@end
@interface NSBundle : NSObject
+ (instancetype)mainBundle;
+ (instancetype)bundleForClass:(Class)c;
- (NSString *)bundlePath;
@end
@interface NSOperationQueue : NSObject
+ (instancetype)mainQueue;
- (void)addOperationWithBlock:(void (^)(void))b;
- (void)setMaxConcurrentOperationCount:(NSInteger)n;
- (void)waitUntilAllOperationsAreFinished;
@end
@interface NSRunLoop : NSObject
+ (instancetype)currentRunLoop;
- (void)runUntilDate:(NSDate *)d;
@end

@interface NSByteCountFormatter : NSObject
+ (NSString *)stringFromByteCount:(long long)n countStyle:(NSInteger)style;
@end
@interface NSNumberFormatter : NSObject
@property NSUInteger numberStyle;
- (NSString *)stringFromNumber:(NSNumber *)n;
- (NSNumber *)numberFromString:(NSString *)s;
@end
@interface NSJSONSerialization : NSObject
+ (NSData *)dataWithJSONObject:(id)o options:(NSUInteger)opts error:(NSError **)e;
+ (id)JSONObjectWithData:(NSData *)d options:(NSUInteger)opts error:(NSError **)e;
@end
@interface NSTextCheckingResult : NSObject
- (NSRange)rangeAtIndex:(NSUInteger)i;
@end
@interface NSRegularExpression : NSObject
+ (instancetype)regularExpressionWithPattern:(NSString *)p options:(NSUInteger)o error:(NSError **)e;
- (NSUInteger)numberOfMatchesInString:(NSString *)s options:(NSUInteger)o range:(NSRange)r;
- (NSTextCheckingResult *)firstMatchInString:(NSString *)s options:(NSUInteger)o range:(NSRange)r;
- (NSString *)stringByReplacingMatchesInString:(NSString *)s options:(NSUInteger)o range:(NSRange)r
                                  withTemplate:(NSString *)t;
@end
@interface NSScanner : NSObject
+ (instancetype)scannerWithString:(NSString *)s;
- (BOOL)scanString:(NSString *)s intoString:(NSString **)out;
- (BOOL)scanInteger:(NSInteger *)v;
- (BOOL)scanDouble:(double *)v;
- (BOOL)isAtEnd;
@end
@interface NSUserDefaults : NSObject
+ (instancetype)standardUserDefaults;
- (void)setObject:(id)o forKey:(NSString *)k;
- (NSData *)dataForKey:(NSString *)k;
- (BOOL)boolForKey:(NSString *)k;
- (NSInteger)integerForKey:(NSString *)k;
- (void)removeObjectForKey:(NSString *)k;
@end
@interface NSLock : NSObject
- (void)lock;
- (void)unlock;
- (BOOL)tryLock;
@end
@interface NSString (Substring)
- (NSString *)substringWithRange:(NSRange)r;
@end

void NSLog(NSString *format, ...);
int printf(const char *, ...);
void exit(int);

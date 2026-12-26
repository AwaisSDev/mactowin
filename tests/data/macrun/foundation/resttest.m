// Smaller things: file coordination, Spotlight that knows of nothing, lists and times in words, hard links, start at login, Touch ID.
// argument: an empty folder
#include "FoundationMini.h"
#include <stdio.h>
extern void NSLog(NSString *, ...);
@interface NSString (Rest)
+ (instancetype)stringWithUTF8String:(const char *)s;
- (NSString *)stringByAppendingString:(NSString *)s;
- (BOOL)writeToFile:(NSString *)p atomically:(BOOL)a encoding:(NSUInteger)e error:(NSError **)r;
@end
@interface NSURL (Rest) + (NSURL *)fileURLWithPath:(NSString *)p; - (NSString *)lastPathComponent; @end
@interface NSError : NSObject
@property (readonly) long code;
@property (readonly) NSString *domain;
@end
@interface NSNumber (Rest) - (int)intValue; @end
@interface NSDate (Rest) + (NSDate *)dateWithTimeIntervalSinceNow:(double)t; @end
@interface NSObject (Rest) - (BOOL)isEqual:(id)o; @end
@interface NSDictionary (Reading) - (instancetype)initWithContentsOfFile:(NSString *)p; - (NSUInteger)count; @end
@interface NSDictionary (Rest) - (id)objectForKeyedSubscript:(id)k; @end
@interface NSArray (Rest) + (instancetype)arrayWithObjects:(const id *)o count:(NSUInteger)n; @end
@interface NSFileManager (Rest)
- (BOOL)linkItemAtURL:(NSURL *)a toURL:(NSURL *)b error:(NSError **)e;
- (NSDictionary *)attributesOfItemAtPath:(NSString *)p error:(NSError **)e;
- (BOOL)setAttributes:(NSDictionary *)a ofItemAtPath:(NSString *)p error:(NSError **)e;
@end
@interface NSFileCoordinator : NSObject
- (instancetype)initWithFilePresenter:(id)p;
- (void)coordinateReadingItemAtURL:(NSURL *)u options:(NSUInteger)o error:(NSError **)e byAccessor:(void (^)(NSURL *))b;
- (void)coordinateWritingItemAtURL:(NSURL *)u options:(NSUInteger)o writingItemAtURL:(NSURL *)v options:(NSUInteger)p error:(NSError **)e byAccessor:(void (^)(NSURL *, NSURL *))b;
@end
@interface NSMetadataQuery : NSObject
@property (strong) id predicate;
@property (readonly) NSUInteger resultCount;
@property (readonly, getter=isGathering) BOOL gathering;
- (BOOL)startQuery;
@end
@interface NSPredicate : NSObject + (id)predicateWithFormat:(NSString *)f, ...; @end
@interface NSNotificationCenter : NSObject
+ (instancetype)defaultCenter;
- (id)addObserverForName:(NSString *)n object:(id)o queue:(id)q usingBlock:(void (^)(id))b;
@end
@interface NSListFormatter : NSObject + (NSString *)localizedStringByJoiningStrings:(NSArray *)a; - (NSString *)stringFromItems:(NSArray *)a; @end
@interface NSRelativeDateTimeFormatter : NSObject
@property NSInteger dateTimeStyle, unitsStyle;
- (NSString *)localizedStringForDate:(NSDate *)d relativeToDate:(NSDate *)e;
- (NSString *)localizedStringFromTimeInterval:(double)t;
@end
@interface SMAppService : NSObject
+ (instancetype)mainAppService;
@property (readonly) NSInteger status;
- (BOOL)registerAndReturnError:(NSError **)e;
- (BOOL)unregisterAndReturnError:(NSError **)e;
@end
@interface LAContext : NSObject
@property NSInteger biometryType;
- (BOOL)canEvaluatePolicy:(NSInteger)p error:(NSError **)e;
- (void)evaluatePolicy:(NSInteger)p localizedReason:(NSString *)r reply:(void (^)(BOOL, NSError *))b;
@end
#define say(...) printf("%s\n", [NSString stringWithFormat:__VA_ARGS__].UTF8String)

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSString *folder = [NSString stringWithUTF8String:argv[1]], *path = [folder stringByAppendingString:@"/one.txt"];
        NSString *other = [folder stringByAppendingString:@"/two.txt"];
        NSURL *one = [NSURL fileURLWithPath:path], *two = [NSURL fileURLWithPath:other];
        [@"text" writeToFile:path atomically:YES encoding:4 error:nil];
        NSFileCoordinator *c = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        [c coordinateReadingItemAtURL:one options:0 error:nil byAccessor:^(NSURL *u) { say(@"read %@", u.lastPathComponent); }];
        [c coordinateWritingItemAtURL:one options:0 writingItemAtURL:two options:0 error:nil byAccessor:^(NSURL *u, NSURL *v) {
            say(@"write %@ and %@", u.lastPathComponent, v.lastPathComponent);
        }];

        NSFileManager *files = [NSFileManager defaultManager];
        NSError *error = nil;
        BOOL linked = [files linkItemAtURL:one toURL:two error:&error];
        NSDictionary *about = [files attributesOfItemAtPath:other error:nil];
        say(@"linked %d, %@ names, mine %d", linked, about[@"NSFileReferenceCount"], [(NSNumber *)about[@"NSFileOwnerAccountID"] intValue]);
        linked = [files linkItemAtURL:one toURL:two error:&error];
        say(@"again %d: %ld", linked, error.code);
        linked = [files setAttributes:@{@"NSFilePosixPermissions": @(0600), @"NSFileModificationDate": [NSDate dateWithTimeIntervalSince1970:1e9]} ofItemAtPath:path error:nil];
        about = [files attributesOfItemAtPath:path error:nil];
        say(@"set %d: %o, %.0f", linked, [(NSNumber *)about[@"NSFilePosixPermissions"] intValue], [(NSDate *)about[@"NSFileModificationDate"] timeIntervalSince1970]);

        NSString *list = [folder stringByAppendingString:@"/list.plist"];
        [@"<?xml version='1.0'?><plist version='1.0'><dict><key>Name</key><string>GPU</string><key>State</key><false/></dict></plist>"
            writeToFile:list atomically:YES encoding:4 error:nil];
        NSDictionary *read = [[NSDictionary alloc] initWithContentsOfFile:list];
        int right = 0;
        for (int i = 0; i < 40; i++) right += [read[@"Name"] isEqual:@"GPU"] && read.count == 2;
        say(@"read %d of 40", right);
        say(@"%@; %@; %@", [NSListFormatter localizedStringByJoiningStrings:@[@"one"]], [NSListFormatter localizedStringByJoiningStrings:@[@"one", @"two"]],
            [[NSListFormatter new] stringFromItems:@[@"one", @2, @"three"]]);
        NSRelativeDateTimeFormatter *f = [NSRelativeDateTimeFormatter new];
        NSDate *now = [NSDate dateWithTimeIntervalSince1970:1e9];
        say(@"%@, %@, %@", [f localizedStringForDate:[NSDate dateWithTimeIntervalSince1970:1e9 - 7300] relativeToDate:now],
            [f localizedStringFromTimeInterval:60], [f localizedStringFromTimeInterval:-86400 * 15]);
        f.dateTimeStyle = 1;
        NSString *named = [f localizedStringFromTimeInterval:-86400];
        f.unitsStyle = 3;
        say(@"%@, %@", named, [f localizedStringFromTimeInterval:-3 * 3600]);

        SMAppService *login = [SMAppService mainAppService];
        printf("login %ld", (long)login.status);
        printf(" %d", [login registerAndReturnError:&error]);
        printf(" %ld", (long)login.status);
        printf(" %d", [login unregisterAndReturnError:&error]);
        printf(" %ld\n", (long)login.status);

        LAContext *touch = [LAContext new];
        BOOL can = [touch canEvaluatePolicy:1 error:&error];
        say(@"touch %d: %@ %ld", can, error.domain, error.code);
        __block int left = 2;
        [touch evaluatePolicy:2 localizedReason:@"to test" reply:^(BOOL yes, NSError *e) { say(@"password %d: %ld", yes, e.code); left--; }];
        NSMetadataQuery *q = [NSMetadataQuery new];
        q.predicate = [NSPredicate predicateWithFormat:@"kMDItemFSName == 'one.txt'"];
        [[NSNotificationCenter defaultCenter] addObserverForName:@"NSMetadataQueryDidFinishGatheringNotification" object:q queue:nil usingBlock:^(id n) {
            say(@"gathered %lu, busy %d", (unsigned long)q.resultCount, q.gathering);
            left--;
        }];
        say(@"query %d", [q startQuery]);
        for (int i = 0; i < 50 && left; i++) [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    return 0;
}

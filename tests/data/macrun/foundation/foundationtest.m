/* Foundation breadth for real apps: dates, time zones, calendars, date formatters, NSData, NSURL,
 * NSFileManager, character sets, KVC/KVO, NSOperationQueue and delayed performSelector. */
#import "FoundationMini.h"

@interface Model : NSObject
@property (copy) NSString *title;
@property NSInteger count;
@property (strong) Model *child;
@end
@implementation Model
@end

@interface Watcher : NSObject
@property NSInteger changes;
@property BOOL delayed;
- (void)fire:(id)arg;
@end
@implementation Watcher
- (void)observeValueForKeyPath:(NSString *)k ofObject:(id)o change:(NSDictionary *)c context:(void *)ctx {
    self.changes++;
}
- (void)fire:(id)arg {
    self.delayed = YES;
}
@end

int main(void) {
    /* dates and time zones */
    NSDate *d = [NSDate dateWithTimeIntervalSince1970:1798218309.0];     /* 2026-12-25 17:05:09 UTC */
    NSDate *later = [d dateByAddingTimeInterval:90];
    printf("interval %.0f, compare %ld, later is later: %d\n", [later timeIntervalSinceDate:d], (long)[d compare:later],
           [d laterDate:later] == later);
    NSTimeZone *utc = [NSTimeZone timeZoneWithName:@"UTC"];
    NSTimeZone *plus2 = [NSTimeZone timeZoneForSecondsFromGMT:7200];
    printf("zones %s %ld\n", [[plus2 name] UTF8String], (long)[plus2 secondsFromGMTForDate:d]);

    NSDateFormatter *f = [NSDateFormatter new];
    f.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
    f.timeZone = utc;
    f.dateFormat = @"yyyy-MM-dd'T'HH:mm:ssZZZZZ";
    printf("iso %s\n", [[f stringFromDate:d] UTF8String]);
    NSDate *parsed = [f dateFromString:@"2026-12-25T19:05:09+02:00"];
    printf("parsed equal: %d\n", [parsed timeIntervalSince1970] == [d timeIntervalSince1970]);
    f.dateFormat = @"EEEE, MMM d, yyyy h:mm a";
    printf("long %s\n", [[f stringFromDate:d] UTF8String]);
    f.timeZone = plus2;
    f.dateFormat = nil;
    f.dateStyle = 1;
    f.timeStyle = 1;
    printf("short %s\n", [[f stringFromDate:d] UTF8String]);

    NSCalendar *cal = [NSCalendar currentCalendar];
    cal.timeZone = utc;
    NSDateComponents *c = [cal components:(4 | 8 | 16 | 32 | 64 | 512) fromDate:d];
    printf("components %ld-%ld-%ld %ld:%ld weekday %ld\n", (long)c.year, (long)c.month, (long)c.day, (long)c.hour,
           (long)c.minute, (long)c.weekday);
    c.month = 2; c.day = 28; c.hour = 0; c.minute = 0;
    NSDate *feb = [cal dateFromComponents:c];
    NSDate *mar = [cal dateByAddingUnit:16 value:1 toDate:feb options:0];
    NSDateComponents *m = [cal components:(8 | 16) fromDate:mar];
    NSDateComponents *diff = [cal components:16 fromDate:feb toDate:d options:0];
    printf("calendar %ld/%ld, %ld days apart\n", (long)m.month, (long)m.day, (long)diff.day);

    /* data, URLs, files */
    NSURL *u = [NSURL URLWithString:@"https://example.com:8080/a/b.txt?q=1"];
    printf("url %s %s %s %s\n", [[u scheme] UTF8String], [[u host] UTF8String], [[u path] UTF8String],
           [[u lastPathComponent] UTF8String]);
    NSString *dir = [[[NSFileManager defaultManager] currentDirectoryPath] stringByAppendingPathComponent:@"ftest.tmp"];
    NSFileManager *fm = [NSFileManager defaultManager];
    [fm createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *file = [dir stringByAppendingPathComponent:@"note.txt"];
    [@"hello, files" writeToFile:file atomically:YES encoding:4 error:nil];
    NSMutableData *md = [NSMutableData data];
    [md appendData:[@"abc" dataUsingEncoding:4]];
    [md appendBytes:"def" length:3];
    NSData *back = [NSData dataWithContentsOfFile:file];
    printf("files exist %d, listed %lu, read %lu bytes, text '%s', data %lu '%.6s'\n", [fm fileExistsAtPath:file],
           (unsigned long)[[fm contentsOfDirectoryAtPath:dir error:nil] count], (unsigned long)[back length],
           [[NSString stringWithContentsOfFile:file encoding:4 error:nil] UTF8String], (unsigned long)[md length],
           (const char *)[md bytes]);
    [fm removeItemAtPath:dir error:nil];
    printf("removed %d\n", ![fm fileExistsAtPath:dir]);

    NSString *q = [@"a b&c" stringByAddingPercentEncodingWithAllowedCharacters:[NSCharacterSet URLQueryAllowedCharacterSet]];
    NSRange r = [@"abc123" rangeOfCharacterFromSet:[NSCharacterSet decimalDigitCharacterSet]];
    printf("percent %s, digit at %lu\n", [q UTF8String], (unsigned long)r.location);

    /* KVC and KVO */
    Model *model = [Model new];
    model.child = [Model new];
    Watcher *w = [Watcher new];
    [model addObserver:w forKeyPath:@"title" options:1 context:0];
    [model setValue:@"Hello" forKey:@"title"];
    [model setValue:[NSNumber numberWithInteger:7] forKey:@"count"];
    [model setValue:@"Inner" forKeyPath:@"child.title"];
    model.title = @"Direct";
    printf("kvc %s %ld %s, kvo changes %ld\n", [[model valueForKey:@"title"] UTF8String],
           (long)[[model valueForKey:@"count"] integerValue], [[model valueForKeyPath:@"child.title"] UTF8String],
           (long)w.changes);
    [model removeObserver:w forKeyPath:@"title"];

    /* bundles, operation queues, delayed messages */
    printf("bundle found: %d\n", [NSBundle bundleForClass:[Model class]] != nil);
    NSOperationQueue *oq = [NSOperationQueue new];
    __block NSInteger sum = 0;
    for (NSInteger i = 1; i <= 10; i++)
        [oq addOperationWithBlock:^{ sum += i; }];
    [oq waitUntilAllOperationsAreFinished];
    printf("operations sum %ld\n", (long)sum);
    [w performSelector:@selector(fire:) withObject:nil afterDelay:0.05];
    [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSince1970:[[NSDate date] timeIntervalSince1970] + 0.3]];
    printf("delayed perform ran: %d\n", w.delayed);
    return 0;
}

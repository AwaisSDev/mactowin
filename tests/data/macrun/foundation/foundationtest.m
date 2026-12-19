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

    /* collections */
    NSArray *names = [NSArray arrayWithObjects:@"pear", @"apple", @"fig", @"banana", nil];
    NSArray *byName = [names sortedArrayUsingSelector:@selector(compare:)];
    NSArray *byLength = [names sortedArrayUsingComparator:^NSInteger(id a, id b) {
        NSInteger x = [a length], y = [b length];
        return x < y ? -1 : x > y ? 1 : 0;
    }];
    NSUInteger fig = [names indexOfObjectPassingTest:^BOOL(id o, NSUInteger i, BOOL *stop) { return [o length] == 3; }];
    printf("sorted %s | %s | fig at %lu | sub %s\n", [[byName componentsJoinedByString:@","] UTF8String],
           [[byLength componentsJoinedByString:@","] UTF8String], (unsigned long)fig,
           [[[names subarrayWithRange:(NSRange){1, 2}] componentsJoinedByString:@","] UTF8String]);
    Model *m1 = [Model new], *m2 = [Model new], *m3 = [Model new];
    m1.count = 3; m2.count = 1; m3.count = 2;
    m1.title = @"c"; m2.title = @"a"; m3.title = @"b";
    NSArray *models = [NSArray arrayWithObjects:m1, m2, m3, nil];
    NSArray *ordered = [models sortedArrayUsingDescriptors:[NSArray arrayWithObjects:
        [NSSortDescriptor sortDescriptorWithKey:@"count" ascending:NO], nil]];
    printf("descriptors %s, @sum %ld, @max %ld, titles %s\n",
           [[[ordered valueForKey:@"title"] componentsJoinedByString:@""] UTF8String],
           (long)[[models valueForKeyPath:@"@sum.count"] integerValue],
           (long)[[models valueForKeyPath:@"@max.count"] integerValue],
           [[[models valueForKey:@"title"] componentsJoinedByString:@"+"] UTF8String]);
    NSMutableArray *ma = [NSMutableArray arrayWithCapacity:4];
    for (NSInteger i = 0; i < 6; i++) [ma addObject:[NSNumber numberWithInteger:i * 10]];
    [ma exchangeObjectAtIndex:0 withObjectAtIndex:5];
    NSMutableIndexSet *drop = [NSMutableIndexSet new];
    [drop addIndex:1]; [drop addIndex:3];
    [ma removeObjectsAtIndexes:drop];
    [ma sortUsingSelector:@selector(compare:)];
    printf("mutable %s\n", [[ma componentsJoinedByString:@" "] UTF8String]);
    NSIndexSet *range = [NSIndexSet indexSetWithIndexesInRange:(NSRange){2, 3}];
    printf("indexes count %lu first %lu next %lu picked %s\n", (unsigned long)[range count],
           (unsigned long)[range firstIndex], (unsigned long)[range indexGreaterThanIndex:2],
           [[[names objectsAtIndexes:range] componentsJoinedByString:@","] UTF8String]);

    NSDictionary *ages = [NSDictionary dictionaryWithObjectsAndKeys:[NSNumber numberWithInteger:31], @"ann",
                          [NSNumber numberWithInteger:25], @"bob", [NSNumber numberWithInteger:40], @"cy", nil];
    NSMutableDictionary *md2 = [NSMutableDictionary dictionaryWithDictionary:ages];
    [md2 setObject:[NSNumber numberWithInteger:19] forKey:@"dee"];
    [md2 removeObjectForKey:@"cy"];
    __block NSInteger total = 0;
    [md2 enumerateKeysAndObjectsUsingBlock:^(id k, id v, BOOL *stop) { total += [v integerValue]; }];
    printf("dict %lu entries, by age %s, total %ld\n", (unsigned long)[md2 count],
           [[[md2 keysSortedByValueUsingSelector:@selector(compare:)] componentsJoinedByString:@","] UTF8String],
           (long)total);

    NSSet *s1 = [NSSet setWithObjects:@"a", @"b", @"c", nil];
    NSMutableSet *s2 = [NSMutableSet setWithCapacity:2];
    [s2 addObject:@"a"]; [s2 addObject:@"b"]; [s2 addObject:@"a"];
    NSCountedSet *bag = [[NSCountedSet alloc] init];
    [bag addObject:@"x"]; [bag addObject:@"x"]; [bag addObject:@"y"];
    printf("sets %lu %lu subset %d contains %d bag x=%lu\n", (unsigned long)[s1 count], (unsigned long)[s2 count],
           [s2 isSubsetOfSet:s1], [[s1 setByAddingObject:@"z"] containsObject:@"z"],
           (unsigned long)[bag countForObject:@"x"]);

    NSData *plist = [NSPropertyListSerialization dataWithPropertyList:ages format:200 options:0 error:nil];
    NSUInteger fmt = 0;
    NSDictionary *round = [NSPropertyListSerialization propertyListWithData:plist options:0 format:&fmt error:nil];
    printf("plist format %lu, cy=%ld\n", (unsigned long)fmt, (long)[[round objectForKey:@"cy"] integerValue]);

    /* formatters, JSON, regular expressions, scanners, defaults, locks */
    printf("bytes '%s' '%s' '%s' '%s'\n", [[NSByteCountFormatter stringFromByteCount:0 countStyle:0] UTF8String],
           [[NSByteCountFormatter stringFromByteCount:999 countStyle:0] UTF8String],
           [[NSByteCountFormatter stringFromByteCount:1500000 countStyle:0] UTF8String],
           [[NSByteCountFormatter stringFromByteCount:3221225472LL countStyle:2] UTF8String]);
    NSNumberFormatter *nf = [NSNumberFormatter new];
    nf.numberStyle = 1;
    NSString *dec = [nf stringFromNumber:[NSNumber numberWithInteger:1234567]];
    NSNumber *parsedNum = [nf numberFromString:@"9,876"];
    nf.numberStyle = 3;
    printf("numbers %s %ld %s\n", [dec UTF8String], (long)[parsedNum integerValue],
           [[nf stringFromNumber:[NSNumber numberWithInteger:2]] UTF8String]);
    NSData *json = [NSJSONSerialization dataWithJSONObject:[NSDictionary dictionaryWithObjectsAndKeys:
        [NSNumber numberWithInteger:1], @"b", [NSArray arrayWithObjects:@"x/y", nil], @"a", nil] options:2 error:nil];
    printf("json %.*s\n", (int)[json length], (const char *)[json bytes]);
    NSDictionary *back2 = [NSJSONSerialization JSONObjectWithData:[@"{\"k\": [1, 2.5, true, null]}"
        dataUsingEncoding:4] options:0 error:nil];
    printf("json back %lu items\n", (unsigned long)[[back2 objectForKey:@"k"] count]);
    NSRegularExpression *rx = [NSRegularExpression regularExpressionWithPattern:@"(\\w+)@(\\w+)\\.com"
                                                                       options:0 error:nil];
    NSString *mail = @"mail ann@example.com and bo@test.com";
    NSTextCheckingResult *first = [rx firstMatchInString:mail options:0 range:(NSRange){0, [mail length]}];
    printf("regex %lu matches, host %s, %s\n",
           (unsigned long)[rx numberOfMatchesInString:mail options:0 range:(NSRange){0, [mail length]}],
           [[mail substringWithRange:[first rangeAtIndex:2]] UTF8String],
           [[rx stringByReplacingMatchesInString:mail options:0 range:(NSRange){0, [mail length]}
                                    withTemplate:@"$2:$1"] UTF8String]);
    NSScanner *sc = [NSScanner scannerWithString:@"x=42 y=3.5"];
    NSInteger sx = 0;
    double sy = 0;
    BOOL ok = [sc scanString:@"x=" intoString:nil] && [sc scanInteger:&sx] && [sc scanString:@"y=" intoString:nil]
              && [sc scanDouble:&sy];
    printf("scanner %d %ld %.1f end %d\n", ok, (long)sx, sy, [sc isAtEnd]);
    NSUserDefaults *ud = [NSUserDefaults standardUserDefaults];
    [ud setObject:[@"blob" dataUsingEncoding:4] forKey:@"ftest.data"];
    [ud setObject:@"YES" forKey:@"ftest.flag"];
    [ud setObject:@"12" forKey:@"ftest.n"];
    NSData *blob = [ud dataForKey:@"ftest.data"];
    printf("defaults data %lu, bool %d, int %ld\n", (unsigned long)[blob length], [ud boolForKey:@"ftest.flag"],
           (long)[ud integerForKey:@"ftest.n"]);
    [ud removeObjectForKey:@"ftest.data"];
    [ud removeObjectForKey:@"ftest.flag"];
    [ud removeObjectForKey:@"ftest.n"];
    NSLock *lk = [NSLock new];
    [lk lock];
    BOOL again = [lk tryLock];
    [lk unlock];
    printf("lock relocked %d, after unlock %d\n", again, [lk tryLock]);
    return 0;
}

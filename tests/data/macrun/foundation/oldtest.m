/* What programs from before Swift use: methods made when they are asked for (@dynamic), NSURLConnection and
 * NSURLDownload with delegates, ICU's regular expressions, freopen, write barriers. (one argument: a folder) */
#import "FoundationMini.h"

@class NSURLRequest, NSURLResponse, NSRunLoop;
typedef unsigned short UChar;
extern BOOL class_addMethod(Class c, SEL s, void *imp, const char *types);
extern const char *sel_getName(SEL s);
extern void *objc_assign_ivar(void *value, void *dest, long offset), *objc_assign_global(void *value, void **dest);
extern int uregex_find(void *, int, int *), uregex_start(void *, int, int *), uregex_end(void *, int, int *), uregex_groupCount(void *, int *);
extern void *uregex_open(const UChar *, int, unsigned, void *, int *);
extern int uregex_findNext(void *, int *), uregex_replaceAll(void *, const UChar *, int, UChar *, int, int *), u_strlen(const UChar *);
extern void uregex_setText(void *, const UChar *, int, int *), uregex_close(void *);
extern const char *u_errorName(int);
extern void *freopen(const char *, const char *, void *);
extern void *__stderrp;
extern int fputs(const char *, void *), fflush(void *);

@interface NSURLRequest : NSObject
+ (instancetype)requestWithURL:(NSURL *)u;
@end
@interface NSURLConnection : NSObject
- (instancetype)initWithRequest:(NSURLRequest *)r delegate:(id)d;
@end
@interface NSURLDownload : NSObject
- (instancetype)initWithRequest:(NSURLRequest *)r delegate:(id)d;
- (void)setDestination:(NSString *)p allowOverwrite:(BOOL)o;
@end
@interface NSError : NSObject
@property (readonly) NSInteger code;
@end
@interface NSObject (Old)
- (BOOL)respondsToSelector:(SEL)s;
@end
@interface NSURL (Old)
+ (NSURL *)fileURLWithPath:(NSString *)p;
@end
@interface NSData (Old)
- (NSUInteger)length;
@end
@interface NSString (Old)
- (NSString *)stringByAppendingPathComponent:(NSString *)c;
+ (instancetype)stringWithCharacters:(const UChar *)c length:(NSUInteger)n;
+ (instancetype)stringWithContentsOfFile:(NSString *)p encoding:(NSUInteger)e error:(NSError **)err;
@end

@interface Settings : NSObject
@property (copy) NSString *theme;
@end
@implementation Settings
@dynamic theme;
static id get(id self, SEL s) { return [NSString stringWithFormat:@"made %s", sel_getName(s)]; }
+ (BOOL)resolveInstanceMethod:(SEL)s {
    printf("asked for %s\n", sel_getName(s));
    return sel_getName(s)[0] == 't' ? class_addMethod(self, s, (void *)get, "@@:") : NO;
}
@end

@interface Listener : NSObject @property (copy) NSString *folder; @end
@implementation Listener
- (void)connection:(id)c didReceiveResponse:(id)r { printf("response\n"); }
- (void)connection:(id)c didReceiveData:(NSData *)d { printf("data %lu\n", (unsigned long)[d length]); }
- (void)connectionDidFinishLoading:(id)c { printf("loaded\n"); }
- (void)connection:(id)c didFailWithError:(NSError *)e { printf("failed %ld\n", (long)[e code]); }
- (void)downloadDidBegin:(id)d { printf("begins\n"); }
- (void)download:(NSURLDownload *)d decideDestinationWithSuggestedFilename:(NSString *)n {
    printf("named %s\n", [n UTF8String]);
    [d setDestination:[self.folder stringByAppendingPathComponent:@"copy.txt"] allowOverwrite:YES];
}
- (void)downloadDidFinish:(id)d {
    printf("downloaded %s", [[NSString stringWithContentsOfFile:[self.folder stringByAppendingPathComponent:@"copy.txt"] encoding:4 error:0] UTF8String]);
}
@end

struct Holder { long isa; void *thing; };
static void *global;

int main(int argc, char **argv) {
    @autoreleasepool {
        NSString *folder = [NSString stringWithUTF8String:argv[1]], *file = [folder stringByAppendingPathComponent:@"note.txt"];
        Settings *s = [Settings new];
        printf("%s\n", [s.theme UTF8String]);
        printf("%s, other %d\n", [s.theme UTF8String], [s respondsToSelector:@selector(nothing)]);

        freopen([file UTF8String], "w", __stderrp);
        fputs("into the file\n", __stderrp);
        fflush(__stderrp);
        Listener *l = [Listener new];
        l.folder = folder;
        id one = [[NSURLConnection alloc] initWithRequest:[NSURLRequest requestWithURL:[NSURL fileURLWithPath:file]] delegate:l];
        id none = [[NSURLConnection alloc] initWithRequest:[NSURLRequest requestWithURL:[NSURL fileURLWithPath:@"/no/such"]] delegate:l];
        id two = [[NSURLDownload alloc] initWithRequest:[NSURLRequest requestWithURL:[NSURL fileURLWithPath:file]] delegate:l];
        (void)one, (void)none, (void)two;

        int status = 0, bad = 0;
        const UChar text[] = u"k1=v1; k2=v2", form[] = u"$2:$1";
        UChar out[40] = {0};
        void *r = uregex_open(u"(\\w+)=(\\w+)", -1, 0, 0, &status);
        uregex_setText(r, text, -1, &status);
        printf("groups %d:", uregex_groupCount(r, &status));
        for (int f = uregex_find(r, 0, &status); f; f = uregex_findNext(r, &status))
            printf(" %d-%d", uregex_start(r, 2, &status), uregex_end(r, 2, &status));
        int n = uregex_replaceAll(r, form, -1, out, 40, &status);
        printf(", %d %s", n, [[NSString stringWithCharacters:out length:u_strlen(out)] UTF8String]);
        uregex_close(r);
        printf(", bad %d %s\n", uregex_open(u"(", 1, 0, 0, &bad) == 0, u_errorName(bad));

        struct Holder h = {0, 0};
        void *it = (__bridge void *)s;
        objc_assign_ivar(it, &h, 8);
        objc_assign_global(it, &global);
        printf("stored %d %d\n", h.thing == it, global == it);
    }
    return 0;
}

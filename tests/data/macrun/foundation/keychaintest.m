/* The keychain: items added, found, changed, deleted; the older functions; what a second run finds. (argv[1]: write or read) */
#import "FoundationMini.h"
typedef __SIZE_TYPE__ size_t;
typedef int OSStatus;
extern int printf(const char *, ...);
extern size_t strlen(const char *);
extern int strcmp(const char *, const char *);
extern NSString *const kSecClass, *const kSecClassGenericPassword, *const kSecClassInternetPassword, *const kSecAttrService, *const kSecAttrAccount,
    *const kSecAttrServer, *const kSecAttrPort, *const kSecAttrLabel, *const kSecValueData, *const kSecReturnData, *const kSecReturnAttributes,
    *const kSecReturnPersistentRef, *const kSecValuePersistentRef, *const kSecMatchLimit, *const kSecMatchLimitAll, *const kSecAttrCreationDate;
extern OSStatus SecItemAdd(id, id *), SecItemCopyMatching(id, id *), SecItemUpdate(id, id), SecItemDelete(id);
extern OSStatus SecKeychainAddGenericPassword(void *, unsigned, const char *, unsigned, const char *, unsigned, const void *, void **);
extern OSStatus SecKeychainFindGenericPassword(void *, unsigned, const char *, unsigned, const char *, unsigned *, void **, void **);
extern OSStatus SecKeychainItemModifyContent(void *, void *, unsigned, const void *), SecKeychainItemDelete(void *), SecKeychainItemFreeContent(void *, void *);
extern id SecCopyErrorMessageString(OSStatus, void *);
@interface NSObject (Keychain)
- (id)dataUsingEncoding:(NSUInteger)e;
- (id)initWithData:(id)d encoding:(NSUInteger)e;
- (BOOL)isKindOfClass:(Class)c;
- (id)objectForKey:(id)k;
@end

static id data(NSString *s) { return [(id)s dataUsingEncoding:4]; }
static const char *text(id d) { return d ? [[(id)[NSString alloc] initWithData:d encoding:4] UTF8String] : "(none)"; }
static const char *secret(NSString *account) {
    id found = nil;
    OSStatus s = SecItemCopyMatching(@{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"tests", (id)kSecAttrAccount: account,
                                       (id)kSecReturnData: @YES}, &found);
    return s ? "(none)" : text(found);
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "read")) {
        printf("again: %s %s\n", secret(@"ada"), secret(@"bob"));
        return 0;
    }
    id item = @{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"tests", (id)kSecAttrAccount: @"ada", (id)kSecValueData: data(@"first")};
    printf("add %d again %d\n", SecItemAdd(item, 0), SecItemAdd(item, 0));
    printf("found %s other %s\n", secret(@"ada"), secret(@"eve"));
    id ref = nil;
    OSStatus s = SecItemAdd(@{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"tests", (id)kSecAttrAccount: @"bob",
                              (id)kSecValueData: data(@"b\u00f6b"), (id)kSecReturnPersistentRef: @YES}, &ref);
    id same = nil;
    OSStatus t = SecItemCopyMatching(@{(id)kSecValuePersistentRef: ref, (id)kSecReturnData: @YES}, &same);
    printf("reference %d %d %s\n", s, t, text(same));
    id all = nil;
    s = SecItemCopyMatching(@{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"tests", (id)kSecReturnAttributes: @YES,
                              (id)kSecReturnData: @YES, (id)kSecMatchLimit: (id)kSecMatchLimitAll}, &all);
    printf("all %d %d\n", s, (int)[all count]);
    for (id one in all)
        printf("  %s %s label %s dated %d class %s\n", [[one objectForKey:kSecAttrAccount] UTF8String], text([one objectForKey:kSecValueData]),
               [[one objectForKey:kSecAttrLabel] UTF8String], [one objectForKey:kSecAttrCreationDate] != nil, [[one objectForKey:kSecClass] UTF8String]);
    id query = @{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"tests", (id)kSecAttrAccount: @"ada"};
    printf("update %d %s; taken name %d\n", SecItemUpdate(query, @{(id)kSecValueData: data(@"second")}), secret(@"ada"),
           SecItemUpdate(query, @{(id)kSecAttrAccount: @"bob"}));
    id web = @{(id)kSecClass: (id)kSecClassInternetPassword, (id)kSecAttrServer: @"example.com", (id)kSecAttrPort: @443, (id)kSecAttrAccount: @"ada",
               (id)kSecValueData: data(@"web")};
    printf("internet %d delete %d %d\n", SecItemAdd(web, 0), SecItemDelete(@{(id)kSecClass: (id)kSecClassInternetPassword, (id)kSecAttrPort: @443}),
           SecItemDelete(@{(id)kSecClass: (id)kSecClassInternetPassword}));
    void *old = 0, *bytes = 0;
    unsigned n = 0;
    printf("older add %d", SecKeychainAddGenericPassword(0, 5, "older", 3, "eve", 3, "abc", 0));
    printf(" find %d", SecKeychainFindGenericPassword(0, 5, "older", 3, "eve", &n, &bytes, &old));
    printf(" %.*s", (int)n, (char *)bytes);
    SecKeychainItemFreeContent(0, bytes);
    printf(" change %d", SecKeychainItemModifyContent(old, 0, 4, "abcd"));
    SecKeychainFindGenericPassword(0, 5, "older", 3, "eve", &n, &bytes, 0);
    printf(" %.*s delete %d", (int)n, (char *)bytes, SecKeychainItemDelete(old));
    printf(" find %d\n", SecKeychainFindGenericPassword(0, 5, "older", 3, "eve", &n, &bytes, &old));
    printf("%s\n", [SecCopyErrorMessageString(-25300, 0) UTF8String]);
    return 0;
}

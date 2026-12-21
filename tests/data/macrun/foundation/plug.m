// A plug-in bundle systemtest loads.
#import "FoundationMini.h"
@interface NSObject (More)
- (Class)class;
@end
extern NSString *NSStringFromClass(Class);
@interface PlugMain : NSObject @end
@implementation PlugMain
- (NSString *)hello { return [NSString stringWithFormat:@"hello from %@", NSStringFromClass([self class])]; }
@end

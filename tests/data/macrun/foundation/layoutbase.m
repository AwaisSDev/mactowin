#define GROWN
#include "layoutbase.h"
@implementation Base
- (instancetype)init { if ((self = [super init])) { a = 1; b = 2; c = 3; d = 4; } return self; }
- (int)sum { return a + b + c + d; }
@end

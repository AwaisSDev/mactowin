#include "FoundationMini.h"
// The class as its author ships it now: four numbers. (layouttest.m was compiled when it had one.)
@interface Base : NSObject { @public int a; 
#ifdef GROWN
    int b, c, d;
#endif
}
@end

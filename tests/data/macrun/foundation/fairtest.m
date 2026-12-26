// The main queue is never empty here: each block queues the next one. Timers and other threads get their turns all the same.
#include "FoundationMini.h"
#include <stdio.h>
#include <stdlib.h>
typedef struct dispatch_queue_s *dispatch_queue_t;
extern struct dispatch_queue_s _dispatch_main_q;
extern dispatch_queue_t dispatch_get_global_queue(long, unsigned long);
extern void dispatch_async(dispatch_queue_t, void (^)(void));
extern void CFRunLoopRun(void);
@interface NSTimer : NSObject
+ (instancetype)scheduledTimerWithTimeInterval:(double)t repeats:(BOOL)r block:(void (^)(NSTimer *))b;
@end

static volatile int worked, ticks;
static int turns;

static void again(void) {
    turns++;
    if (worked && ticks >= 3) {
        printf("the thread worked, the timer ticked, %s\n", turns > 100 ? "hundreds of blocks" : "few blocks");
        exit(0);
    }
    if (turns > 2000000) exit(1);
    dispatch_async(&_dispatch_main_q, ^{ again(); });
}

int main(void) {
    [NSTimer scheduledTimerWithTimeInterval:0.02 repeats:YES block:^(NSTimer *t) { ticks++; }];
    dispatch_async(dispatch_get_global_queue(0, 0), ^{
        volatile unsigned sum = 0;
        for (int i = 0; i < 3000000; i++) sum += i;
        worked = 1;
    });
    again();
    CFRunLoopRun();
    return 2;
}

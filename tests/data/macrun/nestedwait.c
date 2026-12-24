/* Threads that wait inside callbacks (here dispatch_apply's), while another thread inside a callback waits
   for them. Each step a thread makes must happen once: a thread that is resumed from an old state repeats some. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern void dispatch_apply_f(unsigned long, void *, void *, void (*)(void *, unsigned long));
extern int usleep(unsigned), pthread_create(void **, void *, void *(*)(void *), void *), pthread_join(void *, void **);

static volatile int steps, stop, bad;

static void slow(void *n, unsigned long i) {
    usleep(1500);
    ((int *)n)[i] = (int)i + 1;
}

static void *work(void *unused) {
    int mine = 0;                                          /* on the stack: goes back with an old state */
    for (int round = 0; round < 40; round++) {
        int n[3] = {0, 0, 0};
        dispatch_apply_f(3, 0, n, slow);
        mine++;
        if (++steps != mine || n[0] != 1 || n[2] != 3) bad++;
        for (volatile int i = 0; i < 2000; i++) ;
    }
    stop = 1;
    return 0;
}

static void *sleeper(void *unused) {
    while (!stop) usleep(100);                             /* wakes, and waits again, while the others wait */
    return 0;
}

static void waits(void *unused, unsigned long i) {
    while (!stop) usleep(200);
}

int main(void) {
    void *t[2];
    pthread_create(&t[0], 0, sleeper, 0);
    pthread_create(&t[1], 0, work, 0);
    dispatch_apply_f(1, 0, 0, waits);
    pthread_join(t[1], 0);
    pthread_join(t[0], 0);
    printf("steps %d wrong %d\n", steps, bad);
    return 0;
}

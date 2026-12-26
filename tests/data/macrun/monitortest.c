/* What a system monitor asks: how busy the processors are, how full the memory is, since when the computer runs. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned int u32;
typedef unsigned long long u64;
extern u32 mach_host_self(void), mach_task_self_;
extern int host_info(u32, int, void *, u32 *), host_statistics(u32, int, void *, u32 *), host_statistics64(u32, int, void *, u32 *);
extern int host_processor_info(u32, int, u32 *, u32 **, u32 *), vm_deallocate(u32, unsigned long, unsigned long);
extern int sysctl(int *, u32, void *, unsigned long *, void *, unsigned long), sysctlbyname(const char *, void *, unsigned long *, void *, unsigned long);
extern int getloadavg(double *, int), usleep(u32);
extern long time(long *);
extern unsigned long vm_page_size;

static u64 sum(const u32 *v, int n) { u64 s = 0; while (n--) s += *v++; return s; }

int main(void) {
    u32 host = mach_host_self(), load[4], later[4], n = 4, cpus = 0, count = 0, *info = 0;
    printf("load %d %u\n", host_statistics(host, 3, load, &n), n);
    printf("each %d", host_processor_info(host, 2, &cpus, &info, &count));
    int ncpu = 0;
    unsigned long size = sizeof ncpu;
    sysctlbyname("hw.ncpu", &ncpu, &size, 0, 0);
    printf(" all there %d, %d each\n", (int)cpus == ncpu, count / cpus);
    printf("they ran %d, given back %d\n", sum(info, count) > 0, vm_deallocate(mach_task_self_, (unsigned long)info, count * 4));
    usleep(300000);
    host_statistics(host, 3, later, &n);
    printf("time goes on %d\n", sum(later, 4) > sum(load, 4));

    struct { int max, avail; u32 memory; int type, subtype, threads, physical, physical_max, logical, logical_max; u64 max_mem; } basic;
    u64 memsize = 0;
    size = sizeof memsize;
    sysctlbyname("hw.memsize", &memsize, &size, 0, 0);
    n = 12;
    int r = host_info(host, 1, &basic, &n);
    printf("basic %d %u cpus %d memory %d\n", r, n, basic.max == ncpu, basic.max_mem == memsize && memsize > 1 << 28);

    struct { u32 free, active, inactive, wired; u64 a[9]; u32 purgeable, speculative; u64 b[4]; u32 compressor, throttled, external, internal; u64 c; } vm;
    n = sizeof vm / 4;
    r = host_statistics64(host, 4, &vm, &n);
    u64 all = ((u64)vm.free + vm.active + vm.inactive + vm.wired) * vm_page_size;
    printf("vm %d %u fits %d free %d\n", r, n, all > memsize / 2 && all <= memsize + memsize / 50, vm.free > 0);
    n = 2;
    memset(&vm, 0, sizeof vm);
    r = host_statistics64(host, 4, &vm, &n);
    printf("small room %d %u %d\n", r, n, vm.inactive == 0 && vm.wired == 0);

    int boottime[2] = {1, 21};
    struct { long sec; int usec; } boot;
    size = sizeof boot;
    r = sysctl(boottime, 2, &boot, &size, 0, 0);
    printf("boot %d %lu %d\n", r, size, boot.sec > 1500000000 && boot.sec <= time(0));
    struct { u64 total, avail, used; u32 page; int encrypted; } swap;
    size = sizeof swap;
    r = sysctlbyname("vm.swapusage", &swap, &size, 0, 0);
    printf("swap %d %lu %d\n", r, size, swap.total == swap.avail + swap.used);
    double avg[3] = {-1, -1, -1};
    printf("average %d %d\n", getloadavg(avg, 3), avg[0] >= 0 && avg[2] >= 0);
    printf("unknown %d\n", host_info(host, 77, &basic, &n));
    return 0;
}

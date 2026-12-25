/* mactowin's Swift SDK: <mach/clock_types.h> and <mach/mach_time.h> (what the dispatch headers and the packages need). */
#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define NSEC_PER_SEC 1000000000ull
struct mach_timebase_info { uint32_t numer; uint32_t denom; };
typedef struct mach_timebase_info mach_timebase_info_data_t;
int mach_timebase_info(struct mach_timebase_info *_Nonnull info);
uint64_t mach_absolute_time(void);
#ifdef __cplusplus
}
#endif

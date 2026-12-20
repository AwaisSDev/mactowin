/* mactowin Swift SDK stand-in */
#pragma once
#include <stdint.h>
typedef int kern_return_t;
typedef struct mach_timebase_info { uint32_t numer; uint32_t denom; } *mach_timebase_info_t;
typedef struct mach_timebase_info mach_timebase_info_data_t;
kern_return_t mach_timebase_info(mach_timebase_info_t info);
uint64_t mach_absolute_time(void);

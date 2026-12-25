#pragma once
#include_next <sys/mman.h>
#undef MAP_ANON
#undef MAP_ANONYMOUS
#undef MAP_PRIVATE
#undef MAP_FIXED
#define MAP_PRIVATE 0x0002
#define MAP_FIXED 0x0010
#define MAP_ANON 0x1000
#define MAP_ANONYMOUS MAP_ANON
#undef MADV_FREE
#define MADV_FREE 5
#define MADV_FREE_REUSABLE 7
#define MADV_FREE_REUSE 8

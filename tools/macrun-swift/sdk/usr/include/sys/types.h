/* mactowin's Swift SDK: the types of <sys/types.h> (Darwin arm64). */
#pragma once
#include <stddef.h>
#include <stdint.h>
typedef unsigned short mode_t;
typedef long long off_t;
typedef int pid_t;
typedef unsigned int uid_t;
typedef unsigned int gid_t;
typedef long ssize_t;
typedef int32_t dev_t;
typedef uint64_t ino_t;
typedef int kern_return_t;
typedef unsigned int mach_port_t;
typedef unsigned char u_char;
typedef unsigned short u_short;
typedef unsigned int u_int;
typedef unsigned long u_long;
struct timespec { long tv_sec; long tv_nsec; };

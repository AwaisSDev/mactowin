/* The virtual memory calls of Mach the packages use. */
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>
typedef uintptr_t vm_address_t;
typedef uintptr_t vm_size_t;
typedef uintptr_t vm_offset_t;
typedef uint64_t mach_vm_address_t;
typedef uint64_t mach_vm_size_t;
typedef int vm_prot_t;
typedef unsigned int vm_inherit_t;
typedef unsigned int vm_map_t;

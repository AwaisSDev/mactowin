#pragma once
#include <mach/mach.h>
typedef uint64_t mach_vm_address_t;
typedef uint64_t mach_vm_size_t;
typedef unsigned int mach_msg_type_number_t;
typedef int *vm_region_info_t;
typedef struct {
    vm_prot_t protection, max_protection;
    vm_inherit_t inheritance;
    int shared, reserved;
    uint64_t offset __attribute__((packed, aligned(4)));
    int behavior;
    unsigned short user_wired_count;
} vm_region_basic_info_data_64_t;
#define VM_REGION_BASIC_INFO_64 9
#define VM_REGION_BASIC_INFO_COUNT_64 ((mach_msg_type_number_t)(sizeof(vm_region_basic_info_data_64_t) / sizeof(int)))
#define MACH_PORT_NULL 0
#ifdef __cplusplus
extern "C" {
#endif
kern_return_t mach_vm_region(vm_map_t, mach_vm_address_t *, mach_vm_size_t *, int, vm_region_info_t, mach_msg_type_number_t *, mach_port_t *);
kern_return_t mach_port_deallocate(mach_port_t, mach_port_t);
kern_return_t mach_vm_allocate(vm_map_t, mach_vm_address_t *, mach_vm_size_t, int);
kern_return_t mach_vm_deallocate(vm_map_t, mach_vm_address_t, mach_vm_size_t);
kern_return_t mach_vm_read_overwrite(vm_map_t, mach_vm_address_t, mach_vm_size_t, mach_vm_address_t, mach_vm_size_t *);
#ifdef __cplusplus
}
#endif

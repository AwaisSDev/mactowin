#pragma once
#include <mach/vm_types.h>
#include <mach/mach_time.h>
typedef int kern_return_t;
typedef unsigned int mach_port_t;
#define KERN_SUCCESS 0
#define VM_PROT_NONE 0
#define VM_PROT_READ 1
#define VM_PROT_WRITE 2
#define VM_FLAGS_FIXED 0
#define VM_FLAGS_ANYWHERE 1
#define VM_FLAGS_OVERWRITE 0x4000
#define VM_INHERIT_NONE 2
#define VM_INHERIT_COPY 1
#define VM_INHERIT_SHARE 0
#ifdef __cplusplus
extern "C" {
#endif
mach_port_t mach_task_self(void);
kern_return_t vm_remap(vm_map_t, vm_address_t *, vm_size_t, vm_address_t, int, vm_map_t, vm_address_t, int, vm_prot_t *, vm_prot_t *, vm_inherit_t);
kern_return_t vm_allocate(vm_map_t, vm_address_t *, vm_size_t, int);
kern_return_t vm_deallocate(vm_map_t, vm_address_t, vm_size_t);
#ifdef __cplusplus
}
#endif

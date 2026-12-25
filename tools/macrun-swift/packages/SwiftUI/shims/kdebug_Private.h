/* Kernel tracing, as far as OpenSwiftUI uses it: mactowin's own declarations (MIT). */
#pragma once
#include "OpenSwiftUIBase.h"
#include <stdint.h>
#include <stdbool.h>
#define KDBG_CLASS_MASK 0xff000000u
#define KDBG_CLASS_OFFSET 24
#define KDBG_CLASS_MAX 0xff
#define KDBG_SUBCLASS_MASK 0x00ff0000
#define KDBG_SUBCLASS_OFFSET 16
#define KDBG_SUBCLASS_MAX 0xff
#define KDBG_CSC_MASK 0xffff0000u
#define KDBG_CODE_MASK 0x0000fffc
#define KDBG_CODE_OFFSET 2
#define KDBG_CODE_MAX 0x3fff
#define KDBG_FUNC_MASK 3
#define DBG_MISC 20
#define DBG_MISC_INSTRUMENTS 0x15
bool kdebug_is_enabled(uint32_t event);
int kdebug_trace(uint32_t event, uint64_t a, uint64_t b, uint64_t c, uint64_t d);
uint64_t kdebug_trace_string(uint32_t event, uint64_t known, const char *text);

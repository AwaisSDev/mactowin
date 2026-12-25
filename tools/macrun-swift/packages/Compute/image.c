/* image.c: which library code or data lies in, for Compute; in place of its own file, which reads the libraries' headers. (maclayer) */
#include <dlfcn.h>
#include <string.h>
#include <platform/image.h>

void platform_image_infos_for_addresses(uint32_t count, const void *addresses[], platform_image_info_t infos[]) {
    for (uint32_t i = 0; i < count; i++) {
        Dl_info found;
        memset(&infos[i], 0, sizeof(infos[i]));
        if (dladdr(addresses[i], &found) && found.dli_fname) {
            /* (the end of the library's path tells libraries apart as well as its identifier) */
            size_t length = strlen(found.dli_fname), room = sizeof(infos[i].identifier);
            memcpy(infos[i].identifier, found.dli_fname + (length > room ? length - room : 0), length > room ? room : length);
            infos[i].offset = (uint64_t)((const char *)addresses[i] - (const char *)found.dli_fbase);
        }
    }
}

/* mactowin's Swift SDK: <unistd.h> (what the dispatch headers need) */
#pragma once
#include <sys/types.h>
int close(int); long read(int, void *, size_t); long write(int, const void *, size_t);

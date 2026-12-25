# The allocator, thread values and locks, compiled

Programs call `malloc`, `free`, `pthread_getspecific`, `os_unfair_lock_lock` and `dispatch_once` more often than everything else together.
`memory.c` answers them inside the emulated processor. What is unusual (large blocks, a full heap, a lock somebody else has) goes to the
Python layer (`mactowin/macrun/libsystem.py`, `threads.py`), which reads and writes the same memory, described at the top of each part of
`memory.c`.

    python3 tools/macrun-memory/build.py        # needs clang and ld64.lld; writes mactowin/macrun/memory.dylib for both processors

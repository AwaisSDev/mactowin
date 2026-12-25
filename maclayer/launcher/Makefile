# Builds the prebuilt launchers shipped with maclayer (needs mingw-w64).
#   make            -> launcher-gui.exe (no console) and launcher-cli.exe (console)
CC64 ?= x86_64-w64-mingw32-gcc
WINDRES64 ?= x86_64-w64-mingw32-windres
CFLAGS = -Os -s -municode -Wall -fno-asynchronous-unwind-tables -DNDEBUG
LIBS = -lshell32 -luser32 -lkernel32

all: launcher-gui.exe launcher-cli.exe

launcher.res.o: launcher.rc launcher.manifest
	$(WINDRES64) launcher.rc -O coff -o $@

launcher-gui.exe: launcher.c launcher.res.o
	$(CC64) $(CFLAGS) -mwindows -o $@ launcher.c launcher.res.o $(LIBS)

launcher-cli.exe: launcher.c launcher.res.o
	$(CC64) $(CFLAGS) -mconsole -o $@ launcher.c launcher.res.o $(LIBS)

clean:
	rm -f *.o launcher-gui.exe launcher-cli.exe

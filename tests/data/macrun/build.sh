#!/bin/sh
# Rebuild the macOS test programs used by tests/test_macrun.py.
# Needs clang and ld64.lld (LLVM 15+); no Mac or Apple SDK required.
set -e
cd "$(dirname "$0")"
CC=${CC:-$PWD/universal/cc}                     # (for both processors; CC=clang-18 LD=ld64.lld-18: Apple's only)
LD=${LD:-$PWD/universal/ld}
RES=$($CC -print-resource-dir)
build() {
    src=$1; out=$2; shift 2
    $CC -target arm64-apple-macos13 -O2 -nostdinc -isystem sdk -isystem "$RES/include" -c "$src" -o "$out.o"
    $LD -arch arm64 -platform_version macos 13.0 13.0 -undefined dynamic_lookup "$@" -o "$out" "$out.o" libSystem.tbd
    rm -f "$out.o"
}
build hello.c hello
build suite.c suite
build suite.c suite_chained -fixup_chains
build threadtest.c threadtest
build libctest.c libctest
LIBS=../../../maclayer/macrun            # (what tools/macrun-syslibs builds)
build monitortest.c monitortest
build libstest.c libstest $LIBS/libsqlite3.dylib $LIBS/libz.1.dylib $LIBS/libbz2.1.0.dylib
build spawntest.c spawntest
build ptytest.c ptytest
build manythreads.c manythreads
build turntest.c turntest
build porttest.c porttest
build shelltest.c shelltest
build intelnames.c intelnames
# C++: libc++ headers from tools/macrun-libcxx (run its build.py first)
CXXB=../../../tools/macrun-libcxx/build
if [ -d "$CXXB/sysroot" ]; then
    ${CXX:-$PWD/universal/c++} -target arm64-apple-macos13 -O1 -std=c++20 -U__APPLE__ -nostdinc -nostdinc++ \
        -isystem "$CXXB/config" -isystem "$CXXB/llvm-toolchain-18_18.1.8/libcxx/include" -isystem "$CXXB/sysroot/include" \
        -isystem "$RES/include" -D_GNU_SOURCE -c cxxtest.cpp -o cxxtest.o
    $LD -arch arm64 -platform_version macos 13.0 13.0 -undefined dynamic_lookup -o cxxtest cxxtest.o libSystem.tbd libc++.tbd
    rm -f cxxtest.o
fi
build kqtest.c kqtest
build dispatchtest.c dispatchtest
# Objective-C Foundation programs
objc() {
    src=$1; out=$2; shift 2
    $CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -nostdinc -isystem sdk \
        -isystem "$RES/include" -c "$src" -o "$out.o"
    $LD -arch arm64 -platform_version macos 13.0 13.0 -undefined dynamic_lookup -o "$out" "$out.o" \
        appkit/Foundation.tbd appkit/libobjc.tbd libSystem.tbd "$@"
    rm -f "$out.o"
}
objc foundation/foundationtest.m foundation/foundationtest
objc foundation/citest.m foundation/citest
objc foundation/sharedtest.m foundation/sharedtest
objc foundation/oddstest.m foundation/oddstest
objc foundation/keychaintest.m foundation/keychaintest
objc foundation/coredatatest.m foundation/coredatatest
objc foundation/fairtest.m foundation/fairtest
objc foundation/loopstest.m foundation/loopstest foundation/libswiftCore.tbd
$CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -nostdinc -isystem sdk -isystem "$RES/include" \
    -c foundation/layoutbase.m -o foundation/layoutbase.o
objc foundation/layouttest.m foundation/layouttest foundation/layoutbase.o
rm -f foundation/layoutbase.o
objc foundation/sourcetest.m foundation/sourcetest
objc foundation/objcxxtest.mm foundation/objcxxtest
objc foundation/exceptiontest.mm foundation/exceptiontest libc++.tbd
objc foundation/operationtest.m foundation/operationtest
objc foundation/objecttest.m foundation/objecttest
objc foundation/attributedtest.m foundation/attributedtest
build cftest.c cftest
build filetest.c filetest
build modetest.c modetest
build servicestest.c servicestest
build unixtest.c unixtest
build forktest.c forktest
build signaltest.c signaltest
build nestedwait.c nestedwait
objc foundation/oldtest.m foundation/oldtest
objc foundation/jstest.m foundation/jstest
objc foundation/layertest.m foundation/layertest

/* CoreVideo (maclayer's Swift SDK): the times and buffers other headers mention. */
#pragma once
#include <CoreGraphics/CoreGraphics.h>
typedef struct CF_BRIDGED_TYPE(id) __CVBuffer *CVBufferRef;
typedef CVBufferRef CVImageBufferRef;
typedef CVImageBufferRef CVPixelBufferRef;
typedef struct CF_BRIDGED_TYPE(id) __CVDisplayLink *CVDisplayLinkRef;
typedef struct { short subframes; short subframeDivisor; uint32_t counter; uint32_t type; uint32_t flags; short hours, minutes, seconds, frames; } CVSMPTETime;
typedef struct {
    uint32_t version; int32_t videoTimeScale; int64_t videoTime; uint64_t hostTime; double rateScalar; int64_t videoRefreshPeriod;
    CVSMPTETime smpteTime; uint64_t flags; uint64_t reserved;
} CVTimeStamp;
typedef int32_t CVReturn;
typedef uint64_t CVOptionFlags;
enum { kCVReturnSuccess = 0, kCVReturnError = -6660, kCVReturnInvalidArgument = -6661 };
enum { kCVTimeIsIndefinite = 1 << 0 };
typedef struct { int64_t timeValue; int32_t timeScale; int32_t flags; } CVTime;
typedef CVReturn (*CVDisplayLinkOutputCallback)(CVDisplayLinkRef _Nonnull link, const CVTimeStamp *_Nonnull now, const CVTimeStamp *_Nonnull output,
                                                CVOptionFlags in, CVOptionFlags *_Nonnull out, void *_Nullable context);
typedef CVReturn (^CVDisplayLinkOutputHandler)(CVDisplayLinkRef _Nonnull link, const CVTimeStamp *_Nonnull now, const CVTimeStamp *_Nonnull output,
                                               CVOptionFlags in, CVOptionFlags *_Nonnull out);
CF_EXPORT CVReturn CVDisplayLinkCreateWithCGDisplay(CGDirectDisplayID display, CVDisplayLinkRef _Nullable *_Nonnull link);
CF_EXPORT CVReturn CVDisplayLinkCreateWithActiveCGDisplays(CVDisplayLinkRef _Nullable *_Nonnull link);
CF_EXPORT CVReturn CVDisplayLinkSetCurrentCGDisplay(CVDisplayLinkRef _Nonnull link, CGDirectDisplayID display);
CF_EXPORT CGDirectDisplayID CVDisplayLinkGetCurrentCGDisplay(CVDisplayLinkRef _Nonnull link);
CF_EXPORT CVReturn CVDisplayLinkSetOutputCallback(CVDisplayLinkRef _Nonnull link, CVDisplayLinkOutputCallback _Nullable callback, void *_Nullable context);
CF_EXPORT CVReturn CVDisplayLinkSetOutputHandler(CVDisplayLinkRef _Nonnull link, CVDisplayLinkOutputHandler _Nonnull handler);
CF_EXPORT CVReturn CVDisplayLinkStart(CVDisplayLinkRef _Nonnull link);
CF_EXPORT CVReturn CVDisplayLinkStop(CVDisplayLinkRef _Nonnull link);
CF_EXPORT Boolean CVDisplayLinkIsRunning(CVDisplayLinkRef _Nonnull link);
CF_EXPORT CVTime CVDisplayLinkGetNominalOutputVideoRefreshPeriod(CVDisplayLinkRef _Nonnull link);
CF_EXPORT double CVDisplayLinkGetActualOutputVideoRefreshPeriod(CVDisplayLinkRef _Nonnull link);
CF_EXPORT CVReturn CVDisplayLinkGetCurrentTime(CVDisplayLinkRef _Nonnull link, CVTimeStamp *_Nonnull now);
CF_EXPORT CVDisplayLinkRef _Nullable CVDisplayLinkRetain(CVDisplayLinkRef _Nullable link);
CF_EXPORT void CVDisplayLinkRelease(CVDisplayLinkRef _Nullable link);
CF_EXPORT uint64_t CVGetCurrentHostTime(void);
CF_EXPORT double CVGetHostClockFrequency(void);

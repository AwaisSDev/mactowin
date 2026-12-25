/* The part of Apple's CoreMedia headers mactowin's overlay needs (mactowin's Swift SDK): times. */
#pragma once
#include <stdint.h>
typedef int64_t CMTimeValue;
typedef int32_t CMTimeScale;
typedef int64_t CMTimeEpoch;
typedef enum __attribute__((flag_enum, enum_extensibility(open))) : uint32_t {
    kCMTimeFlags_Valid = 1, kCMTimeFlags_HasBeenRounded = 2, kCMTimeFlags_PositiveInfinity = 4, kCMTimeFlags_NegativeInfinity = 8,
    kCMTimeFlags_Indefinite = 16, kCMTimeFlags_ImpliedValueFlagsMask = 28
} CMTimeFlags;
typedef struct { CMTimeValue value; CMTimeScale timescale; CMTimeFlags flags; CMTimeEpoch epoch; } CMTime;
typedef struct { CMTime start, duration; } CMTimeRange;

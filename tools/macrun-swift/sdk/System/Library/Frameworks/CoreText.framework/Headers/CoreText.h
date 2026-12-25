/* The part of Apple's CoreText headers that maclayer implements (maclayer's Swift SDK). */
#pragma once
#include <CoreGraphics/CoreGraphics.h>
#include <Foundation/Foundation.h>

CF_ASSUME_NONNULL_BEGIN
enum { kCTFontClassMaskShift = 28 };
typedef const struct CF_BRIDGED_TYPE(NSFont) __CTFont *CTFontRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTLine *CTLineRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTFramesetter *CTFramesetterRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTFrame *CTFrameRef;

CF_EXPORT CTFontRef CTFontCreateWithName(CFStringRef name, CGFloat size, const CGAffineTransform * _Nullable matrix) CF_RETURNS_RETAINED;
CF_EXPORT CGFloat CTFontGetSize(CTFontRef font);
CF_EXPORT CTLineRef CTLineCreateWithAttributedString(CFAttributedStringRef attrString) CF_RETURNS_RETAINED;
CF_EXPORT void CTLineDraw(CTLineRef line, CGContextRef context);
CF_EXPORT double CTLineGetTypographicBounds(CTLineRef line, CGFloat * _Nullable ascent, CGFloat * _Nullable descent, CGFloat * _Nullable leading);
CF_EXPORT CTFramesetterRef CTFramesetterCreateWithAttributedString(CFAttributedStringRef attrString) CF_RETURNS_RETAINED;
CF_EXPORT CTFrameRef CTFramesetterCreateFrame(CTFramesetterRef framesetter, CFRange stringRange, CGPathRef path, CFDictionaryRef _Nullable frameAttributes) CF_RETURNS_RETAINED;
CF_EXPORT void CTFrameDraw(CTFrameRef frame, CGContextRef context);
CF_EXPORT const CFStringRef kCTFontAttributeName;
CF_EXPORT const CFStringRef kCTForegroundColorAttributeName;
CF_ASSUME_NONNULL_END

#include "CoreTextGenerated.h"

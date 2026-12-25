/* The part of Apple's CoreGraphics headers that maclayer implements (maclayer's Swift SDK). Types,
 * names and ABI match Apple's; Swift names follow Apple's API notes. */
#pragma once
#include <CoreFoundation/CoreFoundation.h>

#define CG_EXTERN CF_EXPORT
#define cg_nullable __nullable
#define CG_AVAILABLE_STARTING(...)
#define CG_AVAILABLE_BUT_DEPRECATED(...)
#define CG_ASSUME_NONNULL_BEGIN CF_ASSUME_NONNULL_BEGIN
#define CG_ASSUME_NONNULL_END CF_ASSUME_NONNULL_END
#define __COREFOUNDATION_CFCGTYPES__ 1      /* (other projects have a copy of that header, for where it is missing) */
#include <float.h>

CF_ASSUME_NONNULL_BEGIN
#pragma clang arc_cf_code_audited begin          /* (what a function returns is owned as its name says) */

/* CGBase / CGGeometry */
typedef double CGFloat;
#define CGFLOAT_IS_DOUBLE 1
#define CGFLOAT_DEFINED 1
#define CGFLOAT_MIN DBL_MIN
#define CGFLOAT_MAX DBL_MAX
#define CGFLOAT_EPSILON DBL_EPSILON
struct CGPoint { CGFloat x; CGFloat y; };
typedef struct CGPoint CGPoint;
struct CGSize { CGFloat width; CGFloat height; };
typedef struct CGSize CGSize;
struct CGVector { CGFloat dx; CGFloat dy; };
typedef struct CGVector CGVector;
struct CGRect { CGPoint origin; CGSize size; };
typedef struct CGRect CGRect;
struct CGAffineTransform { CGFloat a, b, c, d; CGFloat tx, ty; };
typedef struct CGAffineTransform CGAffineTransform;

CG_EXTERN const CGPoint CGPointZero CF_SWIFT_NAME(CGPoint.zero);
CG_EXTERN const CGSize CGSizeZero CF_SWIFT_NAME(CGSize.zero);
CG_EXTERN const CGRect CGRectZero CF_SWIFT_NAME(CGRect.zero);
CG_EXTERN const CGRect CGRectNull CF_SWIFT_NAME(CGRect.null);
CG_EXTERN const CGRect CGRectInfinite CF_SWIFT_NAME(CGRect.infinite);
CG_EXTERN const CGAffineTransform CGAffineTransformIdentity CF_SWIFT_NAME(CGAffineTransform.identity);

static inline CGPoint CGPointMake(CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT { CGPoint p = {x, y}; return p; }
static inline CGSize CGSizeMake(CGFloat w, CGFloat h) CF_REFINED_FOR_SWIFT { CGSize s = {w, h}; return s; }
static inline CGRect CGRectMake(CGFloat x, CGFloat y, CGFloat w, CGFloat h) CF_REFINED_FOR_SWIFT {
    CGRect r = {{x, y}, {w, h}}; return r; }

CG_EXTERN CGFloat CGRectGetMinX(CGRect rect) CF_SWIFT_NAME(getter:CGRect.minX(self:));
CG_EXTERN CGFloat CGRectGetMidX(CGRect rect) CF_SWIFT_NAME(getter:CGRect.midX(self:));
CG_EXTERN CGFloat CGRectGetMaxX(CGRect rect) CF_SWIFT_NAME(getter:CGRect.maxX(self:));
CG_EXTERN CGFloat CGRectGetMinY(CGRect rect) CF_SWIFT_NAME(getter:CGRect.minY(self:));
CG_EXTERN CGFloat CGRectGetMidY(CGRect rect) CF_SWIFT_NAME(getter:CGRect.midY(self:));
CG_EXTERN CGFloat CGRectGetMaxY(CGRect rect) CF_SWIFT_NAME(getter:CGRect.maxY(self:));
CG_EXTERN CGFloat CGRectGetWidth(CGRect rect) CF_SWIFT_NAME(getter:CGRect.width(self:));
CG_EXTERN CGFloat CGRectGetHeight(CGRect rect) CF_SWIFT_NAME(getter:CGRect.height(self:));
CG_EXTERN bool CGRectIsEmpty(CGRect rect) CF_SWIFT_NAME(getter:CGRect.isEmpty(self:));
CG_EXTERN bool CGRectIsNull(CGRect rect) CF_SWIFT_NAME(getter:CGRect.isNull(self:));
CG_EXTERN CGRect CGRectStandardize(CGRect rect) CF_SWIFT_NAME(getter:CGRect.standardized(self:));
CG_EXTERN CGRect CGRectIntegral(CGRect rect) CF_SWIFT_NAME(getter:CGRect.integral(self:));
CG_EXTERN CGRect CGRectInset(CGRect rect, CGFloat dx, CGFloat dy) CF_SWIFT_NAME(CGRect.insetBy(self:dx:dy:));
CG_EXTERN CGRect CGRectOffset(CGRect rect, CGFloat dx, CGFloat dy) CF_SWIFT_NAME(CGRect.offsetBy(self:dx:dy:));
CG_EXTERN CGRect CGRectUnion(CGRect r1, CGRect r2) CF_SWIFT_NAME(CGRect.union(self:_:));
CG_EXTERN CGRect CGRectIntersection(CGRect r1, CGRect r2) CF_SWIFT_NAME(CGRect.intersection(self:_:));
CG_EXTERN bool CGRectIntersectsRect(CGRect r1, CGRect r2) CF_SWIFT_NAME(CGRect.intersects(self:_:));
CG_EXTERN bool CGRectContainsPoint(CGRect rect, CGPoint point) CF_SWIFT_NAME(CGRect.contains(self:_:));
CG_EXTERN bool CGRectContainsRect(CGRect rect1, CGRect rect2) CF_SWIFT_NAME(CGRect.contains(self:_:));
CG_EXTERN bool CGRectEqualToRect(CGRect r1, CGRect r2) CF_SWIFT_NAME(CGRect.equalTo(self:_:));
CG_EXTERN bool CGPointEqualToPoint(CGPoint p1, CGPoint p2) CF_SWIFT_NAME(CGPoint.equalTo(self:_:));
CG_EXTERN bool CGSizeEqualToSize(CGSize s1, CGSize s2) CF_SWIFT_NAME(CGSize.equalTo(self:_:));

CG_EXTERN CGAffineTransform CGAffineTransformMakeTranslation(CGFloat tx, CGFloat ty) CF_SWIFT_NAME(CGAffineTransform.init(translationX:y:));
CG_EXTERN CGAffineTransform CGAffineTransformMakeScale(CGFloat sx, CGFloat sy) CF_SWIFT_NAME(CGAffineTransform.init(scaleX:y:));
CG_EXTERN CGAffineTransform CGAffineTransformMakeRotation(CGFloat angle) CF_SWIFT_NAME(CGAffineTransform.init(rotationAngle:));
CG_EXTERN CGAffineTransform CGAffineTransformConcat(CGAffineTransform t1, CGAffineTransform t2) CF_SWIFT_NAME(CGAffineTransform.concatenating(self:_:));
CG_EXTERN CGAffineTransform CGAffineTransformInvert(CGAffineTransform t) CF_SWIFT_NAME(CGAffineTransform.inverted(self:));
CG_EXTERN CGPoint CGPointApplyAffineTransform(CGPoint point, CGAffineTransform t) CF_SWIFT_NAME(CGPoint.applying(self:_:));
CG_EXTERN CGRect CGRectApplyAffineTransform(CGRect rect, CGAffineTransform t) CF_SWIFT_NAME(CGRect.applying(self:_:));

/* CGColor, CGColorSpace */
typedef struct CF_BRIDGED_TYPE(id) CGColor *CGColorRef;
typedef struct CF_BRIDGED_TYPE(id) CGColorSpace *CGColorSpaceRef;
CG_EXTERN CGColorRef CGColorCreateGenericRGB(CGFloat red, CGFloat green, CGFloat blue, CGFloat alpha) CF_SWIFT_NAME(CGColor.init(red:green:blue:alpha:));
CG_EXTERN CGColorRef CGColorCreateGenericGray(CGFloat gray, CGFloat alpha) CF_SWIFT_NAME(CGColor.init(gray:alpha:));
CG_EXTERN CGColorRef CGColorCreateSRGB(CGFloat red, CGFloat green, CGFloat blue, CGFloat alpha) CF_SWIFT_NAME(CGColor.init(srgbRed:green:blue:alpha:));
CG_EXTERN CGColorRef _Nullable CGColorCreateCopyWithAlpha(CGColorRef color, CGFloat alpha) CF_SWIFT_NAME(CGColor.copy(self:alpha:));
CG_EXTERN CGFloat CGColorGetAlpha(CGColorRef color) CF_SWIFT_NAME(getter:CGColor.alpha(self:));
CG_EXTERN CGColorSpaceRef CGColorSpaceCreateDeviceRGB(void) CF_SWIFT_NAME(CGColorSpaceCreateDeviceRGB()) CF_RETURNS_RETAINED;

/* CGPath */
typedef const struct CF_BRIDGED_TYPE(id) CGPath *CGPathRef;
typedef struct CF_BRIDGED_MUTABLE_TYPE(id) CGPath *CGMutablePathRef;
CG_EXTERN CGMutablePathRef CGPathCreateMutable(void) CF_SWIFT_NAME(CGMutablePath.init());
CG_EXTERN void CGPathMoveToPoint(CGMutablePathRef _Nullable path, const CGAffineTransform * _Nullable m, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddLineToPoint(CGMutablePathRef _Nullable path, const CGAffineTransform * _Nullable m, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddRect(CGMutablePathRef _Nullable path, const CGAffineTransform * _Nullable m, CGRect rect) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddEllipseInRect(CGMutablePathRef _Nullable path, const CGAffineTransform * _Nullable m, CGRect rect) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathCloseSubpath(CGMutablePathRef _Nullable path) CF_SWIFT_NAME(CGMutablePath.closeSubpath(self:));
CG_EXTERN CGPathRef CGPathCreateWithRect(CGRect rect, const CGAffineTransform * _Nullable transform) CF_SWIFT_NAME(CGPath.init(rect:transform:));
CG_EXTERN CGPathRef CGPathCreateWithEllipseInRect(CGRect rect, const CGAffineTransform * _Nullable transform) CF_SWIFT_NAME(CGPath.init(ellipseIn:transform:));
CG_EXTERN CGRect CGPathGetBoundingBox(CGPathRef _Nullable path) CF_SWIFT_NAME(getter:CGPath.boundingBox(self:));

typedef CF_ENUM(int32_t, CGPathElementType) { kCGPathElementMoveToPoint, kCGPathElementAddLineToPoint, kCGPathElementAddQuadCurveToPoint,
  kCGPathElementAddCurveToPoint, kCGPathElementCloseSubpath };
struct CGPathElement { CGPathElementType type; CGPoint * _Nonnull points; };
typedef struct CGPathElement CGPathElement;
typedef void (*CGPathApplierFunction)(void * _Nullable info, const CGPathElement *element);
typedef void (^CGPathApplyBlock)(const CGPathElement *element);
CG_EXTERN void CGPathApply(CGPathRef _Nullable path, void * _Nullable info, CGPathApplierFunction _Nullable function) CF_SWIFT_NAME(CGPath.apply(self:info:function:));
CG_EXTERN void CGPathApplyWithBlock(CGPathRef path, CGPathApplyBlock CF_NOESCAPE block) CF_SWIFT_NAME(CGPath.applyWithBlock(self:_:));

typedef CF_ENUM(uint32_t, CGRectEdge) { CGRectMinXEdge, CGRectMinYEdge, CGRectMaxXEdge, CGRectMaxYEdge };
CG_EXTERN void CGRectDivide(CGRect rect, CGRect *slice, CGRect *remainder, CGFloat amount, CGRectEdge edge);

/* CGContext */
typedef struct CF_BRIDGED_TYPE(id) CGContext *CGContextRef;
CG_EXTERN void CGContextClipToRects(CGContextRef cg_nullable c, const CGRect *rects, size_t count);
typedef CF_ENUM(int32_t, CGPathDrawingMode) { kCGPathFill, kCGPathEOFill, kCGPathStroke, kCGPathFillStroke, kCGPathEOFillStroke };
CG_EXTERN void CGContextSaveGState(CGContextRef _Nullable c) CF_SWIFT_NAME(CGContext.saveGState(self:));
CG_EXTERN void CGContextRestoreGState(CGContextRef _Nullable c) CF_SWIFT_NAME(CGContext.restoreGState(self:));
CG_EXTERN void CGContextScaleCTM(CGContextRef _Nullable c, CGFloat sx, CGFloat sy) CF_SWIFT_NAME(CGContext.scaleBy(self:x:y:));
CG_EXTERN void CGContextTranslateCTM(CGContextRef _Nullable c, CGFloat tx, CGFloat ty) CF_SWIFT_NAME(CGContext.translateBy(self:x:y:));
CG_EXTERN void CGContextRotateCTM(CGContextRef _Nullable c, CGFloat angle) CF_SWIFT_NAME(CGContext.rotate(self:by:));
CG_EXTERN void CGContextConcatCTM(CGContextRef _Nullable c, CGAffineTransform transform) CF_SWIFT_NAME(CGContext.concatenate(self:_:));
CG_EXTERN void CGContextSetLineWidth(CGContextRef _Nullable c, CGFloat width) CF_SWIFT_NAME(CGContext.setLineWidth(self:_:));
CG_EXTERN void CGContextSetAlpha(CGContextRef _Nullable c, CGFloat alpha) CF_SWIFT_NAME(CGContext.setAlpha(self:_:));
CG_EXTERN void CGContextBeginPath(CGContextRef _Nullable c) CF_SWIFT_NAME(CGContext.beginPath(self:));
CG_EXTERN void CGContextMoveToPoint(CGContextRef _Nullable c, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextAddLineToPoint(CGContextRef _Nullable c, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextAddCurveToPoint(CGContextRef _Nullable c, CGFloat cp1x, CGFloat cp1y, CGFloat cp2x, CGFloat cp2y, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextAddArc(CGContextRef _Nullable c, CGFloat x, CGFloat y, CGFloat radius, CGFloat startAngle, CGFloat endAngle, int clockwise) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextClosePath(CGContextRef _Nullable c) CF_SWIFT_NAME(CGContext.closePath(self:));
CG_EXTERN void CGContextAddRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.addRect(self:_:));
CG_EXTERN void CGContextAddEllipseInRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.addEllipse(self:in:));
CG_EXTERN void CGContextAddPath(CGContextRef _Nullable c, CGPathRef _Nullable path) CF_SWIFT_NAME(CGContext.addPath(self:_:));
CG_EXTERN void CGContextDrawPath(CGContextRef _Nullable c, CGPathDrawingMode mode) CF_SWIFT_NAME(CGContext.drawPath(self:using:));
CG_EXTERN void CGContextFillPath(CGContextRef _Nullable c) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextStrokePath(CGContextRef _Nullable c) CF_SWIFT_NAME(CGContext.strokePath(self:));
CG_EXTERN void CGContextFillRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.fill(self:_:));
CG_EXTERN void CGContextStrokeRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.stroke(self:_:));
CG_EXTERN void CGContextFillEllipseInRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.fillEllipse(self:in:));
CG_EXTERN void CGContextStrokeEllipseInRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.strokeEllipse(self:in:));
CG_EXTERN void CGContextClearRect(CGContextRef _Nullable c, CGRect rect) CF_SWIFT_NAME(CGContext.clear(self:_:));
CG_EXTERN void CGContextSetFillColorWithColor(CGContextRef _Nullable c, CGColorRef _Nullable color) CF_SWIFT_NAME(CGContext.setFillColor(self:_:));
CG_EXTERN void CGContextSetStrokeColorWithColor(CGContextRef _Nullable c, CGColorRef _Nullable color) CF_SWIFT_NAME(CGContext.setStrokeColor(self:_:));
CG_EXTERN void CGContextSetRGBFillColor(CGContextRef _Nullable c, CGFloat red, CGFloat green, CGFloat blue, CGFloat alpha) CF_SWIFT_NAME(CGContext.setFillColor(self:red:green:blue:alpha:));
CG_EXTERN void CGContextSetRGBStrokeColor(CGContextRef _Nullable c, CGFloat red, CGFloat green, CGFloat blue, CGFloat alpha) CF_SWIFT_NAME(CGContext.setStrokeColor(self:red:green:blue:alpha:));
CG_EXTERN void CGContextSetGrayFillColor(CGContextRef _Nullable c, CGFloat gray, CGFloat alpha) CF_SWIFT_NAME(CGContext.setFillColor(self:gray:alpha:));
CG_EXTERN void CGContextSetTextPosition(CGContextRef _Nullable c, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN CGPoint CGContextGetTextPosition(CGContextRef _Nullable c) CF_REFINED_FOR_SWIFT;

/* what the overlay wraps */
typedef struct CF_BRIDGED_TYPE(id) CGImage *CGImageRef;
CG_EXTERN void CGContextClip(CGContextRef c) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextEOClip(CGContextRef c) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextEOFillPath(CGContextRef c) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextSetLineDash(CGContextRef c, CGFloat phase, const CGFloat *_Nullable lengths, size_t count) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextDrawImage(CGContextRef c, CGRect rect, CGImageRef image) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextDrawTiledImage(CGContextRef c, CGRect rect, CGImageRef image) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextAddArcToPoint(CGContextRef c, CGFloat x1, CGFloat y1, CGFloat x2, CGFloat y2, CGFloat radius) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGContextAddQuadCurveToPoint(CGContextRef c, CGFloat cpx, CGFloat cpy, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddPath(CGMutablePathRef path1, const CGAffineTransform *_Nullable m, CGPathRef _Nullable path2) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddArcToPoint(CGMutablePathRef path, const CGAffineTransform *_Nullable m, CGFloat x1, CGFloat y1, CGFloat x2, CGFloat y2, CGFloat radius) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddArc(CGMutablePathRef path, const CGAffineTransform *_Nullable m, CGFloat x, CGFloat y, CGFloat radius, CGFloat startAngle, CGFloat endAngle, bool clockwise) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddCurveToPoint(CGMutablePathRef path, const CGAffineTransform *_Nullable m, CGFloat cp1x, CGFloat cp1y, CGFloat cp2x, CGFloat cp2y, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;
CG_EXTERN void CGPathAddQuadCurveToPoint(CGMutablePathRef path, const CGAffineTransform *_Nullable m, CGFloat cpx, CGFloat cpy, CGFloat x, CGFloat y) CF_REFINED_FOR_SWIFT;

typedef CF_ENUM(uint32_t, CGImageAlphaInfo) { kCGImageAlphaNone, kCGImageAlphaPremultipliedLast, kCGImageAlphaPremultipliedFirst, kCGImageAlphaLast,
  kCGImageAlphaFirst, kCGImageAlphaNoneSkipLast, kCGImageAlphaNoneSkipFirst, kCGImageAlphaOnly };
CG_EXTERN CGContextRef _Nullable CGBitmapContextCreate(void *_Nullable data, size_t width, size_t height, size_t bitsPerComponent, size_t bytesPerRow,
  CGColorSpaceRef _Nullable space, uint32_t bitmapInfo) CF_SWIFT_NAME(CGContext.init(data:width:height:bitsPerComponent:bytesPerRow:space:bitmapInfo:)) CF_RETURNS_RETAINED;
CG_EXTERN void *_Nullable CGBitmapContextGetData(CGContextRef _Nullable context) CF_SWIFT_NAME(getter:CGContext.data(self:));

#pragma clang arc_cf_code_audited end
CF_ASSUME_NONNULL_END

#include "CoreGraphicsGenerated.h"

/* keeping and letting go of each kind (Swift does that by itself) */
CG_EXTERN CGPathRef _Nullable CGPathRetain(CGPathRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGPathRelease(CGPathRef _Nullable value);
CG_EXTERN CGColorRef _Nullable CGColorRetain(CGColorRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGColorRelease(CGColorRef _Nullable value);
CG_EXTERN CGColorSpaceRef _Nullable CGColorSpaceRetain(CGColorSpaceRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGColorSpaceRelease(CGColorSpaceRef _Nullable value);
CG_EXTERN CGImageRef _Nullable CGImageRetain(CGImageRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGImageRelease(CGImageRef _Nullable value);
CG_EXTERN CGContextRef _Nullable CGContextRetain(CGContextRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGContextRelease(CGContextRef _Nullable value);
CG_EXTERN CGGradientRef _Nullable CGGradientRetain(CGGradientRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGGradientRelease(CGGradientRef _Nullable value);
CG_EXTERN CGFontRef _Nullable CGFontRetain(CGFontRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGFontRelease(CGFontRef _Nullable value);
CG_EXTERN CGPatternRef _Nullable CGPatternRetain(CGPatternRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGPatternRelease(CGPatternRef _Nullable value);
CG_EXTERN CGShadingRef _Nullable CGShadingRetain(CGShadingRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGShadingRelease(CGShadingRef _Nullable value);
CG_EXTERN CGLayerRef _Nullable CGLayerRetain(CGLayerRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGLayerRelease(CGLayerRef _Nullable value);
CG_EXTERN CGFunctionRef _Nullable CGFunctionRetain(CGFunctionRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGFunctionRelease(CGFunctionRef _Nullable value);
CG_EXTERN CGDataProviderRef _Nullable CGDataProviderRetain(CGDataProviderRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGDataProviderRelease(CGDataProviderRef _Nullable value);
CG_EXTERN CGDataConsumerRef _Nullable CGDataConsumerRetain(CGDataConsumerRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGDataConsumerRelease(CGDataConsumerRef _Nullable value);
CG_EXTERN CGPDFDocumentRef _Nullable CGPDFDocumentRetain(CGPDFDocumentRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGPDFDocumentRelease(CGPDFDocumentRef _Nullable value);
CG_EXTERN CGPDFPageRef _Nullable CGPDFPageRetain(CGPDFPageRef _Nullable value) CF_SWIFT_UNAVAILABLE("");
CG_EXTERN void CGPDFPageRelease(CGPDFPageRef _Nullable value);

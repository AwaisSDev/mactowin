/* Core Image (maclayer's Swift SDK): what SwiftUI needs of it to filter what a canvas draws. */
#pragma once
#include <Foundation/Foundation.h>
#include <CoreGraphics/CoreGraphics.h>

NS_ASSUME_NONNULL_BEGIN

@interface CIImage : NSObject <NSCopying>
+ (CIImage *)imageWithCGImage:(CGImageRef)image;
- (instancetype)initWithCGImage:(CGImageRef)image;
@property (readonly) CGRect extent;
@end

@interface CIFilter : NSObject <NSCopying>
+ (nullable CIFilter *)filterWithName:(NSString *)name;
@property (readonly, nullable) CIImage *outputImage;
@end

@interface CIContext : NSObject
+ (CIContext *)context;
- (instancetype)init;
- (nullable CGImageRef)createCGImage:(CIImage *)image fromRect:(CGRect)fromRect CF_RETURNS_RETAINED;
@end

NS_ASSUME_NONNULL_END

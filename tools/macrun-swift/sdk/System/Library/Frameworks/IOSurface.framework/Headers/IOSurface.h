/* IOSurface (mactowin's Swift SDK): memory for pictures that programs can share. */
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <Foundation/Foundation.h>
typedef struct CF_BRIDGED_TYPE(id) __IOSurface *IOSurfaceRef CF_SWIFT_NAME(IOSurfaceRef);
typedef NSString *IOSurfacePropertyKey NS_TYPED_ENUM;
NS_ASSUME_NONNULL_BEGIN
@interface IOSurface : NSObject <NSSecureCoding>
- (nullable instancetype)initWithProperties:(NSDictionary<IOSurfacePropertyKey, id> *)properties;
@property (readonly) NSInteger allocationSize;
@property (readonly) NSInteger width;
@property (readonly) NSInteger height;
@property (readonly) void *baseAddress NS_RETURNS_INNER_POINTER;
@property (readonly) NSInteger bytesPerRow;
@property (readonly) NSInteger bytesPerElement;
@end
NS_ASSUME_NONNULL_END

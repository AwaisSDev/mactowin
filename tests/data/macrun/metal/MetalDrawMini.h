/* The slice of Apple's Metal, MetalKit and QuartzCore headers MetalDraw.m uses (same names, types and ABI). */
#pragma once
#import "MetalMini.h"
typedef struct { NSUInteger location, length; } NSRange;
@interface NSError : NSObject
@property (readonly) NSString *localizedDescription;
@end
typedef struct { NSUInteger x, y, z; } MTLOrigin;
typedef struct { MTLOrigin origin; MTLSize size; } MTLRegion;
typedef struct { double red, green, blue, alpha; } MTLClearColor;
typedef struct { NSUInteger x, y, width, height; } MTLScissorRect;
typedef struct { double originX, originY, width, height, znear, zfar; } MTLViewport;

@protocol MTLTexture
@property (readonly) NSUInteger width, height, pixelFormat, mipmapLevelCount;
- (void)replaceRegion:(MTLRegion)r mipmapLevel:(NSUInteger)l withBytes:(const void *)b bytesPerRow:(NSUInteger)n;
- (void)getBytes:(void *)b bytesPerRow:(NSUInteger)n fromRegion:(MTLRegion)r mipmapLevel:(NSUInteger)l;
- (id<MTLTexture>)newTextureViewWithPixelFormat:(NSUInteger)f textureType:(NSUInteger)t levels:(NSRange)l slices:(NSRange)s;
@end
@protocol MTLSamplerState @end
@protocol MTLDepthStencilState @end
@protocol MTLRenderPipelineState @end
@protocol MTLDrawable
- (void)addPresentedHandler:(void (^)(id<MTLDrawable> d))b;
@property (readonly) id<MTLTexture> texture;
@end

@interface MTLTextureDescriptor : NSObject
+ (instancetype)texture2DDescriptorWithPixelFormat:(NSUInteger)f width:(NSUInteger)w height:(NSUInteger)h mipmapped:(BOOL)m;
@property NSUInteger usage, storageMode, sampleCount, textureType, mipmapLevelCount;
@end
@interface MTLSamplerDescriptor : NSObject
@property NSUInteger minFilter, magFilter, sAddressMode, tAddressMode;
@end
@interface MTLDepthStencilDescriptor : NSObject
@property NSUInteger depthCompareFunction;
@property (getter=isDepthWriteEnabled) BOOL depthWriteEnabled;
@end
@interface MTLRenderPipelineColorAttachmentDescriptor : NSObject
@property NSUInteger pixelFormat, sourceRGBBlendFactor, destinationRGBBlendFactor, sourceAlphaBlendFactor, destinationAlphaBlendFactor;
@property (getter=isBlendingEnabled) BOOL blendingEnabled;
@end
@interface MTLRenderPipelineColorAttachmentDescriptorArray : NSObject
- (MTLRenderPipelineColorAttachmentDescriptor *)objectAtIndexedSubscript:(NSUInteger)i;
@end
@interface MTLRenderPipelineDescriptor : NSObject
@property (strong) id<MTLFunction> vertexFunction, fragmentFunction;
@property (readonly) MTLRenderPipelineColorAttachmentDescriptorArray *colorAttachments;
@property NSUInteger depthAttachmentPixelFormat, rasterSampleCount;
@end
@interface MTLRenderPassAttachmentDescriptor : NSObject
@property (strong) id<MTLTexture> texture, resolveTexture;
@property NSUInteger loadAction, storeAction;
@end
@interface MTLRenderPassColorAttachmentDescriptor : MTLRenderPassAttachmentDescriptor
@property MTLClearColor clearColor;
@end
@interface MTLRenderPassDepthAttachmentDescriptor : MTLRenderPassAttachmentDescriptor
@property double clearDepth;
@end
@interface MTLRenderPassColorAttachmentDescriptorArray : NSObject
- (MTLRenderPassColorAttachmentDescriptor *)objectAtIndexedSubscript:(NSUInteger)i;
@end
@interface MTLRenderPassDescriptor : NSObject
+ (instancetype)renderPassDescriptor;
@property (readonly) MTLRenderPassColorAttachmentDescriptorArray *colorAttachments;
@property (copy) MTLRenderPassDepthAttachmentDescriptor *depthAttachment;
@end

@protocol MTLRenderCommandEncoder
- (void)setRenderPipelineState:(id<MTLRenderPipelineState>)s;
- (void)setDepthStencilState:(id<MTLDepthStencilState>)s;
- (void)setVertexBuffer:(id<MTLBuffer>)b offset:(NSUInteger)o atIndex:(NSUInteger)i;
- (void)setVertexBytes:(const void *)b length:(NSUInteger)n atIndex:(NSUInteger)i;
- (void)setFragmentTexture:(id<MTLTexture>)t atIndex:(NSUInteger)i;
- (void)setFragmentSamplerState:(id<MTLSamplerState>)s atIndex:(NSUInteger)i;
- (void)setScissorRect:(MTLScissorRect)r;
- (void)setViewport:(MTLViewport)v;
- (void)drawPrimitives:(NSUInteger)t vertexStart:(NSUInteger)s vertexCount:(NSUInteger)n;
- (void)drawIndexedPrimitives:(NSUInteger)t indexCount:(NSUInteger)n indexType:(NSUInteger)i indexBuffer:(id<MTLBuffer>)b
            indexBufferOffset:(NSUInteger)o;
- (void)endEncoding;
@end
@protocol MTLBlitCommandEncoder
- (void)copyFromTexture:(id<MTLTexture>)t sourceSlice:(NSUInteger)s sourceLevel:(NSUInteger)l sourceOrigin:(MTLOrigin)o
             sourceSize:(MTLSize)n toBuffer:(id<MTLBuffer>)b destinationOffset:(NSUInteger)d destinationBytesPerRow:(NSUInteger)r
    destinationBytesPerImage:(NSUInteger)i;
- (void)copyFromBuffer:(id<MTLBuffer>)a sourceOffset:(NSUInteger)o toBuffer:(id<MTLBuffer>)b destinationOffset:(NSUInteger)d size:(NSUInteger)n;
- (void)fillBuffer:(id<MTLBuffer>)b range:(NSRange)r value:(unsigned char)v;
- (void)generateMipmapsForTexture:(id<MTLTexture>)t;
- (void)endEncoding;
@end
@protocol MTLCommandBufferDraw <MTLCommandBuffer>
- (id<MTLRenderCommandEncoder>)renderCommandEncoderWithDescriptor:(MTLRenderPassDescriptor *)d;
- (id<MTLBlitCommandEncoder>)blitCommandEncoder;
- (void)presentDrawable:(id<MTLDrawable>)d;
@end
@protocol MTLDeviceDraw <MTLDevice>
- (id<MTLTexture>)newTextureWithDescriptor:(MTLTextureDescriptor *)d;
- (id<MTLSamplerState>)newSamplerStateWithDescriptor:(MTLSamplerDescriptor *)d;
- (id<MTLDepthStencilState>)newDepthStencilStateWithDescriptor:(MTLDepthStencilDescriptor *)d;
- (id<MTLRenderPipelineState>)newRenderPipelineStateWithDescriptor:(MTLRenderPipelineDescriptor *)d error:(NSError **)e;
- (id<MTLLibrary>)newLibraryWithFile:(NSString *)p error:(NSError **)e;
@end

@interface MTKView : NSView
- (instancetype)initWithFrame:(NSRect)f device:(id<MTLDevice>)d;
@property (weak) id delegate;
@property NSUInteger colorPixelFormat, depthStencilPixelFormat, sampleCount;
@property MTLClearColor clearColor;
@property BOOL enableSetNeedsDisplay, paused;
@property (readonly) MTLRenderPassDescriptor *currentRenderPassDescriptor;
@property (readonly) id<MTLDrawable> currentDrawable;
@property (readonly) NSSize drawableSize;
- (void)draw;
@end

/* Metal's drawing: into a texture, read back and printed as letters; then in a window, through an MTKView. */
#import "../appkit/AppKitMini.h"
#import "MetalDrawMini.h"
#include <stdio.h>
#include <string.h>

typedef struct { float at[2], uv[2], color[4]; } Corner;
enum { SIDE = 32, BGRA8 = 80, DEPTH32 = 252 };

static id<MTLDeviceDraw> device;
static id<MTLCommandQueue> queue;
static id<MTLRenderPipelineState> paint, blend, picture, sampled4;

static void quad(Corner *c, float x0, float y0, float x1, float y1, float r, float g, float b, float a) {
    float p[4][4] = {{x0, y0, 0, 1}, {x1, y0, 1, 1}, {x0, y1, 0, 0}, {x1, y1, 1, 0}};
    for (int i = 0; i < 4; i++) c[i] = (Corner){{p[i][0], p[i][1]}, {p[i][2], p[i][3]}, {r, g, b, a}};
}
static char letter(const unsigned char *p) {             /* blue, green, red */
    int hi = 90;
    if (p[0] > hi && p[1] > hi && p[2] > hi) return 'w';
    if (p[2] > hi && p[1] > hi) return 'y';
    if (p[2] > hi && p[0] > hi) return 'm';
    return p[2] > hi ? 'r' : p[1] > hi ? 'g' : p[0] > hi ? 'b' : '.';
}
static void show(const char *what, const unsigned char *bytes) {
    printf("%s\n", what);
    for (int y = 1; y < SIDE; y += 5) {
        for (int x = 1; x < SIDE; x += 3) printf("%c", letter(bytes + 4 * (SIDE * y + x)));
        printf("\n");
    }
}
static id<MTLTexture> texture(NSUInteger format, NSUInteger storage, NSUInteger samples) {
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format width:SIDE height:SIDE mipmapped:NO];
    d.usage = 5; d.storageMode = storage; d.sampleCount = samples; d.textureType = samples > 1 ? 4 : 2;
    return [device newTextureWithDescriptor:d];
}
static id<MTLRenderPipelineState> pipeline(id<MTLLibrary> l, NSString *fragment, BOOL blends, NSUInteger depth, NSUInteger samples) {
    MTLRenderPipelineDescriptor *d = [MTLRenderPipelineDescriptor new];
    d.vertexFunction = [l newFunctionWithName:@"place"];
    d.fragmentFunction = [l newFunctionWithName:fragment];
    d.colorAttachments[0].pixelFormat = BGRA8;
    d.colorAttachments[0].blendingEnabled = blends;
    d.colorAttachments[0].sourceRGBBlendFactor = 4;       /* source alpha */
    d.colorAttachments[0].destinationRGBBlendFactor = 5;  /* one minus it */
    d.depthAttachmentPixelFormat = depth;
    d.rasterSampleCount = samples;
    NSError *e = nil;
    id<MTLRenderPipelineState> s = [device newRenderPipelineStateWithDescriptor:d error:&e];
    if (!s) printf("no pipeline: %s\n", [e.localizedDescription UTF8String]);
    return s;
}
static MTLRenderPassDescriptor *pass(id<MTLTexture> into, double r, double g, double b) {
    MTLRenderPassDescriptor *d = [MTLRenderPassDescriptor renderPassDescriptor];
    d.colorAttachments[0].texture = into;
    d.colorAttachments[0].loadAction = 2;
    d.colorAttachments[0].storeAction = 1;
    d.colorAttachments[0].clearColor = (MTLClearColor){r, g, b, 1};
    return d;
}
static id<MTLBuffer> hold(const void *bytes, NSUInteger n) { return [device newBufferWithBytes:bytes length:n options:0]; }

@interface Drawer : NSObject @end
@implementation Drawer { int frames; }
- (void)mtkView:(MTKView *)v drawableSizeWillChange:(NSSize)s { printf("size %gx%g\n", s.width, s.height); }
- (void)drawInMTKView:(MTKView *)v {
    MTLRenderPassDescriptor *d = v.currentRenderPassDescriptor;
    id<MTLCommandBufferDraw> c = (id)[queue commandBuffer];
    id<MTLRenderCommandEncoder> e = [c renderCommandEncoderWithDescriptor:d];
    Corner q[4];
    quad(q, -0.5, -0.5, 0.5, 0.5, 1, 0.5, 0, 1);
    float depth[2] = {0};
    [e setRenderPipelineState:sampled4];
    [e setVertexBytes:q length:sizeof q atIndex:0];
    [e setVertexBytes:depth length:sizeof depth atIndex:1];
    [e drawPrimitives:4 vertexStart:0 vertexCount:4];
    [e endEncoding];
    [c presentDrawable:v.currentDrawable];
    [c commit];
    if (++frames == 3) { printf("three frames\n"); fflush(stdout); }
}
@end
@interface Delegate : NSObject <NSApplicationDelegate> @end
@implementation Delegate { NSWindow *w; Drawer *drawer; }
- (void)applicationDidFinishLaunching:(NSNotification *)n {
    w = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 200, 120) styleMask:7 backing:2 defer:NO];
    w.title = @"Metal";
    MTKView *v = [[MTKView alloc] initWithFrame:NSMakeRect(20, 20, 160, 80) device:device];
    v.sampleCount = 4;
    v.clearColor = (MTLClearColor){0, 0, 0.5, 1};
    v.delegate = drawer = [Drawer new];
    [w.contentView addSubview:v];
    [w makeKeyAndOrderFront:nil];
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        device = (id)MTLCreateSystemDefaultDevice();
        if (!device) { printf("no Metal device\n"); return 2; }
        NSError *error = nil;
        id<MTLLibrary> l = [device newLibraryWithFile:[NSString stringWithUTF8String:argv[1]] error:&error];
        if (!l) { printf("no library: %s\n", [error.localizedDescription UTF8String]); return 1; }
        queue = [device newCommandQueue];
        paint = pipeline(l, @"paint", NO, DEPTH32, 1);
        blend = pipeline(l, @"paint", YES, DEPTH32, 1);
        picture = pipeline(l, @"picture", NO, DEPTH32, 1);
        sampled4 = pipeline(l, @"paint", NO, 0, 4);
        MTLDepthStencilDescriptor *dd = [MTLDepthStencilDescriptor new];
        dd.depthCompareFunction = 1; dd.depthWriteEnabled = YES;          /* less */
        id<MTLDepthStencilState> nearer = [device newDepthStencilStateWithDescriptor:dd];

        /* three quads by depth, the last one half transparent; a triangle with indices, cut by a scissor rectangle */
        id<MTLTexture> target = texture(BGRA8, 2, 1), depth = texture(DEPTH32, 2, 1);
        MTLRenderPassDescriptor *d = pass(target, 0, 0, 0);
        d.depthAttachment.texture = depth;
        d.depthAttachment.loadAction = 2;
        d.depthAttachment.clearDepth = 1;
        id<MTLCommandBufferDraw> c = (id)[queue commandBuffer];
        id<MTLRenderCommandEncoder> e = [c renderCommandEncoderWithDescriptor:d];
        Corner q[12];
        quad(q, -1, -1, 0.3, 0.3, 1, 0, 0, 1);
        quad(q + 4, -0.3, -0.3, 1, 1, 0, 1, 0, 1);
        quad(q + 8, -1, 0.6, 1, 1, 0, 0, 1, 0.5);
        id<MTLBuffer> corners = hold(q, sizeof q);
        float depths[3][2] = {{0.2}, {0.5}, {0.1}};
        [e setDepthStencilState:nearer];
        [e setVertexBuffer:corners offset:0 atIndex:0];
        for (int i = 0; i < 3; i++) {
            [e setRenderPipelineState:i == 2 ? blend : paint];
            [e setVertexBytes:depths[i] length:8 atIndex:1];
            [e drawPrimitives:4 vertexStart:4 * i vertexCount:4];
        }
        [e endEncoding];
        /* private: read through a copy */
        id<MTLBuffer> out = [device newBufferWithLength:4 * SIDE * SIDE options:0];
        id<MTLBlitCommandEncoder> b = [c blitCommandEncoder];
        [b copyFromTexture:target sourceSlice:0 sourceLevel:0 sourceOrigin:(MTLOrigin){0} sourceSize:(MTLSize){SIDE, SIDE, 1}
                  toBuffer:out destinationOffset:0 destinationBytesPerRow:4 * SIDE destinationBytesPerImage:4 * SIDE * SIDE];
        [b endEncoding];
        __block int handled = 0;
        [c addCompletedHandler:^(id<MTLCommandBuffer> x) { handled++; }];
        [c commit];
        [c waitUntilCompleted];
        printf("status %d, handlers %d\n", (int)c.status, handled);
        show("depth and blending", [out contents]);

        /* a 2x2 picture, repeated and unfiltered, drawn with indices inside a scissor rectangle */
        MTLTextureDescriptor *small = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:70 width:2 height:2 mipmapped:NO];
        id<MTLTexture> source = [device newTextureWithDescriptor:small];
        unsigned char four[16] = {255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255};
        [source replaceRegion:(MTLRegion){{0, 0, 0}, {2, 2, 1}} mipmapLevel:0 withBytes:four bytesPerRow:8];
        MTLSamplerDescriptor *sd = [MTLSamplerDescriptor new];
        sd.sAddressMode = sd.tAddressMode = 2;                            /* repeat */
        id<MTLSamplerState> sampler = [device newSamplerStateWithDescriptor:sd];
        id<MTLTexture> second = texture(BGRA8, 0, 1);
        c = (id)[queue commandBuffer];
        d = pass(second, 0, 0, 0);
        d.depthAttachment.texture = depth;
        e = [c renderCommandEncoderWithDescriptor:d];
        quad(q, -1, -1, 1, 1, 1, 1, 1, 1);
        for (int i = 0; i < 4; i++) q[i].uv[0] *= 2;
        unsigned short order[] = {0, 1, 2, 2, 1, 3};
        [e setRenderPipelineState:picture];
        [e setVertexBytes:q length:sizeof(Corner) * 4 atIndex:0];
        [e setVertexBytes:depths[0] length:8 atIndex:1];
        [e setFragmentTexture:source atIndex:0];
        [e setFragmentSamplerState:sampler atIndex:0];
        [e setScissorRect:(MTLScissorRect){0, 0, 28, 25}];
        [e drawIndexedPrimitives:3 indexCount:6 indexType:0 indexBuffer:hold(order, sizeof order) indexBufferOffset:0];
        [e endEncoding];
        [c commit];
        [c waitUntilCompleted];
        static unsigned char bytes[4 * SIDE * SIDE];
        [second getBytes:bytes bytesPerRow:4 * SIDE fromRegion:(MTLRegion){{0, 0, 0}, {SIDE, SIDE, 1}} mipmapLevel:0];
        show("picture", bytes);

        /* copies between buffers, one of them private; smaller levels of a texture */
        id<MTLBuffer> private = [device newBufferWithLength:64 options:32], back = [device newBufferWithLength:64 options:0];
        printf("private: %d\n", [private contents] == 0);
        MTLTextureDescriptor *levels = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:70 width:4 height:4 mipmapped:YES];
        id<MTLTexture> chain = [device newTextureWithDescriptor:levels];
        unsigned char checks[64];
        for (int i = 0; i < 64; i++) checks[i] = (i / 4 + i / 16) % 2 ? 200 : 100;
        [chain replaceRegion:(MTLRegion){{0, 0, 0}, {4, 4, 1}} mipmapLevel:0 withBytes:checks bytesPerRow:16];
        c = (id)[queue commandBuffer];
        b = [c blitCommandEncoder];
        [b fillBuffer:private range:(NSRange){0, 32} value:7];
        [b fillBuffer:private range:(NSRange){32, 32} value:9];
        [b copyFromBuffer:private sourceOffset:16 toBuffer:back destinationOffset:0 size:32];
        [b generateMipmapsForTexture:chain];
        [b endEncoding];
        [c commit];
        [c waitUntilCompleted];
        const unsigned char *got = [back contents];
        unsigned char top[4];
        [chain getBytes:top bytesPerRow:4 fromRegion:(MTLRegion){{0, 0, 0}, {1, 1, 1}} mipmapLevel:2];
        printf("copied %d %d %d; %d levels, the last %d\n", got[0], got[16], got[40], (int)chain.mipmapLevelCount, top[0]);
        fflush(stdout);
        if (argc > 2) return 0;
        NSApplication *app = [NSApplication sharedApplication];
        static Delegate *delegate;
        app.delegate = delegate = [Delegate new];
        [app run];
    }
    return 0;
}

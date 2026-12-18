/* Metal compute, as a command-line tool does it: the default device, the default library (the
 * default.metallib next to the program), a pipeline, buffers, an encoder, a dispatch and the results
 * read back through -contents. Built as an arm64 macOS program. */
#import "../appkit/AppKitMini.h"
#import "MetalMini.h"
#include <stdio.h>

int main(void) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) { printf("no Metal device\n"); return 2; }
        printf("device: %s\n", [device.name UTF8String]);
        id<MTLLibrary> library = [device newDefaultLibrary];
        id<MTLFunction> add = [library newFunctionWithName:@"add_arrays"];
        printf("functions: %lu, kernel: %s\n", (unsigned long)library.functionNames.count, [add.name UTF8String]);
        NSError *error = nil;
        id<MTLComputePipelineState> pipeline = [device newComputePipelineStateWithFunction:add error:&error];
        printf("pipeline: max %lu threads, width %lu\n", (unsigned long)pipeline.maxTotalThreadsPerThreadgroup,
               (unsigned long)pipeline.threadExecutionWidth);

        enum { N = 4096 };
        float a[N], b[N];
        for (int i = 0; i < N; i++) { a[i] = i; b[i] = 0.25f * (i % 8); }
        id<MTLBuffer> ba = [device newBufferWithBytes:a length:sizeof a options:MTLResourceStorageModeShared];
        id<MTLBuffer> bb = [device newBufferWithBytes:b length:sizeof b options:MTLResourceStorageModeShared];
        id<MTLBuffer> out = [device newBufferWithLength:sizeof a options:MTLResourceStorageModeShared];

        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> commands = [queue commandBuffer];
        __block int handled = 0;
        [commands addCompletedHandler:^(id<MTLCommandBuffer> done) { handled = (int)done.status; }];
        id<MTLComputeCommandEncoder> encoder = [commands computeCommandEncoder];
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:ba offset:0 atIndex:0];
        [encoder setBuffer:bb offset:0 atIndex:1];
        [encoder setBuffer:out offset:0 atIndex:2];
        [encoder dispatchThreads:MTLSizeMake(N, 1, 1) threadsPerThreadgroup:MTLSizeMake(64, 1, 1)];
        [encoder endEncoding];
        [commands commit];
        [commands waitUntilCompleted];

        const float *r = (const float *)out.contents;
        int wrong = 0;
        for (int i = 0; i < N; i++)
            if (r[i] != a[i] + 2 * b[i]) wrong++;
        printf("status %d, handler saw %d, out[1]=%.2f out[4095]=%.2f, wrong: %d\n", (int)commands.status,
               handled, r[1], r[4095], wrong);
        return wrong ? 1 : 0;
    }
}

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdint.h>
#include <string.h>

static NSString *const Shader =
    @"#include <metal_stdlib>\n"
     "using namespace metal;\n"
     "kernel void placements(device const uint *cells [[buffer(0)]],\n"
     "                       device const uchar *routes [[buffer(1)]],\n"
     "                       device uchar *scores [[buffer(2)]],\n"
     "                       constant uint *sizes [[buffer(3)]],\n"
     "                       uint index [[thread_position_in_grid]]) {\n"
     "    device const uint *row = cells + (index % sizes[0]) * 16;\n"
     "    device const uchar *mask = routes + (index / sizes[0]) * sizes[1];\n"
     "    for (uint i = 0; i < 4; ++i) {\n"
     "        if (mask[row[i]]) { scores[index] = 0; return; }\n"
     "    }\n"
     "    uchar hits = 0;\n"
     "    for (uint i = 4; i < 16; ++i) hits += mask[row[i]];\n"
     "    scores[index] = hits;\n"
     "}\n";

@interface TSPlacementJob : NSObject
@property(nonatomic, strong) id<MTLCommandQueue> queue;
@property(nonatomic, strong) id<MTLBuffer> cells;
@property(nonatomic, strong) id<MTLBuffer> routes;
@property(nonatomic, strong) id<MTLBuffer> scores;
@property(nonatomic) uint32_t count;
@property(nonatomic) uint32_t stride;
@end

@implementation TSPlacementJob
@end

static id<MTLDevice> device;
static id<MTLComputePipelineState> pipeline;

void *ts_make_placement_job(const uint32_t *rows, uint32_t count, uint32_t stride) {
    @autoreleasepool {
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            device = MTLCreateSystemDefaultDevice();
            id<MTLLibrary> library = [device newLibraryWithSource:Shader options:nil error:nil];
            id<MTLFunction> function = [library newFunctionWithName:@"placements"];
            if (function) pipeline = [device newComputePipelineStateWithFunction:function error:nil];
        });
        if (!pipeline) return NULL;

        TSPlacementJob *job = [TSPlacementJob new];
        job.queue = [device newCommandQueue];
        job.cells = [device newBufferWithBytes:rows length:(NSUInteger)count * 16 * sizeof(uint32_t)
                                       options:MTLResourceStorageModeShared];
        job.count = count;
        job.stride = stride;
        return job.queue && job.cells ? (__bridge_retained void *)job : NULL;
    }
}

void ts_release_placement_job(void *handle) {
    if (handle) {
        @autoreleasepool {
            CFRelease(handle);
        }
    }
}

int ts_score_placements(void *handle, const uint8_t *mask, uint32_t count, uint8_t *scores) {
    @autoreleasepool {
        TSPlacementJob *job = (__bridge TSPlacementJob *)handle;
        NSUInteger mask_size = (NSUInteger)job.stride * count;
        NSUInteger score_size = (NSUInteger)job.count * count;
        if (job.routes.length < mask_size)
            job.routes = [device newBufferWithLength:mask_size options:MTLResourceStorageModeShared];
        if (job.scores.length < score_size)
            job.scores = [device newBufferWithLength:score_size options:MTLResourceStorageModeShared];
        if (!job.routes || !job.scores) return 0;

        memcpy(job.routes.contents, mask, mask_size);
        uint32_t sizes[] = {job.count, job.stride};
        id<MTLCommandBuffer> command = [job.queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
        if (!encoder) return 0;
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:job.cells offset:0 atIndex:0];
        [encoder setBuffer:job.routes offset:0 atIndex:1];
        [encoder setBuffer:job.scores offset:0 atIndex:2];
        [encoder setBytes:sizes length:sizeof(sizes) atIndex:3];
        [encoder dispatchThreads:MTLSizeMake(score_size, 1, 1)
           threadsPerThreadgroup:MTLSizeMake(MIN(128, pipeline.maxTotalThreadsPerThreadgroup), 1, 1)];
        [encoder endEncoding];
        [command commit];
        [command waitUntilCompleted];
        if (command.status != MTLCommandBufferStatusCompleted) return 0;
        memcpy(scores, job.scores.contents, score_size);
        return 1;
    }
}

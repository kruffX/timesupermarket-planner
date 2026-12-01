"""CUDA placement scoring with CuPy on Windows and Linux."""
from functools import lru_cache
import sys


SOURCE = r"""
extern "C" __global__
void placements(const unsigned int* cells, const unsigned char* routes,
                unsigned char* scores, unsigned int count,
                unsigned int stride, unsigned int total) {
    unsigned int index = blockIdx.x * blockDim.x + threadIdx.x;
    if (index >= total) return;
    const unsigned int* row = cells + (index % count) * 16;
    const unsigned char* mask = routes + (index / count) * stride;
    for (int i = 0; i < 4; ++i) {
        if (mask[row[i]]) {
            scores[index] = 0;
            return;
        }
    }
    unsigned char hits = 0;
    for (int i = 4; i < 16; ++i) hits += mask[row[i]];
    scores[index] = hits;
}
"""


@lru_cache(maxsize=1)
def load_kernel():
    import cupy

    return cupy.RawKernel(SOURCE, 'placements')


class PlacementGPU:
    def __init__(self, packed, count, board_size):
        if sys.platform not in ('win32', 'linux'):
            raise RuntimeError('CUDA scoring requires Windows or Linux')
        import cupy
        import numpy

        self.cupy = cupy
        self.numpy = numpy
        self.kernel = load_kernel()
        self.count = count
        self.stride = board_size + 1
        self.cells = cupy.asarray(numpy.frombuffer(packed, dtype=numpy.uint32))

    def score(self, masks, paths):
        cp, np = self.cupy, self.numpy
        routes = cp.asarray(np.frombuffer(masks, dtype=np.uint8))
        total = self.count * paths
        scores = cp.empty(total, dtype=cp.uint8)
        block = 128
        self.kernel(((total + block - 1) // block,), (block,),
                    (self.cells, routes, scores, np.uint32(self.count), np.uint32(self.stride), np.uint32(total)))
        return scores.get().tobytes()

"""Metal placement scoring on Apple Silicon, loaded only when requested."""
import ctypes as C
from functools import lru_cache
import os
from pathlib import Path
import platform
import sys
import weakref

from .paths import LOCAL_DATA_DIR


@lru_cache(maxsize=1)
def load_library(path):
    library = C.CDLL(str(path))
    library.ts_make_placement_job.argtypes = (C.POINTER(C.c_uint32), C.c_uint32, C.c_uint32)
    library.ts_make_placement_job.restype = C.c_void_p
    library.ts_release_placement_job.argtypes = (C.c_void_p,)
    library.ts_release_placement_job.restype = None
    library.ts_score_placements.argtypes = (C.c_void_p, C.POINTER(C.c_uint8), C.c_uint32, C.POINTER(C.c_uint8))
    library.ts_score_placements.restype = C.c_int
    return library


class PlacementGPU:
    def __init__(self, packed, count, board_size):
        if sys.platform != 'darwin' or platform.machine() != 'arm64':
            raise RuntimeError('Metal scoring requires an Apple Silicon Mac')
        default = LOCAL_DATA_DIR / 'metal_placements.dylib'
        path = Path(os.environ.get('TIMESUPERMARKET_METAL_LIBRARY', default)).expanduser().resolve()
        self.library = load_library(path)
        self.count = count
        cells = (C.c_uint32 * len(packed)).from_buffer(packed)
        self.handle = self.library.ts_make_placement_job(cells, count, board_size + 1)
        if not self.handle:
            raise RuntimeError('could not create Metal pipeline or placement buffers')
        self.release = weakref.finalize(self, self.library.ts_release_placement_job, self.handle)

    def score(self, masks, paths):
        source = (C.c_uint8 * len(masks)).from_buffer(masks)
        raw = bytearray(self.count * paths)
        scores = (C.c_uint8 * len(raw)).from_buffer(raw)
        if not self.library.ts_score_placements(self.handle, source, paths, scores):
            raise RuntimeError('Metal placement dispatch failed')
        return raw

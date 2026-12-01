"""Optional bulk scoring for fixed-route probes. The joint model always uses CPU."""
from array import array
import logging
import os

from .warm_start import fixed_placements


LOGGER = logging.getLogger(__name__)
FOOTPRINT_CELLS = 4
CONTACT_CELLS = 12
# Avoid dispatch overhead for small route-and-placement batches.
MIN_GPU_WORK = 10_000


def packed_candidates(candidates, board_size):
    """Pad each footprint and its contact cells with a permanently unvisited index."""
    rows = array('I')
    for _, cells, near in candidates:
        if (len(cells) > FOOTPRINT_CELLS or len(near) > CONTACT_CELLS
                or any(not 0 <= cell < board_size for cell in (*cells, *near))):
            raise ValueError('placement does not fit the GPU row format')
        rows.extend(cells)
        rows.extend([board_size] * (FOOTPRINT_CELLS - len(cells)))
        rows.extend(near)
        rows.extend([board_size] * (CONTACT_CELLS - len(near)))
    return rows


def route_masks(paths, board_size):
    stride = board_size + 1
    masks = bytearray(len(paths) * stride)
    for index, path in enumerate(paths):
        for cell in path:
            masks[index * stride + cell] = 1
    return masks


class FixedPlacements:
    """Preserve CPU ordering and facing tie breaks, with an optional GPU scorer."""

    def __init__(self, candidates, board_size):
        self.candidates = candidates
        self.board_size = board_size
        self.backend = None
        self.gpu_enabled = os.environ.get('TIMESUPERMARKET_GPU') == '1'

    def many(self, paths):
        if self.gpu_enabled and len(paths) * len(self.candidates) >= MIN_GPU_WORK:
            yield from self._score_batch(paths)
        else:
            for path in paths:
                yield fixed_placements(self.candidates, path)

    def _score_batch(self, paths):
        try:
            if self.backend is None:
                from .placement_gpu import PlacementGPU
                packed = packed_candidates(self.candidates, self.board_size)
                self.backend = PlacementGPU(packed, len(self.candidates), self.board_size)
            scored = memoryview(self.backend.score(route_masks(paths, self.board_size), len(paths)))
            width = len(self.candidates)
            if len(scored) != width * len(paths):
                raise RuntimeError('wrong number of GPU placement scores')
        except Exception as error:
            LOGGER.warning('GPU placement scoring unavailable, using CPU: %s', error)
            self.backend = None
            self.gpu_enabled = False
            for path in paths:
                yield fixed_placements(self.candidates, path)
            return
        for i, path in enumerate(paths):
            yield fixed_placements(self.candidates, path, scored[i * width:(i + 1) * width])

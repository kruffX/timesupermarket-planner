import os
import unittest
from unittest.mock import patch

from src.placement_acceleration import FixedPlacements, packed_candidates, route_masks
from src.warm_start import fixed_placements


ROWS = [
    ({'dir': 0}, [2, 3], [0, 1]),
    ({'dir': 2}, [2, 3], [4, 5]),
    ({'dir': 1}, [0], [1]),
]
PATHS = [[0, 1, 4], [1, 4, 5], [1, 2, 5], []]
BOARD_SIZE = 6


class PlacementAccelerationTests(unittest.TestCase):
    def test_packing_and_tie_break(self):
        rows = packed_candidates(ROWS, BOARD_SIZE)
        self.assertEqual(list(rows[:16]), [2, 3, 6, 6, 0, 1] + [6] * 10)
        self.assertEqual(route_masks(PATHS[:1], BOARD_SIZE), bytes((1, 1, 0, 0, 1, 0, 0)))
        self.assertEqual(fixed_placements(iter(ROWS), PATHS[0]), [({'dir': 0}, [2, 3], 2)])
        self.assertEqual(fixed_placements(ROWS, PATHS[0], bytes((2, 1, 0))),
                         fixed_placements(ROWS, PATHS[0]))

    def test_backend_error_falls_back_to_cpu(self):
        with patch.dict(os.environ, {'TIMESUPERMARKET_GPU': '1'}), \
                patch('src.placement_acceleration.MIN_GPU_WORK', 1), \
                patch('src.placement_gpu.PlacementGPU', side_effect=RuntimeError('unavailable')):
            finder = FixedPlacements(ROWS, BOARD_SIZE)
            with self.assertLogs('src.placement_acceleration', level='WARNING'):
                self.assertEqual(list(finder.many(PATHS)), [fixed_placements(ROWS, path) for path in PATHS])
            self.assertFalse(finder.gpu_enabled)

    @unittest.skipUnless(os.environ.get('TIMESUPERMARKET_GPU') == '1', 'GPU parity is opt-in')
    def test_gpu_matches_cpu(self):
        with patch('src.placement_acceleration.MIN_GPU_WORK', 1):
            finder = FixedPlacements(ROWS, BOARD_SIZE)
            self.assertEqual(list(finder.many(PATHS)), [fixed_placements(ROWS, path) for path in PATHS])
            self.assertIsNotNone(finder.backend)

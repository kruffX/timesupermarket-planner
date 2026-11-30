import json
import unittest
from pathlib import Path

from game_demand import peak_demands


D = json.loads(Path(__file__).with_name('maps.json').read_text())


class GameDemandTests(unittest.TestCase):
    def test_peak_targets_on_all_maps(self):
        self.assertEqual(len(D['demand']), 91)
        for key, entry in D['demand'].items():
            peak = entry['peak']
            self.assertEqual(len(peak), 9, key)
            self.assertEqual([amount > 0 for amount in peak], [count > 0 for count in entry['buyers']], key)
        self.assertEqual(D['demand']['1-1']['peak'], [11, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(D['demand']['2-3']['peak'], [0, 330, 275, 165, 0, 0, 0, 0, 0])
        self.assertEqual(D['demand']['4-1']['peak'][3], 165)
        self.assertEqual(D['demand']['7-13']['peak'],
                         [11275, 17050, 0, 0, 15950, 18219, 18334, 21695, 22894])

    def test_peak_uses_one_point_below_effective_upgrade_threshold(self):
        entry = {'values': [100, 25, 0, 0], 'buyers': [1, 1, 1, 0]}
        self.assertEqual(peak_demands(entry, None, 4, 0.5), [88, 22, 4, 0])

    def test_peak_uses_previous_rank_and_new_category_fallback(self):
        entry = {'values': [100, 19], 'buyers': [1, 1]}
        previous = {'values': [90, 0], 'buyers': [1, 0]}
        self.assertEqual(peak_demands(entry, previous, 2, 1), [110, 17])

import json
import threading
import unittest
from importlib.util import find_spec

from src.game_export import export_game
from src.paths import maps_path
from src.shelf_gems import resolve_gems
from src.solver import contacts, shelf_upgrade_costs, solve_joint


DATA = json.loads(maps_path().read_text(encoding='utf-8'))
CATALOG = DATA['gems']
SALES = [entry['sell'] for entry in DATA['shelfLevels']]
STOCKS = [entry['capacity'] for entry in DATA['shelfLevels']]
UPGRADE_GOLD = shelf_upgrade_costs(DATA['shelfLevels'])


class GemTests(unittest.TestCase):
    def test_item_data_and_slot_validation(self):
        gems = resolve_gems(CATALOG, {'facet': 9103, 'capacity': 9201, 'sell': 9309})
        self.assertEqual((gems.faces, gems.capacity_bonus, gems.sell_bonus), (8, 200, 150))
        self.assertEqual(gems.supply(10, 350, 4), 550)
        self.assertEqual(len(CATALOG['capacity']), 9)
        self.assertEqual(len(CATALOG['sell']), 9)
        with self.assertRaises(ValueError):
            resolve_gems(CATALOG, {'capacity': 9309})

    def test_contact_range_and_facing_for_all_shelf_sizes(self):
        all_cells = set(range(36))
        for (w, h), expected in [((1, 1), [1, 2, 4, 8]),
                                 ((2, 1), [2, 4, 6, 10]),
                                 ((2, 2), [2, 4, 8, 12])]:
            shelf = {'i': 14, 'w': w, 'h': h, 'dir': 0}
            self.assertEqual([contacts(6, 6, shelf, all_cells, faces) for faces in (1, 2, 4, 8)],
                             expected)
        shelf = {'i': 14, 'w': 1, 'h': 1, 'dir': 1}
        self.assertEqual(contacts(6, 6, shelf, {8}, 2), 0)
        self.assertEqual(contacts(6, 6, shelf, {8}, 4), 1)
        self.assertEqual(contacts(6, 6, shelf, {7}, 4), 0)
        self.assertEqual(contacts(6, 6, shelf, {7}, 8), 1)

    def test_export_gems_and_engine_direction(self):
        data = {'maps': {'1-1': [[2, 0, 0, 3], [0, 0, 0, 0], [0, 0, 0, 0]]},
                'coords': {'1-1': {'x': 60, 'y': 60}}, 'gems': CATALOG}
        shelf = {'i': 4, 'w': 2, 'h': 2, 'k': '2x2', 'dir': 0, 'cat': 8, 'lv': 10}
        config = {'gems': {'facet': 9101, 'capacity': 9205, 'sell': 9303}}
        preset = export_game(data, 1, 1, [shelf], [7], config)
        item, block = preset['doodadLayoutDataList']
        self.assertEqual((item['nGemID_MultiFacet'], item['nGemID_Capacity'], item['nGemID_SellCount']),
                         (9101, 9205, 9303))
        self.assertEqual(item['eDirection'], 1)
        self.assertTrue(all(value == 0 for key, value in block.items() if key.startswith('nGemID_')))

    @unittest.skipUnless(find_spec('ortools'), 'OR-Tools not installed')
    def test_stock_limit_in_joint_solver(self):
        grid = [[2, 0, 3], [1, 0, 1]]
        demand = [400] + [0] * 8
        for stock, expected in [(0, 'INFEASIBLE'), (9201, 'OPTIMAL')]:
            gems = resolve_gems(CATALOG, {'facet': 9103, 'capacity': stock, 'sell': 9309})
            status, result = solve_joint(grid, demand, SALES, 10, 5, 1, lambda result: None,
                                         threading.Event(), lambda solver: None,
                                         upgrade_gold=UPGRADE_GOLD, gems=gems, stocks=STOCKS)
            self.assertEqual(status, expected)
            if result:
                self.assertEqual((result['contacts'][0], result['capacity'][0]), (3, 480))

    @unittest.skipUnless(find_spec('ortools'), 'OR-Tools not installed')
    def test_diagonal_only_shelf_requires_eight_faces(self):
        grid = [[2, 3, 1], [1, 1, 0]]
        for facet, expected in [(9102, 'INFEASIBLE'), (9103, 'OPTIMAL')]:
            gems = resolve_gems(CATALOG, {'facet': facet})
            status, result = solve_joint(grid, [10] + [0] * 8, SALES, 10, 5, 1, lambda result: None,
                                         threading.Event(), lambda solver: None,
                                         upgrade_gold=UPGRADE_GOLD, gems=gems, stocks=STOCKS)
            self.assertEqual(status, expected)
            if result:
                self.assertEqual(result['contacts'][0], 1)

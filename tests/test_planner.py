import json, unittest, threading, importlib.util
from unittest.mock import patch
from src.game_export import BARRIER_TEMPLATE, export_game
from src.layout_routes import trim_barriers
from src.paths import maps_path
from src.shelf_gems import NO_GEMS
from src.solver import graph,bfs,contacts,validate_result,solve_joint,shelf_upgrade_costs,path_service,shelf_service
from src.warm_start import solve_fixed_route
D=json.loads(maps_path().read_text(encoding='utf-8'));SALES=[r['sell'] for r in D['shelfLevels']]
UPGRADE_GOLD = shelf_upgrade_costs(D['shelfLevels'])
class Tests(unittest.TestCase):
    def test_maps_and_demand(self):
        self.assertEqual(len(D['maps']),91);self.assertEqual(len(D['demand']),91)
        for key,g in D['maps'].items():
            _,_,_,_,adj,s,t=graph(g);self.assertTrue(bfs(adj,s,t));self.assertEqual(len(D['demand'][key]['estimated']),9)
        self.assertEqual(D['demand']['2-3']['estimated'],[0,300,250,150,0,0,0,0,0])
        self.assertEqual(D['demand']['7-13']['fractional'],['电子','奢侈','服装','电器'])
    def test_real_level_table(self):
        self.assertEqual(len(SALES),60);self.assertEqual([SALES[x-1] for x in (1,10,11,20,30,60)],[1,10,12,30,60,230])
    def test_contact_export(self):
        g=D['maps']['1-1'];H,W,flat,floor,adj,s,t=graph(g);path=bfs(adj,s,t);p=set(path)
        i=next(i for i in floor if flat[i]==0 and i not in p and any(v in p for v in adj[i]));v=next(v for v in adj[i] if v in p);d={-W:0,1:1,W:2,-1:3}[v-i];a=dict(i=i,w=1,h=1,k='1x1',cat=0,dir=d,lv=20)
        blocks=sorted(set(floor)-p-{i});self.assertEqual(contacts(H,W,a,p),1)
        faces,cap=validate_result(g,path,[a],blocks,[30]+[0]*8,SALES,60);self.assertEqual(cap[0],30)
        out=export_game(D,1,1,[a],blocks,{'slot':2});self.assertEqual(out['doodadLayoutDataList'][0]['nLevel'],20);self.assertEqual(out['doodadLayoutDataList'][0]['nGemID_MultiFacet'],0)

    def test_game_preset_slot_range(self):
        data = {'maps': {'1-1': [[2, 3], [0, 0]]}, 'coords': {'1-1': {'x': 60, 'y': 60}}}
        shelf = {'i': 2, 'w': 1, 'h': 1, 'k': '1x1', 'cat': 0, 'lv': 10, 'dir': 0}
        for slot in range(5):
            with self.subTest(slot=slot):
                self.assertEqual(export_game(data, 1, 1, [shelf], [], {'slot': slot})['nSlotIndex'], slot)
        self.assertEqual(export_game(data, 1, 1, [shelf], [], {})['nSlotIndex'], 2)
        for slot in (-1, 5, 2.5):
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, '0–4'):
                export_game(data, 1, 1, [shelf], [], {'slot': slot})

    @unittest.skipUnless(importlib.util.find_spec('ortools'),'OR-Tools not installed')
    def test_joint(self):
        g=[[2,0,3],[0,0,0]]
        status,r=solve_joint(g,[2]+[0]*8,SALES,60,10,1,lambda r:None,threading.Event(),lambda s:None,
                             upgrade_gold=UPGRADE_GOLD)
        self.assertEqual(status,'OPTIMAL');self.assertEqual(r['avgLevel'],10);self.assertEqual(r['capacity'][0],10)
    @unittest.skipUnless(importlib.util.find_spec('ortools'),'OR-Tools not installed')
    def test_joint_nonlinear(self):
        g=[[2,0,3],[1,0,1]]
        status,r=solve_joint(g,[30]+[0]*8,SALES,60,10,1,lambda r:None,threading.Event(),lambda s:None,
                             upgrade_gold=UPGRADE_GOLD)
        self.assertEqual(status,'OPTIMAL');self.assertEqual(r['avgLevel'],20);self.assertEqual(r['capacity'][0],30)

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_first_shop_needs_no_barriers_even_when_stopped(self):
        grid = D['maps']['1-1']
        demands = D['demand']['1-1']['peak']
        stop = threading.Event()
        reports = []

        def report(result):
            reports.append(result)
            if result['upgradeGold'] == 2 * UPGRADE_GOLD[9]:
                stop.set()

        status, result = solve_joint(grid, demands, SALES, 60, 1, 1, report, stop, lambda _: None,
                                     upgrade_gold=UPGRADE_GOLD)
        self.assertTrue(stop.is_set())
        self.assertIn(status, ('STOPPED', 'OPTIMAL'))
        self.assertEqual(result['blocks'], [])
        self.assertEqual(reports[-2]['blocks'], [])
        preset = export_game(D, 1, 1, result['shelves'], result['blocks'], {})
        self.assertNotIn(BARRIER_TEMPLATE, [doodad['nTemplateID'] for doodad in preset['doodadLayoutDataList']])

    def test_one_barrier_can_protect_demand_on_all_shortest_paths(self):
        grid = [[2, 0, 0], [0, 0, 0], [0, 0, 3]]
        shelf = dict(i=1, w=1, h=1, k='1x1', cat=0, dir=2, lv=10)
        path = [0, 3, 4, 5, 8]
        demands = [10] + [0] * 8
        height, width, _, _, adj, _, _ = graph(grid)
        service = list(shelf_service(height, width, [shelf], SALES, None, NO_GEMS))

        def usable(candidate, choices):
            if not candidate:
                return False
            try:
                path_service(candidate, choices, service, demands)
            except ValueError:
                return False
            return True

        with self.assertRaisesRegex(ValueError, '等长路线'):
            validate_result(grid, path, [shelf], [], demands, SALES, 60)
        cleaned_path, barriers = trim_barriers(adj, path, {1}, usable)
        self.assertEqual(len(barriers), 1)
        _, supply = validate_result(grid, cleaned_path, [shelf], barriers, demands, SALES, 60)
        self.assertEqual(supply[0], 10)

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_one_customer_can_buy_from_four_shelves(self):
        grid = [[2, 0, 0, 3], [0, 0, 0, 0]]
        status, result = solve_joint(grid, [100] + [0] * 8, SALES, 20, 10, 1,
                                     lambda result: None, threading.Event(), lambda solver: None,
                                     upgrade_gold=UPGRADE_GOLD)
        self.assertEqual(status, 'OPTIMAL')
        self.assertEqual(result['capacity'][0], 100)
        self.assertEqual(sorted(shelf['lv'] for shelf in result['shelves']), [10, 20, 20, 20])

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_gold_objective_allows_wide_level_gap(self):
        # The cheap shelf only needs to satisfy its own category.
        grid = [[2, 0, 3], [0, 1, 0]]
        status, result = solve_joint(grid, [60, 10] + [0] * 7, SALES, 60, 6, 1,
                                     lambda result: None, threading.Event(), lambda solver: None,
                                     upgrade_gold=UPGRADE_GOLD)
        self.assertEqual(status, 'OPTIMAL')
        self.assertEqual(sorted(shelf['lv'] for shelf in result['shelves']), [10, 30])
        expected = sum(row['gold'] for row in D['shelfLevels'][:9]) + sum(
            row['gold'] for row in D['shelfLevels'][:29])
        self.assertEqual(result['upgradeGold'], expected)

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_continued_solve_preserves_incumbent_on_stop_and_can_improve_it(self):
        grid = [[2, 0, 3], [0, 0, 0]]
        desired = [20] + [0] * 8
        shelf = dict(i=4, w=1, h=1, k='1x1', cat=0, dir=0, lv=20)
        incumbent = dict(path=[0, 1, 2], shelves=[shelf], blocks=[])
        reports = []
        stop = threading.Event()
        stop.set()
        status, result = solve_joint(grid, desired, SALES, 60, 1, 1, reports.append, stop,
                                     lambda _: None, upgrade_gold=UPGRADE_GOLD, incumbent=incumbent, search_round=1)
        self.assertEqual(status, 'STOPPED')
        self.assertEqual(result['upgradeGold'], UPGRADE_GOLD[19])
        self.assertEqual(result['shelves'], [shelf])
        stop.clear()
        reports.clear()
        status, result = solve_joint(grid, desired, SALES, 60, 1, 1, reports.append, stop,
                                     lambda _: None, upgrade_gold=UPGRADE_GOLD, incumbent=incumbent, search_round=2)
        self.assertEqual(reports[0]['upgradeGold'], UPGRADE_GOLD[19])
        self.assertEqual(status, 'OPTIMAL')
        self.assertEqual(result['upgradeGold'], 2 * UPGRADE_GOLD[9])

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_joint_search_improves_a_feasible_fixed_route(self):
        grid = [[2, 0, 3], [0, 0, 0]]
        longer_route = [0, 3, 4, 5, 2]
        reports = []
        with patch('src.solver.detour_route', return_value=longer_route):
            status, result = solve_joint(grid, [20] + [0] * 8, SALES, 60, 6, 1,
                                         reports.append, threading.Event(), lambda solver: None,
                                         longer_route, upgrade_gold=UPGRADE_GOLD)
        self.assertEqual(reports[0]['path'], longer_route)
        self.assertGreater(reports[0]['upgradeGold'], result['upgradeGold'])
        self.assertEqual(status, 'OPTIMAL')
        self.assertEqual(result['path'], [0, 1, 2])
        self.assertEqual(result['upgradeGold'], 2 * UPGRADE_GOLD[9])

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_large_map_reports_fixed_route_incumbent_before_joint_proof(self):
        grid = [[2, 3] + [1] * 18, [0, 0] + [1] * 18, [1] * 20] + [[0] * 20 for _ in range(8)]
        reports = []
        with patch('src.solver.solve_fixed_route', wraps=solve_fixed_route) as fixed:
            status, result = solve_joint(grid, [20] + [0] * 8, SALES, 10, 6, 1, reports.append,
                                         threading.Event(), lambda _: None, upgrade_gold=UPGRADE_GOLD)
        fixed.assert_called_once()
        self.assertFalse(reports[0]['optimal'])
        self.assertEqual(reports[0]['capacity'][0], 20)
        self.assertEqual(status, 'OPTIMAL')
        self.assertTrue(result['optimal'])
        self.assertEqual(result['upgradeGold'], 2 * UPGRADE_GOLD[9])

    @unittest.skipUnless(importlib.util.find_spec('ortools'), 'OR-Tools not installed')
    def test_cancel_during_solver_registration(self):
        from ortools.sat.python import cp_model
        grid = [[2, 0, 3], [1, 0, 1]]
        stop = threading.Event()
        with patch.object(cp_model.CpSolver, 'Solve', side_effect=AssertionError('solver started after cancellation')):
            for budget in (1, 5):
                stop.clear()
                self.assertEqual(solve_joint(grid, [30] + [0] * 8, SALES, 60, budget, 1,
                                             lambda result: None, stop, lambda solver: stop.set(),
                                             upgrade_gold=UPGRADE_GOLD),
                                 ('STOPPED', None))
if __name__=='__main__':unittest.main()

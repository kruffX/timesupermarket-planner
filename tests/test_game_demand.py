import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from src.game_demand import MAX_PRAISE_THRESHOLD, demand_profile, demands_at_experience, peak_demands
from src.import_settings import build_data, open_settings, read_challenges
from src.paths import PROJECT_ROOT, maps_path


D = json.loads(maps_path().read_text(encoding='utf-8'))


class GameDemandTests(unittest.TestCase):
    def test_shop_list_excludes_editor_scenes_and_levels_follow_the_tables(self):
        with TemporaryDirectory() as directory, ZipFile(PROJECT_ROOT / 'data' / 'Settings.zip') as source:
            path = Path(directory) / 'settings.zip'
            with ZipFile(path, 'w') as archive:
                archive.writestr('Normal/SceneList.tab', 'nSceneID\n10\n')
                archive.writestr('Normal/Scene/999/buildConstData.json', '{}')
                for name in source.namelist():
                    relative = name.removeprefix('Settings/')
                    if relative == 'Normal/SceneList.tab':
                        continue
                    if relative.startswith('Normal/Scene/') and not relative.startswith('Normal/Scene/1/'):
                        continue
                    content = source.read(name)
                    if relative.endswith('buildConstData.json'):
                        build = json.loads(content)
                        build['data'] = build['data'][:1]
                        content = json.dumps(build)
                    elif relative.endswith('sceneConstDataList.tab'):
                        content = b'\n'.join(content.splitlines()[:2])
                    elif relative.endswith('customerConstData.tab'):
                        content = b'\n'.join(content.splitlines()[:3])
                    archive.writestr(relative.replace('Scene/1/', 'Scene/10/'), content)
            with open_settings(path) as (read, shops):
                data = build_data(read, shops)
            self.assertEqual(list(data['maps']), ['10-1'])
            self.assertEqual(list(data['demand']), ['10-1'])
            self.assertEqual(list(data['challenges']), ['10'])

    def test_bundled_settings_include_both_game_modes(self):
        with open_settings(PROJECT_ROOT / 'data' / 'Settings.zip') as (read, shops):
            data = build_data(read, shops)
        self.assertEqual(len(data['maps']), 104)
        self.assertEqual(data['demand'].keys(), data['maps'].keys())
        self.assertEqual(sum(map(len, data['challenges'].values())), 255)
        self.assertEqual(data['demand']['8-1']['peak'][3:5], [475, 475])
        self.assertEqual(data['challenges']['8']['1030-5']['peak'][4], 25000)

    def test_challenge_targets_use_the_selected_stars_and_float32_truncation(self):
        table = (
            'nSpecialGuestID\tnLevel\tnUnlockLevel\tNeedGoods_Type\tNeedGoods_Count\tNeedGoods_Coefficient\n'
            '1001\t1\t8\t水果,饮料\t600\t0.1\n'
            '1001\t4\t8\t水果,蔬菜\t600\t0.78\n'
        ).encode('utf-8')
        files = {f'Scene/{shop}/SpecialGuestData.tab': table for shop in range(1, 8)}
        npc = {'1001': {'strTemplateName': '测试顾客'}}
        challenges = read_challenges(files.__getitem__, npc, range(1, 8))
        self.assertEqual(len(challenges), 7)
        self.assertEqual(challenges['1']['1001-1']['peak'], [60, 60] + [0] * 7)
        self.assertEqual(challenges['1']['1001-4']['peak'], [467, 0, 467] + [0] * 6)
        self.assertEqual(challenges['1']['1001-4']['unlockLevel'], 8)
        del files['Scene/7/SpecialGuestData.tab']
        self.assertEqual(len(read_challenges(files.__getitem__, npc, range(1, 8))), 6)

    def test_peak_targets_on_all_maps(self):
        self.assertEqual(D['demand'].keys(), D['maps'].keys())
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

    def test_experience_interpolates_ceiled_per_customer_values_with_unity_rounding(self):
        entry = {'values': [19, 0, 100], 'buyers': [2, 0, 1]}
        profile = demand_profile(entry, None, 8, 1)
        self.assertEqual(profile['ceiling'], [10, 0, 100])
        self.assertEqual(demands_at_experience(profile, 0), [7, 0, 66])
        self.assertEqual(demands_at_experience(profile, 1), [7, 0, 71])
        self.assertEqual(demands_at_experience(profile, 3), [9, 0, 83])
        self.assertEqual(demands_at_experience(profile, 7), [11, 0, 105])
        with self.assertRaises(ValueError):
            demands_at_experience(profile, 8)

    def test_max_reputation_uses_the_game_internal_threshold(self):
        profile = demand_profile({'values': [10], 'buyers': [1]}, None, -1, 1)
        self.assertTrue(profile['capped'])
        self.assertEqual(profile['threshold'], MAX_PRAISE_THRESHOLD)
        self.assertEqual(demands_at_experience(profile, MAX_PRAISE_THRESHOLD - 1), [11])

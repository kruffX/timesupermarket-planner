from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.game_export import PLANNER_FIELDS, export_game, import_game
from src.game_save import PresetSlotOccupied, save_game_preset


class GamePresetTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            'maps': {'5-1': [[2] + [0] * 7 + [3]] + [[0] * 9 for _ in range(3)]},
            'coords': {'5-1': {'x': 59, 'y': 60}},
            'demand': {'5-1': {'experience': {'threshold': 100}}},
            'gems': {
                'facet': [{'id': 9101, 'value': 2}, {'id': 9102, 'value': 4}],
                'capacity': [{'id': 9201, 'value': 200}],
                'sell': [{'id': 9301, 'value': 2}],
            },
        }
        self.items = [
            dict(i=10, w=1, h=1, k='1x1', cat=0, dir=3, lv=10),
            dict(i=12, w=2, h=1, k='1x2', cat=3, dir=2, lv=20),
            dict(i=14, w=1, h=2, k='1x2', cat=4, dir=1, lv=30),
            dict(i=15, w=2, h=2, k='2x2', cat=8, dir=0, lv=60),
        ]
        self.blocks = [35]
        self.context = {'demands': [20] + [0] * 8, 'praiseExp': 33}
        self.gems = {'facet': 9101, 'capacity': 9201, 'sell': 9301}
        config = dict(slot=4, name='回读测试', gems=self.gems, planner=self.context)
        self.preset = export_game(self.data, 5, 1, self.items, self.blocks, config)

    def test_round_trip_restores_geometry_gems_slot_and_targets(self):
        for shelf in self.preset['doodadLayoutDataList'][:len(self.items)]:
            self.assertEqual((shelf['nGemID_MultiFacet'], shelf['nGemID_Capacity'], shelf['nGemID_SellCount']),
                             (9101, 9201, 9301))
        result = import_game(self.data, self.preset)
        self.assertEqual((result['shop'], result['level'], result['slot'], result['name']), (5, 1, 4, '回读测试'))
        self.assertEqual(result['items'], self.items)
        self.assertEqual(result['blocks'], self.blocks)
        self.assertEqual(result['gems'], self.gems)
        for key, value in self.context.items():
            self.assertEqual(result[key], value)

    def test_accepts_recognizable_older_planner_preset(self):
        del self.preset[PLANNER_FIELDS]
        result = import_game(self.data, self.preset)
        self.assertEqual(result['items'], self.items)
        self.assertNotIn('demands', result)
        self.assertNotIn('praiseExp', result)

    def test_challenge_preset_uses_the_base_game_format_and_keeps_its_own_targets(self):
        challenge = dict(self.data, mode='challenge', challenges={'5': {'1001-1': {}}})
        demands = [90] + [0] * 8
        preset = export_game(challenge, 5, 1, self.items, self.blocks, {
            'gems': self.gems, 'planner': {'challenge': '1001-1', 'demands': demands},
        })
        self.assertEqual(preset['szModID'], '')
        self.assertEqual(preset['doodadLayoutDataList'], self.preset['doodadLayoutDataList'])
        restored = import_game(challenge, preset)
        self.assertEqual((restored['challenge'], restored['demands']), ('1001-1', demands))
        for data, other_mode_preset in ((self.data, preset), (challenge, self.preset)):
            with self.subTest(mode=data.get('mode', 'normal')):
                restored = import_game(data, other_mode_preset)
                self.assertEqual(restored['items'], self.items)
                self.assertNotIn('challenge', restored)
                self.assertNotIn('demands', restored)

    def test_direct_export_checks_occupied_slot_and_backs_up_the_confirmed_version(self):
        with TemporaryDirectory() as directory:
            game_dir = Path(directory).resolve()
            scene = game_dir / 'UserData' / 'Current' / 'Normal' / 'scene_5'
            (scene / 'layout').mkdir(parents=True)
            result = save_game_preset(game_dir, self.preset)
            path = game_dir / result['file']
            self.assertEqual(path, scene / 'layout' / 'layout_4.json')
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), self.preset)
            self.assertIsNone(result['backup'])

            replacement = dict(self.preset, szName='新预设')
            with self.assertRaises(PresetSlotOccupied) as first_notice:
                save_game_preset(game_dir, replacement)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), self.preset)
            self.assertFalse(path.with_suffix('.json.bak').exists())

            changed = dict(self.preset, szName='游戏内刚保存的预设')
            path.write_text(json.dumps(changed), encoding='utf-8')
            with self.assertRaises(PresetSlotOccupied) as second_notice:
                save_game_preset(game_dir, replacement, overwrite_token=first_notice.exception.overwrite_token)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), changed)
            self.assertFalse(path.with_suffix('.json.bak').exists())

            result = save_game_preset(game_dir, replacement, overwrite_token=second_notice.exception.overwrite_token)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), replacement)
            self.assertEqual(json.loads((game_dir / result['backup']).read_text(encoding='utf-8')), changed)

    def test_missing_scene_and_layout_are_reported_and_left_for_the_user(self):
        with TemporaryDirectory() as directory:
            game_dir = Path(directory).resolve()
            normal = game_dir / 'UserData' / 'Current' / 'Normal'
            normal.mkdir(parents=True)
            scene = normal / 'scene_5'
            for missing in (scene, scene / 'layout'):
                with self.subTest(missing=missing):
                    with self.assertRaises(ValueError) as error:
                        save_game_preset(game_dir, self.preset)
                    self.assertIn(f'「{missing}」', str(error.exception))
                    self.assertFalse(missing.exists())
                    missing.mkdir()
            result = save_game_preset(game_dir, self.preset)
            self.assertTrue((game_dir / result['file']).is_file())

    def test_rejects_foreign_presets_invalid_grades_and_mixed_gems(self):
        foreign = deepcopy(self.preset)
        del foreign[PLANNER_FIELDS]
        foreign['szDesc'] = '游戏内保存'
        invalid_level = deepcopy(self.preset)
        invalid_level['doodadLayoutDataList'][0]['nLevel'] = 11
        mixed = deepcopy(self.preset)
        mixed['doodadLayoutDataList'][1]['nGemID_MultiFacet'] = 9102
        wrong_slot = deepcopy(self.preset)
        wrong_slot['doodadLayoutDataList'][0]['nGemID_SellCount'] = 9101
        overlap = deepcopy(self.preset)
        overlap['doodadLayoutDataList'].append(overlap['doodadLayoutDataList'][0])
        for preset in (foreign, invalid_level, mixed, wrong_slot, overlap):
            with self.subTest(preset=preset), self.assertRaisesRegex(ValueError, '只能导入本系统'):
                import_game(self.data, preset)

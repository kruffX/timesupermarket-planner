import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.server_config import DEFAULT_SETTINGS, load_server_settings


class ServerConfigTests(unittest.TestCase):
    def test_first_run_writes_defaults_even_with_command_line_overrides(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / 'settings.json'
            settings = load_server_settings(config, mode='challenge', port=8766, open_browser=False)
            self.assertEqual(json.loads(config.read_text(encoding='utf-8')), DEFAULT_SETTINGS)
            self.assertEqual(settings['mode'], 'challenge')
            self.assertEqual(settings['port'], 8766)
            self.assertFalse(settings['open_browser'])
            self.assertIsNone(settings['game_dir'])

    def test_command_line_overrides_file_and_missing_keys_use_defaults(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / 'settings.json'
            config.write_text(json.dumps({'host': '::1', 'port': 8877, 'game_dir': '游戏目录',
                                          'open_browser': False}), encoding='utf-8')
            settings = load_server_settings(config, port=0)
            self.assertEqual(settings['port'], 0)
            self.assertEqual(str(settings['host']), '::1')
            self.assertEqual(settings['mode'], 'normal')
            self.assertFalse(settings['open_browser'])
            self.assertEqual(settings['game_dir'], Path(directory).resolve() / '游戏目录')
            self.assertIsNone(load_server_settings(config, game_dir='')['game_dir'])

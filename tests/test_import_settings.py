import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ImportSettingsTests(unittest.TestCase):
    def test_zip_import_needs_no_math_lcm(self):
        project = Path(__file__).resolve().parents[1]
        program = '''
import math
import runpy
import sys

if hasattr(math, 'lcm'):
    del math.lcm
sys.argv = ['import_settings.py', 'data/Settings.zip', '--output-dir', sys.argv[1]]
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        with tempfile.TemporaryDirectory() as output:
            result = subprocess.run([sys.executable, '-c', program, output], cwd=project,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads((Path(output) / 'maps.json').read_text(encoding='utf-8'))
            self.assertEqual(len(data['maps']), 91)
            self.assertEqual(data['demand']['2-3']['peak'], [0, 330, 275, 165, 0, 0, 0, 0, 0])

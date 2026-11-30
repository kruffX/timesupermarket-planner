"""Paths for generated data and the legacy project-root cache."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_DATA_DIR = PROJECT_ROOT / 'data' / 'local'


def maps_path():
    local = LOCAL_DATA_DIR / 'maps.json'
    legacy = PROJECT_ROOT / 'maps.json'
    return legacy if not local.exists() and legacy.is_file() else local

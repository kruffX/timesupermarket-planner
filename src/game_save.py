"""Write a validated preset to the game's Normal save."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from .game_export import preset_slot


class PresetSlotOccupied(Exception):
    def __init__(self, slot, overwrite_token):
        super().__init__(f'槽位 {slot} 已有预设。覆盖时会把原文件备份为 .bak。')
        self.overwrite_token = overwrite_token


def _replace_file(path, contents):
    file = NamedTemporaryFile('wb', dir=path.parent, prefix='.preset-', delete=False)
    pending = Path(file.name)
    try:
        with file:
            file.write(contents)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def save_game_preset(game_dir, preset, *, overwrite_token=None):
    shop = preset['nSceneID']
    if type(shop) is not int or shop < 1:
        raise ValueError('店铺编号无效')
    slot = preset_slot(preset['nSlotIndex'])
    game_dir = game_dir.resolve()
    scene = game_dir / 'UserData' / 'Current' / 'Normal' / f'scene_{shop}'
    if not scene.is_dir():
        raise ValueError(f'找不到店铺目录「{scene}」。请检查游戏目录，或手动新建该店铺目录后重试。')
    layout = scene / 'layout'
    if layout.resolve() != layout:
        raise ValueError(f'预设目录包含链接，请检查「{layout}」。')
    if not layout.is_dir():
        raise ValueError(f'找不到布局目录「{layout}」。请手动新建该目录后重试。')
    target = layout / f'layout_{slot}.json'
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError(f'预设文件路径无效「{target}」。')

    backup = None
    contents = json.dumps(preset, ensure_ascii=False, indent=2).encode('utf-8')
    if target.is_file():
        previous = target.read_bytes()
        version = sha256(str(target).encode('utf-8') + b'\0' + previous).hexdigest()
        if overwrite_token != version:
            raise PresetSlotOccupied(slot, version)
        backup = target.with_suffix('.json.bak')
        _replace_file(backup, previous)
    _replace_file(target, contents)
    return {'file': str(target.relative_to(game_dir)),
            'backup': str(backup.relative_to(game_dir)) if backup else None}

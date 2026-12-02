"""Write a validated preset to the game's Normal save."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .game_export import preset_slot


def _replace_file(path, contents):
    file = NamedTemporaryFile('wb', dir=path.parent, prefix='.preset-', delete=False)
    pending = Path(file.name)
    try:
        with file:
            file.write(contents)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def save_game_preset(game_dir, preset):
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
    layout.mkdir(exist_ok=True)
    target = layout / f'layout_{slot}.json'
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError(f'预设文件路径无效「{target}」。')

    backup = None
    contents = json.dumps(preset, ensure_ascii=False, indent=2).encode('utf-8')
    if target.is_file():
        backup = target.with_suffix('.json.bak')
        _replace_file(backup, target.read_bytes())
    _replace_file(target, contents)
    return {'file': str(target.relative_to(game_dir)),
            'backup': str(backup.relative_to(game_dir)) if backup else None}

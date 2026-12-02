"""Load and validate the settings for the local planner service."""
import json
from ipaddress import ip_address
from pathlib import Path

from .paths import PROJECT_ROOT

SETTINGS_PATH = PROJECT_ROOT / 'settings.json'
MODE_NAMES = {'normal': '普通', 'challenge': '挑战'}
DEFAULT_SETTINGS = {
    'game_dir': '',
    'host': '127.0.0.1',
    'port': 8765,
    'mode': 'normal',
    'open_browser': True,
}


def load_server_settings(path, **overrides):
    try:
        config = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        try:
            with path.open('x', encoding='utf-8') as file:
                json.dump(DEFAULT_SETTINGS, file, indent=2)
                file.write('\n')
        except FileExistsError:
            config = json.loads(path.read_text(encoding='utf-8-sig'))
        else:
            config = {}
    if not isinstance(config, dict):
        raise ValueError(f'{path} 必须包含一个 JSON 对象')

    settings = {
        key: overrides[key] if overrides.get(key) is not None else config.get(key, default)
        for key, default in DEFAULT_SETTINGS.items()
    }
    host = settings['host']
    if not isinstance(host, str) or '%' in host:
        raise ValueError('host 须为 IPv4 或 IPv6 地址')
    try:
        settings['host'] = ip_address(host)
    except ValueError as error:
        raise ValueError('host 须为 IPv4 或 IPv6 地址') from error
    port = settings['port']
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('port 须为 0–65535 的整数')
    if settings['mode'] not in tuple(MODE_NAMES):
        raise ValueError('mode 须为 normal 或 challenge')
    if type(settings['open_browser']) is not bool:
        raise ValueError('open_browser 须为 true 或 false')
    game_dir = settings['game_dir']
    if not isinstance(game_dir, str) or '\0' in game_dir:
        raise ValueError('game_dir 须为游戏目录路径或空字符串')
    if game_dir:
        base = Path.cwd() if overrides.get('game_dir') is not None else path.parent
        settings['game_dir'] = (base / Path(game_dir).expanduser()).resolve()
    else:
        settings['game_dir'] = None
    return settings

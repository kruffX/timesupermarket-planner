"""Convert a validated editor layout to the game's scene preset format."""
import time

from .shelf_gems import NO_GEMS, resolve_gems
from .solver import bfs, graph, layout_occupancy

GAME_DIRECTIONS = (1, 2, 3, 0)
BARRIER_TEMPLATE = 20030
PRESET_SLOT_COUNT = 5
CELL_ORDER = {
    (1, 1): ((0, 0),),
    (2, 1): ((0, 1), (0, 0)),
    (1, 2): ((1, 0), (0, 0)),
    (2, 2): ((1, 1), (1, 0), (0, 0), (0, 1)),
}


def preset_doodad(template_id, level, direction, positions, coord, gems=NO_GEMS):
    cells = [{'x': coord['x'] - row, 'y': coord['y'] - col} for row, col in positions]
    anchor = cells[0]
    x, y = anchor['x'], anchor['y']
    return {
        'nTemplateID': template_id,
        'nLevel': level,
        'eDirection': direction,
        'cellPositions': cells,
        'worldPos': {'x': (x - y) * .5, 'y': (x + y + 1) * .25},
        'nGemID_MultiFacet': gems.facet_id,
        'nGemID_Capacity': gems.capacity_id,
        'nGemID_SellCount': gems.sell_id,
    }


def export_game(data, shop, level, items, blocks, config):
    if not isinstance(config, dict):
        raise ValueError('预设配置无效')
    slot = config.get('slot', 2)
    if type(slot) is not int or not 0 <= slot < PRESET_SLOT_COUNT:
        raise ValueError(f'槽位索引须为 0–{PRESET_SLOT_COUNT - 1} 的整数')

    key = f'{shop}-{level}'
    grid = data['maps'][key]
    height, width, flat, _, neighbors, start, finish = graph(grid)
    coord = data['coords'][key]
    gems = resolve_gems(data.get('gems', {}), config.get('gems'))
    used = layout_occupancy(height, width, flat, items, blocks)
    if not bfs(neighbors, start, finish, used):
        raise ValueError('导出布局堵死通道')
    if not items:
        raise ValueError('游戏预设至少需要一件货架')

    doodads = []
    for shelf in items:
        row, col = divmod(shelf['i'], width)
        offsets = CELL_ORDER[shelf['w'], shelf['h']]
        cells = [(row + dr, col + dc) for dr, dc in offsets]
        doodads.append(preset_doodad(shelf['cat'] + 1, shelf.get('lv', 10),
                                     GAME_DIRECTIONS[shelf['dir']], cells, coord, gems))
    doodads.extend(preset_doodad(BARRIER_TEMPLATE, 1, 3, [divmod(index, width)], coord) for index in blocks)
    return {
        'nVersion': 1,
        'szModID': '',
        'nSlotIndex': slot,
        'szName': str(config.get('name') or f'{shop}店{level}口碑'),
        'szDesc': '设计需求 / 货架布局',
        'szIconPath': 'icon/室内装饰/20030',
        'nSceneID': shop,
        'nScenePraise': level,
        'nCreateTime': int(time.time()),
        'doodadLayoutDataList': doodads,
    }

"""Translate between editor layouts and the game's scene preset format."""
import time

from .shelf_gems import NO_GEMS, resolve_gems
from .solver import SIZES, bfs, graph, layout_occupancy

GAME_DIRECTIONS = (1, 2, 3, 0)
BARRIER_TEMPLATE = 20030
PRESET_SLOT_COUNT = 5
PLANNER_FIELDS = 'timeSupermarketPlanner'
PRESET_DESCRIPTION = '设计需求 / 货架布局'
PRESET_ICON = 'icon/室内装饰/20030'
IMPORT_HINT = '只能导入本系统导出的游戏预设来查看布局，当前要求十级档货架，各货架对应的宝石槽配置一致。'
GEM_FIELDS = {'facet': 'nGemID_MultiFacet', 'capacity': 'nGemID_Capacity', 'sell': 'nGemID_SellCount'}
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


def gem_ids(gems):
    return {'facet': gems.facet_id, 'capacity': gems.capacity_id, 'sell': gems.sell_id}


def preset_slot(slot):
    if type(slot) is not int or not 0 <= slot < PRESET_SLOT_COUNT:
        raise ValueError(f'槽位索引须为 0–{PRESET_SLOT_COUNT - 1} 的整数')
    return slot


def planner_context(value, profile):
    if not isinstance(value, dict):
        return {}
    result = {}
    demands = value.get('demands')
    if (isinstance(demands, list) and len(demands) == len(SIZES) and
            all(n is None or (type(n) is int and 0 <= n <= 10_000_000) for n in demands)):
        result['demands'] = demands
    experience = value.get('praiseExp')
    if type(experience) is int and profile and 0 <= experience < profile['threshold']:
        result['praiseExp'] = experience
    return result


def preset_context(data, shop, level, value):
    if not isinstance(value, dict):
        return {}
    if data.get('mode') == 'challenge':
        challenge = value.get('challenge')
        if isinstance(challenge, str) and challenge in data['challenges'].get(str(shop), {}):
            return {'challenge': challenge, **planner_context(value, None)}
        return {}
    if 'challenge' in value:
        return {}
    profile = data.get('demand', {}).get(f'{shop}-{level}', {}).get('experience')
    return planner_context(value, profile)


def export_game(data, shop, level, items, blocks, config):
    if not isinstance(config, dict):
        raise ValueError('预设配置无效')
    slot = preset_slot(config.get('slot', 0))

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
    preset = {
        'nVersion': 1,
        'szModID': '',
        'nSlotIndex': slot,
        'szName': str(config.get('name') or f'{shop}店{level}口碑'),
        'szDesc': PRESET_DESCRIPTION,
        'szIconPath': PRESET_ICON,
        'nSceneID': shop,
        'nScenePraise': level,
        'nCreateTime': int(time.time()),
        'doodadLayoutDataList': doodads,
    }
    preset[PLANNER_FIELDS] = {'version': 1, **preset_context(data, shop, level, config.get('planner'))}
    return preset


def import_game(data, preset):
    try:
        return _decode_preset(data, preset)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        raise ValueError(f'{IMPORT_HINT}（{error}）') from error


def _decode_preset(data, preset):
    if (not isinstance(preset, dict) or type(preset.get('nVersion')) is not int or preset['nVersion'] != 1
            or not isinstance(preset.get('doodadLayoutDataList'), list) or preset.get('szModID')):
        raise ValueError('请选择普通模式的第 1 版游戏预设 JSON')
    context = preset.get(PLANNER_FIELDS)
    if context is not None:
        if not isinstance(context, dict) or type(context.get('version')) is not int or context['version'] != 1:
            raise ValueError('工作台预设版本不支持')
    elif preset.get('szDesc') != PRESET_DESCRIPTION or preset.get('szIconPath') != PRESET_ICON:
        raise ValueError('没有找到本系统的预设标记')
    shop, level = preset.get('nSceneID'), preset.get('nScenePraise')
    key = f'{shop}-{level}'
    if type(shop) is not int or type(level) is not int or key not in data['maps']:
        raise ValueError('预设的店铺或口碑在当前 Settings 中不存在')
    slot = preset_slot(preset.get('nSlotIndex'))
    coord = data['coords'][key]
    height, width, flat, _, neighbors, start, finish = graph(data['maps'][key])
    catalog = data.get('gems', {})
    items, blocks = [], []
    gems = None
    for doodad in preset['doodadLayoutDataList']:
        if not isinstance(doodad, dict):
            raise ValueError('预设中有无效的摆件')
        template, direction = doodad.get('nTemplateID'), doodad.get('eDirection')
        if type(template) is not int or (not 1 <= template <= len(SIZES) and template != BARRIER_TEMPLATE):
            raise ValueError('预设含不支持的摆件')
        if type(direction) is not int or direction not in GAME_DIRECTIONS:
            raise ValueError('预设中的摆件方向无效')
        positions = doodad.get('cellPositions')
        if not isinstance(positions, list) or not 1 <= len(positions) <= 4:
            raise ValueError('预设中的摆件占地无效')
        occupied = set()
        for cell in positions:
            if not isinstance(cell, dict) or type(cell.get('x')) is not int or type(cell.get('y')) is not int:
                raise ValueError('预设中的摆件坐标无效')
            row, col = coord['x'] - cell['x'], coord['y'] - cell['y']
            if not (0 <= row < height and 0 <= col < width):
                raise ValueError('预设中的摆件超出地图边界')
            occupied.add((row, col))
        top, left = min(r for r, _ in occupied), min(c for _, c in occupied)
        h, w = max(r for r, _ in occupied) - top + 1, max(c for _, c in occupied) - left + 1
        if len(occupied) != len(positions) or h * w != len(positions):
            raise ValueError('预设中的摆件占地不是完整矩形')
        index = top * width + left
        if template == BARRIER_TEMPLATE:
            if len(positions) != 1 or direction != 3 or doodad.get('nLevel') != 1:
                raise ValueError('预设中的路障规格不符')
            blocks.append(index)
            continue
        loadout = resolve_gems(catalog, {slot: doodad.get(field, 0) for slot, field in GEM_FIELDS.items()})
        if gems is not None and gems != loadout:
            raise ValueError('货架的宝石配置不一致')
        gems = loadout
        category = template - 1
        items.append(dict(i=index, w=w, h=h, k=SIZES[category], cat=category,
                          dir=GAME_DIRECTIONS.index(direction), lv=doodad.get('nLevel')))

    used = layout_occupancy(height, width, flat, items, blocks)
    if not items or not bfs(neighbors, start, finish, used):
        raise ValueError('预设需要至少一件货架和连通的购物路线')
    return dict(shop=shop, level=level, items=items, blocks=blocks, gems=gem_ids(gems),
                slot=slot, name=preset.get('szName') if isinstance(preset.get('szName'), str) else '',
                **preset_context(data, shop, level, context))

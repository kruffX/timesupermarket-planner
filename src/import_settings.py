"""Build local game data from a player's Settings folder or ZIP."""
import argparse
import csv
import io
import json
import zipfile
from collections import Counter
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile

from .game_demand import demand_profile, demands_at_experience, special_guest_demand
from .paths import LOCAL_DATA_DIR, maps_path
from .shelf_gems import gem_catalog
from .solver import NAMES, bfs, graph


@contextmanager
def open_settings(path):
    prefixes = ('Settings/Normal/', 'Normal/', '')
    if path.is_dir():
        for prefix in prefixes:
            source = path / prefix
            if (source / 'NpcTemplate.tab').is_file():
                read = lambda name: (source / name).read_bytes()
                maps = (file.relative_to(source).as_posix() for file in source.glob('Scene/*/buildConstData.json'))
                yield read, shop_ids(read, maps)
                return
    elif path.is_file() and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            for prefix in prefixes:
                if prefix + 'NpcTemplate.tab' in names:
                    read = lambda name: archive.read(prefix + name)
                    maps = (name[len(prefix):] for name in names if name.startswith(prefix))
                    yield read, shop_ids(read, maps)
                    return
    raise ValueError('找不到普通模式的配置。请选择游戏的 Settings 目录或 Settings ZIP。')


def read_table(read, name):
    return list(csv.DictReader(io.StringIO(read(name).decode('utf-8-sig')), delimiter='\t'))


def shop_ids(read, files):
    # The game lists playable shops separately from editor scenes. Older bundles omit this list.
    try:
        rows = read_table(read, 'SceneList.tab')
    except (FileNotFoundError, KeyError):
        ids = []
        for name in files:
            parts = name.split('/')
            if len(parts) == 3 and parts[0] == 'Scene' and parts[2] == 'buildConstData.json':
                ids.append(parts[1])
    else:
        ids = [row['nSceneID'] for row in rows]
    shops = sorted({int(value) for value in ids if value.isdecimal() and int(value) > 0})
    if not shops:
        raise ValueError('配置中没有可用的店铺')
    return shops


def build_shop_maps(build, levels):
    commands_by_level = {level: [] for level in levels}
    for stage in build['data']:
        commands_by_level[stage['nUnlockPraiseLevel']].extend(stage['CommandList'])
    initial = {command['type']: command['Params'] for command in commands_by_level[1]}
    entrance = tuple(initial[301][2:])
    checkout = tuple(initial[303])
    high = {(cell['x'], cell['y']) for cell in build['highPlatformArr']}
    cx, cy = checkout
    cashier_footprint = {(cx + 1, cy), (cx, cy + 1), (cx + 1, cy + 1)}
    floor_by_level = {}
    ground = set()
    for level, commands in commands_by_level.items():
        for command in commands:
            if command['type'] == 101:
                x, y, width, height = command['Params']
                ground.update((r, c) for r in range(x, x + width) for c in range(y, y + height))
        floor_by_level[level] = ground - high - cashier_footprint
    if not ground:
        raise ValueError('地图缺少地面配置')
    # Keep the same matrix coordinates as older saved layouts, including the outdoor door margin.
    outdoor_doors = [tuple(initial[301][:2]), tuple(initial[302][:2])]
    ox = max(x for x, _ in ground.union(outdoor_doors))
    oy = max(y for _, y in ground.union(outdoor_doors))
    min_x = min(x for x, _ in ground)
    min_y = min(y for _, y in ground)

    coords = {'x': ox, 'y': oy, 'checkout': list(checkout)}
    for level, floor in floor_by_level.items():
        if entrance == checkout or not {entrance, checkout} <= floor:
            raise ValueError(f'口碑 {level} 的入口或收银点不在可通行地面')
        tiles = dict.fromkeys(floor, 0)
        tiles[entrance], tiles[checkout] = 2, 3
        grid = [[tiles.get((x, y), 1) for y in range(oy, min_y - 1, -1)]
                for x in range(ox, min_x - 1, -1)]
        _, _, _, _, adj, start, end = graph(grid)
        if not bfs(adj, start, end):
            raise ValueError(f'口碑 {level} 的入口与收银点不连通')
        yield level, grid, coords


def read_challenges(read, npc, shops):
    challenges = {}
    for shop in shops:
        try:
            rows = read_table(read, f'Scene/{shop}/SpecialGuestData.tab')
        except (FileNotFoundError, KeyError):
            continue

        entries = {}
        for row in rows:
            if not row['nSpecialGuestID'].isdigit():
                continue
            guest = int(row['nSpecialGuestID'])
            stars = int(row['nLevel'])
            categories = {name.strip() for name in row['NeedGoods_Type'].split(',')}
            amount = special_guest_demand(int(row['NeedGoods_Count']), float(row['NeedGoods_Coefficient']))
            key = f'{guest}-{stars}'
            if stars < 1 or amount < 1 or categories.difference(NAMES) or key in entries:
                raise ValueError(f'{shop} 店的挑战需求配置无效')
            entries[key] = {
                'guest': guest, 'name': npc[str(guest)]['strTemplateName'], 'stars': stars,
                'unlockLevel': int(row['nUnlockLevel']),
                'peak': [amount if name in categories else 0 for name in NAMES],
            }
        if entries:
            challenges[str(shop)] = entries
    return challenges


def build_data(read, shops):
    npc = {row['nTemplateID']: row for row in read_table(read, 'NpcTemplate.tab')}
    shelves = [
        {'level': int(row['Level']), 'sell': int(row['SellCount']), 'gold': int(row['NeedGold']),
         'capacity': int(row['Capacity']), 'rest': row['RestTime']}
        for row in read_table(read, 'ShelfLevelData/Other.tab')
    ]
    if [row['level'] for row in shelves] != list(range(1, 61)):
        raise ValueError('普通货架等级表须包含 1–60 级')
    data = {'maps': {}, 'coords': {}, 'seeds': {}, 'demand': {}, 'shelfLevels': shelves,
            'gems': gem_catalog(read_table(read, 'ItemTemplate.tab'))}
    for shop in shops:
        scene = f'Scene/{shop}'
        build = json.loads(read(f'{scene}/buildConstData.json'))
        praise = {int(row['praiseLevel']): row for row in read_table(read, f'{scene}/sceneConstDataList.tab')
                  if row['praiseLevel'].isdigit()}
        customers = {int(row['PraiseLevel']): row for row in read_table(read, f'{scene}/customerConstData.tab')
                     if row['PraiseLevel'].isdigit()}
        levels = sorted(praise)
        if not levels or levels != list(range(1, levels[-1] + 1)) or praise.keys() != customers.keys():
            raise ValueError(f'{shop} 店的口碑配置不完整')
        for level, grid, coords in build_shop_maps(build, levels):
            key = f'{shop}-{level}'
            data['maps'][key] = grid
            data['coords'][key] = coords
        counts = Counter()
        previous = None
        for level in levels:
            row = customers[level]
            categories = (row['NeedGoods'] or npc[row['NpcTemplateID']]['NeedGoods']).split(',')
            count = int(row['Count'])
            if count < 0 or any(category not in NAMES for category in categories):
                raise ValueError(f'{shop} 店 {level} 口的顾客人数或品类无效')
            for category in categories:
                counts[category] += count
            totals = [int(row[f'NeedGoodsCount{i}'] or 0) for i in range(1, 10)]
            buyers = [counts[category] for category in NAMES]
            if any(total < 0 or (total and not buyer) for total, buyer in zip(totals, buyers)):
                raise ValueError(f'{shop} 店 {level} 口的需求配置无效')
            entry = {
                'values': totals, 'buyers': buyers,
                'estimated': [ceil(total / buyer) if buyer else 0 for total, buyer in zip(totals, buyers)],
                'fractional': [name for name, total, buyer in zip(NAMES, totals, buyers) if buyer and total % buyer],
                'customer': row['Remark1'], 'count': count,
            }
            row = praise[level]
            profile = demand_profile(entry, previous, int(row['praiseUpgradeExp']),
                                     float(row['praiseUpgradeExpRatio']))
            entry['experience'] = profile
            entry['peak'] = demands_at_experience(profile, profile['threshold'] - 1)
            data['demand'][f'{shop}-{level}'] = entry
            previous = entry
    challenges = read_challenges(read, npc, shops)
    if challenges:
        data['challenges'] = challenges
    return data


def load_settings(path, output_dir=LOCAL_DATA_DIR):
    path, output_dir = Path(path), Path(output_dir)
    with open_settings(path) as (read, shops):
        data = build_data(read, shops)
    output_dir.mkdir(parents=True, exist_ok=True)
    maps_file = output_dir / 'maps.json'
    previous_file = maps_path() if output_dir.resolve() == LOCAL_DATA_DIR else maps_file
    try:
        previous = json.loads(previous_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        previous = None
    if isinstance(previous, dict) and isinstance(previous.get('maps'), dict) and isinstance(previous.get('seeds'), dict):
        for key, seed in previous['seeds'].items():
            if key in data['maps'] and previous['maps'].get(key) == data['maps'][key] and isinstance(seed, list):
                data['seeds'][key] = seed
    with NamedTemporaryFile('w', encoding='utf-8', dir=output_dir, prefix='.maps-', suffix='.tmp', delete=False) as out:
        pending = Path(out.name)
        try:
            json.dump(data, out, ensure_ascii=False, separators=(',', ':'))
            out.close()
            pending.replace(maps_file)
        finally:
            pending.unlink(missing_ok=True)
    with (output_dir / 'demand_estimates.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['店铺','口碑','品类','原始需求','累计购买人数','参考均分','单客需求上界_升口前1经验'])
        for key, entry in data['demand'].items():
            shop, level = key.split('-')
            for row in zip(NAMES, entry['values'], entry['buyers'], entry['estimated'], entry['peak']):
                writer.writerow([shop, level, *row])
    with (output_dir / 'shelf_levels.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(data['shelfLevels'][0]))
        writer.writeheader()
        writer.writerows(data['shelfLevels'])
    print(f'已生成 {len(data["maps"])} 张地图、{len(data["demand"]) * len(NAMES)} 条品类需求和 60 级货架数据。')
    if 'challenges' in data:
        print(f'已导入 {sum(map(len, data["challenges"].values()))} 项特殊顾客挑战。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('settings', type=Path, help='游戏目录、Settings 目录或 Settings ZIP')
    parser.add_argument('--output-dir', type=Path, default=LOCAL_DATA_DIR)
    args = parser.parse_args()
    try:
        load_settings(args.settings, args.output_dir)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as error:
        parser.exit(1, f'导入失败：{error}\n')


if __name__ == '__main__':
    main()

"""Compare the solver against tiny independent enumerations and verify layout validation."""
import json
import random
import threading
from itertools import combinations
from pathlib import Path

from game_export import export_game
from shelf_gems import resolve_gems
from solver import solve_joint, validate_result

DATA = json.loads((Path.cwd() / "maps.json").read_text())
SALES = [row["sell"] for row in DATA["shelfLevels"]]
STOCKS = [row["capacity"] for row in DATA["shelfLevels"]]
UPGRADE_GOLD = [sum(row['gold'] for row in DATA['shelfLevels'][:level - 1]) for level in range(1, 61)]
GRADES = range(10, 61, 10)


def exhaustive(grid, demands, max_level, gems):
    """Enumerate paths and concrete shelves by 2-D coordinate and grade."""
    cells = {(r, c): value for r, row in enumerate(grid) for c, value in enumerate(row)}
    floor = {cell for cell, value in cells.items() if value == 0}
    source = next(cell for cell, value in cells.items() if value == 2)
    target = next(cell for cell, value in cells.items() if value == 3)
    walkable = floor | {source, target}
    steps = [(-1, 0), (0, 1), (1, 0), (0, -1)]
    neighbors = {
        (r, c): {(r + dr, c + dc) for dr, dc in steps} & walkable
        for r, c in walkable
    }

    def paths(path):
        last = path[-1]
        if last == target:
            yield path
        else:
            for cell in neighbors[last] - set(path):
                if not (neighbors[cell] & set(path[:-1])):
                    yield from paths((*path, cell))

    def candidates(path):
        for r, c in sorted(floor - path):
            for cat, demand in enumerate(demands):
                if not demand:
                    continue
                sizes = [(1, 1)] if cat < 3 else [(1, 2), (2, 1)] if cat < 8 else [(2, 2)]
                for h, w in sizes:
                    footprint = {(r + i, c + j) for i in range(h) for j in range(w)}
                    if not footprint <= floor - path:
                        continue
                    sides = [
                        {(r - 1, j) for j in range(c, c + w)},
                        {(i, c + w) for i in range(r, r + h)},
                        {(r + h, j) for j in range(c, c + w)},
                        {(i, c - 1) for i in range(r, r + h)},
                    ]
                    directions = (0, 2) if w > h else (1, 3) if h > w else range(4)
                    corner_cells = {(i, j) for i in (r - 1, r + h) for j in (c - 1, c + w)}
                    if gems.faces >= 4:
                        coverage = [set.union(*sides) | (corner_cells if gems.faces == 8 else set())]
                    elif gems.faces == 2:
                        coverage = [sides[d] | sides[(d + 2) % 4] for d in directions]
                    else:
                        coverage = [sides[d] for d in directions]
                    # Identical occupied cells and contribution are interchangeable
                    # for the optimum. Keep each contact count only once.
                    for contact in {len(side & path) for side in coverage} - {0}:
                        for grade in GRADES:
                            if grade <= max_level:
                                supply = min(contact * (SALES[grade - 1] + gems.sell_bonus),
                                             STOCKS[grade - 1] + gems.capacity_bonus)
                                yield footprint, cat, supply, grade

    best = None
    route_count = 0
    for path in paths((source,)):
        route_count += 1
        options = list(candidates(set(path)))
        for count in range(1, len(floor - set(path)) + 1):
            for shelves in combinations(options, count):
                if len(set().union(*(item[0] for item in shelves))) != sum(len(item[0]) for item in shelves):
                    continue
                capacity = [0] * 9
                for _, cat, contribution, _ in shelves:
                    capacity[cat] += contribution
                if any(a < b for a, b in zip(capacity, demands)):
                    continue
                if any(capacity[cat] - contribution >= demands[cat] for _, cat, contribution, _ in shelves):
                    continue
                gold = sum(UPGRADE_GOLD[item[3] - 1] for item in shelves)
                best = gold if best is None else min(best, gold)
    return best, route_count


def demand(*goods):
    values = [0] * 9
    for cat, count in goods:
        values[cat] = count
    return values


def check_optimum(grid, values, max_level, selection, label):
    gems = resolve_gems(DATA['gems'], selection)
    optimum, routes = exhaustive(grid, values, max_level, gems)
    status, found = solve_joint(grid, values, SALES, max_level, 3, 1,
                                lambda result: None, threading.Event(), lambda solver: None,
                                upgrade_gold=UPGRADE_GOLD, stocks=STOCKS, gems=gems)
    actual = found['upgradeGold'] if found else None
    expected_status = 'INFEASIBLE' if optimum is None else 'OPTIMAL'
    if (status, actual) != (expected_status, optimum):
        raise AssertionError((label, grid, values, max_level, selection, status, actual, optimum))
    return status, actual, routes


def compare_small_maps():
    corridor = [[2, 0, 3], [0, 0, 0]]
    cases = [
        ("one shelf on single floor", [[2, 0, 3], [1, 0, 1]], demand((0, 30)), 30),
        ("adjacent doors", [[2, 3], [0, 0]], demand((0, 20)), 30),
        ("unreachable", [[2, 1, 3], [0, 1, 0]], demand((0, 1)), 30),
        ("zero demand requires a shelf", corridor, demand(), 30),
        ("grade cap", [[2, 0, 3], [1, 0, 1]], demand((0, 11)), 10),
        ("redundant grade-10 shelves disallowed", corridor, demand((0, 60)), 30),
        ("two categories of same size", corridor, demand((0, 19), (1, 11)), 30),
        ("lower gold with higher average level", [[2, 0, 3], [0, 1, 0]], demand((0, 101)), 60),
        ("mixed sizes", corridor, demand((0, 10), (3, 40)), 30),
        ("two competing routes", [[2, 0, 0], [0, 0, 3]], demand((0, 25)), 30),
        ("2x2 long side", [[2, 0, 3], [0, 0, 1], [0, 0, 1]], demand((8, 100)), 30),
        ("expensive grade required alongside a cheap grade", [[2, 0, 3], [0, 1, 0]], demand((0, 180), (1, 10)), 60),
    ]
    gem_cases = [
        ("double face across two aisles", [[2, 0, 0], [0, 0, 0], [3, 0, 0]], demand((0, 31)), 30,
         {'facet': 9101}),
        ("four-face 1x2", [[2, 0, 3], [0, 0, 0]], demand((3, 61)), 40,
         {'facet': 9102, 'sell': 9301}),
        ("eight-face with stock cap", [[2, 0, 3], [1, 0, 1]], demand((0, 400)), 30,
         {'facet': 9103, 'sell': 9309}),
        ("eight-face with increased stock", [[2, 0, 3], [1, 0, 1]], demand((0, 400)), 30,
         {'facet': 9103, 'sell': 9309, 'capacity': 9201}),
    ]
    for label, grid, values, max_level, selection in [(*case, {}) for case in cases] + gem_cases:
        status, actual, routes = check_optimum(grid, values, max_level, selection, label)
        print(f"PASS {label}: {routes} paths, {status}, upgrade gold={actual}")


def compare_generated_maps():
    rng = random.Random(20261201)
    for case in range(64):
        width, height = 3, 2 + case % 2
        cells = [0 if rng.random() < .78 else 1 for _ in range(width * height)]
        entrance, checkout = rng.sample(range(len(cells)), 2)
        cells[entrance], cells[checkout] = 2, 3
        grid = [cells[i:i + width] for i in range(0, len(cells), width)]
        cats = rng.sample(range(9), 2 if case % 3 == 0 else 1)
        values = demand(*[(cat, rng.choice((5, 15, 30, 61, 111, 185, 340, 455))) for cat in cats])
        selection = {'facet': (0, 9101, 9102, 9103)[case % 4], 'sell': (0, 9301, 9309)[case % 3],
                     'capacity': 9201 if case % 5 == 0 else 0}
        check_optimum(grid, values, GRADES[case % len(GRADES)], selection, f'generated map {case}')
    print('PASS 64 generated maps matched independent enumeration')


def probe_validator():
    cases = [
        ("cross-row 1x2", [[2, 0, 3], [1, 0, 0], [0, 1, 1]],
         [{"i": 5, "w": 2, "h": 1, "k": "1x2", "cat": 3, "dir": 0, "lv": 10}],
         [4], demand((3, 10))),
        ("removable shelf", [[2, 0, 3], [0, 1, 0]],
         [{"i": i, "w": 1, "h": 1, "k": "1x1", "cat": 0, "dir": 0, "lv": level}
          for i, level in [(3, 20), (5, 10)]], [], demand((0, 30))),
        ("duplicate block", [[2, 0, 3], [0, 1, 0]],
         [{"i": 3, "w": 1, "h": 1, "k": "1x1", "cat": 0, "dir": 0, "lv": 10}],
         [5, 5], demand((0, 10))),
    ]
    for label, grid, items, blocks, values in cases:
        try:
            validate_result(grid, [0, 1, 2], items, blocks, values, SALES, 60)
        except ValueError:
            print(f"PASS validator rejected {label}")
        else:
            raise AssertionError(f"validator accepted {label}")


def check_export():
    # Dedicated floor fixture isolates coordinate conversion from packing geometry.
    floor = [[2, 0, 0, 0, 0, 3]] + [[0] * 6 for _ in range(4)]
    cases = {
        (1, 1): [(0, 1), (1, 2), (2, 3), (3, 0)],
        (2, 1): [(0, 1), (2, 3)],
        (1, 2): [(1, 2), (3, 0)],
        (2, 2): [(0, 1), (1, 2), (2, 3), (3, 0)],
    }
    offsets = {1: (60, 60), 5: (59, 60), 6: (60, 59)}
    expected_orders = {(1, 1): [(1, 1)], (2, 1): [(1, 2), (1, 1)],
                       (1, 2): [(2, 1), (1, 1)],
                       (2, 2): [(2, 2), (2, 1), (1, 1), (1, 2)]}
    for shop, (x, y) in offsets.items():
        key = f"{shop}-1"
        data = {"maps": {key: floor}, "coords": {key: DATA["coords"][key]}}
        for (w, h), orientations in cases.items():
            cat = 0 if w * h == 1 else 3 if w * h == 2 else 8
            for d, ed in orientations:
                for level in range(10, 61, 10):
                    shelf = dict(i=7, w=w, h=h, k=["1x1", "1x2", "2x2"][w*h//2],
                                 cat=cat, dir=d, lv=level)
                    exported = export_game(data, shop, 1, [shelf], [24], {"slot": 0})
                    item, block = exported["doodadLayoutDataList"]
                    assert (item["nTemplateID"], item["nLevel"], item["eDirection"]) == (cat + 1, level, ed)
                    assert [(x - p["x"], y - p["y"]) for p in item["cellPositions"]] == expected_orders[w, h]
                    head = item["cellPositions"][0]
                    assert item["worldPos"] == {"x": (head["x"] - head["y"]) / 2,
                                                "y": (head["x"] + head["y"] + 1) / 4}
                    assert all(value == 0 for name, value in item.items() if name.startswith("nGemID"))
                    assert (block["nTemplateID"], block["nLevel"], block["eDirection"]) == (20030, 1, 3)
                    assert block["cellPositions"] == [{"x": x - 4, "y": y}]
                    assert exported["nSlotIndex"] == 0
    data = {"maps": {"1-1": floor}, "coords": {"1-1": DATA["coords"]["1-1"]}}
    crossing = dict(i=11, w=2, h=1, k="1x2", cat=3, dir=0, lv=10)
    invalid = [([crossing], []), ([], [24, 24]), ([], [0])]
    for shelves, blocks in invalid:
        try:
            export_game(data, 1, 1, shelves, blocks, {})
        except ValueError:
            continue
        raise AssertionError((shelves, blocks))
    print("PASS 216 export direction/grade/offset combinations and 3 invalid layouts rejected")


if __name__ == "__main__":
    compare_small_maps()
    compare_generated_maps()
    check_export()
    probe_validator()

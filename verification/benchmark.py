"""Compare solvers on the same local maps, single-customer targets, and search budget."""
import argparse
import inspect
import json
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import ortools
from ortools.sat.python import cp_model

PROJECT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--solver-dir', type=Path, default=PROJECT)
    parser.add_argument('--maps', type=Path, default=PROJECT / 'maps.json')
    parser.add_argument('--map', action='append', dest='cases')
    parser.add_argument('--seconds', type=float, default=5)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--facet', type=int, default=0, help='Game item ID for the multi-face slot')
    parser.add_argument('--capacity', type=int, default=0, help='Game item ID for the capacity slot')
    parser.add_argument('--sell', type=int, default=0, help='Game item ID for the sale slot')
    args = parser.parse_args()
    sys.path[:0] = [str(args.solver_dir.resolve()), str(PROJECT)]
    from solver import graph, solve_joint
    from shelf_gems import resolve_gems

    data = json.loads(args.maps.read_text())
    selections = {slot: getattr(args, slot) for slot in ('facet', 'capacity', 'sell')}
    gems = resolve_gems(data.get('gems', {}), selections)
    sales = [row['sell'] for row in data['shelfLevels']]
    stock = [row['capacity'] for row in data['shelfLevels']]
    solver_parameters = inspect.signature(solve_joint).parameters
    supports_gems = 'gems' in solver_parameters
    if any(selections.values()) and not supports_gems:
        parser.error('所选求解器版本不支持宝石')
    options = {'gems': gems, 'stocks': stock} if supports_gems else {}
    upgrade_gold = [sum(row['gold'] for row in data['shelfLevels'][:level - 1]) for level in range(1, 61)]
    if 'upgrade_gold' in solver_parameters:
        options['upgrade_gold'] = upgrade_gold
    cp_model.CpSolver()
    print(json.dumps({'ortools': ortools.__version__, 'solver': str(args.solver_dir),
                      'objective': 'upgrade_gold' if 'upgrade_gold' in solver_parameters else 'avg_level',
                      'seconds': args.seconds, 'workers': args.workers, 'gem_ids': selections}), flush=True)

    for key in args.cases or ('1-1', '2-3', '4-6'):
        grid, demand = data['maps'][key], data['demand'][key]['peak']
        max_sale = sales[59] + gems.sell_bonus
        required = sum((quantity + max_sale - 1) // max_sale for quantity in demand)
        contact_bound = gems.contact_upper_bound(len(graph(grid)[3]))
        for trial in range(1, args.repeats + 1):
            first = None

            def report(result):
                nonlocal first
                if first is None:
                    first = round(result['elapsed'], 4)

            start = time.monotonic()
            if required > contact_bound:
                status, result = 'PRECHECK_INFEASIBLE', None
            else:
                status, result = solve_joint(grid, demand, sales, 60, args.seconds, args.workers, report,
                                             threading.Event(), lambda solver: None,
                                             data.get('seeds', {}).get(key), **options)
            levels = Counter(shelf['lv'] for shelf in result['shelves']) if result else None
            print(json.dumps({'map': key, 'demand': demand, 'trial': trial, 'first_seconds': first,
                              'elapsed_seconds': round(time.monotonic() - start, 4), 'status': status,
                              'avg_level': round(result['avgLevel'], 4) if result else None,
                              'levels': levels, 'upgrade_gold': sum(upgrade_gold[lv-1]*n for lv,n in levels.items())
                              if levels else None}), flush=True)


if __name__ == '__main__':
    main()

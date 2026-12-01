"""Small fixed-route models used to find an incumbent before the joint search."""
from collections import defaultdict
import random
import time


def extend_route(neighbors, route, shortest_path, contact_bound, deadline, stop, seed):
    """Replace short sections while keeping the resulting route chordless."""
    rng = random.Random(seed)
    for _ in range(min(1600, 4 * len(neighbors))):
        if stop.is_set() or time.monotonic() >= deadline or len(route) < 3:
            break
        left = rng.randrange(len(route) - 2)
        right = rng.randint(left + 2, min(left + 7, len(route) - 1))
        start, finish = route[left], route[right]
        retained = route[:left] + route[right + 1:]
        # A new segment cannot touch the old route except at its own endpoints.
        blocked = {cell for previous in retained for cell in neighbors[previous]}
        blocked.update(retained)
        blocked.difference_update((start, finish))
        blocked.add(rng.choice(route[left + 1:right]))
        replacement = shortest_path(neighbors, start, finish, blocked)
        if replacement:
            candidate = route[:left] + replacement + route[right + 1:]
            if contact_bound(candidate) >= contact_bound(route):
                route = candidate
    return route


def fixed_placements(candidates, path):
    """Find each available footprint and its best-facing contact count."""
    path_cells = set(path)
    placements = {}
    for shelf, cells, near in candidates:
        if path_cells.intersection(cells):
            continue
        hits = sum(cell in path_cells for cell in near)
        if not hits:
            continue
        footprint = tuple(cells)
        if footprint not in placements or hits > placements[footprint][2]:
            placements[footprint] = (shelf, cells, hits)
    return list(placements.values())


def route_rank(placements, needed, best_supply):
    # Estimate the demand shortfall with one cheap packing pass. This only orders probes.
    occupied = set()
    capacity = defaultdict(int)
    for shelf, cells, hits in sorted(placements, key=lambda row: (-len(row[1]), -row[2])):
        shape = shelf['k']
        if capacity[shape] < needed[shape] and not occupied.intersection(cells):
            occupied.update(cells)
            capacity[shape] += best_supply[shape, hits]
    return sum(max(0, need - capacity[shape]) for shape, need in needed.items())


def solve_fixed_route(placements, sizes, options, demands, deadline, workers, stop, register_solver, report):
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    cover, groups = defaultdict(list), defaultdict(list)
    selected = []
    for shelf, cells, hits in placements:
        var = model.NewBoolVar(f'place{len(selected)}')
        selected.append((shelf, hits, var))
        groups[shelf['k'], hits].append(var)
        for cell in cells:
            cover[cell].append(var)

    for variables in cover.values():
        model.AddAtMostOne(variables)

    assigned = defaultdict(list)
    allocations = []
    for cat, variants in options.items():
        capacity = []
        for (hits, level), (supply, cost) in variants.items():
            key = (sizes[cat], hits)
            if key not in groups:
                continue
            count = model.NewIntVar(0, min(len(groups[key]), (demands[cat] + supply - 1) // supply),
                                    f'count{cat}_{hits}_{level}')
            assigned[key].append(count)
            allocations.append((cat, hits, level, supply, cost, count))
            capacity.append(supply * count)
        if not capacity:
            return
        model.Add(sum(capacity) >= demands[cat])
    for key, variables in groups.items():
        model.Add(sum(variables) == sum(assigned[key]))
    model.Minimize(sum(cost * count for _, _, _, _, cost, count in allocations))

    class Callback(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            buckets, items = defaultdict(list), defaultdict(list)
            for shelf, hits, var in selected:
                if self.Value(var):
                    buckets[shelf['k'], hits].append(shelf)
            for cat, hits, level, supply, _, count in allocations:
                for _ in range(self.Value(count)):
                    items[cat].append((supply, dict(buckets[sizes[cat], hits].pop(), cat=cat, lv=level)))
            # The joint model requires every shelf to contribute to meeting demand.
            trimmed = []
            for cat, shelves in items.items():
                capacity = sum(supply for supply, _ in shelves)
                for supply, shelf in shelves:
                    if capacity - supply >= demands[cat]:
                        capacity -= supply
                    else:
                        trimmed.append(shelf)
            report(trimmed)
            if stop.is_set():
                self.StopSearch()

    remaining = deadline - time.monotonic()
    if remaining <= 0 or stop.is_set():
        return
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = remaining
    solver.parameters.num_search_workers = min(2, workers)
    register_solver(solver)
    if not stop.is_set():
        status = solver.Solve(model, Callback())
        if status == cp_model.MODEL_INVALID:
            raise ValueError('CP-SAT 固定路径模型未通过校验')

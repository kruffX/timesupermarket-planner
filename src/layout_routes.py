"""Remove barriers while keeping every possible shortest route usable."""
from collections import deque


def shortest_routes(neighbors, start, end, blocked):
    """Return the displayed shortest path and all choices on shortest paths."""
    if start in blocked or end in blocked:
        return None, {}
    distance = {end: 0}
    queue = deque([end])
    while queue:
        cell = queue.popleft()
        if cell == start:
            break
        for near in neighbors[cell]:
            if near not in blocked and near not in distance:
                distance[near] = distance[cell] + 1
                queue.append(near)
    if start not in distance:
        return None, {}

    choices = {}
    reachable = {start}
    queue = deque([start])
    while queue:
        cell = queue.popleft()
        following = tuple(near for near in neighbors[cell] if distance.get(near) == distance[cell] - 1)
        choices[cell] = following
        for near in following:
            if near not in reachable:
                reachable.add(near)
                queue.append(near)

    # Match the editor's BFS ordering by taking its first viable neighbor at each step.
    path = [start]
    while path[-1] != end:
        path.append(choices[path[-1]][0])
    return path, choices


def routes_cover_demand(choices, start, service, demands):
    """Bound each category's supply from below over the shortest path graph."""
    weights = [{} for _ in demands]
    for category, contacts, per_sale, stock in service:
        reachable = contacts.intersection(choices)
        if reachable:
            # Each route visits at most this many contact cells, so these credits never exceed stock.
            units = per_sale if stock is None else min(per_sale, stock // len(reachable))
            for cell in reachable:
                weights[category][cell] = weights[category].get(cell, 0) + units

    for goal, credit in zip(demands, weights):
        if not goal:
            continue
        minimum = {}
        # Choices are ordered by distance from the entrance; their successors appear later.
        for cell, following in reversed(choices.items()):
            minimum[cell] = credit.get(cell, 0) + min((minimum[near] for near in following), default=0)
        if minimum[start] < goal:
            return False
    return True


def trim_barriers(neighbors, path, occupied, usable):
    """Try zero and one barriers, then remove individual barriers while routes stay usable."""
    start, end = path[0], path[-1]

    def routes_with(barriers):
        return shortest_routes(neighbors, start, end, occupied | barriers)

    direct, choices = routes_with(set())
    if usable(direct, choices):
        return direct, []
    # A barrier outside all current shortest paths cannot change any of those paths.
    for cell in sorted(choices.keys() - {start, end}):
        candidate, alternatives = routes_with({cell})
        if usable(candidate, alternatives):
            return candidate, [cell]

    # Blocking the open neighbors of the model's induced path isolates it.
    barriers = {near for cell in path for near in neighbors[cell]} - set(path) - occupied
    changed = True
    while changed:
        changed = False
        for cell in sorted(barriers):
            barriers.remove(cell)
            candidate, alternatives = routes_with(barriers)
            if usable(candidate, alternatives):
                path = candidate
                changed = True
            else:
                barriers.add(cell)
    return path, sorted(barriers)

"""Joint route and shelf placement with minimum shelf upgrade cost.
No OR-Tools import at module load so the editor works without it.
"""
from collections import deque, defaultdict
from fractions import Fraction
from itertools import accumulate
from math import ceil, lcm
import time
from .layout_routes import routes_cover_demand, shortest_routes, trim_barriers
from .shelf_gems import NO_GEMS
from .warm_start import (extend_route, fixed_placements, improve_routes, route_rank, single_face_contact_bound,
                         solve_fixed_route)

NAMES=['水果','饮料','蔬菜','日用','体育','电子','奢侈','服装','电器']
SIZES=['1x1']*3+['1x2']*5+['2x2']
LEVELS=(10,20,30,40,50,60)
SHELF_SHAPES = ((1, 1, '1x1'), (2, 1, '1x2'), (1, 2, '1x2'), (2, 2, '2x2'))


def shelf_upgrade_costs(shelf_levels):
    # Going from level 1 to level n charges the rows for levels 1 through n - 1.
    return [0, *accumulate(row['gold'] for row in shelf_levels[:-1])]


def contact_cost_lines(options):
    """Lower envelope on (supply/contact, gold/contact), with exact coefficients."""
    points = {Fraction(0): Fraction(0)}
    for (contacts, _), (supply, cost) in options.items():
        rate, price = Fraction(supply, contacts), Fraction(cost, contacts)
        points[rate] = min(points.get(rate, price), price)

    hull = []
    for rate, price in sorted(points.items()):
        while len(hull) >= 2:
            x, y = hull[-2]
            u, v = hull[-1]
            if (v - y) * (rate - u) < (price - v) * (u - x):
                break
            hull.pop()
        hull.append((rate, price))

    for (x, y), (u, v) in zip(hull, hull[1:]):
        slope = (v - y) / (u - x)
        if slope > 0:
            discount = slope * x - y
            scale = lcm(slope.denominator, discount.denominator)
            # Every shelf satisfies scale*gold + discount*contacts >= slope*supply.
            yield scale, int(scale * discount), int(scale * slope)


def category_bounds(model, options, variables, contact_count, max_contacts, demand):
    gold = sum(cost * variables[key] for key, (_, cost) in options.items())
    lower_gold = 0
    for scale, discount, rate in contact_cost_lines(options):
        model.Add(scale * gold + discount * contact_count >= rate * demand)
        lower_gold = max(lower_gold, (rate * demand - discount * max_contacts + scale - 1) // scale)
    model.Add(gold >= lower_gold)

    # Allow every contact the best rate below the grade cutoff. Each higher-grade
    # shelf can add at most the largest residual after crediting that base supply.
    grades = sorted({level for _, level in options})
    for cutoff in grades[:-1]:
        low_rate = max(Fraction(supply, contacts) for (contacts, level), (supply, _) in options.items()
                       if level <= cutoff)
        missing = demand - low_rate * max_contacts
        if missing > 0:
            extra = max(supply - low_rate * contacts for (contacts, level), (supply, _) in options.items()
                        if level > cutoff)
            if extra > 0:
                model.Add(sum(n for (_, level), n in variables.items() if level > cutoff) >= ceil(missing / extra))
    return gold, lower_gold


def graph(grid):
    if not grid or not grid[0] or any(len(row) != len(grid[0]) for row in grid):
        raise ValueError('地图必须是非空矩形')
    H,W=len(grid),len(grid[0]);flat=sum(grid,[])
    if (any(type(v) is not int or not 0 <= v <= 3 for v in flat)
            or flat.count(2) != 1 or flat.count(3) != 1):
        raise ValueError('地图格子无效，或入口与收银点不唯一')
    floor=[i for i,v in enumerate(flat) if v!=1]
    adj={i:[r*W+c for r,c in [(i//W-1,i%W),(i//W,i%W+1),(i//W+1,i%W),(i//W,i%W-1)] if 0<=r<H and 0<=c<W and flat[r*W+c]!=1] for i in floor}
    return H,W,flat,floor,adj,flat.index(2),flat.index(3)

def bfs(adj,s,t,blocked=(),unique=False):
    blocked=set(blocked)
    if s in blocked or t in blocked:return None
    q=deque([s]);dist={s:0};par={s:None};ways={s:1}
    while q:
        u=q.popleft()
        if u==t:break
        for v in adj[u]:
            if v in blocked:continue
            if v not in dist:dist[v]=dist[u]+1;par[v]=u;ways[v]=ways[u];q.append(v)
            elif dist[v]==dist[u]+1:ways[v]=min(2,ways[v]+ways[u])
    if t not in dist or (unique and ways[t]!=1):return None
    p=[];u=t
    while u is not None:p.append(u);u=par[u]
    return p[::-1]


def route_contact_bound(path, walkable, gems):
    length = len(path)
    return min(gems.faces * (walkable - length), gems.path_contact_factor * length + 2)


def detour_route(adj, path, gems, deadline, stop):
    """Try induced routes with more potential contacts by blocking cells during BFS."""
    blocked = set()
    for _ in range(12):
        current_bound = route_contact_bound(path, len(adj), gems)
        next_bound, next_path, next_block = current_bound, path, None
        for cell in path[1:-1:max(1, (len(path) - 2) // 16)]:
            if stop.is_set() or time.monotonic() >= deadline:
                return next_path
            candidate = bfs(adj, path[0], path[-1], blocked | {cell})
            if candidate:
                bound = route_contact_bound(candidate, len(adj), gems)
                if bound > next_bound:
                    next_bound, next_path, next_block = bound, candidate, cell
        if next_block is None:
            break
        blocked.add(next_block)
        path = next_path
    return path


def initial_grades(grades, active, demands, contact_bound):
    """Pick a cheap adjacent grade band for an optional fixed-route probe."""
    for index in range(len(grades) - 1):
        band = grades[max(0, index - 1):index + 1]
        needed = 0
        for category, options in active.items():
            rate = max((Fraction(units, contacts) for (contacts, level), (units, _) in options.items()
                        if level in band), default=0)
            if not rate:
                break
            needed += ceil(demands[category] / rate)
        else:
            if needed <= contact_bound:
                return band
    return ()


def footprint(W,a):
    return [a['i']+r*W+c for r in range(a['h']) for c in range(a['w'])]

def side_cells(H,W,a):
    r,c=divmod(a['i'],W);h,w=a['h'],a['w']
    sides=[[(r-1,j) for j in range(c,c+w)],[(i,c+w) for i in range(r,r+h)],[(r+h,j) for j in range(c,c+w)],[(i,c-1) for i in range(r,r+h)]]
    corners=[(i,j) for i in (r-1,r+h) for j in (c-1,c+w)]
    return [[i*W+j for i,j in ar if 0<=i<H and 0<=j<W] for ar in sides+[corners]]

def allowed_dirs(w,h):return [0,2] if w>h else [1,3] if h>w else [0,1,2,3]

def contact_cells(H, W, shelf, faces):
    sides = side_cells(H, W, shelf)
    if faces >= 4:
        return [cell for side in sides[:4 if faces == 4 else 5] for cell in side]
    direction = shelf['dir']
    if faces == 2:
        return sides[direction] + sides[(direction + 2) % 4]
    return sides[direction]


def contacts(H, W, shelf, path, faces=1):
    return sum(cell in path for cell in contact_cells(H, W, shelf, faces))


def candidates(grid,weights,faces=1):
    H,W,flat,floor,adj,s,t=graph(grid);out=[];active={SIZES[k] for k,w in enumerate(weights) if w>0};fs=set(floor)
    for i in floor:
        if flat[i]!=0:continue
        r,c=divmod(i,W)
        for w,h,k in SHELF_SHAPES:
            if k not in active or r+h>H or c+w>W:continue
            a=dict(i=i,w=w,h=h,k=k);cells=footprint(W,a)
            if any(flat[v]!=0 for v in cells):continue
            dirs=allowed_dirs(w,h)
            if faces >= 4:
                dirs = dirs[:1]
            elif faces == 2:
                dirs = [d for d in dirs if d < 2]
            for d in dirs:
                shelf = dict(a, dir=d)
                near = [v for v in contact_cells(H, W, shelf, faces) if v in fs]
                if near:out.append((shelf,cells,near))
    return out


def layout_occupancy(height, width, flat, items, blocks, max_level=60):
    used = set()
    for shelf in items:
        index, category = shelf['i'], shelf['cat']
        w, h, direction, level = shelf['w'], shelf['h'], shelf['dir'], shelf.get('lv', 10)
        if (any(type(value) is not int for value in (index, category, w, h, direction, level))
                or not 0 <= index < height * width or not 0 <= category < len(SIZES)
                or (w, h, shelf['k']) not in SHELF_SHAPES or shelf['k'] != SIZES[category]
                or direction not in allowed_dirs(w, h) or level not in LEVELS or level > max_level):
            raise ValueError('非法货架几何、品类、方向或等级')
        row, col = divmod(index, width)
        if row + h > height or col + w > width:
            raise ValueError('货架超出地图边界')
        cells = footprint(width, shelf)
        if any(flat[cell] != 0 or cell in used for cell in cells):
            raise ValueError('货架重叠或占用固定地形')
        used.update(cells)
    for cell in blocks:
        if type(cell) is not int or not 0 <= cell < len(flat) or flat[cell] != 0 or cell in used:
            raise ValueError('路障重叠或占用固定地形')
        used.add(cell)
    return used


def shelf_service(height, width, items, sales, stocks, gems):
    for shelf in items:
        level = shelf.get('lv', 10) - 1
        stock = stocks[level] + gems.capacity_bonus if stocks else None
        yield (shelf['cat'], set(contact_cells(height, width, shelf, gems.faces)),
               sales[level] + gems.sell_bonus, stock)


def path_service(path, choices, service, demands):
    if not service:
        raise ValueError('求解结果没有货架')
    path_cells = set(path)
    faces, capacity, contributions = [0] * len(SIZES), [0] * len(SIZES), []
    for category, near, per_sale, stock in service:
        count = len(near.intersection(path_cells))
        if not count or not demands[category]:
            raise ValueError('结果含无有效接触或无需求品类的货架')
        supply = count * per_sale if stock is None else min(count * per_sale, stock)
        faces[category] += count
        capacity[category] += supply
        contributions.append((category, supply))
    if any(amount < goal for amount, goal in zip(capacity, demands)):
        raise ValueError('货架未满足各品类的单客需求')
    if any(capacity[category] - supply >= demands[category] for category, supply in contributions):
        raise ValueError('结果含可直接移除的冗余货架')
    if len(choices) > len(path) and not routes_cover_demand(choices, path[0], service, demands):
        raise ValueError('存在无法保证单客供给的等长路线')
    return faces, capacity


def validate_result(grid,path,items,blocks,demands,sales,max_level,*,gems=NO_GEMS,stocks=None):
    height, width, flat, _, adj, start, end = graph(grid)
    used = layout_occupancy(height, width, flat, items, blocks, max_level)
    actual, choices = shortest_routes(adj, start, end, used)
    if not path or any(type(cell) is not int for cell in path) or actual != path:
        raise ValueError('求解路径与实际最短路径不符')
    service = list(shelf_service(height, width, items, sales, stocks, gems))
    return path_service(path, choices, service, demands)


def solve_joint(grid,demands,sales,max_level,seconds,workers,report,stop,register_solver,seed=None,
                *,upgrade_gold,gems=NO_GEMS,stocks=None,incumbent=None,search_round=0):
    from ortools.sat.python import cp_model
    start=time.monotonic();H,W,flat,floor,adj,s,t=graph(grid);K=len(floor)
    if max_level not in LEVELS:raise ValueError('等级上限必须是10的倍数')
    best = None

    def record_result(path, items, blocks):
        nonlocal best
        faces, capacity = validate_result(grid, path, items, blocks, demands, sales, max_level, gems=gems, stocks=stocks)
        cost = sum(upgrade_gold[shelf['lv'] - 1] for shelf in items)
        level_sum = sum(shelf['lv'] for shelf in items)
        best = dict(path=path, shelves=items, blocks=blocks, contacts=faces, capacity=capacity,
                    score=sum(faces), levelSum=level_sum, shelfCount=len(items), avgLevel=level_sum/len(items),
                    upgradeGold=cost, elapsed=time.monotonic()-start, optimal=False)
        report(best)

    if incumbent is not None:
        record_result(incumbent['path'], incumbent['shelves'], incumbent['blocks'])
        seed = best['path']
    if stop.is_set():
        return 'STOPPED', best

    allowed=[lv for lv in LEVELS if lv<=max_level]
    m=cp_model.CpModel();x={i:m.NewBoolVar(f'p{i}') for i in floor};m.Add(x[s]==1);m.Add(x[t]==1)
    ids={v:i for i,v in enumerate(floor)};arcs=[];edge={}
    for u in floor:
        arcs.append((ids[u],ids[u],x[u].Not()))
        for v in adj[u]:
            if u==t or v==s:continue
            e=m.NewBoolVar(f'e{u}_{v}');edge[u,v]=e;arcs.append((ids[u],ids[v],e))
    arcs.append((ids[t],ids[s],1));m.AddCircuit(arcs)
    for u in floor:
        for v in adj[u]:
            if u<v:m.Add(x[u]+x[v]<=1+edge.get((u,v),0)+edge.get((v,u),0))
    cover=defaultdict(list);groups=defaultdict(list);placements=[]
    placements_on_map = candidates(grid, demands, gems.faces)
    for j,(a,cells,near) in enumerate(placements_on_map):
        if stop.is_set():return 'STOPPED',best
        z = m.NewBoolVar(f'z{j}')
        by_count = []
        if len(near) == 1:
            m.AddImplication(z, x[near[0]])
            groups[a['k'], 1].append(z)
        else:
            hits = sum(x[v] for v in near)
            for count in range(1, len(near) + 1):
                selected = m.NewBoolVar(f'hits{j}_{count}')
                m.Add(hits == count).OnlyEnforceIf(selected)
                groups[a['k'], count].append(selected)
                by_count.append(selected)
            m.Add(sum(by_count) == z)
        placements.append((a,z,near,by_count))
        for v in cells:cover[v].append(z)
    for u in floor:
        if cover[u]:m.Add(sum(cover[u])+x[u]<=1)
    # Assign category/level in aggregate, not for every placement: identical geometry is interchangeable.
    # Aggregate identical geometry by category, effective contacts and actual level.
    # Only allow layouts in which no individual shelf can be removed while still meeting its category demand.
    counts={};levels={};used_levels={};category_capacity={}
    max_contacts = gems.contact_upper_bound(K)
    options_by_shape = defaultdict(dict)
    for shape, f in sorted(groups):
        for lv in allowed:
            stock = stocks[lv - 1] if stocks else None
            contribution = gems.supply(sales[lv - 1], stock, f)
            if contribution > 0:
                options_by_shape[shape][f, lv] = (contribution, upgrade_gold[lv - 1])

    active = {k: options_by_shape[SIZES[k]] for k, d in enumerate(demands) if d}
    if not active or any(not options for options in active.values()):
        return 'INFEASIBLE', None
    min_contacts = {k: ceil(demands[k] / max(Fraction(supply, f) for (f, _), (supply, _) in options.items()))
                    for k, options in active.items()}
    total_min_contacts = sum(min_contacts.values())
    if total_min_contacts > max_contacts:
        return 'INFEASIBLE', None

    costs = {}
    for k, options in active.items():
        d = demands[k]
        terms=[];category_vars={}
        for shape, f in sorted(groups):
            if shape != SIZES[k]:continue
            vs=[]
            for lv in allowed:
                if (f, lv) not in options:
                    continue
                contribution, _ = options[f, lv]
                n=m.NewIntVar(0,min(K,(d+contribution-1)//contribution),f'n{k}_{f}_{lv}')
                levels[k,f,lv]=n;category_vars[f,lv]=n;vs.append(n);terms.append(contribution*n)
            counts[k,f]=m.NewIntVar(0,min(K,d),f'n{k}_{f}');m.Add(counts[k,f]==sum(vs))
        max_contribution = max(supply for supply, _ in options.values())
        cap=m.NewIntVar(d,d+max_contribution-1,f'cap{k}');m.Add(cap==sum(terms))
        category_capacity[k] = cap
        for key, n in category_vars.items():
            contribution, _ = options[key]
            use=m.NewBoolVar('used_'+n.Name());m.Add(n>=1).OnlyEnforceIf(use);m.Add(n==0).OnlyEnforceIf(use.Not());m.Add(cap<=d+contribution-1).OnlyEnforceIf(use)
            used_levels[(k, *key)] = use
        category_contacts = sum(f*n for (kk,f),n in counts.items() if kk == k)
        category_max = max_contacts - total_min_contacts + min_contacts[k]
        m.Add(category_contacts >= min_contacts[k])
        costs[k] = category_bounds(m, options, category_vars, category_contacts, category_max, d)
    for (shape,f), candidates_at_count in groups.items():
        m.Add(sum(candidates_at_count)==sum(n for (k,ff),n in counts.items() if SIZES[k]==shape and ff==f))
    m.Add(sum(counts.values()) >= 1)
    gold = sum(cost for cost, _ in costs.values())
    m.Minimize(gold)
    T=m.NewIntVar(total_min_contacts,max_contacts,'T')
    m.Add(T==sum(f*n for (k,f),n in counts.items()))
    m.Add(T<=gems.faces*(K-sum(x.values())));m.Add(T<=gems.path_contact_factor*sum(x.values())+2)
    def valid_seed(path):
        if not path or path[0]!=s or path[-1]!=t or len(set(path))!=len(path):return False
        p=set(path)
        return all(u in adj and sum(v in p for v in adj[u])==(1 if u in (s,t) else 2) for u in p) and all(v in adj[u] for u,v in zip(path,path[1:]))
    direct = bfs(adj, s, t)
    seed = seed if valid_seed(seed) else direct

    def hint_route(path):
        p=set(path);se=set(zip(path,path[1:]));
        for u in floor:m.AddHint(x[u],int(u in p))
        for uv,e in edge.items():m.AddHint(e,int(uv in se))

    def hint_layout(result):
        hint_route(result['path'])
        path_cells = set(result['path'])
        selected = {(a['i'], a['w'], a['h'], a['dir']): a for a in result['shelves']}
        assigned = defaultdict(int)
        by_category = defaultdict(int)
        for a, var, near, by_count in placements:
            shelf = selected.get((a['i'], a['w'], a['h'], a['dir']))
            hits = sum(cell in path_cells for cell in near) if shelf else 0
            m.AddHint(var, int(hits > 0))
            for f, hit_var in enumerate(by_count, 1):
                m.AddHint(hit_var, int(f == hits))
            if shelf:
                assigned[shelf['cat'], hits, shelf['lv']] += 1
                by_category[shelf['cat'], hits] += 1
        for key, var in levels.items():
            m.AddHint(var, assigned[key])
            m.AddHint(used_levels[key], int(assigned[key] > 0))
        for key, var in counts.items():
            m.AddHint(var, by_category[key])
        for k, var in category_capacity.items():
            m.AddHint(var, result['capacity'][k])
        m.AddHint(T, result['score'])

    def save_result(path, items):
        cost = sum(upgrade_gold[a['lv'] - 1] for a in items)
        if best is not None and cost >= best['upgradeGold']:
            return
        occupied = {cell for shelf in items for cell in footprint(W, shelf)}
        service = list(shelf_service(H, W, items, sales, stocks, gems))

        def usable(candidate, choices):
            if not candidate:
                return False
            try:
                path_service(candidate, choices, service, demands)
            except ValueError:
                return False
            return True

        path, blocks = trim_barriers(adj, path, occupied, usable)
        record_result(path, items, blocks)

    def extract(cb):
        path=[s];u=s
        while u!=t:
            u=next(v for v in adj[u] if (u,v) in edge and cb.Value(edge[u,v]));path.append(u)
        buckets=defaultdict(list);path_cells=set(path)
        for a,z,near,_ in placements:
            if cb.Value(z):buckets[a['k'],sum(v in path_cells for v in near)].append(a)
        items=[]
        for (k,f,lv),n in levels.items():
            for _ in range(int(cb.Value(n))):items.append(dict(buckets[SIZES[k],f].pop(),cat=k,lv=lv))
        return path, items

    def offer(solution):
        if best is None or solution.Value(gold) < best['upgradeGold']:
            save_result(*extract(solution))

    class Callback(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            offer(self)
            if stop.is_set():
                self.StopSearch()

    status_name = 'UNKNOWN'
    proved = False
    # Limit the probes to the existing warm-start budget. Their restrictions live on clones.
    now = time.monotonic()
    remaining = seconds - (now - start)
    hint_solver = None
    if K >= 150 and direct and remaining >= 3 and not stop.is_set():
        deadline = now + min(5, remaining * .15)
        route_deadline = min(deadline, now + .35)
        needed = defaultdict(int)
        best_supply = defaultdict(int)
        for cat, options in active.items():
            shape = SIZES[cat]
            needed[shape] += demands[cat]
            for (hits, _), (supply, _) in options.items():
                best_supply[shape, hits] = max(best_supply[shape, hits], supply)

        if gems.faces == 1:
            # Single-facing shelves need a distinct unoccupied front cell for each contact.
            neighbor_masks = {u: sum(1 << v for v in neighbors) for u, neighbors in adj.items()}

            def contact_bound(path):
                return single_face_contact_bound(path, neighbor_masks)
        else:
            def contact_bound(path):
                return route_contact_bound(path, K, gems)

        paths = {tuple(seed): seed}
        for route_seed in (12, 29, 101, 321):
            if stop.is_set() or time.monotonic() >= route_deadline:
                break
            path = extend_route(adj, direct, bfs, contact_bound, route_deadline, stop, route_seed + 307 * search_round)
            paths[tuple(path)] = path
        probes = []
        for path in paths.values():
            if contact_bound(path) >= total_min_contacts:
                fixed = fixed_placements(placements_on_map, path)
                probes.append((route_rank(fixed, needed, best_supply), path, fixed))
        probes.sort(key=lambda probe: probe[0])
        for index, (_, path, fixed) in enumerate(probes):
            if stop.is_set() or time.monotonic() >= deadline:
                break
            budget = (deadline - time.monotonic()) / (len(probes) - index)
            solve_fixed_route(fixed, SIZES, active, demands, time.monotonic() + budget, workers, stop,
                              register_solver, lambda items, path=path: save_result(path, items))
        now = time.monotonic()
        remaining = seconds - (now - start)
        # Keep most of the remaining time for the complete model, and skip light workloads.
        if best and best['upgradeGold'] > 0 and total_min_contacts >= 24 and remaining >= 3 and not stop.is_set():
            repair_deadline = now + min(12, remaining * .45)

            def try_repair(path, max_gold):
                if contact_bound(path) >= total_min_contacts:
                    fixed = fixed_placements(placements_on_map, path)
                    probe_deadline = min(repair_deadline, time.monotonic() + .27)
                    solve_fixed_route(fixed, SIZES, active, demands, probe_deadline, workers, stop, register_solver,
                                      lambda items: save_result(path, items), max_gold=max_gold)

            improve_routes(adj, bfs, lambda shelf: contact_cells(H, W, shelf, gems.faces), max_level, lambda: best,
                           try_repair, repair_deadline, stop, seed=search_round)
    elif incumbent is None and seed and remaining >= 3 and not stop.is_set():
        deadline = now + min(5, remaining * .15)
        alternative = detour_route(adj, direct, gems, min(deadline, now + .12), stop) if direct else seed
        routes = [seed]
        if alternative != seed:
            routes.append(alternative)
        routes = [path for path in routes if route_contact_bound(path, K, gems) >= total_min_contacts]
        probes = [(path, ()) for path in routes]
        if routes and remaining >= 6:
            cheap_route = max(routes, key=lambda path: route_contact_bound(path, K, gems))
            band = initial_grades(allowed, active, demands, route_contact_bound(cheap_route, K, gems))
            if band:
                probes.insert(0, (cheap_route, band))

        for index, (path, band) in enumerate(probes):
            if stop.is_set() or time.monotonic() >= deadline:
                break
            warm = m.Clone()
            fixed = set(path)
            for u in floor:
                warm.Add(x[u] == int(u in fixed))
            if band:
                for (_, _, lv), n in levels.items():
                    if lv not in band:
                        warm.Add(n == 0)
            ws = cp_model.CpSolver()
            budget = (deadline - time.monotonic()) / (len(probes) - index)
            if budget <= 0:
                break
            ws.parameters.max_time_in_seconds = budget
            ws.parameters.num_search_workers = min(2, workers)
            register_solver(ws)
            if stop.is_set():
                break
            st = ws.Solve(warm, Callback())
            if st == cp_model.MODEL_INVALID:
                raise ValueError('CP-SAT 固定路径模型未通过校验')
            if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                offer(ws)
                if ws.Value(gold) == best['upgradeGold']:
                    hint_solver = ws

    if hint_solver is not None:
        for i in range(len(m.Proto().variables)):
            variable = m.GetIntVarFromProtoIndex(i)
            m.AddHint(variable, hint_solver.Value(variable))
    elif best is not None:
        hint_layout(best)
    elif seed:
        hint_route(seed)
    if best is not None:
        # Reserve the other categories' lower bounds under the validated incumbent's cost.
        m.Add(gold <= best['upgradeGold'])
        total_lower_gold = sum(lower for _, lower in costs.values())
        for cost, lower in costs.values():
            m.Add(cost <= best['upgradeGold'] - total_lower_gold + lower)

    if not stop.is_set() and time.monotonic()-start<seconds:
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = max(.01, seconds - (time.monotonic() - start))
        solver.parameters.num_search_workers = workers
        solver.parameters.random_seed += search_round
        register_solver(solver)
        if not stop.is_set():
            status=solver.Solve(m,Callback());status_name=solver.StatusName(status)
            if status == cp_model.MODEL_INVALID:
                raise ValueError('CP-SAT 联合模型未通过校验')
            if status in (cp_model.OPTIMAL,cp_model.FEASIBLE):
                offer(solver)
                proved = status == cp_model.OPTIMAL
    if best:
        best=dict(best,optimal=proved,elapsed=time.monotonic()-start);report(best)
    return ('OPTIMAL' if proved else 'STOPPED' if stop.is_set() else 'FEASIBLE' if best else status_name),best

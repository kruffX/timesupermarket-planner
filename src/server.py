"""Serve the planner and its cancellable CP-SAT jobs on the loopback interface."""
import argparse
import importlib.util
import json
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .game_export import export_game, import_game
from .paths import maps_path
from .shelf_gems import resolve_gems
from .solver import LEVELS, graph, shelf_upgrade_costs, solve_joint

WEB_DIR = Path(__file__).with_name('web')
JSON_TYPE = 'application/json; charset=utf-8'
CONTINUABLE = {'STOPPED', 'FEASIBLE', 'UNKNOWN'}
MODE_NAMES = {'normal': '普通', 'challenge': '挑战'}


class ContinuationUnavailable(ValueError):
    pass


class PlannerServer(ThreadingHTTPServer):
    def __init__(self, maps, port, mode='normal'):
        if not maps.is_file():
            raise ValueError('请先运行 python3 import_settings.py <Settings 目录或 ZIP>，生成本地地图数据。')
        self.data = json.loads(maps.read_text(encoding='utf-8'))
        if mode == 'challenge' and not self.data.get('challenges'):
            raise ValueError('本地数据缺少特殊顾客挑战表。'
                             '请运行 python3 import_settings.py <游戏的 Settings 目录或完整 ZIP>。')
        if mode == 'normal':
            self.data.pop('challenges', None)
        self.data['mode'] = mode
        self.sales = [row['sell'] for row in self.data['shelfLevels']]
        self.stocks = [row['capacity'] for row in self.data['shelfLevels']]
        self.upgrade_gold = shelf_upgrade_costs(self.data['shelfLevels'])
        self.data['upgradeGold'] = self.upgrade_gold
        payload = json.dumps(self.data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
        template = (WEB_DIR / 'index.template.html').read_text(encoding='utf-8')
        self.html = template.replace('__MODE__', MODE_NAMES[mode]).replace('__DATA__', payload, 1)
        self.assets = {}
        for name in ('core.js', 'layout_file.js', 'app.js', 'theme.js', 'theme.css'):
            media = 'text/css' if name.endswith('.css') else 'text/javascript'
            self.assets[f'/{name}'] = ((WEB_DIR / name).read_text(encoding='utf-8'), f'{media}; charset=utf-8')
        self.jobs = {}
        self.lock = threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)
        self.hosts = {f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}
        if self.server_port == 80:
            self.hosts.update({'127.0.0.1', 'localhost'})

    def start_job(self, request):
        shop = int(request['shop'])
        key = f"{shop}-{int(request['level'])}"
        grid = self.data['maps'][key]
        demands = request['demands']
        max_level = int(request.get('maxLevel', 60))
        seconds = float(request.get('seconds', 60))
        workers = int(request.get('workers', 4))
        experience = request.get('praiseExp')
        challenge = request.get('challenge')
        if self.data['mode'] == 'challenge':
            if not isinstance(challenge, str) or challenge not in self.data['challenges'][str(shop)]:
                raise ValueError('请选择本店的挑战顾客和星级')
        elif challenge is not None:
            raise ValueError('请用 --mode=挑战 启动工作台')
        if experience is not None and (type(experience) is not int or experience < 0):
            raise ValueError('口碑经验非法')
        if request.get('confirmed') is not True:
            raise ValueError('请先确认各品类的单客设计需求')
        if (not isinstance(demands, list) or len(demands) != 9
                or any(type(value) is not int or not 0 <= value <= 10_000_000 for value in demands)
                or not any(demands) or max_level not in LEVELS
                or not 1 <= seconds <= 86400 or not 1 <= workers <= 32):
            raise ValueError('需求、等级上限、时限或线程数非法')

        gems = resolve_gems(self.data.get('gems', {}), request.get('gems'))
        walkable = len(graph(grid)[3])
        max_sale = max(self.sales[lv - 1] for lv in LEVELS if lv <= max_level) + gems.sell_bonus
        required = sum((goal + max_sale - 1) // max_sale for goal in demands)
        upper = gems.contact_upper_bound(walkable)
        if required > upper:
            guidance = ('可调整个别品类目标。' if self.data['mode'] == 'challenge'
                        else '可调低口碑经验或个别品类目标。')
            raise ValueError(f'当前目标和等级上限超出模型能力：至少需 {required} 个接触面，'
                             f'几何理论上限 {upper}。{guidance}')

        job_id = uuid.uuid4().hex
        configuration = (key, experience, challenge, tuple(demands), max_level, gems)
        resume_id = request.get('resumeId')
        incumbent, search_round = None, 0
        with self.lock:
            if any(not job['done'] for job in self.jobs.values()):
                return None
            if resume_id is not None:
                previous = self.jobs.get(resume_id) if isinstance(resume_id, str) else None
                if not previous or previous['status'] not in CONTINUABLE or previous['configuration'] != configuration:
                    raise ContinuationUnavailable('上轮任务已失效或求解配置已改变，请重新开始求解。')
                incumbent = previous['result']
                search_round = previous['search_round'] + 1
            for old_id in list(self.jobs)[:-10]:
                del self.jobs[old_id]
            result = dict(incumbent, elapsed=0, optimal=False) if incumbent else None
            job = dict(status='RUNNING', done=False, result=result, error=None, stop=threading.Event(), solver=None,
                       configuration=configuration, search_round=search_round)
            self.jobs[job_id] = job
        threading.Thread(target=self.run_job, daemon=True,
                         args=(job, grid, demands, max_level, seconds, workers,
                               self.data.get('seeds', {}).get(key), gems, incumbent, search_round)).start()
        return job_id

    def run_job(self, job, grid, demands, max_level, seconds, workers, seed, gems, incumbent, search_round):
        def report(result):
            with self.lock:
                job['result'] = result

        def register(solver):
            with self.lock:
                job['solver'] = solver

        try:
            status, result = solve_joint(
                grid, demands, self.sales, max_level, seconds, workers, report, job['stop'], register, seed,
                upgrade_gold=self.upgrade_gold, gems=gems, stocks=self.stocks,
                incumbent=incumbent, search_round=search_round,
            )
            with self.lock:
                job.update(status=status, result=result or job['result'], done=True, solver=None)
        except Exception as error:
            traceback.print_exc()
            with self.lock:
                job.update(status='ERROR', error=str(error), done=True, solver=None)

    def stop_job(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            interrupt = job and not job['done'] and not job['stop'].is_set()
            if interrupt:
                job['stop'].set()
        if interrupt:
            threading.Thread(target=self.interrupt_search, args=(job,), daemon=True).start()
        return job is not None

    def interrupt_search(self, job):
        # CP-SAT can ignore a stop requested just before its worker starts.
        while True:
            with self.lock:
                if job['done']:
                    return
                solver = job['solver']
            if solver is not None:
                solver.StopSearch()
            time.sleep(0.025)

    def job_snapshot(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            snapshot = {key: job[key] for key in ('status', 'done', 'result', 'error')}
            snapshot['canResume'] = job['done'] and job['status'] in CONTINUABLE
            return snapshot


class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, body, content_type):
        encoded = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(encoded)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(encoded)

    def send_json(self, status, data):
        self.send_body(status, json.dumps(data, ensure_ascii=False), JSON_TYPE)

    def allow_request(self):
        host = self.headers.get('Host')
        origin = self.headers.get('Origin')
        if host not in self.server.hosts or (origin is not None and origin != f'http://{host}'):
            self.send_json(403, {'error': '只允许本地工作台访问'})
            return False
        return True

    def do_GET(self):
        if not self.allow_request():
            return
        route = urlsplit(self.path).path
        if route == '/':
            self.send_body(200, self.server.html, 'text/html; charset=utf-8')
        elif route in self.server.assets:
            self.send_body(200, *self.server.assets[route])
        elif route == '/api/health':
            self.send_json(200, {'ortools': importlib.util.find_spec('ortools') is not None})
        elif route.startswith('/api/job/'):
            result = self.server.job_snapshot(route.removeprefix('/api/job/'))
            self.send_json(200, result) if result else self.send_json(404, {'error': '任务不存在'})
        else:
            self.send_json(404, {'error': 'not found'})

    def read_json(self):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('请求须为 JSON')
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 2_000_000:
            raise ValueError('请求大小无效')
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError('请求须为 JSON 对象')
        return data

    def do_POST(self):
        if not self.allow_request():
            return
        try:
            route = urlsplit(self.path).path
            if route not in ('/api/import', '/api/export', '/api/stop', '/api/solve'):
                self.send_json(404, {'error': 'not found'})
                return
            data = self.read_json()
            if route == '/api/import':
                self.send_json(200, import_game(self.server.data, data))
            elif route == '/api/export':
                preset = export_game(self.server.data, int(data['shop']), int(data['level']),
                                     data['items'], data['blocks'], data['config'])
                self.send_json(200, preset)
            elif route == '/api/stop':
                self.send_json(200, {'ok': self.server.stop_job(data['id'])})
            elif importlib.util.find_spec('ortools') is None:
                self.send_json(503, {'error': '未安装 OR-Tools，请执行 python -m pip install -r requirements.txt'})
            else:
                job_id = self.server.start_job(data)
                if job_id is None:
                    self.send_json(409, {'error': '已有求解任务，请先停止'})
                else:
                    self.send_json(200, {'id': job_id})
        except ContinuationUnavailable as error:
            self.send_json(410, {'error': str(error)})
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
            self.send_json(400, {'error': str(error)})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {'error': '服务处理请求时出错。'})

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--mode', choices=(*MODE_NAMES, *MODE_NAMES.values()), default='normal',
                        help='选择普通或挑战模式，默认为普通')
    args = parser.parse_args()
    mode = next((key for key, name in MODE_NAMES.items() if args.mode == name), args.mode)
    try:
        server = PlannerServer(maps_path(), args.port, mode)
    except (OSError, ValueError, OverflowError) as error:
        parser.exit(1, f'{error}\n')
    with server:
        url = f'http://127.0.0.1:{server.server_port}/'
        print(f'时光超市布局规划器 · {MODE_NAMES[mode]}模式', url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

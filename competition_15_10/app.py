"""本地课程演示服务。运行 python app.py，访问 http://127.0.0.1:5000。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, BoundedSemaphore
from time import monotonic
from uuid import uuid4

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from backend import load_state, dump_state, move_tuple, move_object
from core.rules import Game
from live import LiveGames
from engines.adapter import choose, resolve_engine


def create_app():
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 16384
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='ai')
    slots = BoundedSemaphore(4)
    jobs, lock = {}, Lock()
    live = LiveGames()
    app.extensions["live_games"] = live

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError('JSON 请求体必须是对象')
        return data

    @app.errorhandler(ValueError)
    def invalid(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(HTTPException)
    def http_error(e):
        return jsonify(error=e.description), e.code

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/api/state')
    def initial():
        return jsonify(state=dump_state(Game()))

    @app.post('/api/state')
    def state():
        return jsonify(state=dump_state(load_state(body().get('state'))))

    @app.post('/api/move')
    def move():
        data = body()
        state = data.get('state')
        if isinstance(state, dict) and state.get('gameId'):
            return jsonify(state=live.move(state,move_tuple(data.get('move'))))
        g = load_state(state)
        g.apply(move_tuple(data.get('move')))
        return jsonify(state=dump_state(g))

    @app.post('/api/live/new')
    def new_live(): return jsonify(state=live.new())

    @app.get('/api/live/<key>')
    def live_state(key): return jsonify(state=live.state(key))

    @app.post('/api/live/<key>/resign')
    def resign_live(key):
        from backend import integer
        return jsonify(state=live.resign(key,integer(body().get('player'),1,2)))

    @app.get('/api/cnn/status')
    def cnn_status():
        try:
            from mod3.inference import status
            return jsonify(**status())
        except ImportError:
            return jsonify(ready=False, error='请安装实验三 requirements-cnn.txt 依赖')

    @app.get('/api/hw4/status')
    def hw4_status():
        try:
            from mod4.models import status
            return jsonify(**status())
        except ImportError:
            return jsonify(ready=False,paired_ready=False,requirements_completed=False,
                           error='请先安装requirements-cnn.txt依赖')

    def compute(g, engine=None, analyze_only=False, provider=None, search=None):
        try:
            analysis = None
            if engine == 'alphazero':
                from mod4.inference import predict
                analysis=predict(g,provider=provider,search=search)
                move=move_tuple(analysis['move']) if analysis['move'] else None
                used='alphazero'
            elif engine == 'cnn':
                from mod3.inference import predict
                analysis = predict(g)
                move = move_tuple(analysis['move']) if analysis['move'] else None
                used = 'cnn'
            else:
                move, used = choose(g, engine)
            if move is not None and not analyze_only:
                g.apply(move)
            return dict(move=move_object(move), state=dump_state(g), engine=used, analysis=analysis)
        finally:
            slots.release()

    @app.post('/api/ai')
    def ai():
        data = body()
        state = data.get('state')
        g = live.snapshot(state) if isinstance(state,dict) and state.get('gameId') else load_state(state)
        engine = resolve_engine(data.get('engine'))
        analyze_only = data.get('analyzeOnly', False)
        if type(analyze_only) is not bool or (analyze_only and engine not in ('cnn','alphazero')):
            raise ValueError('analyzeOnly必须为布尔值，且只用于cnn或alphazero')
        provider=search=None
        if engine=='alphazero':
            from mod4.models import Provider
            from mod4.inference import options
            mode=data.get('networkMode','paired')
            if mode not in ('initial','paired'): raise ValueError('networkMode只能为initial或paired')
            search=options(data.get('search',{}))
            # Fail missing/incompatible models before returning a task ID; freeze this pair per task.
            if mode == "paired":
                from learning import current_best
                provider=current_best(g.player)
            else:
                provider=Provider(mode)
        elif 'networkMode' in data or 'search' in data:
            raise ValueError('networkMode/search只用于alphazero')
        context=None
        if isinstance(state,dict) and state.get('gameId'):
            context=dict(gameId=state['gameId'],revision=state['revision'])
        with lock:
            now = monotonic()
            for key, (created, future, _) in list(jobs.items()):
                if future.done() and now - created > 300:
                    del jobs[key]
            if len(jobs) >= 256 or not slots.acquire(blocking=False):
                return jsonify(error='AI 队列已满，请稍后重试'), 429
            key = uuid4().hex
            try:
                jobs[key] = (now, pool.submit(compute, g, engine, analyze_only, provider, search),context)
            except Exception:
                slots.release()
                raise
        return jsonify(taskId=key, status='pending', engine=engine), 202

    @app.get('/api/tasks/<key>')
    def task(key):
        with lock:
            entry = jobs.get(key)
        if entry is None:
            return jsonify(error='任务不存在或已过期'), 404
        if entry[2] is not None:
            current=live.state(entry[2]['gameId'])
            if current['revision']!=entry[2]['revision']:
                return jsonify(status='stale',error='棋局已走子、认输或超时，旧AI结果已失效',
                               state=current),409
        future = entry[1]
        if not future.done():
            return jsonify(status='pending')
        try:
            return jsonify(status='done', request_context=entry[2], **future.result())
        except Exception:
            app.logger.exception('AI task failed')
            return jsonify(status='failed', error='算法计算失败，请查看后端日志'), 500

    app.extensions['ai_pool'] = pool
    return app


app = create_app()
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, threaded=True, debug=False)

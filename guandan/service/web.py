"""Public app factory. Every application resource has an authenticated owner."""
import atexit
import json
import os
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path

from flask import Flask, request, jsonify, render_template, session, redirect, g, send_from_directory
from flask_login import LoginManager, current_user, login_user, logout_user
from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf

from .storage import Store, dumps, SCHEMA_VERSION
from ..runtime import RuntimeResources, current_resources
from .vault import Vault
from . import accounts, billing
from .limits import Limiter
from .jobs import Jobs, BusyError

ROOT = Path(__file__).resolve().parents[2]


def create_app(config=None):
    data = Path(os.environ.get('GUANDAN_SERVICE_DIR', ROOT / 'instance' / 'service'))
    app = Flask(__name__, template_folder=str(ROOT / 'guandan/ui/web/templates'),
                static_folder=str(ROOT / 'guandan/ui/web/static'))
    app.config.update(SERVICE_DB=str(data/'app.sqlite'), MASTER_KEY_FILE=str(data/'private/master.key'),
                      SECRET_FILE=str(data/'private/session.key'), SCHEDULER=True,
                      PRODUCT_UI=os.environ.get('GUANDAN_WEB_UI')=='product',
                      PRODUCT_DIST=ROOT/'frontend/dist',
                      MAX_CONTENT_LENGTH=65536, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('GUANDAN_HTTPS') == '1',
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
                      TRUSTED_HOSTS=['localhost','127.0.0.1','guandan.my1ab.fyi'])
    if config:
        app.config.update(config)
    product_dist=Path(app.config['PRODUCT_DIST'])
    if app.config['PRODUCT_UI'] and not (product_dist/'index.html').is_file():
        raise RuntimeError('Product frontend is missing. Build frontend/dist before starting.')
    # Public Gunicorn binds loopback only; Cloudflare is the single trusted proxy.
    if os.environ.get('GUANDAN_HTTPS') == '1':
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=0,x_port=0)
    if not app.config.get('SECRET_KEY'):
        app.config['SECRET_KEY'] = Path(app.config['SECRET_FILE']).read_text().strip()
    store = Store(app.config['SERVICE_DB'])
    vault = Vault(app.config['MASTER_KEY_FILE'])
    resources=RuntimeResources(Path(app.config['SERVICE_DB']).parent)
    jobs = Jobs(store,resources=resources)
    limits = Limiter()
    live = {}
    live_lock = threading.Lock()
    app.extensions.update(service_store=store, service_vault=vault, service_jobs=jobs,
                          service_limiter=limits, service_presence=live,service_resources=resources)
    def close():
        rooms=app.extensions.get("service_rooms")
        if rooms:
            rooms.close()
        jobs.close()
        resources.close()
    app.extensions["service_close"]=close
    atexit.register(close)
    login = LoginManager(app)
    login.user_loader(lambda identity: accounts.load_user(store, identity))

    @app.before_request
    def authorize():
        g.resource_token=current_resources.set(resources)
        g.request_id=uuid.uuid4().hex
        from .diagnostics import request_context
        g.diagnostic_token=request_context.set(g.request_id)
        g.request_started=time.perf_counter()
        path = request.path
        if path.startswith('/api/v1/'):
            path='/api/'+path[len('/api/v1/'):]
        if app.config['SESSION_COOKIE_SECURE'] and not request.is_secure and path!='/health':
            return redirect(request.url.replace('http://','https://',1),code=308)
        if request.is_json and request.method!='GET' and not isinstance(request.get_json(silent=True),dict):
            return jsonify(error='请求正文须为 JSON 对象'),400
        if path.startswith(('/static/','/product-assets/')) or path in ('/health', '/login', '/api/session', '/api/login', '/api/redeem'):
            return None
        if path == '/' and not current_user.is_authenticated:
            return redirect('/login')
        if not current_user.is_authenticated:
            if path.startswith('/api/'):
                return jsonify(error='会话已过期，请重新登录'), 401
            return redirect('/login')
        if (path.startswith('/api/admin') or path.startswith('/api/eval') or path in ('/admin','/eval')) \
                and current_user.role != 'admin':
            return jsonify(error='仅管理员可用'), 403
        if request.method != 'GET' and not limits.allow(('write',current_user.id), 120, 60):
            return jsonify(error='操作过于频繁，请稍后重试'), 429
        if path=='/api/logout':
            return None
        with live_lock:
            now = time.monotonic()
            for uid in [uid for uid, stamp in live.items() if now-stamp > 120]:
                live.pop(uid)
            if current_user.id not in live and len(live) >= 20:
                return jsonify(error='在线人数已达 20 人，请稍后重试'), 503
            live[current_user.id] = now

    CSRFProtect(app)

    if app.config['PRODUCT_UI']:
        @app.before_request
        def product_page():
            path=request.path
            if request.method in ('GET','HEAD') and (
                path in ('/','/login','/game','/settings','/admin','/arena','/eval','/replays')
                or (path.startswith('/rooms/') and path.count('/')==2)
            ):
                return send_from_directory(product_dist,'index.html')

        @app.get('/product-assets/<path:filename>')
        def product_assets(filename):
            return send_from_directory(product_dist/'product-assets',filename)

    @app.errorhandler(CSRFError)
    def csrf_error(exc):
        if request.path.startswith('/api/v1/'):
            return jsonify(error=dict(code='csrf_invalid',message='会话校验失败，请刷新页面后重试',
                                      request_id=g.request_id,fields=[])),400
        return jsonify(error='会话校验失败，请刷新页面后重试'), 400

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(BusyError)
    def busy(exc):
        return jsonify(error=str(exc)), 429

    @app.after_request
    def response_headers(response):
        from .diagnostics import emit
        emit('http',request_id=getattr(g,'request_id',None),operation=request.endpoint,
             user_id=current_user.id if current_user.is_authenticated else None,status=response.status_code,
             elapsed_ms=round((time.perf_counter()-getattr(g,'request_started',time.perf_counter()))*1000,2))
        response.headers['X-Request-ID']=getattr(g,'request_id','')
        if request.path.startswith('/api/v1/') and response.status_code>=400:
            value=response.get_json(silent=True) or {}
            if not isinstance(value.get('error'),dict):
                code={400:'invalid_request',401:'unauthenticated',403:'forbidden',404:'not_found',
                      405:'method_not_allowed',409:'state_conflict',413:'request_too_large',415:'unsupported_media_type',
                      429:'rate_limited',503:'capacity_unavailable'}.get(response.status_code,'internal_error')
                message=value.get('error') if isinstance(value.get('error'),str) else '请求未能完成'
                response.set_data(json.dumps({'error':{'code':code,'message':message,
                    'request_id':g.request_id,'fields':[]}},ensure_ascii=False))
                response.content_type='application/json'
        response.headers['Server-Timing']='app;dur='+str(round((time.perf_counter()-getattr(g,'request_started',time.perf_counter()))*1000,2))
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if app.config['PRODUCT_UI'] and request.path.startswith('/product-assets/') and response.status_code==200:
            response.headers['Cache-Control']='public, max-age=31536000, immutable'
        if not app.config['PRODUCT_UI'] and request.path in ('/arena','/eval') and response.mimetype == 'text/html':
            response.set_data(response.get_data(as_text=True).replace('</head>',
                '<meta name="csrf-token" content="'+generate_csrf()+'">'
                '<script src="/static/service-bridge.js"></script></head>').replace(
                    '/static/coach.js','/static/service-coach.js'))
        return response

    @app.get('/health')
    def health():
        return jsonify(status='ok', service='guandan', schema=SCHEMA_VERSION)

    @app.teardown_request
    def release_resources(error=None):
        from .diagnostics import request_context
        diagnostic=g.pop('diagnostic_token',None)
        if diagnostic is not None:
            request_context.reset(diagnostic)
        token=g.pop('resource_token',None)
        if token is not None:
            current_resources.reset(token)

    @app.get('/login')
    @app.get('/')
    @app.get('/settings')
    @app.get('/admin')
    @app.get('/game')
    def page():
        return render_template('service.html', page=request.path,
                               user=current_user.public() if current_user.is_authenticated else None)

    @app.get('/api/session')
    def me():
        return jsonify(user=current_user.public() if current_user.is_authenticated else None,
                       csrf_token=generate_csrf())

    def login_limit(name):
        ip = request.remote_addr or 'unknown'
        if not limits.allow(('login-ip',ip),10,60) or not limits.allow(('login-name',str(name)[:80]),6,60):
            return jsonify(error='登录或兑换尝试过于频繁，请稍后重试'),429

    @app.post('/api/login')
    def sign_in():
        body = request.get_json() or {}
        refused = login_limit(body.get('name'))
        if refused:
            return refused
        user = accounts.authenticate(store, body.get('name'), body.get('password'))
        if user is None:
            return jsonify(error='用户名、密码无效或账号已停用'),401
        session.clear()
        login_user(user)
        session.permanent = True
        return jsonify(user=user.public(), csrf_token=generate_csrf())

    @app.post('/api/redeem')
    def redeem():
        body = request.get_json() or {}
        refused = login_limit(body.get('name'))
        if refused:
            return refused
        user = accounts.redeem(store, body.get('token'), body.get('name'), body.get('password'))
        session.clear()
        login_user(user)
        session.permanent = True
        return jsonify(user=user.public(), csrf_token=generate_csrf()),201

    @app.post('/api/logout')
    def sign_out():
        with live_lock:
            live.pop(current_user.id, None)
        logout_user()
        session.clear()
        return jsonify(ok=True)

    @app.route('/api/preferences', methods=['GET','POST'])
    @app.route('/api/config', methods=['GET','POST'])
    def preferences():
        uid = current_user.id
        if request.method == 'POST':
            value = billing.validate_selection(store, request.get_json())
            with store.connect(write=True) as db:
                db.execute('INSERT OR REPLACE INTO preferences VALUES (?,?)', (uid,dumps(value)))
        row = store.one('SELECT value FROM preferences WHERE user_id=?', (uid,))
        return jsonify(selection=json.loads(row['value']) if row else None)

    @app.get('/api/llm/profiles')
    def profiles():
        catalog=billing.profiles(store)
        row=store.one('SELECT value FROM preferences WHERE user_id=?',(current_user.id,))
        saved=json.loads(row['value']) if row else {}
        params={
            'profile':dict(type='select',name='服务',default=saved.get('profile','bai'),options={k:v['label'] for k,v in catalog.items()}),
            'model':dict(type='text',name='模型',default=saved.get('model','deepseek-v4.1-flash')),
            'funding':dict(type='select',name='付费来源',default=saved.get('funding',''),options={'':'请选择','site':'站点额度','personal':'个人 Key'}),
            'speed':dict(type='select',name='推理档位',default=saved.get('speed','standard'),options={'standard':'标准 high / 8192','quick':'快速试用 low / 8192'})}
        for value in params.values():
            value['label']=value['name']
        return jsonify(profiles={k:dict(label=v['label'],models=v['models'],
                       site_available=bool(os.environ.get(v['api_key_env']))) for k,v in catalog.items()},params=params)

    @app.route('/api/credentials/<profile>', methods=['PUT','DELETE'])
    def credential(profile):
        if profile not in billing.profiles(store):
            raise ValueError('未知服务')
        if request.method == 'PUT':
            vault.put(store,current_user.id,profile,(request.get_json() or {}).get('api_key'))
        else:
            vault.revoke(store,current_user.id,profile)
        return jsonify(ok=True)

    @app.get('/api/credentials')
    def credentials():
        return jsonify(credentials=store.all('SELECT profile,updated FROM credentials WHERE user_id=?',(current_user.id,)))

    @app.get('/api/usage')
    def usage():
        return jsonify(billing.usage(store,current_user.id))

    @app.get('/api/tasks/<tid>')
    def task(tid):
        item = jobs.get(current_user.id,tid)
        return (jsonify(item) if item else (jsonify(error='任务不存在'),404))

    @app.post('/api/tasks/<tid>/cancel')
    def cancel(tid):
        if not jobs.cancel(current_user.id,tid):
            return jsonify(error='任务不存在'),404
        return jsonify(ok=True,status=jobs.get(current_user.id,tid)['status'])

    @app.post('/api/admin/invites')
    def new_invite():
        role = (request.get_json(silent=True) or {}).get('role','user')
        return jsonify(token=accounts.invite(store,current_user.id,role)),201

    @app.get('/api/admin/users')
    def users():
        return jsonify(users=store.all('SELECT id,name,role,active,created FROM users ORDER BY created'))

    @app.post('/api/admin/users/<uid>')
    def user_update(uid):
        body = request.get_json() or {}
        if 'active' in body and type(body['active']) is not bool:
            raise ValueError('active 须为布尔值')
        accounts.update_account(store,uid,active=body.get('active'),password=body.get('password'))
        return jsonify(ok=True)

    @app.route('/api/admin/profiles',methods=['GET','POST'])
    def admin_profiles():
        if request.method == 'POST':
            store.set_setting('profiles',billing.validate_profiles(request.get_json()))
        return jsonify(profiles=billing.profiles(store))

    from .room_api import install as install_rooms
    from .arena_service import install as install_arena
    install_arena(app)
    install_rooms(app)
    from .replays import install as install_replays
    install_replays(app)
    from .eval_service import install as install_eval
    install_eval(app)
    from .api_v1 import install as install_v1
    install_v1(app)
    return app

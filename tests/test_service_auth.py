import pytest
from guandan.service.web import create_app
from guandan.service.vault import Vault
from guandan.service import accounts


@pytest.fixture
def public_app(tmp_path):
    Vault.initialize(tmp_path/'master.key')
    app=create_app(dict(TESTING=True,SECRET_KEY='test-session-secret',SERVICE_DB=str(tmp_path/'app.sqlite'),
                        MASTER_KEY_FILE=str(tmp_path/'master.key'),SCHEDULER=False))
    yield app
    app.extensions['service_jobs'].close()


def sign_in(app, name='player', role='user'):
    store=app.extensions['service_store']
    token=accounts.invite(store,role=role)
    client=app.test_client()
    csrf=client.get('/api/session').json['csrf_token']
    response=client.post('/api/redeem',json=dict(name=name,password='long-test-password',token=token),
                         headers={'X-CSRFToken':csrf})
    assert response.status_code==201,response.json
    return client,{'X-CSRFToken':response.json['csrf_token']}


def test_auth_csrf_and_admin_boundaries(public_app):
    anonymous=public_app.test_client()
    assert anonymous.get('/api/credentials').status_code==401
    client,headers=sign_in(public_app)
    assert client.post('/api/preferences',json={}).status_code==400
    assert client.get('/api/admin/users').status_code==403
    assert client.get('/api/eval/history').status_code==403
    assert client.post('/api/admin/invites',json={},headers=headers).status_code==403
    # The authenticated public app never registers the legacy all-hands route.
    assert client.get('/api/debug').status_code==404


def test_https_redirect_and_forwarded_scheme(public_app):
    from werkzeug.middleware.proxy_fix import ProxyFix
    public_app.config['SESSION_COOKIE_SECURE']=True
    public_app.wsgi_app=ProxyFix(public_app.wsgi_app,x_for=1,x_proto=1)
    client=public_app.test_client()
    assert client.get('/login').status_code==308
    response=client.get('/login',headers={'X-Forwarded-Proto':'https'})
    assert response.status_code==200
    assert 'Secure' in response.headers['Set-Cookie']
    assert client.get('/health').status_code==200
    assert client.get('/login',headers={'Host':'attacker.invalid'}).status_code==400


def test_capacity_rejection_still_allows_logout(public_app):
    import time
    client,headers=sign_in(public_app)
    public_app.extensions['service_presence'].update({str(n):time.monotonic() for n in range(20)})
    assert client.get('/api/rooms').status_code==503
    assert client.post('/api/logout',json={},headers=headers).status_code==200
    assert client.get('/api/session').json['user'] is None


def test_preferences_and_keys_are_private(public_app):
    a,ha=sign_in(public_app,'alice')
    b,hb=sign_in(public_app,'bob')
    chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal')
    assert a.post('/api/preferences',json=chosen,headers=ha).status_code==200
    assert b.get('/api/preferences').json['selection'] is None
    assert a.put('/api/credentials/bai',json={'api_key':'private-key-string'},headers=ha).status_code==200
    assert b.get('/api/credentials').json['credentials']==[]
    assert 'private-key-string' not in a.get('/api/credentials').text
    assert a.get('/api/credentials/bai').status_code==405
    assert a.post('/api/preferences',json={**chosen,'api_base_url':'https://attacker'},headers=ha).status_code==400


def test_disabling_user_revokes_existing_cookie(public_app):
    admin,headers=sign_in(public_app,'admin','admin')
    user,_=sign_in(public_app,'player')
    uid=user.get('/api/session').json['user']['id']
    assert admin.post('/api/admin/users/'+uid,json={'active':False},headers=headers).status_code==200
    assert user.get('/api/credentials').status_code==401

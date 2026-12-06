import uuid

from guandan.service.compute import fallback
from guandan.service.rooms import Rooms
from guandan.service.vault import Vault
from guandan.service.web import create_app
from tests.test_service_auth import public_app, sign_in
from tests.test_v1_workflows import completed


def test_replay_is_transactional_and_projected_at_the_requested_step(public_app):
    players = [sign_in(public_app, 'replay-seat-' + str(i)) for i in range(4)]
    host, headers = players[0]
    store = public_app.extensions['service_store']
    rooms = public_app.extensions['service_rooms']
    made = host.post('/api/v1/rooms', json={'mode':'friends','ai':'blind'}, headers=headers).json
    rid = made['room_id']
    path = '/api/v1/rooms/' + rid
    uids = [client.get('/api/v1/session').json['user']['id'] for client,_ in players]

    def commit(actor, action, **kwargs):
        revision = rooms.rooms[rid]['revision']
        body = dict(action=action, state_revision=revision, command_id=uuid.uuid4().hex, **kwargs)
        return body, rooms.command(rid,uids[actor],body)

    for seat,(client, token) in enumerate(players):
        if seat:
            assert client.post('/api/v1/rooms/join', json={'token':made['invite']}, headers=token).status_code == 200
            commit(seat,'seat',seat=seat)
        commit(seat,'ready',enabled=True)
    commit(0,'start')
    initial = [client.get(path).json['game'] for client,_ in players]
    round_url = '/api/v1/replays/' + rid + '/1/'
    assert host.get(round_url+'0').status_code == 404
    assert host.get('/api/v1/replays').json['rooms'] == []

    first_seat = initial[0]['current_player']
    first, csrf = players[first_seat]
    revision = rooms.rooms[rid]['revision']
    empty = first.post(path+'/commands',headers=csrf,json=dict(
        action='play',card_ids=[],state_revision=revision,command_id=uuid.uuid4().hex))
    assert empty.status_code == 400
    assert first.post(path+'/analyze',headers=csrf,json=dict(kind='blind',state_revision=revision-1)).status_code == 409
    n = 0
    while not rooms.rooms[rid]['match'].state.round_over:
        assert n < 240
        match = rooms.rooms[rid]['match']
        seat = match.state.current_player
        cards = fallback(match.view(seat))
        body, receipt = commit(seat,'play',card_ids=cards) if cards else commit(seat,'pass')
        assert rooms.command(rid,uids[seat],body) == receipt
        n += 1

    summary = host.get('/api/v1/replays?offset=0').json['rooms'][0]
    assert summary['rounds'][0]['steps'] == n
    for seat,(client,_) in enumerate(players):
        result = client.get(round_url+'0').json
        assert result['game'] == initial[seat]
        assert 'hands' not in result['game']
    tip = first.post(round_url+'0/analyze',headers=csrf,json={'kind':'blind'})
    assert tip.status_code == 202,tip.json
    value = completed(first,tip.json['task_id'])['value']
    assert (value['replay_round'],value['replay_step']) == (1,0)
    final = host.get(round_url+str(n)).json['game']
    assert final == host.get(path).json['game']
    outsider,_ = sign_in(public_app,'replay-outsider')
    assert outsider.get(round_url+'0').status_code == 404
    assert outsider.get('/api/v1/replays').json['rooms'] == []
    commit(0,'next')
    restored = Rooms(store,rooms.jobs,rooms.vault,run=False)
    assert restored.rooms[rid]['match'].state.round_number == 2
    assert host.get(round_url+str(n)).json['game'] == final
    with store.connect(write=True) as db:
        db.execute('UPDATE replay_rounds SET rules_version=? WHERE room_id=? AND round_number=1',('earlier-rules',rid))
    assert host.get('/api/v1/replays').json['rooms'][0]['rounds'][0]['steps'] is None
    assert host.get(round_url+'0').status_code == 404


def test_new_room_invitation_invalidates_old_code_without_unseating_members(public_app):
    host, csrf = sign_in(public_app,'invite-owner')
    member, member_csrf = sign_in(public_app,'invite-member')
    guest, guest_csrf = sign_in(public_app,'invite-guest')
    created = host.post('/api/v1/rooms',headers=csrf,json={'mode':'friends'}).json
    rid = created['room_id']
    invite = '/api/v1/rooms/' + rid + '/invite'

    def join(client, headers, code):
        return client.post('/api/v1/rooms/join',headers=headers,json={'token':code})

    assert join(member,member_csrf,created['invite']).status_code == 200
    assert member.post(invite,headers=member_csrf,json={}).status_code == 409
    new = host.post(invite,headers=csrf,json={}).json
    assert join(guest,guest_csrf,created['invite']).status_code == 404
    assert join(guest,guest_csrf,new['invite']).status_code == 200
    assert member.get('/api/v1/rooms/'+rid).status_code == 200


def test_both_web_interfaces_can_use_the_same_upgraded_database(tmp_path):
    key = tmp_path/'master.key'
    Vault.initialize(key)
    dist = tmp_path/'dist'
    assets = dist/'product-assets'
    assets.mkdir(parents=True)
    (dist/'index.html').write_text('<title>Product preview</title>',encoding='utf-8')
    (assets/'preview-52afde2.js').write_text('export {};',encoding='utf-8')
    config = dict(TESTING=True, SCHEDULER=False, SECRET_KEY='isolated-preview-test',
                  SERVICE_DB=str(tmp_path/'app.sqlite'), MASTER_KEY_FILE=str(key), PRODUCT_DIST=dist)
    product = create_app(dict(config,PRODUCT_UI=True))
    try:
        client, _ = sign_in(product,'retained-preview-account')
        assert client.get('/login').data == b'<title>Product preview</title>'
        assert client.get('/replays').data == b'<title>Product preview</title>'
        assert client.get('/api/v1/replays').json == dict(rooms=[],next_offset=None)
        anonymous = product.test_client()
        assert anonymous.get('/product-assets/preview-52afde2.js').status_code == 200
        assert 'immutable' in anonymous.get('/product-assets/preview-52afde2.js').headers['Cache-Control']
        cookie = client.get_cookie(product.config['SESSION_COOKIE_NAME'])
    finally:
        product.extensions['service_close']()
    legacy = create_app(dict(config,PRODUCT_UI=False))
    try:
        client = legacy.test_client()
        client.set_cookie(cookie.key,cookie.value)
        assert client.get('/api/v1/session').json['user']['name'] == 'retained-preview-account'
        assert client.get('/login').data != b'<title>Product preview</title>'
        assert client.get('/api/v1/replays').json == dict(rooms=[],next_offset=None)
    finally:
        legacy.extensions['service_close']()

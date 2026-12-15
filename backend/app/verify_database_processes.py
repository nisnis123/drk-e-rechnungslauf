"""Signature activation races in an explicitly isolated integration database."""
from concurrent.futures import ThreadPoolExecutor
import time
from unittest.mock import patch
from uuid import uuid4
from fastapi import Response
from fastapi.testclient import TestClient


def verify():
    import database
    from app.app import app
    from core.browser_sessions import create_session, new_identity
    from core.config import settings
    from models.identity import AppConfiguration
    from models.process import ProcessHead, ProcessVersion
    from models.user import User
    from processes.store import require_verified
    with database.SessionLocal() as db:
        config = db.get(AppConfiguration, 1)
        subject = str(uuid4())
        identity = new_identity(db, config.active_provider, subject, db.get(User, 1), roles=['admin'])
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []},
                       {'refresh_token': 'synthetic-only', 'expires_in': 300}, response)
        db.commit()
        session_cookie = response.headers['set-cookie'].split(';')[0]
        original_active = db.get(ProcessHead, 1).active_id
    root = '/api/v1/admin/processes'
    headers = {'Origin': settings.APP_PUBLIC_URL, 'Cookie': session_cookie}
    with TestClient(app, base_url=settings.APP_PUBLIC_URL) as client:
        state = client.get(root, headers=headers).json()
        result = client.post(root + '/draft', headers=headers, json={'revision': state['revision']})
        assert result.status_code == 201, result.text
        version = result.json()
        path = root + '/draft/' + version['id']
        with patch('processes.reauth.authorize_url', return_value='https://login.example.org/authorize'):
            result = client.post(path + '/reauthenticate', headers=headers, json={'revision': version['revision']})
        assert result.status_code == 200, result.text
        cookie = result.headers['set-cookie'].split(';')[0]
        state_token = cookie.split('=', 1)[1].split('.')[0]
        bound = {**headers, 'Cookie': session_cookie + '; ' + cookie}
        with patch('processes.reauth.exchange_reauthentication', return_value={'id_token': 'synthetic-only'}), \
             patch('processes.reauth.token_identity', return_value={'subject': subject, 'roles': []}), \
             patch('processes.reauth.validate_jwt', return_value={'auth_time': int(time.time())}):
            result = client.get('/api/v1/auth/callback', headers=bound,
                                params={'state': state_token, 'code': 'synthetic-code'}, follow_redirects=False)
        assert result.headers['location'].endswith('verified=1'), result.headers['location']
        def sign(_):
            return client.post(path + '/sign', headers=bound, json={'revision': version['revision'], 'confirm': True})
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(sign, range(4)))
        assert sorted(r.status_code for r in results) == [200, 409, 409, 409], [(r.status_code, r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(ProcessHead, 1).active_id == version['id']
            require_verified(db, db.get(ProcessVersion, version['id']))
            require_verified(db, db.get(ProcessVersion, original_active))
    print('PASS: Vier parallele Signaturen aktivieren genau eine Version; alte und neue Signatur bleiben gültig.')

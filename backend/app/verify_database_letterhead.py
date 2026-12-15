"""Exercise concurrent draft saves and publication in a disposable PostgreSQL DB."""
from concurrent.futures import ThreadPoolExecutor
import base64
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
    from models.letterhead import InvoiceLetterhead
    from models.user import User
    with database.SessionLocal() as db:
        config=db.get(AppConfiguration,1)
        identity=new_identity(db,config.active_provider,str(uuid4()),db.get(User,1),roles=['treasurer'])
        response=Response()
        create_session(db,identity,config.active_provider,{'roles':[]},{'refresh_token':'test-only','expires_in':300},response)
        db.commit()
        cookie=response.headers['set-cookie'].split(';')[0]
    with TestClient(app,base_url=settings.APP_PUBLIC_URL,headers={'Origin':settings.APP_PUBLIC_URL,'Cookie':cookie}) as client:
        root='/api/v1/admin/letterhead'
        current=client.get(root).json()
        value={key:current[key] for key in ('revision','name','layout')}
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:client.put(root,json=value),range(4)))
        assert sorted(r.status_code for r in results)==[200,409,409,409],[(r.status_code,r.text) for r in results]
        revision=client.get(root).json()['revision']
        with patch('api.letterhead.document_request',return_value={'pdf_base64':base64.b64encode(b'%PDF-synthetic').decode()}):
            preview=client.post(root+'/preview',json={'revision':revision})
            assert preview.status_code==200,preview.text
        with database.SessionLocal() as db:
            config_revision=db.get(AppConfiguration,1).revision
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:client.post(root+'/publish',json={'revision':revision,'enabled':True}),range(4)))
        assert sorted(r.status_code for r in results)==[200,409,409,409],[(r.status_code,r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(AppConfiguration,1).revision==config_revision+1
            row=db.get(InvoiceLetterhead,1)
            assert row.active['revision']==revision and row.revision==revision+1
        print('PASS: Vier parallele Briefpapier-Änderungen und Aktivierungen ergeben jeweils einen Erfolg und drei Versionskonflikte.')

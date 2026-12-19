#!/usr/bin/env python3
"""Disposable real Docker test. Loopback only; test CA only; never contacts ACME.

Run with Python 3.11+ after building the local postgres and
frontend/backend/keycloak/ocr images. Does not touch the local application stack.
"""
import copy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from installer.configuration import initialize, json_write, private_write, proxy_config, compose_config
from installer.runtime import Runtime, OperationError


def main():
    root=ROOT/'.local/installer-check'/('run-'+secrets.token_hex(4))
    root.mkdir(mode=0o700,parents=True)
    settings=initialize(root, {'domain':'rechnungen.example.org','email':'test@example.org','http_port':18080,'https_port':18443,
        'challenge':'dns','dns_provider':'cloudflare','listen_address':'127.0.0.1','admin_cidrs':['192.0.2.7/32'],'subnet':'10.249.211.0/24'})
    settings['project']='drk-installer-check-'+secrets.token_hex(4)
    json_write(root/'config/settings.json',settings)
    (root/'acme').mkdir()
    private_write(root/'acme/acme.json','{}\n')
    certs=root/'certs';certs.mkdir()
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=Rechnungen TEST CA',
        '-keyout',str(certs/'ca.key'),'-out',str(certs/'ca.crt'),'-addext','basicConstraints=critical,CA:TRUE',
        '-addext','keyUsage=critical,keyCertSign,cRLSign','-addext','subjectKeyIdentifier=hash'],
        check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    subprocess.run(['openssl','req','-new','-newkey','rsa:2048','-nodes','-subj','/CN=rechnungen.example.org',
        '-keyout',str(certs/'server.key'),'-out',str(certs/'server.csr')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    (certs/'ext.txt').write_text(
        'subjectAltName=DNS:rechnungen.example.org\nextendedKeyUsage=serverAuth\n'
        'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
        'subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
    subprocess.run(['openssl','x509','-req','-in',str(certs/'server.csr'),'-CA',str(certs/'ca.crt'),'-CAkey',str(certs/'ca.key'),
        '-CAcreateserial','-days','1','-extfile',str(certs/'ext.txt'),'-out',str(certs/'server.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for name in ('ca.crt', 'server.crt', 'server.key'):
        (certs/name).chmod(0o644)
    runtime=Runtime(root,settings)
    def prepare(name, previous=False):
        release=root/'releases'/name;release.mkdir(parents=True)
        static,dynamic=proxy_config(settings)
        static.pop('certificatesResolvers')
        for router in dynamic['http']['routers'].values():
            if 'tls' in router: router['tls']={}
        dynamic['tls']['certificates']=[{'certFile':'/certs/server.crt','keyFile':'/certs/server.key'}]
        json_write(release/'proxy/traefik.yml',static,mode=0o644)
        json_write(release/'proxy/routes.yml',dynamic,mode=0o644)
        (release/'proxy').chmod(0o755)
        config=compose_config(root,release,settings,name)
        for svc,value in config['services'].items():
            value.pop('build',None)
            if svc=='proxy':
                if previous and os.environ.get('DRK_TEST_PREVIOUS_PROXY_IMAGE'):
                    value['image'] = os.environ['DRK_TEST_PREVIOUS_PROXY_IMAGE']
                    value['pull_policy'] = 'never'
                value['user']=str(os.getuid())+':'+str(os.getgid())
                for filename in ('server.crt', 'server.key'):
                    value['volumes'].append(f'{certs}/{filename}:/certs/{filename}:ro')
            else:
                service = 'backend' if svc.endswith('-worker') else 'ocr' if svc=='ai' else 'ollama' if svc=='ollama-install' else svc
                image = os.environ.get(f'DRK_TEST_{service.upper()}_IMAGE', f'drk-invoices-local-{service}:latest')
                if previous:
                    image = os.environ.get(f'DRK_TEST_PREVIOUS_{service.upper()}_IMAGE', image)
                value['image'] = image
                value['pull_policy'] = 'never'
        # Add a CA only inside this isolated test backend; production retains certifi.
        backend = config['services']['backend']
        ca_path = subprocess.check_output([
            'docker', 'run', '--pull=never', '--rm', '--network=none', '--read-only',
            '--cap-drop=ALL', '--security-opt=no-new-privileges', '--entrypoint=python',
            backend['image'], '-c', 'import certifi; print(certifi.where())',
        ], text=True).strip()
        backend.setdefault('volumes',[]).append(f'{certs}/ca.crt:{ca_path}:ro')
        json_write(release/'compose.json',config)
        runtime.compose(release,'config','--quiet')
        return release

    def sql(release, statement):
        return runtime.compose(release, 'exec', '-T', 'postgres', 'psql', '-XAtq', '-U', 'rechnungen',
            '-d', 'rechnungen', '-v', 'ON_ERROR_STOP=1', '-c', statement, capture=True).decode().strip()

    def snapshot(release):
        revision = sql(release, 'SELECT version_num FROM alembic_version')
        invoice = json.loads(sql(release, "SELECT to_jsonb(i) FROM invoices i WHERE invoice_number='MIGRATION-TEST'"))
        return revision, invoice

    release=prepare('test-v1', previous=True)
    print('Isolated test:',settings['project'],'| evidence:',root,flush=True)
    try:
        runtime.apply(release)
        def curl(path, *, http=False, headers=None, status=False):
            port=18080 if http else 18443
            cmd=['curl','--silent','--show-error','--max-time','20','--noproxy','*','--cacert',str(certs/'ca.crt'),
                 '--resolve',f'rechnungen.example.org:{port}:127.0.0.1']
            for h in headers or []:cmd+=['-H',h]
            if status:cmd+=['-o','/dev/null','-w','%{http_code}']
            elif http:cmd+=['-D','-','-o','/dev/null']
            return subprocess.check_output(cmd+[f'{"http" if http else "https"}://rechnungen.example.org:{port}'+path]).decode()
        value=json.loads(curl('/api/v1/auth/status'))
        assert value['setup_available'] and not value['configured'],value
        redirect=curl('/login?next=demo',http=True)
        assert 'https://rechnungen.example.org:18443/login?next=demo' in redirect,redirect
        assert curl('/auth/admin/',status=True)=='403'
        assert curl('/auth/admin/',headers=['X-Forwarded-For: 192.0.2.7'],status=True)=='403'
        discovery=json.loads(curl('/auth/realms/rechnungen/.well-known/openid-configuration'))
        assert discovery['issuer']=='https://rechnungen.example.org:18443/auth/realms/rechnungen',discovery
        for key in ('authorization_endpoint','token_endpoint','jwks_uri'):
            assert discovery[key].startswith('https://rechnungen.example.org:18443/auth/'),key
        probe="from core.oidc import discovery; p={'kind':'keycloak','issuer':'https://rechnungen.example.org:18443/auth/realms/rechnungen','revision':'test'}; m,k=discovery(p); assert k; print('OIDC HTTPS with internal DNS and verified test CA: OK')"
        print(runtime.compose(release,'exec','-T','backend','python','-c',probe,capture=True).decode(),flush=True)
        inspect=json.loads(runtime.run(['docker','inspect',*runtime.compose(release,'ps','-q',capture=True).decode().split()],capture=True))
        published={c['Config']['Labels']['com.docker.compose.service']:c['HostConfig']['PortBindings'] for c in inspect if c['HostConfig'].get('PortBindings')}
        assert set(published)=={'proxy'},published
        assert all(b['HostIp']=='127.0.0.1' for entries in published['proxy'].values() for b in entries),published
        print('HTTPS, redirect, OIDC, forged-header rejection and port isolation: OK',flush=True)
        # A real invoice row exercises the migration, including binary and JSON columns.
        sql(release, """INSERT INTO invoices
            (id, invoice_number, amount, currency, is_outgoing, status, file_blob, xml_blob, document_data)
            VALUES (gen_random_uuid(), 'MIGRATION-TEST', 119.25, 'EUR', true, 'OUT_SENT_AWAITING_PAYMENT',
                decode('255044462d312e3700ff', 'hex'), convert_to('<Invoice/>','UTF8'), '{"test":true}')""")
        previous, invoice = snapshot(release)
        assert previous == os.environ.get('DRK_TEST_PREVIOUS_SCHEMA', previous), previous
        print('Previous schema:', previous, flush=True)
        success=prepare('test-v2')
        def verify_upgrade():
            revision, migrated = snapshot(success)
            assert revision == os.environ.get('DRK_TEST_SCHEMA', revision), revision
            assert 'waiver_request' in migrated and migrated['waiver_request'] is None
            expected = {**invoice, 'waiver_request': None}
            if revision == '0052_process_reviews' and 'process_context' not in invoice:
                # Existing invoices must not acquire invented routing inputs.
                expected['process_context'] = None
            assert migrated == expected, 'Invoice changed during migration'
            print('Migrated schema and preserved invoice:', revision, flush=True)

        # Fail after the target migrations, before workers or public traffic may write.
        class SimulatedFailure(OperationError):
            pass
        original_start = runtime.start_core
        def fail_after_migration(target):
            original_start(target)
            if target == success:
                running = runtime.compose(target, 'ps', '--services', '--status', 'running', capture=True).decode().split()
                assert 'proxy' not in running and not any(s.endswith('-worker') for s in running), running
                verify_upgrade()
                assert sql(target, "DELETE FROM invoices WHERE invoice_number='MIGRATION-TEST' RETURNING 1") == '1'
                raise SimulatedFailure('Test rollback after migration')
        runtime.start_core = fail_after_migration
        try:
            runtime.apply(success, release)
        except SimulatedFailure:
            pass
        else:
            raise AssertionError('Broken release was accepted')
        finally:
            runtime.start_core = original_start
        assert root.joinpath('current').resolve() == release and not (root/'maintenance.json').exists()
        assert snapshot(release) == (previous, invoice), 'Rollback did not restore original schema and invoice'
        assert json.loads(curl('/api/v1/auth/status'))['setup_available']
        print(runtime.compose(release,'exec','-T','backend','python','-c',probe,capture=True).decode(),flush=True)
        print('Rollback to previous schema including invoice and OIDC: OK',flush=True)

        runtime.apply(success,release)
        assert root.joinpath('current').resolve()==success and not (root/'maintenance.json').exists()
        verify_upgrade()
        print(runtime.compose(success,'exec','-T','backend','python','-c',probe,capture=True).decode(),flush=True)
        assert json.loads(curl('/api/v1/auth/status'))['setup_available']
        print('Successful update, backup and restore verification: OK',flush=True)
        (root/'RESULT.txt').write_text('PASS: HTTPS/redirect/custom ports/OIDC/header spoofing/port isolation/update/verified backup/rollback\n')
    finally:
        runtime.compose(release,'logs','--no-color','--tail','30',check=False)
        runtime.compose(release,'down','--volumes','--remove-orphans',check=False)
        print('Disposable containers/volumes removed; logs retained:',runtime.log,flush=True)


if __name__=='__main__':main()

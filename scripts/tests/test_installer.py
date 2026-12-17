"""Security boundaries and failure ordering of the manually invoked installer."""
import copy
import contextlib
import hashlib
import ipaddress
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import shutil
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from installer.configuration import app_origin, compose_config, dns_credentials, initialize, proxy_config, validate
from installer.bundle import extract_sources, inspect_bundle
from scripts.package_rechnungen import files as release_files
from installer.runtime import Runtime, OperationError, verify_backup
from installer.main import restore, recover, report_https, parser, options, admin_networks


def settings(**values):
    return validate(dict(domain='rechnungen.example.org', email='admin@example.org', http_port=80, https_port=443,
                         challenge='http', dns_provider=None, listen_address='127.0.0.1', admin_cidrs=['192.0.2.7/32'],
                         subnet='10.246.217.0/24', **values))


class InstallerTests(unittest.TestCase):
    def test_dyndns_keeps_fixed_urls_and_internal_resolution_without_wan_ip(self):
        args = parser().parse_args(['plan', '--domain', 'verein.dyn.example.org', '--email', 'admin@example.org',
                                   '--admin-cidr', '10.8.0.0/24', '--non-interactive'])
        with patch('socket.getaddrinfo', side_effect=AssertionError('Do not resolve/pin the WAN IP during configuration')):
            s = options(args, '10.246.217.0/24')
            config = compose_config('/opt/test', '/opt/test/releases/v1', {**s, 'project':'test'}, 'v1')
            self.assertEqual(config['services']['keycloak']['environment']['KC_HOSTNAME'], 'https://verein.dyn.example.org/auth')
            self.assertEqual(config['services']['keycloak']['environment']['KC_HOSTNAME_STRICT'], 'true')
            self.assertEqual(config['services']['proxy']['networks']['web']['aliases'], ['verein.dyn.example.org'])
            with tempfile.TemporaryDirectory() as folder:
                initialize(folder, s)
                realm = json.loads((Path(folder)/'secrets/realm/rechnungen-realm.json').read_text())
                client = next(c for c in realm['clients'] if c['clientId']=='backend')
                self.assertEqual(client['redirectUris'], ['https://verein.dyn.example.org/api/v1/auth/callback'])

    def test_dyndns_certificate_providers_use_only_their_own_secrets(self):
        for provider, key in [('duckdns','DUCKDNS_TOKEN'), ('desec','DESEC_TOKEN')]:
            s = validate({**settings(), 'http_port':0, 'https_port':8443, 'challenge':'dns', 'dns_provider':provider})
            self.assertEqual(proxy_config(s)[0]['certificatesResolvers']['letsencrypt']['acme']['dnsChallenge']['provider'], provider)
            self.assertEqual(dns_credentials(provider, key+'=private-token'), {key:'private-token'})
            with self.assertRaises(ValueError): dns_credentials(provider, key+'=secret\nTRAEFIK_API_INSECURE=true')

    def test_admin_from_ssh_requires_explicit_flag_and_validates_the_peer(self):
        args = parser().parse_args(['admin-access','--admin-from-ssh','--admin-cidr','10.8.0.0/24'])
        with patch.dict('os.environ', {'SSH_CONNECTION':'203.0.113.17 51345 192.168.1.50 22'}):
            self.assertEqual(admin_networks(args), ['10.8.0.0/24','203.0.113.17/32'])
            self.assertEqual(admin_networks(parser().parse_args(['admin-access'])), [])
        with patch.dict('os.environ', {'SSH_CONNECTION':'2001:db8::17 51345 2001:db8::50 22'}):
            self.assertEqual(admin_networks(args)[-1], '2001:db8::17/128')
        for value in ['', 'evil 1 192.168.1.50 22', '0.0.0.0 1 192.168.1.50 22', '127.0.0.1 1 127.0.0.1 22', '203.0.113.1 bad 192.168.1.50 22']:
            with patch.dict('os.environ', {'SSH_CONNECTION':value}), self.assertRaises(ValueError): admin_networks(args)

    def test_missing_nat_loopback_reports_external_test_as_unconfirmed(self):
        output=io.StringIO()
        with patch('installer.main.tls_ready', side_effect=[True,False]) as probe, contextlib.redirect_stdout(output):
            self.assertTrue(report_https(settings()))
        self.assertTrue(probe.call_args_list[0].kwargs['local'])
        self.assertIn('kein',output.getvalue())
        self.assertIn('NAT-Loopback',output.getvalue())
        self.assertIn('Mobilfunk',output.getvalue())

    def test_invalid_local_certificate_cannot_be_overridden_by_external_success(self):
        with patch('installer.main.tls_ready', return_value=False) as probe, contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(report_https(settings()))
        self.assertEqual(probe.call_count,1)

    def test_port_and_origin_validation_rejects_injection_and_invalid_combinations(self):
        s = settings()
        for changes in [{'domain':'example.org/evil'}, {'domain':'x.example.org` || true'}, {'https_port':0},
                        {'http_port':443}, {'https_port':True}, {'http_port':8080}, {'http_port':0},
                        {'admin_cidrs':['0.0.0.0/0']}, {'admin_cidrs':[]}, {'subnet':'8.8.8.0/24'}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError): validate({**s, **changes})
        s = validate({**s, 'http_port':8080, 'https_port':8443, 'challenge':'dns', 'dns_provider':'cloudflare'})
        self.assertEqual(app_origin(s), 'https://rechnungen.example.org:8443')
        validate({**s, 'http_port':0})
        validate({**s, 'challenge':'http', 'http_80_forwarded':True})

    def test_dns_secrets_cannot_override_proxy_configuration(self):
        self.assertEqual(dns_credentials('cloudflare', 'CF_DNS_API_TOKEN=$literal"value\n')['CF_DNS_API_TOKEN'], '$literal"value')
        for value in ['CF_DNS_API_TOKEN=x\nTRAEFIK_API_INSECURE=true', 'CF_API_KEY=global', 'export CF_DNS_API_TOKEN=x',
                      'CF_DNS_API_TOKEN=x\nCF_DNS_API_TOKEN=y', 'CF_DNS_API_TOKEN=']:
            with self.assertRaises(ValueError): dns_credentials('cloudflare', value)

    def test_proxy_only_publishes_selected_ports_and_isolates_database_and_documents(self):
        s = {**settings(), 'project':'test-rechnungen'}
        for http_port, https_port, challenge in [(80,443,'http'),(8081,8444,'dns'),(0,8444,'dns')]:
            s.update(http_port=http_port, https_port=https_port, challenge=challenge, dns_provider='cloudflare')
            config = compose_config('/opt/test', '/opt/test/releases/v1', s, 'v1')
            sv = config['services']
            self.assertEqual([name for name, value in sv.items() if value.get('ports')], ['proxy'])
            self.assertEqual(len(sv['proxy']['ports']), 2 if http_port else 1)
            self.assertEqual(sv['ocr']['networks'], ['documents'])
            for worker in ('mail-worker', 'notification-worker'):
                self.assertEqual(sv[worker]['volumes'], ['/etc/localtime:/etc/localtime:ro'])
            self.assertIn('egress', sv['notification-worker']['networks'])
            self.assertTrue(config['networks']['documents']['internal'])
            self.assertTrue(config['networks']['database']['internal'])
            self.assertEqual(sv['postgres']['user'], 'postgres')
            self.assertEqual(sv['postgres']['cap_drop'], ['ALL'])
            self.assertFalse(sv['postgres'].get('cap_add'))
            self.assertIn('no-new-privileges:true', sv['postgres']['security_opt'])
            self.assertNotIn('docker.sock', json.dumps(config))
            self.assertNotIn('start-dev', json.dumps(config))
            self.assertEqual(sv['keycloak']['environment']['KC_HOSTNAME'], app_origin(s)+'/auth')
            self.assertEqual(sv['backend']['environment']['FORWARDED_ALLOW_IPS'], '10.246.217.2')
            static, routes = proxy_config(s)
            self.assertEqual(static['entryPoints']['websecure']['address'], ':'+str(https_port))
            self.assertFalse(static.get('api'))
            if http_port:
                self.assertEqual(routes['http']['middlewares']['https-only']['redirectRegex']['replacement'], app_origin(s)+'${1}')
            self.assertEqual(routes['http']['routers']['identity-admin']['middlewares'][0], 'admin-network')
            self.assertNotIn('trustedIPs', json.dumps(static))
            self.assertNotIn('insecure', json.dumps(static))
            headers = routes['http']['middlewares']['security']['headers']
            for name, router in routes['http']['routers'].items():
                policies = [routes['http']['middlewares'][key].get('headers', {}) for key in router['middlewares']]
                if name == 'app':
                    self.assertIn(headers, policies)
                    self.assertTrue(any(p.get('frameDeny') and p.get('contentSecurityPolicy') == "frame-ancestors 'none'"
                                        for p in policies))
                else:
                    self.assertFalse(any('contentSecurityPolicy' in p or p.get('frameDeny') for p in policies))
            if https_port == 443: self.assertEqual(headers['stsSeconds'],31536000)
            else: self.assertEqual(headers['customResponseHeaders']['Strict-Transport-Security'],'')
            self.assertNotIn(ipaddress.ip_address('10.246.217.2'), ipaddress.ip_network(config['networks']['web']['ipam']['config'][0]['ip_range']))

    def test_fresh_secrets_are_private_unique_and_never_rotated_on_rerun(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            s=initialize(root, settings())
            secret=(root/'secrets/backend.env').read_text()
            self.assertIn('LOCAL_DEMO_MODE=false', secret)
            self.assertIn('KEYCLOAK_URL=https://rechnungen.example.org/auth', secret)
            self.assertNotIn('localhost', secret)
            self.assertEqual((root/'ZUGANG.txt').stat().st_mode & 0o777, 0o600)
            realm=json.loads((root/'secrets/realm/rechnungen-realm.json').read_text())
            self.assertEqual(len(realm['users']),1)
            self.assertEqual(realm['users'][0]['requiredActions'],['UPDATE_PASSWORD','CONFIGURE_TOTP'])
            self.assertEqual(realm['browserFlow'],'drk-browser-mfa')
            with self.assertRaises(ValueError): initialize(root,s)
            self.assertEqual((root/'secrets/backend.env').read_text(), secret)

    def test_upgrade_failure_restores_before_reopening_and_after_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); previous=root/'releases/v1'; target=root/'releases/v2'
            runtime=Runtime(root, settings())
            events=[]
            runtime.quiesce=lambda r: events.append(('stop',r.name))
            runtime.backup=lambda r: events.append(('backup',r.name)) or root/'backups/checkpoint'
            runtime.start_database=lambda r: events.append(('database',r.name))
            runtime.restore_databases=lambda r,b: events.append(('restore',r.name))
            runtime.activate=lambda r: events.append(('activate',r.name))
            runtime.expose=lambda r: events.append(('expose',r.name))
            def start(r):
                events.append(('start',r.name))
                if r==target: raise OperationError('migration failed')
            runtime.start_core=start
            with self.assertRaises(OperationError): runtime.apply(target, previous)
            self.assertEqual(events,[('stop','v1'),('backup','v1'),('start','v2'),('stop','v2'),('database','v1'),('restore','v1'),('start','v1'),('activate','v1'),('expose','v1')])
            self.assertFalse((root/'maintenance.json').exists())

    def test_retention_worker_stops_for_backup_and_starts_only_in_supported_releases(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runtime = Runtime(root, settings())
            calls = []
            runtime.compose = lambda release, *args: calls.append(args)
            for included in (False, True):
                (root / 'compose.json').write_text(json.dumps({'services': {'retention-worker': {}, 'notification-worker': {}} if included else {}}))
                runtime.quiesce(root)
                self.assertEqual('retention-worker' in calls[-1], included)
                self.assertEqual('notification-worker' in calls[-1], included)
                runtime.expose(root)
                self.assertEqual('retention-worker' in calls[-1], included)
                self.assertEqual('notification-worker' in calls[-1], included)

    def test_proxy_failure_after_commit_never_rolls_back_newly_accepted_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); runtime=Runtime(root,settings()); events=[]
            runtime.quiesce=lambda r: events.append('stop')
            runtime.backup=lambda r: root/'backups/checkpoint'
            runtime.start_core=lambda r: events.append('check')
            runtime.activate=lambda r: events.append('commit')
            runtime.restore_databases=lambda r,b: events.append('UNSAFE RESTORE')
            def expose(r):
                events.append('open'); raise OperationError('proxy failed')
            runtime.expose=expose
            with self.assertRaises(OperationError): runtime.apply(root/'releases/v2',root/'releases/v1')
            self.assertEqual(events,['stop','check','commit','open'])
            self.assertFalse((root/'maintenance.json').exists())

    def test_failed_backup_does_not_start_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); runtime=Runtime(root,settings()); events=[]
            runtime.quiesce=lambda r: events.append('stop')
            def backup(r): raise OperationError('disk full')
            runtime.backup=backup
            runtime.start_core=lambda r: events.append('start '+r.name)
            runtime.expose=lambda r: events.append('open '+r.name)
            with self.assertRaises(OperationError): runtime.apply(root/'v2',root/'v1')
            self.assertEqual(events,['stop','start v1','open v1'])

    def test_backup_checksum_rejects_corruption_before_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            data={'format':1,'postgres_major':18}
            (root/'snapshot.json').write_text(json.dumps(data))
            digest=hashlib.sha256((root/'snapshot.json').read_bytes()).hexdigest()
            (root/'SHA256SUMS.json').write_text(json.dumps({'snapshot.json':digest}))
            self.assertEqual(verify_backup(root),data)
            (root/'snapshot.json').write_text('corrupt')
            with self.assertRaises(OperationError): verify_backup(root)

    def test_interrupted_manual_restore_stays_closed_and_resumes_the_selected_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();config=initialize(root,settings())
            (root/'acme').mkdir();(root/'acme/acme.json').write_text('{}')
            for name in ('v1','v2'):
                (root/'releases'/name).mkdir(parents=True);(root/'releases'/name/'compose.json').write_text('{}')
            runtime=Runtime(root,config);runtime.activate(root/'releases/v2')
            backup=root/'backups/snapshot';backup.mkdir(parents=True)
            for name in ('config','secrets','acme'):shutil.copytree(root/name,backup/name)
            shutil.copyfile(root/'ZUGANG.txt',backup/'ZUGANG.txt')
            (backup/'snapshot.json').write_text(json.dumps({'format':1,'postgres_major':18,'domain':config['domain'],'project':config['project'],'release':'v1'}))
            (backup/'SHA256SUMS.json').write_text(json.dumps({str(p.relative_to(backup)):hashlib.sha256(p.read_bytes()).hexdigest() for p in backup.rglob('*') if p.is_file()}))
            events=[]
            runtime.quiesce=lambda r:events.append('stop')
            runtime.backup=lambda r:events.append('save current')
            runtime.start_database=lambda r:events.append('database')
            runtime.prepare=lambda r,v:events.append('prepare '+v)
            runtime.start_core=lambda r:events.append('start '+r.name)
            runtime.expose=lambda r:events.append('open '+r.name)
            runtime.restore_databases=lambda r,b:(_ for _ in ()).throw(OperationError('interrupted'))
            with self.assertRaises(OperationError):restore(runtime,'snapshot',confirmed=True)
            self.assertTrue((root/'maintenance.json').exists())
            self.assertFalse(any(e.startswith('open') for e in events))
            runtime.restore_databases=lambda r,b:events.append('restore snapshot')
            with patch('installer.main.os.chown'):recover(runtime)
            self.assertEqual(events.count('save current'),1)
            self.assertEqual(events[-3:],['prepare v1','start v1','open v1'])
            self.assertEqual((root/'current').resolve(),root/'releases/v1')
            self.assertFalse((root/'maintenance.json').exists())

    def test_source_package_rejects_private_data_even_if_accidentally_tracked(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            paths=['backend/Dockerfile','backend/.env','backend/testdata/private.pdf','backend/uploads/invoice.pdf',
                   'frontend/public/pdf/invoice.pdf','frontend/pages/index.vue','frontend/.env.production',
                   '.local/access.json','installer/main.py','scripts/keycloak_policy.py']
            for name in paths:
                path=root/name; path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture')
            with patch('scripts.publication.subprocess.check_output', return_value=('\0'.join(paths)+'\0').encode()):
                with self.assertRaisesRegex(ValueError, 'Nicht zur Veröffentlichung zugelassener Pfad'):
                    release_files(root)

    def test_private_umask_keeps_extracted_app_readable_inside_non_root_images(self):
        prefix = b'#!/bin/sh\nexit 0\n'
        content = {'__main__.py': b'pass', 'installer/main.py': b'pass', 'installer/bootstrap.sh': prefix,
                   'app/backend/app/migrate.py': b'pass', 'app/.dockerignore': b'*',
                   **{f'app/{service}/Dockerfile': b'FROM image' for service in ('backend','frontend','ocr-service')}}
        manifest = {'format': 1, 'postgres_major': 18, 'release': 'test', 'commit': 'a'*40,
                    'files': {k: hashlib.sha256(v).hexdigest() for k,v in content.items()}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'installer.zip'
            path.write_bytes(prefix)
            with zipfile.ZipFile(path, 'a') as archive:
                for name, value in content.items():
                    archive.writestr(name, value)
                archive.writestr('manifest.json', json.dumps(manifest))
            root = Path(folder)/'src'
            previous = os.umask(0o077)
            try:
                extract_sources(path, root)
            finally:
                os.umask(previous)
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            for directory in ('backend', 'backend/app', 'frontend', 'ocr-service'):
                self.assertEqual((root/directory).stat().st_mode & 0o777, 0o755)
            self.assertEqual((root/'backend/app/migrate.py').stat().st_mode & 0o777, 0o644)

    def test_archive_checksum_detects_modified_source_and_prefix(self):
        prefix=b'#!/bin/sh\nexit 0\n'
        content={'__main__.py':b'pass','installer/main.py':b'pass','installer/bootstrap.sh':prefix,
                 'app/backend/Dockerfile':b'FROM image','app/frontend/Dockerfile':b'FROM image','app/ocr-service/Dockerfile':b'FROM image'}
        manifest={'format':1,'postgres_major':18,'release':'test','commit':'a'*40,
                  'files':{k:hashlib.sha256(v).hexdigest() for k,v in content.items()}}
        with tempfile.TemporaryDirectory() as folder:
            def archive(name,payload,start):
                path=Path(folder)/name
                with path.open('wb') as stream:
                    stream.write(start)
                    with zipfile.ZipFile(stream,'w') as z:
                        for key,value in payload.items():z.writestr(key,value)
                        z.writestr('manifest.json',json.dumps(manifest))
                return path
            inspect_bundle(archive('good.zip',content,prefix))
            with self.assertRaises(ValueError):inspect_bundle(archive('modified.zip',{**content,'app/backend/Dockerfile':b'CHANGED'},prefix))
            with self.assertRaises(ValueError):inspect_bundle(archive('prefix.zip',content,b'#!/bin/sh\necho changed\n'))

    def test_archive_rejects_traversal_and_duplicate_files(self):
        with tempfile.TemporaryDirectory() as folder:
            for i,name in enumerate(['../escape','/absolute','app/../escape','app\\escape']):
                path=Path(folder)/f'{i}.zip'
                with zipfile.ZipFile(path,'w') as archive: archive.writestr(name,'payload')
                with self.assertRaises(ValueError): inspect_bundle(path)


if __name__=='__main__': unittest.main()

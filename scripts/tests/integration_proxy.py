#!/usr/bin/env python3
"""Real unprivileged proxy tests on loopback, using an existing isolated test CA."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from installer.configuration import TRAEFIK_IMAGE, proxy_config


def main():
    certs=Path(sys.argv[1]).resolve()
    for http_port,https_port,host_http,host_https in [(80,443,18081,18444),(8081,8444,18082,18445)]:
        s={'domain':'rechnungen.example.org','email':'test@example.org','http_port':http_port,'https_port':https_port,
           'challenge':'http' if http_port==80 else 'dns','dns_provider':'cloudflare','admin_cidrs':['192.0.2.7/32']}
        static,dynamic=proxy_config(s)
        # No external CA calls: exercise TLS with a test-issued certificate.
        static.pop('certificatesResolvers')
        for router in dynamic['http']['routers'].values():
            if 'tls' in router:router['tls']={}
        dynamic['tls']['certificates']=[{'certFile':'/certs/server.crt','keyFile':'/certs/server.key'}]
        dynamic['http']['routers']['probe']={'rule':'Host(`rechnungen.example.org`) && Path(`/probe`)','entryPoints':['websecure'],
            'service':'ping@internal','middlewares':['security'],'priority':50,'tls':{}}
        folder=ROOT/'.local/installer-check'/('proxy-'+secrets.token_hex(4));folder.mkdir()
        (folder/'traefik.yml').write_text(json.dumps(static))
        (folder/'routes.yml').write_text(json.dumps(dynamic))
        name='drk-proxy-check-'+secrets.token_hex(4)
        subprocess.run(['docker','run','-d','--name',name,'--user','65532:65532','--read-only','--cap-drop','ALL',
            '--security-opt','no-new-privileges:true','--sysctl','net.ipv4.ip_unprivileged_port_start=0',
            '-v',f'{folder}:/etc/traefik:ro','-v',f'{certs}:/certs:ro',
            '-p',f'127.0.0.1:{host_http}:{http_port}','-p',f'127.0.0.1:{host_https}:{https_port}',
            TRAEFIK_IMAGE,'--configFile=/etc/traefik/traefik.yml'],check=True,stdout=subprocess.DEVNULL)
        try:
            for _ in range(30):
                result=subprocess.run(['docker','exec',name,'traefik','healthcheck','--ping','--ping.entrypoint=health','--entrypoints.health.address=127.0.0.1:9000'],capture_output=True)
                if result.returncode==0:break
                time.sleep(.5)
            else:raise AssertionError('Proxy failed to bind ports')
            def curl(port,path,secure):
                return subprocess.check_output(['curl','--silent','--show-error','--max-time','5','--noproxy','*',
                    '--cacert',str(certs/'ca.crt'),'--resolve',f'rechnungen.example.org:{port}:127.0.0.1','-D','-',
                    f'{"https" if secure else "http"}://rechnungen.example.org:{port}'+path]).decode()
            response=curl(host_https,'/probe',True)
            assert '200' in response.splitlines()[0] and response.endswith('OK'),response
            has_hsts='strict-transport-security:' in response.lower()
            assert has_hsts==(https_port==443),response
            redirect=curl(host_http,'/probe?x=1',False)
            expected='https://rechnungen.example.org'+(':'+str(https_port) if https_port!=443 else '')+'/probe?x=1'
            assert expected in redirect,redirect
            print(f'UID 65532, TLS verified, HTTP {http_port} → HTTPS {https_port}, correct HSTS: PASS',flush=True)
        finally:
            subprocess.run(['docker','rm','-f',name],check=True,stdout=subprocess.DEVNULL)

if __name__=='__main__':main()

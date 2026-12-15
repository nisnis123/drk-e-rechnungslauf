import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createPrivateKey, X509Certificate } from 'node:crypto';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { get as httpGet } from 'node:http';
import { get as httpsGet } from 'node:https';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { listen } from 'listhen';
import { getArgs, parseArgs } from 'listhen/cli';

const require = createRequire(import.meta.url);

function request(url, options = {}) {
  return new Promise((resolve, reject) => {
    const get = url.startsWith('https:') ? httpsGet : httpGet;
    get(url, { ...options, agent: false }, (response) => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', chunk => body += chunk);
      response.on('end', () => resolve({ status: response.statusCode, body }));
      response.on('error', reject);
    }).on('error', reject);
  });
}

async function start(t, https, listenFn = listen) {
  const listener = await listenFn((_request, response) => response.end('listener-ok'), {
    port: 0, hostname: '127.0.0.1', isTest: true, autoClose: false, https,
  });
  t.after(() => listener.close());
  return listener;
}

test('the installed ESM and CommonJS listeners and CLI retain their HTTP interfaces', async (t) => {
  for (const listenFn of [listen, require('listhen').listen]) {
    const listener = await start(t, false, listenFn);
    assert.deepEqual(await request(listener.url), { status: 200, body: 'listener-ok' });
  }
  assert.ok(getArgs().https);
  assert.equal(parseArgs({ port: '3456' }).port, '3456');
});

test('automatic HTTPS uses a valid matching key and DNS/IPv4/IPv6 certificate', async (t) => {
  const listener = await start(t, true);
  const certificate = new X509Certificate(listener.https.cert);
  assert.equal(certificate.ca, false);
  assert.equal(certificate.checkHost('localhost'), 'localhost');
  assert.equal(certificate.checkIP('127.0.0.1'), '127.0.0.1');
  assert.ok(certificate.checkIP('::1'));
  assert.equal(certificate.publicKey.asymmetricKeyDetails.modulusLength, 2048);
  assert.ok(certificate.checkPrivateKey(createPrivateKey(listener.https.key)));
  assert.equal(Date.parse(certificate.validTo) - Date.parse(certificate.validFrom), 86_400_000);
  // Upstream exposes the CA-signed leaf only; trust this exact certificate in the test.
  assert.deepEqual(await request(listener.url, { ca: listener.https.cert, allowPartialTrustChain: true }), { status: 200, body: 'listener-ok' });
  await assert.rejects(request(listener.url, {
    ca: listener.https.cert, allowPartialTrustChain: true, servername: 'untrusted.example.org',
  }), { code: 'ERR_TLS_CERT_ALTNAME_INVALID' });
  await assert.rejects(request(listener.url), error => [
    'DEPTH_ZERO_SELF_SIGNED_CERT', 'UNABLE_TO_VERIFY_LEAF_SIGNATURE', 'UNABLE_TO_GET_ISSUER_CERT_LOCALLY',
  ].includes(error.code));
});

test('explicit encrypted PEM files and PFX containers work through the official listener', async (t) => {
  const directory = await mkdtemp(join(tmpdir(), 'listener-tls-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const passphrase = 'temporary-test-passphrase';
  const generated = await start(t, { passphrase, validityDays: 2, domains: ['dev.example.org', '127.0.0.1'] });
  const pem = generated.https;
  assert.match(pem.key, /ENCRYPTED PRIVATE KEY/);
  const certificate = new X509Certificate(pem.cert);
  assert.equal(certificate.checkHost('dev.example.org'), 'dev.example.org');
  assert.equal(Date.parse(certificate.validTo) - Date.parse(certificate.validFrom), 2 * 86_400_000);
  const key = join(directory, 'server.key');
  const cert = join(directory, 'server.crt');
  const pfx = join(directory, 'server.p12');
  await writeFile(key, pem.key, { mode: 0o600 });
  await writeFile(cert, pem.cert);

  const fromFiles = await start(t, { key, cert, passphrase });
  assert.equal((await request(fromFiles.url, { ca: pem.cert, allowPartialTrustChain: true })).status, 200);
  const fromInline = await start(t, pem, require('listhen').listen);
  assert.equal((await request(fromInline.url, { ca: pem.cert, allowPartialTrustChain: true })).status, 200);

  const unencryptedKey = createPrivateKey({ key: pem.key, passphrase }).export({ type: 'pkcs8', format: 'pem' });
  // OpenSSL cannot reopen Node's child-process stdin pipe through /dev/stdin on Linux.
  const exportKey = join(directory, 'pkcs12-export.key');
  await writeFile(exportKey, unencryptedKey, { mode: 0o600, flag: 'wx' });
  try {
    execFileSync('openssl', ['pkcs12', '-export', '-inkey', exportKey, '-in', cert, '-out', pfx,
      '-passout', `pass:${passphrase}`, '-keypbe', 'AES-256-CBC', '-certpbe', 'AES-256-CBC', '-macalg', 'sha256'],
    { stdio: 'pipe' });
  } finally {
    await rm(exportKey, { force: true });
  }
  const fromPfx = await start(t, { pfx, passphrase });
  const imported = new X509Certificate(fromPfx.https.cert);
  assert.equal(imported.fingerprint256, certificate.fingerprint256);
  assert.ok(imported.checkPrivateKey(createPrivateKey(fromPfx.https.key)));
  await assert.rejects(start(t, { key, cert, passphrase: 'wrong' }));
  assert.equal((await request(fromPfx.url, { ca: pem.cert, allowPartialTrustChain: true })).status, 200);
  await assert.rejects(start(t, { pfx, passphrase: 'wrong' }));
});

test('invalid explicit TLS files fail instead of silently serving HTTP', async (t) => {
  const directory = await mkdtemp(join(tmpdir(), 'listener-invalid-tls-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const missing = join(directory, 'missing');
  const malformed = join(directory, 'malformed.pem');
  await writeFile(malformed, 'invalid synthetic TLS input');
  for (const options of [
    { key: missing, cert: missing }, { pfx: missing },
    { key: malformed, cert: malformed }, { pfx: malformed },
  ]) {
    await assert.rejects(start(t, options));
  }
});

import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { resolveAppRelease } from '../scripts/app-version.mjs';

function fixture(t) {
  const folder = mkdtempSync(join(tmpdir(), 'app-version-'));
  t.after(() => rmSync(folder, { recursive: true, force: true }));
  return folder;
}

test('exported versions survive builds without Git and mark development packages once', (t) => {
  const folder = fixture(t);
  for (const [version, development, expected] of [
    ['2026.11.15-0123456789ab', false, '2026.11.15-0123456789ab'],
    ['1.2.3', true, '1.2.3-dev'],
    ['1.2.3-dev', true, '1.2.3-dev'],
  ]) {
    writeFileSync(join(folder, 'app-version.json'), JSON.stringify({ version, development }));
    assert.deepEqual(resolveAppRelease(folder), { appVersion: expected, appSourceUrl: '' });
  }
});

test('release links follow the installed tag and the publishing repository, including forks', (t) => {
  const folder = fixture(t);
  const version = '2026.11.15-0123456789ab';
  for (const repository of ['owner/project', 'Verein-42/app.fork_2']) {
    writeFileSync(join(folder, 'app-version.json'), JSON.stringify({ version, development: false, repository }));
    assert.deepEqual(resolveAppRelease(folder), {
      appVersion: version,
      appSourceUrl: `https://github.com/${repository}/releases/download/v2026.11.15-0123456789ab/rechnungen-source.zip`,
    });
  }
});

test('no source download is advertised for local, malformed or development packages', (t) => {
  const folder = fixture(t);
  const release = { version: '2026.11.15-0123456789ab', repository: 'owner/project', development: false };
  for (const changes of [
    { development: true }, { development: undefined }, { version: 'custom-release' },
    { version: '../latest' }, { repository: 'owner/..' }, { repository: 'owner/repo?other' },
    { repository: 'owner@other.example/repo' }, { repository: 'owner/repo/path' }, { repository: null },
  ]) {
    writeFileSync(join(folder, 'app-version.json'), JSON.stringify({ ...release, ...changes }));
    assert.equal(resolveAppRelease(folder).appSourceUrl, '');
  }
});

test('Git builds follow the current commit and distinguish uncommitted changes', (t) => {
  const folder = fixture(t);
  const git = (...args) => execFileSync('git', ['-C', folder, ...args], { encoding: 'utf8' }).trim();
  git('init', '-q');
  writeFileSync(join(folder, 'source.txt'), 'first version');
  git('add', '.');
  git('-c', 'user.name=Version Test', '-c', 'user.email=version@example.org', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'First');
  const commit = git('rev-parse', 'HEAD');
  const date = git('show', '-s', '--format=%cs', 'HEAD').replaceAll('-', '.');
  assert.deepEqual(resolveAppRelease(folder), { appVersion: `${date}-${commit.slice(0, 12)}`, appSourceUrl: '' });
  writeFileSync(join(folder, 'source.txt'), 'second version');
  assert.equal(resolveAppRelease(folder).appVersion, `${date}-${commit.slice(0, 12)}-dev`);
  git('add', '.');
  git('-c', 'user.name=Version Test', '-c', 'user.email=version@example.org', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Second');
  assert.notEqual(resolveAppRelease(folder).appVersion, `${date}-${commit.slice(0, 12)}`);
  assert.ok(!resolveAppRelease(folder).appVersion.endsWith('-dev'));
  writeFileSync(join(folder, 'app-version.json'), JSON.stringify({ version: 'custom-release', development: false }));
  assert.equal(resolveAppRelease(folder).appVersion, 'custom-release');
});

test('standalone Docker builds receive a build ID without Git or package metadata', (t) => {
  const release = resolveAppRelease(fixture(t));
  assert.match(release.appVersion, /^build-\d{14}$/);
  assert.equal(release.appSourceUrl, '');
});

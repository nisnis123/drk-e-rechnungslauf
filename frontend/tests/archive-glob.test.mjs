import assert from 'node:assert/strict';
import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { finished } from 'node:stream/promises';
import test from 'node:test';
import { ZipArchive } from 'archiver';

// Exercise the public archive API, including the overridden minimatch dependency.
async function archivedFiles(cwd, pattern, options = {}) {
  const archive = new ZipArchive();
  const entries = [];
  archive.on('entry', entry => entries.push(entry.name));
  const completed = finished(archive);
  archive.resume();
  archive.glob(pattern, { cwd, nodir: true, ...options });
  await Promise.all([archive.finalize(), completed]);
  return entries.sort();
}

test('archive file discovery preserves nested files, exclusions and dotfile handling', async (t) => {
  const cwd = await mkdtemp(join(tmpdir(), 'archive-glob-'));
  t.after(() => rm(cwd, { recursive: true, force: true }));
  await mkdir(join(cwd, 'nested'));
  for (const name of ['index.html', '.config', 'nested/data.json', 'nested/skip.json']) {
    await writeFile(join(cwd, name), name);
  }

  assert.deepEqual(
    await archivedFiles(cwd, '**/*', { dot: true, ignore: '**/skip.json' }),
    ['.config', 'index.html', 'nested/data.json'],
  );
  assert.deepEqual(
    await archivedFiles(cwd, '**/*'),
    ['index.html', 'nested/data.json', 'nested/skip.json'],
  );
  assert.deepEqual(await archivedFiles(cwd, '**/*.missing'), []);
});

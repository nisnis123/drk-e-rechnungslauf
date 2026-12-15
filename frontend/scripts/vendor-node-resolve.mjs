import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// Read an extracted official npm archive. No upstream installation/build scripts.
const upstream = process.argv[2];
assert.ok(upstream, 'Usage: node scripts/vendor-node-resolve.mjs /path/to/extracted/package');
const destination = fileURLToPath(new URL('../vendor/rollup-node-resolve/', import.meta.url));
const provenance = JSON.parse(await readFile(join(destination, 'upstream.json'), 'utf8'));
const originals = new Map();
for (const [file, hash] of Object.entries(provenance.files)) {
  const bytes = await readFile(resolve(upstream, file));
  assert.equal(createHash('sha256').update(bytes).digest('hex'), hash, `Upstream file changed: ${file}`);
  originals.set(file, bytes.toString('utf8'));
}
for (const [file, original] of originals) {
  if (file === 'package.json') continue;
  let content = original;
  if (file === 'README.md') {
    content = content.replace('](/.github/CONTRIBUTING.md)', '](https://github.com/rollup/plugins/blob/master/.github/CONTRIBUTING.md)')
      .replace('](/LICENSE)', '](https://github.com/rollup/plugins/blob/master/LICENSE)');
  }
  if (file === 'dist/es/index.js' || file === 'dist/cjs/index.js') {
    const importLine = file.includes('/es/') ? "import deepMerge from 'deepmerge';\n" : "var deepMerge = require('deepmerge');\n";
    const clone = 'deepMerge({}, defaults)';
    assert.equal(content.split(importLine).length, 2);
    assert.equal(content.split(clone).length, 2);
    content = content.replace(importLine, '').replace(clone, 'structuredClone(defaults)');
    assert.ok(!/deepmerge/i.test(content), 'Unexpected additional deepmerge use');
  }
  const target = join(destination, file === 'README.md' ? 'UPSTREAM-README.md' : file.replace(/^dist\//, 'runtime/'));
  await mkdir(dirname(target), { recursive: true });
  await writeFile(target, content);
}
const metadata = JSON.parse(originals.get('package.json'));
for (const key of ['scripts', 'devDependencies', 'ava', 'publishConfig']) delete metadata[key];
delete metadata.dependencies.deepmerge;
const manifest = { ...metadata, version: '16.0.3-native-clone.1', private: true,
  engines: { node: '>=24 <27' }, license: 'SEE LICENSE IN README.md',
  files: ['runtime', 'types', 'LICENSE', 'README.md', 'UPSTREAM-README.md', 'upstream.json'] };
await writeFile(join(destination, 'package.json'), JSON.stringify(manifest, null, 2).replaceAll('./dist/', './runtime/') + '\n');
console.log(`Vendored node-resolve ${provenance.version}: native clone, no deepmerge dependency.`);

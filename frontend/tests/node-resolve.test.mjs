import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createRequire } from 'node:module';
import { DEFAULTS, nodeResolve } from '@rollup/plugin-node-resolve';

const require = createRequire(import.meta.url);
// Use Nitro's dependencies even when npm installs Rollup below nitropack.
const nitroRequire = createRequire(require.resolve('nitropack/package.json'));
const { rollup } = nitroRequire('rollup');
const commonjs = nitroRequire('@rollup/plugin-commonjs');
const cjs = require('@rollup/plugin-node-resolve');

test('installed resolver has native cloning and no deepmerge dependency anywhere in the lockfile', async () => {
  const lock = JSON.parse(await readFile(new URL('../package-lock.json', import.meta.url), 'utf8'));
  const resolver = lock.packages['node_modules/@rollup/plugin-node-resolve'];
  assert.equal(resolver.version, '16.0.3-native-clone.1');
  assert.equal(Object.keys(lock.packages).some(name => /(?:^|\/)deepmerge$/.test(name)), false);
  assert.equal(Object.values(lock.packages).some(pkg => Object.hasOwn(pkg.dependencies || {}, 'deepmerge')), false);
});

test('both entry points preserve deeply frozen defaults and callers can use their own mutable options', () => {
  const expected = { dedupe: [], extensions: ['.mjs', '.js', '.json', '.node'], resolveOnly: [],
    moduleDirectories: ['node_modules'], modulePaths: [], ignoreSideEffectsForRoot: false, allowExportsFolderMapping: true };
  for (const [defaults, resolver] of [[DEFAULTS, nodeResolve], [cjs.DEFAULTS, cjs.nodeResolve]]) {
    assert.deepEqual(defaults, expected);
    assert.ok(Object.isFrozen(defaults));
    assert.ok(Object.isFrozen(defaults.extensions));
    assert.throws(() => defaults.extensions.push('.poison'), TypeError);
    const extensions = ['.js'];
    resolver({ extensions, dedupe: ['synthetic'] });
    extensions.push('.custom'); // Consumer-owned arrays are not frozen or changed.
    assert.deepEqual(defaults, expected);
    assert.equal(resolver().name, 'node-resolve');
  }
});

for (const [entrypoint, resolver] of [['ESM', nodeResolve], ['CommonJS', cjs.nodeResolve]]) {
  test(`${entrypoint} resolver bundles ESM/CJS conditional exports and browser overrides independently`, async () => {
    const root = await mkdtemp(join(tmpdir(), 'node-resolve-regression-'));
    try {
      const dependency = join(root, 'node_modules', 'synthetic-dependency');
      await mkdir(dependency, { recursive: true });
      await writeFile(join(root, 'package.json'), JSON.stringify({ type: 'module' }));
      await writeFile(join(dependency, 'package.json'), JSON.stringify({ name: 'synthetic-dependency', type: 'module',
        exports: { '.': { browser: './browser.js', import: './esm.js', require: './cjs.cjs' } } }));
      await writeFile(join(dependency, 'browser.js'), "export default {kind:'browser'};");
      await writeFile(join(dependency, 'esm.js'), "export default {kind:'import'};");
      await writeFile(join(dependency, 'cjs.cjs'), "module.exports={kind:'require'};");
      await writeFile(join(root, 'entry.js'), "import value from 'synthetic-dependency'; export default value.kind;");
      await writeFile(join(root, 'entry.cjs'), "module.exports=require('synthetic-dependency').kind;");
      for (const [file, browser, expected] of [['entry.js', false, 'import'], ['entry.js', true, 'browser'], ['entry.cjs', false, 'require'], ['entry.js', false, 'import']]) {
        const bundle = await rollup({ input: join(root, file), plugins: [resolver({ rootDir: root, browser }), commonjs()],
          onwarn(warning) { throw new Error(warning.message); } });
        try {
          const { output } = await bundle.generate({ format: 'es' });
          assert.deepEqual(output[0].imports, []);
          const result = await import('data:text/javascript;base64,' + Buffer.from(output[0].code).toString('base64'));
          assert.equal(result.default, expected);
        } finally { await bundle.close(); }
      }
    } finally { await rm(root, { recursive: true, force: true }); }
  });
}

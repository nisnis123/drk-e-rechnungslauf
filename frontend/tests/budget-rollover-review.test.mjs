import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { compileScript, parse } from '@vue/compiler-sfc';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import { createSSRApp, h, ref, watch } from 'vue';

const require = createRequire(import.meta.url);
const source = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const compile = input => ts.transpileModule(input, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;

test('both invoice directions search bookable budgets while historical assignments still resolve by ID', async () => {
  const { descriptor } = parse(source('../components/BudgetChoice.vue'));
  const script = compileScript(descriptor, { id: 'budget-choice', inlineTemplate: true }).content;
  const component = {};
  new Function('require', 'exports', 'ref', 'watch', 'useBoardName', 'useApi', compile(script))(
    require, component, ref, watch, () => ref('Ausschuss'), () => ({ get: async () => ({ monitoring: null }) }));
  for (const income of [false, true]) {
    const app = createSSRApp(component.default, { modelValue: 2026, income });
    app.component('AutocompleteChoice', {
      inheritAttrs: false,
      props: ['query', 'endpoint', 'resolveUrl', 'modelValue'],
      setup(props, { slots }) {
        assert.equal(props.endpoint, '/api/v1/budgets/');
        assert.equal(props.query.is_active, true);
        assert.equal(props.query.is_archived, false);
        assert.equal(props.resolveUrl + '/' + props.modelValue, '/api/v1/budgets/2026');
        return () => slots.option({ item: { name: 'Haushalt 2027', monitoring: { state: 'provisional' } } });
      },
    });
    app.component('BudgetMonitoringBadge', {
      props: ['value'],
      setup: props => () => h('span', props.value.state),
    });
    const html = await renderToString(app);
    assert.match(html, /Haushalt 2027/);
    assert.equal(html.includes('provisional'), !income);
  }
});

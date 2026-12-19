import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { parse, compileScript } from '@vue/compiler-sfc';
import { createRenderer } from 'vue';
import ts from 'typescript';

const typesSource = await readFile(new URL('../components/budget/types.ts', import.meta.url), 'utf8');
const typesCode = ts.transpileModule(typesSource, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ESNext },
}).outputText;
const typesUrl = `data:text/javascript;base64,${Buffer.from(typesCode).toString('base64')}`;
const {
  createEmptyFinancialReportBudget,
  transformFinancialReportBudgetFromBackend,
  transformFinancialReportBudgetToBackend,
} = await import(typesUrl);

// Exercise the real modal setup and save event without a browser or API calls.
const source = await readFile(new URL('../components/budget/BudgetModal.vue', import.meta.url), 'utf8');
const { descriptor } = parse(source);
const { content } = compileScript(descriptor, { id: 'budget-amounts-test' });
const compiled = content
  .replace('useBoardName()', "ref('Ausschuss')")
  .replace('from "vue"', `from ${JSON.stringify(import.meta.resolve('vue'))}`)
  .replace('import { useOrgUnitService } from "~/services/orgUnitService";',
    `const useOrgUnitService = () => ({ getOrgUnitsTree: async () => [
      { id: 1, name: 'Verein', children: [{ id: 2, name: 'Jugend', children: [] }] },
    ] });`)
  .replace('"~/utils/organizationTree"', JSON.stringify(new URL('../utils/organizationTree.ts', import.meta.url).href))
  .replace('"~/components/budget/types"', JSON.stringify(typesUrl));
const { default: BudgetModal } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
const renderer = createRenderer({
  createComment: () => ({}), insert() {}, remove() {},
  parentNode: () => null, nextSibling: () => null,
});

async function openModal(t, budget, editMode = false) {
  const saved = [];
  const app = renderer.createApp({ ...BudgetModal, render: () => null }, {
    budget, editMode, currentYear: 2026, onSave: value => saved.push(value),
  });
  const vm = app.mount({});
  t.after(() => app.unmount());
  await Promise.resolve();
  return { state: vm.$.setupState, saved };
}

const newBudget = () => ({
  ...createEmptyFinancialReportBudget('2026'),
  organisationseinheitId: 1, organisationseinheit: 'Verein', beschreibung: 'Mitgliedsbeiträge',
});

test('budget editing requires a selected unit and submits the matching name and ID', async t => {
  const { state, saved } = await openModal(t, { ...newBudget(), tilgungsbetrag:'0,00' }, true);
  assert.equal(state.selectedUnit.name, 'Verein');
  for (const id of [null, 999]) {
    state.selectUnit(id);
    state.handleSubmit();
    assert.equal(saved.length, 0);
    assert.match(state.errors.organisationseinheit, /Trefferliste/);
  }
  state.selectUnit(2);
  assert.equal(state.errors.organisationseinheit, '');
  assert.equal(state.selectedUnit.subtitle, 'Übergeordnet: Verein');
  state.handleSubmit();
  assert.equal(saved[0].organisationseinheit, 'Jugend');
  assert.equal(transformFinancialReportBudgetToBackend(saved[0]).org_unit_id, 2);
});

test('the donation default can be set and removed without releasing a provisional budget', async t => {
  const { state, saved } = await openModal(t, { ...newBudget(), tilgungsbetrag:'0,00' });
  state.standard = true;
  state.handleSubmit();
  assert.equal(saved[0].is_donation_default,true);
  const old = transformFinancialReportBudgetFromBackend({id: 5, name: 'Spenden', start_date: '2026-01-01',
    plan_status:'provisional', is_donation_default:true });
  const modal = await openModal(t,old,true);
  assert.equal(modal.state.standard,true);
  modal.state.standard=false;
  modal.state.handleSubmit();
  assert.equal(modal.saved[0].is_donation_default,false);
  assert.equal(modal.saved[0].plan_status,'provisional');
});

for (const income of ['1.250,50', '0,00', '']) {
  test(`new budget with zero expenses and income '${income}' saves exact amounts`, async t => {
    const { state, saved } = await openModal(t, newBudget());
    state.form.tilgungsbetrag = '0,00';
    state.form.zielbetragAusgang = income;
    state.handleSubmit();
    assert.equal(saved.length, 1, JSON.stringify(state.errors));
    const payload = transformFinancialReportBudgetToBackend(saved[0]);
    assert.equal(payload.total_amount, 0);
    assert.equal(payload.outgoing_target, income === '1.250,50' ? 1250.5 : 0);
  });
}

test('an existing budget can be reduced to zero on both sides and reopened', async t => {
  const { state, saved } = await openModal(t, {
    ...newBudget(), id: 7, budgetId: '7', tilgungsbetrag: '100,00 €', zielbetragAusgang: '500,00 €',
  }, true);
  state.form.tilgungsbetrag = '0';
  state.form.zielbetragAusgang = '0';
  state.handleSubmit();
  assert.equal(saved.length, 1, JSON.stringify(state.errors));
  const payload = transformFinancialReportBudgetToBackend(saved[0]);
  assert.equal(payload.total_amount, 0);
  assert.equal(payload.outgoing_target, 0);
  const reloaded = transformFinancialReportBudgetFromBackend({ ...payload, id: 7 });
  assert.equal(reloaded.tilgungsbetrag, '0,00 €');
  assert.equal(reloaded.zielbetragAusgang, '0,00 €');
  const reopened = await openModal(t, reloaded, true);
  reopened.state.handleSubmit();
  assert.equal(reopened.saved.length, 1, JSON.stringify(reopened.state.errors));
  assert.equal(transformFinancialReportBudgetToBackend(reopened.saved[0]).outgoing_target, 0);
});

test('clearing an existing income target sends zero to the API', async t => {
  const { state, saved } = await openModal(t, {
    ...newBudget(), tilgungsbetrag: '0,00 €', zielbetragAusgang: '500,00 €',
  }, true);
  state.form.zielbetragAusgang = '';
  state.handleSubmit();
  assert.equal(saved.length, 1, JSON.stringify(state.errors));
  assert.equal(transformFinancialReportBudgetToBackend(saved[0]).outgoing_target, 0);
});

test('positive cent amounts still save', async t => {
  const { state, saved } = await openModal(t, newBudget());
  state.form.tilgungsbetrag = '0,01';
  state.form.zielbetragAusgang = '0,01';
  state.handleSubmit();
  assert.equal(saved.length, 1, JSON.stringify(state.errors));
  const payload = transformFinancialReportBudgetToBackend(saved[0]);
  assert.equal(payload.total_amount, 0.01);
  assert.equal(payload.outgoing_target, 0.01);
});

for (const field of ['tilgungsbetrag', 'zielbetragAusgang']) {
  for (const value of ['-0,01', 'ungültig', 'NaN', 'Infinity']) {
    test(`${field} rejects ${value} instead of treating it as zero`, async t => {
      const budget = { ...newBudget(), tilgungsbetrag: '1,00', zielbetragAusgang: '1,00', [field]: value };
      const { state, saved } = await openModal(t, newBudget());
      state.form.tilgungsbetrag = budget.tilgungsbetrag;
      state.form.zielbetragAusgang = budget.zielbetragAusgang;
      state.handleSubmit();
      assert.equal(saved.length, 0);
      assert.ok(state.errors[field]);
      assert.throws(() => transformFinancialReportBudgetToBackend(budget));
    });
  }
}

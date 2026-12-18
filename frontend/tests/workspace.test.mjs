import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { computed, createSSRApp, h, reactive, ref, watch } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as display from '../utils/workspace.ts';

const require = createRequire(import.meta.url);
function component(file, globals = {}) {
  const { descriptor } = parse(readFileSync(new URL(file, import.meta.url), 'utf8'));
  const source = compileScript(descriptor, { id: file, inlineTemplate: true }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {};
  new Function('require', 'exports', ...Object.keys(globals), compiled)(specifier =>
    specifier === '~/utils/workspace' ? display : require(specifier), exports, ...Object.values(globals));
  return exports.default;
}
const list = component('../components/workspace/InvoiceList.vue');
const pagination = component('../components/workspace/Pagination.vue');
const invoice = { id: 14, invoice_number: 'OUT-14', counterparty: 'Kunde <script>alert(1)</script>',
  amount: '100.00', currency: 'EUR', is_outgoing: true, budget_name: 'Budget A', unit_name: 'Referat A',
  due_date: '2026-10-30T00:00:00Z', overdue: false, next_action: 'Sachlich prüfen', action_label: 'Prüfen' };
function appFor(component, props) {
  const app = createSSRApp(component, props);
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => h('a', { href: p.to }, slots.default?.()) });
  app.component('AppIcon', { render: () => h('svg') });
  app.component('LoadingState', { render: () => h('p', 'Wird geladen …') });
  app.component('WorkspaceInvoiceList', list);
  app.component('WorkspacePagination', pagination);
  app.component('WorkspacePageHeader', { setup: (_, { slots }) => () => h('header', [slots.default?.(), slots.description?.(), slots.actions?.()]) });
  return app;
}

test('informational payments have no task button and preserve escaped counterparties', async () => {
  const html = await renderToString(appFor(list, { invoices: [{ ...invoice, info_status: 'paid', paid_at: '2026-10-27T23:30:00Z' }], mode: 'info' }));
  assert.match(html, /Bezahlt am/);
  assert.match(html, /28\.10\.2026/);
  assert.match(html, /Ansehen/);
  assert.match(html, /RechnungsDetails\?id=14&amp;from=dashboard/);
  assert.doesNotMatch(html, /primary-button|<script>/);
  assert.match(html, /&lt;script&gt;/);
  const waiting = await renderToString(appFor(list, { invoices: [{ ...invoice, info_status: 'waiting' }], mode: 'info' }));
  assert.match(waiting, /Zahlung offen/);
  assert.match(waiting, /Fällig am/);
  assert.doesNotMatch(waiting, /Überfällig|Bezahlt am/);
});

test('task links open the invoice instead of executing approval', async () => {
  const html = await renderToString(appFor(list, { invoices: [{ ...invoice, is_outgoing: false, overdue: true }], mode: 'tasks' }));
  assert.match(html, /RechnungseingangEinzelansicht\?id=14&amp;from=dashboard/);
  assert.match(html, /aria-label="Prüfen: OUT-14"/);
  assert.match(html, /Frist überschritten/);
  assert.match(html, /primary-button/);
});

test('payment terms stay calendar dates while payment timestamps use local German dates', () => {
  assert.equal(display.workspaceDate('2026-10-30T00:00:00+02:00'), '30.10.2026');
  assert.equal(display.workspaceDate(null), 'Keine Frist');
  assert.equal(display.workspacePaymentDate('2026-10-27T23:30:00Z'), '28.10.2026');
});

test('dashboard links preserve the active list, but only allow local overview destinations', () => {
  for (const outgoing of [false, true]) {
    const link = display.workspaceInvoiceLink({ id: 'item', is_outgoing: outgoing }, { task_page: 2, task_filter: 'payment' });
    const params = Object.fromEntries(new URL(link, 'http://localhost').searchParams);
    assert.equal(params.from, 'dashboard');
    assert.equal(display.invoiceOverviewLink(outgoing, params), '/startseite?task_page=2&task_filter=payment');
    const list = outgoing ? '/rechnungen/Rechnungsausgang' : '/rechnungen/Rechnungseingang';
    for (const from of [undefined, 'invoices', '//other.example', ['dashboard']]) {
      assert.equal(display.invoiceOverviewLink(outgoing, { from }), list);
    }
  }
  assert.equal(display.invoiceOverviewLink(true, { from: 'dashboard', unit_id: '0', unit_page: '3' }),
    '/startseite?unit_id=0&unit_page=3#unit-invoices');
  assert.equal(display.invoiceOverviewLink(false, { from: 'dashboard', unit_id: '7' }), '/startseite?unit_id=7#unit-invoices');
  assert.equal(display.invoiceOverviewLink(false, { from: 'dashboard', unit_id: '-1', task_page: '0', info_filter: ['paid'], unit_page: '12', redirect: 'https://other.example' }), '/startseite');
});

async function dashboard(data, query = {}, update = () => {}) {
  const page = component('../pages/startseite.vue', { computed, reactive, watch, definePageMeta() {},
    useNavigationUpdates: () => ({ update, taskPoll: ref() }),
    useRoute: () => ({ query }), useRouter: () => ({}),
    useAuth: () => ({ user: ref({ firstName: 'Nils' }) }), useAccess: () => ({ can: () => true }),
    useApi: () => ({ get: async () => data }),
    useAsyncData: async (_key, callback) => ({ data: ref(await callback()), pending: ref(false), error: ref(null), refresh() {} }),
  });
  return renderToString(appFor(page));
}
const empty = { items: [], total: 0, page: 1, pages: 1, counts: {} };
test('filtered dashboard sends the unfiltered personal task total to the menu', async () => {
  const updates = [];
  await dashboard({ tasks: { ...empty, total: 0, counts: { all: 5, approval: 0 } } },
    { task_filter: 'approval' }, totals => updates.push(totals));
  assert.deepEqual(updates, [{ tasks: 5 }]);
});

test('menu badges are independent, keep exact accessible totals and only appear on the two target links', async () => {
  const items = [
    { to: '/startseite', label: 'Übersicht', icon: 'home' },
    { to: '/posteingang', label: 'Posteingang', icon: 'inbox' },
    { to: '/rechnungen/Rechnungseingang', label: 'Eingangsrechnungen', icon: 'inbox' },
  ];
  const menu = component('../components/NavBar.vue', {
    computed, useRoute: () => ({ path: '/posteingang' }),
    useBranding: () => ({ hasLogo: ref(false), organization: ref('') }),
    useNavigation: () => ({ groups: ref([{ label: 'Arbeitsplatz', sections: [{ label: '', items }] }]), sectionTopic: ref() }),
    useAuth: () => ({ user: ref(), logout() {} }),
  });
  const render = counts => {
    const app = appFor(menu, { counts });
    app.component('BrandLogo', { render: () => null });
    return renderToString(app);
  };
  for (const counts of [undefined, { tasks: 0, inbox: 0 }]) {
    assert.doesNotMatch(await render(counts), /nav-count|99\+/);
  }
  const both = await render({ tasks: 12, inbox: 1 });
  assert.equal(both.match(/class="nav-count"/g).length, 2);
  assert.match(both, /aria-label="Übersicht, 12 offene Aufgaben"[^>]*>.*?title="12 offene Aufgaben">12<\/span>/);
  assert.match(both, /aria-label="Posteingang, 1 offener Rechnungseingang"[^>]*>.*?title="1 offener Rechnungseingang">1<\/span>/);
  assert.doesNotMatch(both, /aria-label="Eingangsrechnungen,/);
  const onlyTasks = await render({ tasks: 103, inbox: 0 });
  assert.equal(onlyTasks.match(/class="nav-count"/g).length, 1);
  assert.match(onlyTasks, /title="103 offene Aufgaben">99\+<\/span>/);
  const onlyInbox = await render({ tasks: 0, inbox: 2 });
  assert.equal(onlyInbox.match(/class="nav-count"/g).length, 1);
  assert.match(onlyInbox, /aria-label="Posteingang, 2 offene Rechnungseingänge"/);
});

test('dashboard separates actions, payment information and optional leadership in that order', async () => {
  const own = { tasks: { ...empty, items: [{ ...invoice, counterparty: 'Eigene Aufgabe' }], counts: { all: 1, review: 1 } },
    outgoing_info: { ...empty, items: [{ ...invoice, id: 15, info_status: 'waiting' }], counts: { all: 1, waiting: 1 } } };
  const member = await dashboard(own);
  assert.match(member, /<a [^>]*href="\/budget\/bankimport"[^>]*class="primary-button"[^>]*>.*?Kontoauszug hochladen/);
  assert.ok(member.indexOf('Meine Vorgänge') < member.indexOf('Meine Zahlungseingänge'));
  assert.doesNotMatch(member, /Vereinsüberblick|Zuletzt bearbeitet/);
  const leader = await dashboard({ ...own, leadership: { open: 1, payment: 1, overdue: 0, units: [], invoices: empty } });
  assert.ok(leader.indexOf('Meine Zahlungseingänge') < leader.indexOf('Vereinsüberblick'));
  assert.match(leader, /Leitungssicht/);
  assert.match(leader, /Hier ist keine Aktion erforderlich/);
  const selected = await dashboard({ ...own, leadership: { open: 1, payment: 1, overdue: 0, units: [], invoices: { ...empty, items: [invoice] } } },
    { unit_id: '0', unit_page: '2', info_filter: 'waiting' });
  assert.match(selected, /id="unit-invoices"/);
  assert.match(selected, /id=14&amp;from=dashboard&amp;unit_id=0&amp;unit_page=2/);
  assert.match(selected, /id=15&amp;from=dashboard&amp;info_filter=waiting/);
  const noFinance = await dashboard({});
  assert.doesNotMatch(noFinance, /Meine Vorgänge|Meine Zahlungseingänge|Vereinsüberblick/);
});

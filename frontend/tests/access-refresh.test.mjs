import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createContext, runInContext } from 'node:vm';
import ts from 'typescript';
import * as vue from 'vue';
import { compileScript, parse } from '@vue/compiler-sfc';
import * as navigation from '../utils/navigation.ts';
import * as organizationTree from '../utils/organizationTree.ts';

const admin = { roles: ['admin'], permissions: ['system.manage', 'organization.read'], finance_org_ids: [], organization_ids: [1] };
const leader = { ...admin, permissions: [...admin.permissions, 'invoice.read', 'invoice.write'], finance_org_ids: [1] };

function harness(provider = 'keycloak') {
  const route = vue.reactive({ path: '/startseite' });
  const state = new Map();
  let now = 100_000, serverAccess = admin, sessionReads = 0;
  const scope = {
    ...vue, onMounted() {}, onUnmounted() {}, definePageMeta() {},
    Date: { now: () => now },
    useRoute: () => route,
    useState(key, initial) { if (!state.has(key)) state.set(key, vue.ref(initial())); return state.get(key); },
    navigateTo: destination => destination,
    defineNuxtRouteMiddleware: handler => handler,
    useApi: () => ({ get: async () => serverAccess }),
    $fetch: async (url, options) => {
      if (url === '/api/v1/auth/session') {
        sessionReads++;
        return { user: { id: '1' }, access: serverAccess, provider_kind: provider };
      }
      if (url.endsWith('/group-assignments') && options?.method === 'PUT') return {};
      if (url.includes('/group-assignments/') && options?.method === 'DELETE') return {};
      if (url.endsWith('/group-assignments')) return [];
      throw new Error(`Unexpected request: ${url}`);
    },
  };
  const services = {
    getUserAssignments: async () => [],
    addUsersToOrgUnit: async () => {},
    removeUsersFromOrgUnit: async () => {},
  };
  function load(source) {
    const output = ts.transpileModule(source.replaceAll('import.meta.server', 'false'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    const context = createContext({ ...scope, exports: {}, require(name) {
      if (name === 'vue') return vue;
      if (name === '~/utils/navigation') return navigation;
      if (name === '~/services/orgUnitService') return { useOrgUnitService: () => services };
      if (name === '~/utils/organizationTree') return organizationTree;
      if (name.endsWith('/OrgUnitTreeItem.vue')) return {};
      throw new Error(`Unexpected import: ${name}`);
    } });
    runInContext(output, context);
    return context.exports;
  }
  const source = path => readFileSync(new URL(path, import.meta.url), 'utf8');
  scope.useAccess = load(source('../composables/useAccess.ts')).useAccess;
  scope.useAuth = load(source('../composables/useAuth.ts')).useAuth;
  const guard = load(source('../middleware/permissions.global.ts')).default;
  const menu = load(source('../composables/useNavigation.ts')).useNavigation();
  const component = compileScript(parse(source('../pages/organisationseinheit/Organisationseinheit.vue')).descriptor,
    { id: 'organization-access-test' });
  const page = load(component.content).default.setup({}, { expose() {} });
  return {
    auth: scope.useAuth(), access: scope.useAccess(), guard, page, route, menu,
    changeAccess: access => { serverAccess = access; },
    elapse: ms => { now += ms; }, reads: () => sessionReads,
  };
}

test('invoice read alone does not grant management of allocation rules', async () => {
  const h = harness();
  const path = '/rechnungen/zuordnungsregeln';
  h.changeAccess(leader);
  assert.equal(await h.guard({ path, fullPath: path }), '/startseite');
  h.changeAccess({ ...leader, permissions: [...leader.permissions, 'inbox.rules.manage'] });
  h.elapse(30_001);
  assert.equal(await h.guard({ path, fullPath: path }), undefined);
});

test('navigation refreshes expired group permissions before denying an invoice page', async () => {
  const h = harness();
  await h.auth.initAuth();
  h.changeAccess(leader);
  h.elapse(30_001);
  assert.equal(await h.guard({ path: '/rechnungen/NeueRechnung', fullPath: '/rechnungen/NeueRechnung' }), undefined);
  assert.equal(h.access.can('invoice.write'), true);
  assert.equal(h.reads(), 2);
});

test('navigation also removes expired permissions when group access is revoked', async () => {
  const h = harness();
  h.changeAccess(leader);
  await h.auth.initAuth();
  h.changeAccess(admin);
  h.elapse(30_001);
  assert.equal(await h.guard({ path: '/rechnungen/NeueRechnung', fullPath: '/rechnungen/NeueRechnung' }), '/startseite');
  assert.equal(h.access.can('invoice.write'), false);
});

for (const assignment of ['group', 'user']) {
  test(`${assignment} assignment immediately exposes invoice permissions without a treasury role`, async () => {
    const h = harness();
    await h.auth.initAuth();
    h.page.selectedUnit.value = { id: 1 };
    h.changeAccess(leader);
    if (assignment === 'group') await h.page.setGroup('team-1', true);
    else { h.page.newMemberId.value = 1; await h.page.addMember(); }
    assert.equal(h.page.memberError.value, '');
    assert.equal(h.access.can('invoice.write'), true);
    assert.deepEqual(Array.from(h.access.access.value.roles), ['admin']);
    assert.equal(h.reads(), 2);
  });

  test(`${assignment} removal immediately hides revoked invoice permissions`, async () => {
    const h = harness();
    h.changeAccess(leader);
    await h.auth.initAuth();
    h.page.selectedUnit.value = { id: 1 };
    h.changeAccess(admin);
    if (assignment === 'group') await h.page.removeGroup('team-1');
    else await h.page.removeMember(1);
    assert.equal(h.page.memberError.value, '');
    assert.equal(h.access.can('invoice.write'), false);
    assert.equal(h.reads(), 2);
  });
}

const links = h => Array.from(h.menu.groups.value).flatMap(group =>
  Array.from(group.sections).flatMap(section => Array.from(section.items, item => item.to)));
const guard = (h, path) => h.guard({ path, fullPath: path });
const fullAccess = [...new Set(navigation.navigationTopics.flatMap(topic => topic.items.map(item => item.permission))),
  'organization.read', 'audit.read', 'invoice.read', 'invoice.write', 'mail.manage'];

test('budget access does not imply access to bank statements', async () => {
  const h = harness();
  const path = '/budget/bankimport';
  h.changeAccess({ ...leader, permissions: ['budget.read','budget.book'] });
  assert.equal(await guard(h, path), '/startseite');
  h.changeAccess({ ...leader, permissions: ['budget.read','bank.import'] });
  h.elapse(30_001);
  assert.equal(await guard(h, path), undefined);
});

test('a full menu keeps the invoice and master data links intact and groups 20 pages into six topics', async () => {
  const h = harness('microsoft');
  h.changeAccess({ ...admin, permissions: fullAccess });
  await h.auth.initAuth();
  assert.deepEqual(links(h), [
    '/startseite', '/posteingang', '/rechnungen/Rechnungseingang', '/rechnungen/Rechnungsausgang', '/versand',
    '/rechnungen/adressbuch', '/rechnungen/vorlagen', '/themen/budgets', '/organisationseinheit/Organisationseinheit',
    '/auditprotokoll', '/themen/rechnungsausstellung', '/themen/prozesse-freigaben', '/themen/kommunikation',
    '/themen/benutzer-zugriff', '/themen/system-datenschutz',
  ]);
  const destinations = new Set();
  for (const topic of navigation.navigationTopics) {
    h.route.path = topic.to;
    assert.equal(await guard(h, topic.to), undefined);
    assert.equal(h.menu.sectionTopic.value, undefined);
    assert.deepEqual(h.menu.overview.value.items.map(item => item.to), topic.items.map(item => item.to));
    for (const page of topic.items) {
      destinations.add(page.to);
      h.route.path = page.to;
      assert.equal(await guard(h, page.to), undefined);
      assert.equal(h.menu.overview.value, undefined);
      assert.equal(h.menu.sectionTopic.value.to, topic.to);
      assert.equal(h.menu.sectionTopic.value.items.length, topic.items.length);
    }
  }
  assert.equal(destinations.size, 20);
});

test('one visible page is linked directly and an empty topic disappears after a permission refresh', async () => {
  const h = harness();
  h.changeAccess({ ...admin, permissions: ['retention.manage', 'budget.read'] });
  await h.auth.initAuth();
  assert.deepEqual(links(h), ['/startseite', '/themen/budgets', '/administration/aufbewahrung']);
  assert.equal(await guard(h, '/themen/system-datenschutz'), '/administration/aufbewahrung');
  h.route.path = '/administration/aufbewahrung';
  assert.equal(h.menu.sectionTopic.value, undefined);
  h.route.path = '/budget/dashboard/';
  assert.deepEqual(h.menu.sectionTopic.value.items.map(item => item.to), ['/budget/Dashboard', '/budget/buchungen']);
  assert.equal(await guard(h, '/budget/Budgetverwaltung/'), '/startseite');
  assert.equal(await guard(h, '/administration/erscheinungsbild'), '/startseite');
  h.changeAccess({ ...admin, permissions: [] });
  h.elapse(30_001);
  assert.equal(await guard(h, '/themen/budgets'), '/startseite');
  assert.equal(h.menu.sectionTopic.value, undefined);
  assert.deepEqual(links(h), ['/startseite']);
  assert.equal(await guard(h, '/themen/unbekannt'), '/startseite');
});

test('the Microsoft item follows the identity provider and the original Keycloak information link still works', async () => {
  const h = harness('keycloak');
  h.changeAccess({ ...admin, permissions: ['users.manage', 'system.manage'] });
  await h.auth.initAuth();
  h.route.path = '/themen/benutzer-zugriff';
  const pages = h.menu.overview.value.items.map(page => page.to);
  assert.deepEqual(pages, ['/administration/benutzer', '/administration/gruppen', '/administration/identitaet']);
  h.route.path = '/administration/gruppen';
  assert.deepEqual(h.menu.sectionTopic.value.items.map(page => page.to), pages);
  assert.equal(await guard(h, '/administration/bereitstellung'), undefined);
});

test('each original detail URL enforces its own permission even when a sibling is allowed', async () => {
  const h = harness('microsoft');
  for (const topic of navigation.navigationTopics) {
    for (const page of topic.items) {
      h.changeAccess({ ...admin, permissions: fullAccess.filter(permission => permission !== page.permission) });
      await h.auth.initAuth(true);
      assert.equal(await guard(h, page.to), '/startseite', page.to);
      h.route.path = topic.to;
      assert.equal(h.menu.overview.value?.items.some(item => item.to === page.to) ?? false, false);
    }
  }
});

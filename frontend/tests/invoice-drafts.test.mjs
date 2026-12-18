import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createContext, runInContext } from 'node:vm';
import ts from 'typescript';
import * as vue from 'vue';
import { compileScript, parse } from '@vue/compiler-sfc';
import { draftAttachment, invoiceDraftKey } from '../utils/invoiceDraftStorage.ts';
import * as invoiceIds from '../utils/invoiceIds.ts';
import * as outgoingDocument from '../services/outgoingDocument.ts';
import * as outgoingAmounts from '../utils/outgoingAmounts.ts';
import * as incomingValidation from '../utils/incomingValidation.ts';
import * as manualDiscount from '../utils/manualDiscount.ts';
import * as incomingCorrections from '../utils/incomingCorrections.ts';
import * as invoiceDuplicates from '../utils/invoiceDuplicates.ts';
import * as budgetDistribution from '../utils/budgetDistribution.ts';
import * as documentFieldValidation from '../utils/documentFieldValidation.ts';
import { incomingKind, intakeLabel, intakeDescription } from '../types/incomingCancellation.ts';

const source = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
function browser() {
  return { text: new Map(), files: new Map(), denyText: false, denyFiles: false, confirm: false, confirmations: [] };
}
function harness({ storage = browser(), userId = 'alice', kind = 'outgoing', invoiceId = null, query = {}, fetcher, navigate = async () => {} } = {}) {
  const owner = vue.ref({ id: userId });
  const mounted = [], unmount = [], events = new Map(), guards = {};
  const effectScope = vue.effectScope();
  const route = { path: '/rechnungen/' + (kind === 'outgoing' ? 'NeueRechnung' : 'EingangErfassen'), query: invoiceId ? { id: String(invoiceId) } : query };
  const window = {
    localStorage: {
      get length() { return storage.text.size; },
      key: index => [...storage.text.keys()][index] ?? null,
      getItem: key => { if (storage.denyText) throw Error('blocked'); return storage.text.get(key) ?? null; },
      setItem: (key, value) => { if (storage.denyText) throw Error('quota'); storage.text.set(key, value); },
      removeItem: key => storage.text.delete(key),
    },
    confirm: message => { storage.confirmations.push(message); return storage.confirm; },
    addEventListener: (name, handler) => events.set(name, handler),
    removeEventListener: name => events.delete(name),
  };
  window.document = { addEventListener: window.addEventListener, removeEventListener: window.removeEventListener };
  const scope = {
    ...vue, window, File, Blob, FormData, URL, crypto, structuredClone, AbortController,
    useAuth: () => ({ user: owner }), useRoute: () => route,
    onMounted: fn => mounted.push(fn), onBeforeUnmount: fn => unmount.push(fn),
    useAccess: () => ({ can: () => true }), navigateTo: navigate,
    $fetch: fetcher ?? (async () => { throw Error('offline'); }),
  };
  const router = { onBeforeRouteLeave: fn => { guards.leave = fn; }, onBeforeRouteUpdate: fn => { guards.update = fn; } };
  const storageModule = { invoiceDraftKey, async draftAttachment(key, action, value) {
    if (storage.denyFiles) throw Error('quota');
    if (action === 'write') storage.files.set(key, value);
    if (action === 'delete') storage.files.delete(key);
    if (action === 'read') return storage.files.get(key);
  } };
  function load(input) {
    const output = ts.transpileModule(input, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
    const context = createContext({ ...scope, exports: {}, require(name) {
      if (name === 'vue') return { ...vue, onBeforeUnmount: scope.onBeforeUnmount, useId: () => 'draft-test' };
      if (name === 'vue-router') return router;
      if (name === '~/utils/invoiceDraftStorage') return storageModule;
      if (name === '~/utils/invoiceIds') return invoiceIds;
      if (name === '~/services/outgoingDocument') return outgoingDocument;
      if (name === '~/utils/outgoingAmounts') return outgoingAmounts;
      if (name === '~/utils/incomingValidation') return incomingValidation;
      if (name === '~/utils/manualDiscount') return manualDiscount;
      if (name === '~/utils/incomingCorrections') return incomingCorrections;
      if (name === '~/utils/invoiceDuplicates') return invoiceDuplicates;
      if (name === '~/utils/budgetDistribution') return budgetDistribution;
      if (name === '~/utils/documentFieldValidation') return documentFieldValidation;
      if (name === '~/composables/useInvoiceFormValidation') return load(source('../composables/useInvoiceFormValidation.ts'));
      if (name === '~/types/incomingCancellation') return { incomingKind, intakeLabel, intakeDescription };
      throw Error(`Unexpected import ${name}`);
    } });
    runInContext(output, context);
    return context.exports;
  }
  scope.useInvoiceDraft = load(source('../composables/useInvoiceDraft.ts')).useInvoiceDraft;
  scope.useDuplicateCheck = () => ({ blocked: false, refresh() {} });
  scope.useIncomingRequirements = load(source('../composables/useIncomingRequirements.ts')).useIncomingRequirements;
  return {
    storage, owner, events, guards, key: invoiceDraftKey(userId, kind, invoiceId),
    async editor() {
      const name = kind === 'outgoing' ? 'NeueRechnung' : 'IncomingInvoiceEditor';
      const script = compileScript(parse(source(`../components/rechnungen/${name}.vue`)).descriptor, { id: 'draft-test' });
      const component = load(script.content).default;
      const page = effectScope.run(() => component.setup({}, { expose() {} }));
      for (const hook of mounted) await hook();
      return page;
    },
    async draft() {
      const form = vue.reactive({ name: '' }), lines = vue.ref([{ amount: '0' }]), file = vue.shallowRef(null);
      const draft = effectScope.run(() => scope.useInvoiceDraft({ kind, invoiceId, file,
        snapshot: () => ({ form: { ...form }, lines: lines.value }),
        restore: data => { Object.assign(form, data.form); lines.value = data.lines; },
      }));
      await draft.restore(); await draft.start();
      return { draft, form, lines, file };
    },
    close() { unmount.forEach(fn => fn()); effectScope.stop(); },
  };
}

test('existing numeric draft and attachment move to the migrated UUID', async () => {
  const storage = browser();
  const oldKey = invoiceDraftKey('alice', 'incoming', '42');
  const invoiceId = await invoiceIds.legacyInvoiceId('invoice', '42');
  const newKey = invoiceDraftKey('alice', 'incoming', invoiceId);
  const file = new File(['test invoice'], 'invoice.pdf', { type: 'application/pdf' });
  storage.text.set(oldKey, JSON.stringify({ schema: 1, state: { form: { name: 'Legacy' }, lines: [] }, attachmentId: 'attachment' }));
  storage.files.set(oldKey, { id: 'attachment', file });
  const h = harness({ storage, kind: 'incoming', invoiceId });
  const restored = await h.draft();
  assert.equal(restored.form.name, 'Legacy');
  assert.equal(restored.file.value, file);
  assert.equal(storage.text.has(oldKey), false);
  assert.equal(storage.files.has(oldKey), false);
  assert.equal(storage.files.get(newKey).file, file);
  h.close();
});

test('last keystroke and nested invoice lines survive immediate unload, logout and reopen', async () => {
  const h = harness(); const p = await h.draft();
  assert.equal(h.events.has('beforeunload'), false);
  p.form.name = 'Rechnung ÄÖÜ'; p.lines.value[0].amount = '123,45';
  assert.equal(JSON.parse(h.storage.text.get(h.key)).state.lines[0].amount, '123,45');
  h.owner.value = null;
  const event = { preventDefault() { this.prevented = true; } };
  h.events.get('beforeunload')(event);
  assert.equal(event.prevented, true);
  assert.equal(event.returnValue, '');
  h.close();
  const reopened = harness({ storage: h.storage }); const restored = await reopened.draft();
  assert.equal(restored.form.name, 'Rechnung ÄÖÜ');
  assert.equal(restored.lines.value[0].amount, '123,45');
  assert.equal(restored.draft.restored.value, true);
  reopened.close();
});

test('back/link/query navigation requires confirmation; stay and leave both retain the draft', async () => {
  const h = harness(); const p = await h.draft();
  assert.equal(await h.guards.leave(), true);
  p.form.name = 'Keep me';
  assert.equal(await h.guards.leave(), false);
  assert.equal(await h.guards.update({ path: '/edit', query: { id: '2' } }, { path: '/edit', query: { id: '1' } }), false);
  assert.equal(h.storage.text.has(h.key), true);
  h.storage.confirm = true;
  assert.equal(await h.guards.leave(), true);
  assert.equal(h.storage.text.has(h.key), true);
  h.close();
});

test('users, invoice directions and existing invoice IDs have separate drafts', async () => {
  const h = harness(); const p = await h.draft(); p.form.name = 'Private'; h.close();
  for (const options of [{ userId: 'bob' }, { kind: 'incoming' }, { invoiceId: '00000000-0000-4000-8000-000000000042' }]) {
    const other = harness({ storage: h.storage, ...options }); const q = await other.draft();
    assert.equal(q.draft.restored.value, false); assert.equal(q.form.name, ''); other.close();
  }
});

test('returning all fields to their initial values removes an obsolete draft', async () => {
  const h = harness(); const p = await h.draft(); p.form.name = 'Transient'; p.form.name = '';
  assert.equal(p.draft.dirty.value, false); assert.equal(h.storage.text.has(h.key), false);
  assert.equal(h.events.has('beforeunload'), false); h.close();
});

test('old and new IndexedDB drafts rebuild an independent, byte-exact upload for WebKit', async t => {
  const values = new Map();
  const originalDB = globalThis.indexedDB;
  t.after(() => { if (originalDB) globalThis.indexedDB = originalDB; else delete globalThis.indexedDB; });
  globalThis.indexedDB = {
    open() {
      const request = { result: {
        close() {},
        transaction() {
          const transaction = { objectStore: () => ({
            get: key => ({ result: values.get(key) }),
            put: (entry, key) => values.set(key, structuredClone(entry)),
            delete: key => values.delete(key),
          }) };
          queueMicrotask(() => transaction.oncomplete());
          return transaction;
        },
      } };
      queueMicrotask(() => request.onsuccess());
      return request;
    },
  };
  const bytes = Uint8Array.of(37, 80, 68, 70, 0, 255, 13, 10);
  const original = new File([bytes], 'Prüfung.pdf', { type: 'application/pdf', lastModified: 333 });
  values.set('legacy', { id: 'pdf', file: original });
  await draftAttachment('new', 'write', { id: 'pdf', file: original });
  assert.ok(values.get('new').bytes instanceof ArrayBuffer);
  for (const key of ['legacy', 'new']) {
    const { id, file } = await draftAttachment(key, 'read');
    assert.equal(id, 'pdf');
    assert.notEqual(file, original);
    assert.ok(file instanceof File);
    assert.equal(file.name, original.name);
    assert.equal(file.type, original.type);
    assert.equal(file.lastModified, original.lastModified);
    const form = new FormData();
    form.append('datei', file);
    form.append('data', JSON.stringify({ reviewed: true }));
    const multipart = await new Response(form).formData();
    assert.deepEqual(new Uint8Array(await multipart.get('datei').arrayBuffer()), bytes);
    assert.equal(JSON.parse(multipart.get('data')).reviewed, true);
  }
  values.get('new').bytes = bytes.slice(0, 1).buffer;
  await assert.rejects(draftAttachment('new', 'read'), /unvollständig/);
  await draftAttachment('new', 'delete');
  assert.equal(await draftAttachment('new', 'read'), undefined);
});

test('original PDF bytes survive reopen; completed saving removes text and file without another prompt', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.draft();
  p.file.value = new File(['%PDF invoice'], 'original.pdf', { type: 'application/pdf', lastModified: 42 });
  p.form.name = 'Uploaded invoice'; h.storage.confirm = true; await h.guards.leave(); h.close();
  const next = harness({ storage: h.storage, kind: 'incoming' }); const q = await next.draft();
  assert.equal(q.file.value.name, 'original.pdf'); assert.equal(q.file.value.lastModified, 42);
  assert.equal(await q.file.value.text(), '%PDF invoice');
  await q.draft.complete(); q.form.name = 'Late response';
  assert.equal(await next.guards.leave(), true); next.close();
  assert.equal(h.storage.text.size, 0); assert.equal(h.storage.files.size, 0);
});

test('storage failures remain visible and keep navigation protection active', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.draft();
  h.storage.denyText = true; h.storage.denyFiles = true;
  p.form.name = 'Still in memory'; p.file.value = new File(['xml'], 'invoice.xml');
  await new Promise(resolve => setImmediate(resolve));
  assert.match(p.draft.error.value, /nicht lokal gespeichert/);
  assert.match(p.draft.error.value, /nicht lokal gesichert/);
  assert.equal(await h.guards.leave(), false);
  assert.equal(p.form.name, 'Still in memory'); h.close();
});

test('explicit discard requires confirmation and removes the saved draft', async () => {
  const h = harness(); const p = await h.draft(); p.form.name = 'Draft';
  assert.equal(await p.draft.discard(), false); assert.equal(h.storage.text.has(h.key), true);
  h.storage.confirm = true; assert.equal(await p.draft.discard(), true);
  h.close(); assert.equal(h.storage.text.has(h.key), false);
});

const issuer = { revision: 1, profile: { lieferant_name: 'Verein' } };
const settings = { payment_days: 30, payment_terms: '30 Tage', tax_rate: '0', tax_category: 'E', exemption_reason: 'Befreit' };
async function outgoingFetch(url) {
  if (url === '/api/v1/issuer') return issuer;
  if (url === '/api/v1/outgoing/settings') return { settings };
  throw Error('offline');
}

test('return opens a distinct, restorable replacement draft with a fresh number and optional fee', async () => {
  const rueckbuchung = 'be262040-898e-4577-8e30-865487c335ae';
  const query = { rueckbuchung, version: '5', gebuehr:'ja' };
  const fetcher = async url => {
    if (url === '/api/v1/outgoing/settings') return { settings: { ...settings, tax_rate:'19', tax_category:'S', exemption_reason:null } };
    if (url === '/api/v1/outgoing-e-invoices/invoice/' + rueckbuchung) return {
      version:5, budget_id:11, format:'xrechnung', document:{ rechnungsnummer:'BI-2026-454', rechnungsdatum:'2026-12-01',
        faelligkeitsdatum:'2026-12-30', kunde_name:'Beispielkunde', posten:[outgoingDocument.newDocumentLine(1)] },
    };
    if (url === '/api/v1/invoice-corrections/invoice/' + rueckbuchung) return {
      return_review:{pending:true, allowed:['clarify'], can_replace:true, fee:'2.50'},
    };
    return outgoingFetch(url);
  };
  const h = harness({fetcher,query}), p = await h.editor();
  assert.equal(p.error.value, '');
  assert.equal(p.form.rechnungsnummer,'');
  assert.equal(p.form.kunde_name,'Beispielkunde');
  assert.equal(p.budgetId.value,11);
  assert.match(p.form.einleitung,/BI-2026-454/);
  assert.equal(p.lines.value[1].einzelpreis_netto,'2.10');
  assert.equal(p.lines.value[1].beschreibung,'Bankgebühr zur Rückbuchung');
  p.form.kunde_name='Geändert';
  assert.equal(h.storage.text.has(h.key),false);
  h.close();
  const restored = harness({fetcher,query,storage:h.storage}), q = await restored.editor();
  assert.equal(q.form.kunde_name,'Geändert');
  assert.equal(q.lines.value.length,2);
  restored.close();
  const other = harness({fetcher,query:{...query,gebuehr:'nein'},storage:h.storage}), r = await other.editor();
  assert.equal(r.form.kunde_name,'Beispielkunde');
  assert.equal(r.lines.value.length,1);
  other.close();
});

test('numeric Skontofrist from the browser reaches preview and save together with the reserved invoice number', async () => {
  let preview, saved;
  const h = harness({fetcher:async (url, options) => {
    if (url.endsWith('/outgoing/number')) return {number:'RE-42'};
    if (url.endsWith('/generate')) {
      preview = plain(options.body);
      return {generated:true, pruefbericht:{status:'gueltig'}, pdf_base64:'JVBERi0=', xml_base64:'PD94bWw='};
    }
    if (url.endsWith('/outgoing-e-invoices/invoice')) {
      saved = plain(options.body.document);
      return {id: 42};
    }
    return outgoingFetch(url);
  }});
  try {
    const p = await h.editor();
    p.budgetId.value = 1;
    p.form.skonto_prozent = '2';
    p.form.skonto_tage = 10; // Previously saved by Vue as a number.
    Object.assign(p.lines.value[0], { beschreibung: 'Sanitätsdienst', einzelpreis_netto: '1234', steuerbefreiungsgrund: null });
    await p.preview();
    assert.equal(preview, undefined);
    assert.match(p.validation.issues.value[0].message, /Begründung/);
    p.lines.value[0].steuerbefreiungsgrund = '§ 4 Nr. 14 Buchst. a UStG';
    await vue.nextTick();
    await p.preview();
    assert.equal(preview.rechnungsnummer, 'RE-42');
    assert.equal(preview.skonto_tage, 10);
    assert.equal(preview.skonto_prozent, '2');
    assert.match(preview.zahlungsbedingung_text, /30 Tagen nach Rechnungsdatum/);
    assert.match(preview.zahlungsbedingung_text, /10 Tagen nach Rechnungsdatum.*2 % Skonto/);
    assert.equal(preview.posten[0].steuerbefreiungsgrund, '§ 4 Nr. 14 Buchst. a UStG');
    assert.match(preview.zahlungsbedingung_text, /Mit Skonto überweisen Sie 1\.209,32 €\./);
    assert.equal(p.paymentTerms.value, preview.zahlungsbedingung_text);
    assert.equal(p.previewCurrent.value, true);
    p.saveRecipient.value = false;
    await p.save();
    assert.deepEqual(saved,preview);
  } finally { h.close(); }
});

test('discount terms recalculate the transfer on the outstanding gross amount, rounding the deduction first', async () => {
  const h = harness({ fetcher: outgoingFetch });
  try {
    const p = await h.editor();
    const line = p.lines.value[0];
    Object.assign(p.form, { skonto_tage: '10', skonto_prozent: '2' });
    Object.assign(line, { beschreibung: 'Artikel', einzelpreis_netto: '100', steuerkategorie: 'S',
      steuerbefreiungsgrund: null, umsatzsteuersatz: '19' });
    assert.match(p.paymentTerms.value, /116,62 €/);
    Object.assign(p.form, { vorausgezahlt: '20,00', rundungsbetrag: '-0,01' });
    line.rabatt_prozent = '10';
    assert.match(p.paymentTerms.value, /85,35 €/);
    p.form.waehrung = 'CHF';
    assert.match(p.paymentTerms.value, /85,35 CHF/);
    Object.assign(p.form, { vorausgezahlt: '', rundungsbetrag: '', skonto_prozent: '2,5' });
    Object.assign(line, { einzelpreis_netto: '10,20', steuerkategorie: 'E', umsatzsteuersatz: '0', rabatt_prozent: '0' });
    assert.match(p.paymentTerms.value, /9,94 CHF/); // 25.5 cents of discount round up to 26 cents.
    p.changePaymentTermsMode(true);
    p.paymentTerms.value = 'Bitte die Referenz 4711 angeben.';
    assert.match(p.document.value.zahlungsbedingung_text, /4711 angeben\.[\s\S]*9,94 CHF/);
    line.einzelpreis_netto = '';
    assert.doesNotMatch(p.document.value.zahlungsbedingung_text, /CHF/);
    p.form.skonto_prozent = '';
    assert.equal(p.document.value.zahlungsbedingung_text, 'Bitte die Referenz 4711 angeben.');
  } finally { h.close(); }
});

test('discount terms follow edits, draft reload and removal without changing the normal due date', async () => {
  const h = harness({ fetcher: outgoingFetch });
  const p = await h.editor();
  p.manualInvoiceDate.value = true;
  const normal = p.document.value.zahlungsbedingung_text;
  const due = p.document.value.faelligkeitsdatum;
  p.form.skonto_prozent = '2,50';
  assert.equal(p.paymentTerms.value, normal);
  assert.equal(p.validation.validate(), false);
  assert.match(p.validation.issues.value[0].message, /Skontofrist/);
  p.form.skonto_tage = 1;
  assert.equal(p.validation.validate(), true);
  assert.match(p.paymentTerms.value, /30 Tagen nach Versand der Rechnung/);
  assert.match(p.paymentTerms.value, /1 Tag nach Rechnungsdatum.*2,5 % Skonto/);
  assert.equal(p.document.value.skonto_prozent, '2.50');
  assert.equal(p.document.value.faelligkeitsdatum, due);
  const original = plain(p.document.value);
  h.close();

  const restored = harness({ storage: h.storage, fetcher: outgoingFetch });
  try {
    const q = await restored.editor();
    assert.deepEqual(plain(q.document.value), original);
    q.form.skonto_prozent = '3';
    q.form.skonto_tage = '14';
    assert.match(q.paymentTerms.value, /14 Tagen nach Rechnungsdatum.*3 % Skonto/);
    assert.doesNotMatch(q.paymentTerms.value, /2,5 %/);
    for (const rate of ['0', '']) {
      q.form.skonto_prozent = rate;
      assert.equal(q.paymentTerms.value, normal);
      assert.equal(q.document.value.skonto_tage, null);
      assert.equal(q.document.value.skonto_prozent, '0');
    }
  } finally { restored.close(); }
});

test('discount terms keep custom instructions and update once after reopening a saved invoice', async () => {
  const reference = 'Bitte bei Überweisung auf unser Vereinskonto die Referenz 4711 nennen.';
  const invoiceId = 'be262040-898e-4577-8e30-865487c335ae';
  const h = harness({ invoiceId, fetcher: async url => {
    if (url.endsWith('/invoice/' + invoiceId)) return {
      version: 1, budget_id: 1, format: 'zugferd', dispatch_data: { payment_days: 30, custom_payment_terms: true },
      document: { rechnungsnummer: 'RE-15', skonto_prozent: '2.00', skonto_tage: 10,
        zahlungsbedingung_text: reference + '\n' + outgoingAmounts.discountPaymentTerms(2, 10) + '\nMit Skonto überweisen Sie 1.209,32 €.',
        posten: [outgoingDocument.newDocumentLine(1)] },
    };
    return outgoingFetch(url);
  } });
  try {
    const p = await h.editor();
    assert.equal(p.paymentTerms.value, reference);
    p.form.skonto_tage = 7;
    assert.equal(p.document.value.zahlungsbedingung_text, reference + '\n' + outgoingAmounts.discountPaymentTerms(2, 7));
    p.form.skonto_prozent = '0';
    assert.equal(p.document.value.zahlungsbedingung_text, reference);
    p.form.skonto_prozent = '2';
    p.paymentTerms.value = 'Bei Zahlung binnen sieben Tagen gewähren wir 2 % Skonto.';
    assert.equal(p.document.value.zahlungsbedingung_text, p.paymentTerms.value);
    p.changePaymentTermsMode(false);
    assert.equal(p.paymentTerms.value, outgoingAmounts.standardPaymentTerms(30) + '\n' + outgoingAmounts.discountPaymentTerms(2, 7));
  } finally { h.close(); }
});

test('automatic payment terms follow the deadline until explicitly edited and survive draft reload', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  assert.equal(p.customPaymentTerms.value, false);
  assert.match(p.document.value.zahlungsbedingung_text, /30 Tagen nach Rechnungsdatum/);
  p.paymentDays.value = 45;
  assert.match(p.document.value.zahlungsbedingung_text, /45 Tagen nach Rechnungsdatum/);
  p.manualInvoiceDate.value = true;
  assert.match(p.document.value.zahlungsbedingung_text, /45 Tagen nach Versand der Rechnung/);

  p.changePaymentTermsMode(true);
  assert.equal(p.customPaymentTerms.value, true);
  assert.match(p.paymentTerms.value, /45 Tagen nach Versand der Rechnung/);
  p.paymentTerms.value = 'Bitte Zahlungsreferenz 4711 angeben.';
  p.paymentDays.value = 60;
  await vue.nextTick();
  assert.equal(p.document.value.zahlungsbedingung_text, 'Bitte Zahlungsreferenz 4711 angeben.');
  h.close();

  const restored = harness({ storage: h.storage, fetcher: outgoingFetch }); const q = await restored.editor();
  assert.equal(q.customPaymentTerms.value, true);
  assert.equal(q.paymentTerms.value, 'Bitte Zahlungsreferenz 4711 angeben.');
  q.changePaymentTermsMode(false);
  assert.equal(q.customPaymentTerms.value, false);
  assert.match(q.document.value.zahlungsbedingung_text, /60 Tagen nach Versand der Rechnung/);
  restored.close();
});

test('historical templates supply content without assigning their old budget to a new invoice', async () => {
  const h = harness({ fetcher: outgoingFetch });
  try {
    const p = await h.editor();
    p.selectedTemplate.value = { id: 1, budget_id: 7, budget_bookable: false, data: {
      betreff: 'Jahresveranstaltung', waehrung: 'EUR', payment_days: 21,
      zahlungsbedingung_text: 'Zahlbar in 21 Tagen', posten: [outgoingDocument.newDocumentLine(1)],
    } };
    p.budgetId.value = null;
    p.applyTemplate();
    assert.equal(p.budgetId.value, null);
    assert.equal(p.document.value.betreff, 'Jahresveranstaltung');
    assert.match(p.notice.value, /B7.*aktuelles Budget auswählen/);
    p.budgetId.value = 42;
    p.applyTemplate();
    assert.equal(p.budgetId.value, 42);
    assert.match(p.notice.value, /Budgetauswahl bleibt erhalten/);
    p.selectedTemplate.value.budget_bookable = true;
    p.applyTemplate();
    assert.equal(p.budgetId.value, 7);
  } finally { h.close(); }
});

test('templates recompute stale standard text and retain individually formulated terms', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  p.selectedTemplate.value = { id: 1, data: {
    waehrung: 'EUR', payment_days: 21, zahlungsbedingung_text: outgoingAmounts.standardPaymentTerms(30),
    posten: [outgoingDocument.newDocumentLine(1)],
  } };
  p.applyTemplate();
  assert.equal(p.customPaymentTerms.value, false);
  assert.match(p.document.value.zahlungsbedingung_text, /21 Tagen nach Rechnungsdatum/);
  p.selectedTemplate.value.data.zahlungsbedingung_text = 'Bitte die vereinbarte Buchungsreferenz angeben.';
  p.applyTemplate();
  assert.equal(p.customPaymentTerms.value, true);
  assert.equal(p.document.value.zahlungsbedingung_text, p.selectedTemplate.value.data.zahlungsbedingung_text);
  h.close();
});

test('optional section budgets survive an offline reload and disabling allocation keeps the single-budget payload', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  assert.equal(p.multipleBudgets.value, false);
  assert.equal(p.budgetAllocation.value.lines, null);
  p.budgetId.value = 1; p.multipleBudgets.value = true; p.sectionBudgets.value = { house: 2 };
  p.lines.value = [{ ...outgoingDocument.newDocumentLine(1), abschnitt_id: 'house', abschnitt: 'Vermietung', beschreibung: 'Miete', menge: '1', einzelpreis_netto: '100', steuerkategorie: 'S', umsatzsteuersatz: '19', steuerbefreiungsgrund: null }];
  assert.equal(p.budgetAllocation.value.lines[0].shares[0].budget_id, 2);
  assert.equal(p.budgetAllocation.value.lines[0].amount, '119.00');
  h.close();
  const next = harness({ storage: h.storage }); const q = await next.editor();
  assert.equal(q.multipleBudgets.value, true);
  assert.equal(q.sectionBudgets.value.house, 2);
  assert.equal(q.lines.value[0].abschnitt, 'Vermietung');
  q.multipleBudgets.value = false;
  assert.equal(q.budgetAllocation.value.lines, null);
  next.close();
});

test('incoming quantity splits and the optional allocation flag survive offline draft restoration', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.editor();
  assert.equal(p.multipleBudgets.value, false);
  p.multipleBudgets.value = true;
  p.budgetDistribution.value = [{ position: 'manual:1', description: 'Pflaster', amount: '60', quantity: '100', mode: 'quantity', shares: [{ budgetId: 1, value: '50' }, { budgetId: 2, value: '50' }] }];
  h.close();
  const next = harness({ kind: 'incoming', storage: h.storage }); const q = await next.editor();
  assert.equal(q.multipleBudgets.value, true);
  assert.equal(q.budgetDistribution.value[0].shares[1].value, '50');
  next.close();
});

test('outgoing editor validates the period in days before reserving a number and restores explicit date choice', async () => {
  const requests = [];
  const h = harness({ fetcher: async url => { requests.push(url); return outgoingFetch(url); } });
  const p = await h.editor();
  let validity = '';
  p.deadlineInput.value = { setCustomValidity: message => { validity = message; }, reportValidity() {} };
  assert.equal(p.manualInvoiceDate.value, false);
  p.paymentDays.value = 13; p.budgetId.value = 1;
  await vue.nextTick();
  assert.match(validity, /mindestens 14 Tage/);
  await p.preview();
  assert.match(p.error.value, /mindestens 14 Tage/);
  assert.deepEqual(requests, ['/api/v1/issuer', '/api/v1/outgoing/settings']);
  p.paymentDays.value = 14; await vue.nextTick();
  assert.equal(p.deadlineError.value, ''); assert.equal(validity, '');
  p.manualInvoiceDate.value = true;
  p.form.rechnungsdatum = '2026-10-20'; await vue.nextTick();
  assert.equal(p.deadlineError.value, '');
  h.close();
  const restored = harness({ storage: h.storage, fetcher: outgoingFetch }); const q = await restored.editor();
  assert.equal(q.paymentDays.value, 14);
  assert.equal(q.manualInvoiceDate.value, true);
  assert.equal(q.form.rechnungsdatum, '2026-10-20');
  assert.equal(q.deadlineError.value, '');
  restored.close();
});

test('legacy template deadlines are visibly invalid until corrected', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  p.selectedTemplate.value = { id: 1, data: { waehrung: 'EUR', payment_days: 7,
    zahlungsbedingung_text: '7 Tage', posten: [outgoingDocument.newDocumentLine(1)] } };
  p.applyTemplate(); await vue.nextTick();
  assert.match(p.deadlineError.value, /mindestens 14 Tage/);
  p.paymentDays.value = 14; await vue.nextTick();
  assert.equal(p.deadlineError.value, '');
  h.close();
});

test('outgoing form restores every input before network access without resetting number, dates or recipient decision', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  p.form.kunde_name = 'Kunde'; p.form.rechnungsdatum = '2026-10-24'; p.form.faelligkeitsdatum = '2026-12-31';
  p.form.einleitung = 'Sehr geehrte Frau Beispiel,\n\nvielen Dank für Ihren Auftrag.';
  p.budgetId.value = 7; await vue.nextTick();
  p.form.rechnungsnummer = 'RE-42'; p.reservationKey.value = 'reserved';
  p.lines.value.push({ ...outgoingDocument.newDocumentLine(2), beschreibung: 'Weitere Leistung', menge: '2,5' });
  p.notes.value = 'Interne Notiz'; p.saveRecipient.value = false; p.format.value = 'xrechnung';
  const expected = JSON.parse(h.storage.text.get(h.key)).state;
  h.close();
  const next = harness({ storage: h.storage }); const q = await next.editor();
  assert.deepEqual(plain(q.form), expected.form); assert.deepEqual(plain(q.lines.value), expected.lines);
  assert.equal(q.reservationKey.value, 'reserved'); assert.equal(q.saveRecipient.value, false);
  assert.equal(q.notes.value, 'Interne Notiz'); assert.equal(q.budgetId.value, 7);
  assert.equal(q.loaded.value, true); assert.equal(q.draft.restored.value, true);
  next.close();
});

test('templates copy their introduction and legacy templates clear it; editing invalidates the PDF preview', async () => {
  const h = harness({ fetcher: outgoingFetch }); const p = await h.editor();
  p.selectedTemplate.value = { id: 1, data: { betreff: 'Projekt A', einleitung: 'Guten Tag,\n\nvielen Dank!',
    waehrung: 'EUR', payment_days: 30, zahlungsbedingung_text: '30 Tage', posten: [outgoingDocument.newDocumentLine(1)] } };
  p.applyTemplate();
  assert.equal(p.form.einleitung, 'Guten Tag,\n\nvielen Dank!');
  assert.equal(p.document.value.einleitung, p.form.einleitung);
  await vue.nextTick();
  p.generated.value = {}; p.previewSource.value = p.fingerprint.value;
  assert.equal(p.previewCurrent.value, true);
  p.form.einleitung = 'Persönliche Anrede';
  assert.equal(p.previewCurrent.value, false);
  await vue.nextTick();
  assert.equal(p.generated.value, null);
  delete p.selectedTemplate.value.data.einleitung;
  p.applyTemplate();
  assert.equal(p.form.einleitung, '');
  assert.equal(p.document.value.einleitung, null);
  h.close();
});

test('text recognition needs an available service and a PDF, even for cached suggestions', async () => {
  const calls = [];
  let available = false;
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/availability')) return { available };
    calls.push(url);
    return { llm_status: 'disabled', text: 'Not for display' };
  } });
  const p = await h.editor();
  p.file.value = new File(['pdf'], 'Test.PDF', { type: 'application/pdf' });
  assert.equal(p.canReadText.value, false);
  await p.readText();
  p.preview.value = { filename: 'Test.PDF', structured: false };
  await new Promise(resolve => setImmediate(resolve));
  p.aiSuggestions.value = { description: 'Old suggestion' };
  p.acceptSuggestions();
  assert.equal(p.form.description, '');
  await p.readText();
  assert.deepEqual(calls, []);
  available = true;
  h.events.get('focus')();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(p.canReadText.value, true);
  p.file.value = new File(['xml'], 'Test.xml', { type: 'application/xml' });
  assert.equal(p.canReadText.value, false);
  await p.readText();
  assert.deepEqual(calls, []);
  p.file.value = new File(['pdf'], 'Test.PDF', { type: 'application/pdf' });
  await new Promise(resolve => setImmediate(resolve));
  await p.readText();
  assert.deepEqual(calls, ['/api/v1/ocr/']);
  assert.equal(p.canReadText.value, false);
  assert.equal(p.ocrText.value, '');
  h.close();
});

test('a late availability response cannot show recognition for a replacement XML', async () => {
  const deferred = Promise.withResolvers();
  const h = harness({ kind: 'incoming', fetcher: async url => url.endsWith('/requirements') ? { required_fields: [] } : deferred.promise });
  const p = await h.editor();
  p.preview.value = { filename: 'Test.pdf', structured: false };
  p.file.value = new File(['pdf'], 'Test.pdf', { type: 'application/pdf' });
  p.file.value = new File(['xml'], 'Test.xml', { type: 'application/xml' });
  deferred.resolve({ available: true });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(p.canReadText.value, false);
  h.close();
});

test('activated PDF extraction suggests fields without overwriting manual input', async () => {
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/availability')) return { available: true };
    return { llm_status: 'success', text: 'PDF', structured_data: { rechnungsnummer: '123', betreff: 'Test' } };
  } });
  const p = await h.editor();
  assert.equal(p.canReadText.value, false);
  p.file.value = new File(['pdf'], 'beleg.pdf', { type: 'application/pdf' });
  p.preview.value = { filename: 'beleg.pdf', structured: false };
  p.form.description = 'Manuell';
  await new Promise(resolve => setImmediate(resolve));
  await p.readText();
  assert.equal(p.ocrText.value, 'PDF');
  assert.equal(p.form.invoice_number, '');
  p.acceptSuggestions();
  assert.equal(p.form.invoice_number, '123');
  assert.equal(p.form.description, 'Manuell');
  h.close();
});

test('standalone credit keeps the document, entered data and issuer when switching modes and restoring a local draft', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.editor();
  p.file.value = new File(['credit'], 'GS.pdf', { type: 'application/pdf' });
  p.preview.value = { filename: 'GS.pdf', structured: false, suggested: {}, pruefbericht: { status: 'nicht_unterstuetzt', issues: [] } };
  p.form.invoice_number = 'GS-1'; p.form.amount = '420,00'; p.form.description = 'Sanitätsdienst';
  p.issuerVat.value = 'DE123456789';
  p.reviewed.value = true; p.changeKind('credit');
  assert.equal(p.reviewed.value, false);
  p.checkField('amount');
  assert.equal(p.form.payment_amount, '420,00');
  p.changeKind('correction'); p.changeKind('credit');
  h.storage.confirm = true; await h.guards.leave(); h.close();
  const next = harness({ storage: h.storage, kind: 'incoming' }); const q = await next.editor();
  assert.equal(q.supplierCredit.value, true);
  assert.equal(q.issuerVat.value, 'DE123456789');
  assert.equal(q.form.description, 'Sanitätsdienst');
  assert.equal(q.form.invoice_number, 'GS-1');
  assert.equal(await q.file.value.text(), 'credit');
  next.close();
});

test('adding PDF or XML discounts clears a previous debit and removing terms never restores it', async () => {
  const h = harness({ kind: 'incoming' });
  const p = await h.editor();
  p.preview.value = { plain_pdf: true, suggested: {} };
  p.paymentMethod.value = 'direct_debit';
  assert.equal(p.canUseDebit.value, true);
  p.discount.value[0].percent = '2,5';
  await vue.nextTick();
  assert.equal(p.canUseDebit.value, false);
  assert.equal(p.paymentMethod.value, 'transfer');
  p.discount.value = manualDiscount.discountDrafts();
  await vue.nextTick();
  assert.equal(p.canUseDebit.value, true);
  assert.equal(p.paymentMethod.value, 'transfer');
  p.preview.value = { structured: true, suggested: {} };
  p.metadata.value = { skontostaffeln: [{ prozent: '2.50' }, { prozent: '1.50' }] };
  p.paymentMethod.value = 'direct_debit';
  await vue.nextTick();
  assert.equal(p.canUseDebit.value, false);
  assert.equal(p.paymentMethod.value, 'transfer');
  h.close();
});

test('incoming form restores manual review, OCR, notes and original even when session/network requests fail', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.editor();
  p.file.value = new File(['original'], 'rechnung.xml', { type: 'application/xml' });
  p.preview.value = { filename: 'rechnung.xml', structured: false, suggested: {}, pruefbericht: { status: 'gueltig', issues: [] } };
  p.form.invoice_number = 'E-12'; p.form.amount = '45,67'; p.budgetId.value = 11;
  p.paymentMethod.value = 'direct_debit';
  p.notes.value = 'Beleg geprüft'; p.reviewReason.value = 'Mit Original verglichen'; p.reviewed.value = true;
  p.ocrText.value = 'Vollständiger Text'; p.aiSuggestions.value = { supplier_name: 'Vorschlag' };
  h.storage.confirm = true; await h.guards.leave();
  const expected = JSON.parse(h.storage.text.get(h.key)).state; h.close();
  const next = harness({ storage: h.storage, kind: 'incoming' }); const q = await next.editor();
  assert.deepEqual(plain(q.form), expected.form); assert.equal(q.reviewed.value, true);
  assert.equal(q.paymentMethod.value, 'direct_debit');
  assert.equal(q.reviewReason.value, expected.reviewReason); assert.equal(q.notes.value, expected.notes);
  assert.equal(q.canReadText.value, false);
  assert.equal(q.ocrText.value, expected.ocrText); assert.deepEqual(plain(q.aiSuggestions.value), expected.aiSuggestions);
  assert.equal(await q.file.value.text(), 'original'); assert.match(q.originalUrl.value, /^blob:/);
  next.close();
});

test('a missing or mismatched binary attachment never restores the wrong original over the typed inputs', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.draft();
  p.form.name = 'Retain despite missing file'; p.file.value = new File(['xml'], 'invoice.xml');
  h.storage.confirm = true; await h.guards.leave(); h.close();
  h.storage.files.set(h.key, { id: 'another-version', file: new File(['other'], 'wrong.xml') });
  const next = harness({ kind: 'incoming', storage: h.storage }); const q = await next.draft();
  assert.equal(q.form.name, 'Retain despite missing file'); assert.equal(q.file.value, null);
  assert.match(q.draft.error.value, /Rechnungsoriginal ist jedoch nicht verfügbar/); next.close();
});

test('outgoing server failure retains the draft; only a successful save clears it', async () => {
  let accept = false;
  const h = harness({ fetcher: async (url, options) => {
    if (url.endsWith('/outgoing-e-invoices/invoice') && options.method === 'POST') {
      if (!accept) throw Error('offline');
      return { id: 99 };
    }
    return outgoingFetch(url);
  } });
  const p = await h.editor(); p.form.kunde_name = 'Test'; p.budgetId.value = 1;
  await vue.nextTick();
  p.saveRecipient.value = false; p.generated.value = {}; p.previewSource.value = p.fingerprint.value;
  await p.save();
  assert.equal(h.storage.text.has(h.key), true); assert.equal(p.draft.dirty.value, true);
  accept = true; await p.save();
  assert.equal(h.storage.text.has(h.key), false); assert.equal(p.draft.dirty.value, false);
  assert.equal(await h.guards.leave(), true); h.close();
});

const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};

test('outgoing preview shows the actual number and generation phases and rejects repeat clicks', async () => {
  const number = deferred(), generation = deferred(), numberStarted = deferred(), generationStarted = deferred();
  let reservations = 0, generations = 0;
  const h = harness({ fetcher: async (url, options) => {
    if (url.endsWith('/outgoing/number')) { reservations++; numberStarted.resolve(); return number.promise; }
    if (url.endsWith('/generate')) { generations++; generationStarted.resolve(); return generation.promise; }
    return outgoingFetch(url, options);
  } });
  const p = await h.editor(); p.budgetId.value = 1; await vue.nextTick();
  const first = p.preview();
  assert.equal(p.busy.value, true); assert.equal(p.progress.value, 'number');
  await numberStarted.promise;
  await p.preview(); assert.equal(reservations, 1);
  number.resolve({ number: 'RE-42' });
  await generationStarted.promise;
  assert.equal(p.progress.value, 'generate'); assert.equal(p.form.rechnungsnummer, 'RE-42');
  await p.preview(); assert.equal(generations, 1);
  generation.resolve({ generated: true, pruefbericht: { status: 'gueltig' }, pdf_base64: 'JVBERi0=', xml_base64: 'PD94bWw=' });
  await first;
  assert.equal(p.busy.value, false); assert.equal(p.progress.value, null);
  assert.equal(p.previewCurrent.value, true); h.close();
});

test('outgoing save stays visibly busy through navigation, sends once and recovers after errors', async () => {
  const saved = deferred(), saveStarted = deferred(), navigated = deferred(), navigationStarted = deferred();
  let calls = 0, fail = true;
  const h = harness({ fetcher: async (url, options) => {
    if (url.endsWith('/outgoing-e-invoices/invoice')) {
      calls++; if (fail) throw { data: { detail: 'Dokumentdienst nicht erreichbar.' } };
      saveStarted.resolve(); return saved.promise;
    }
    return outgoingFetch(url, options);
  }, navigate: async url => { navigationStarted.resolve(url); await navigated.promise; } });
  const p = await h.editor(); p.budgetId.value = 1; p.form.kunde_name = 'Test'; await vue.nextTick();
  p.saveRecipient.value = false; p.generated.value = {}; p.previewSource.value = p.fingerprint.value;
  await p.save();
  assert.equal(p.busy.value, false); assert.equal(p.progress.value, null);
  assert.match(p.error.value, /Dokumentdienst nicht erreichbar/);
  assert.equal(p.draft.dirty.value, true);
  fail = false;
  const saving = p.save();
  assert.equal(p.progress.value, 'save'); assert.equal(p.error.value, '');
  await saveStarted.promise;
  await p.save(); await p.preview(); assert.equal(calls, 2);
  saved.resolve({ id: 99 });
  assert.equal(await navigationStarted.promise, '/rechnungen/RechnungsDetails?id=99');
  assert.equal(p.progress.value, 'navigate'); assert.equal(p.busy.value, true);
  assert.equal(p.draft.dirty.value, false);
  navigated.resolve(); await saving;
  assert.equal(p.progress.value, null); assert.equal(p.busy.value, false); h.close();
});

test('dropping a single PDF runs the same preview as picking a file, with no second upload while busy', async t => {
  const pending = deferred();
  const files = [];
  const h = harness({ kind: 'incoming', fetcher: async (url, options) => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/preview')) {
      files.push(options.body.get('datei').name);
      return pending.promise;
    }
    throw Error('Unexpected request');
  } });
  t.after(() => h.close());
  const page = await h.editor();
  const transfer = { types: ['Files'], files: [new File(['test'], 'original.PDF')] };
  page.dragOver({ dataTransfer: transfer });
  assert.equal(transfer.dropEffect, 'copy');
  assert.equal(page.dragging.value, true);
  const upload = page.dropFile({ dataTransfer: transfer });
  assert.equal(page.dragging.value, false);
  await page.dropFile({ dataTransfer: transfer });
  await page.selectFile({ target: { files: [new File(['xml'], 'next.xml')] } });
  assert.deepEqual(files, ['original.PDF']);
  pending.resolve({ structured: false, suggested: { amount: '45.00' } });
  await upload;
  assert.equal(page.hasPdf.value, true);
  assert.equal(page.form.amount, '45.00');
  await page.dropFile({ dataTransfer: { files: [new File(['new'], 'other.xml')] } });
  assert.equal(page.file.value.name, 'original.PDF');
  assert.equal(files.length, 1);
});

test('standalone XML puts the preview next to the original even if no positions are available', async t => {
  const h = harness({ kind: 'incoming', fetcher: async () => ({ required_fields: [], available: false }) });
  t.after(() => h.close());
  const page = await h.editor();
  page.originalUrl.value = 'blob:demo';
  page.preview.value = { filename: 'RE-17.XML', structured: true, suggested: {}, pruefbericht: { scope: 'xml' } };
  page.metadata.value = { posten: [] };
  assert.equal(page.xmlOnly.value, true);
  page.metadata.value.posten.push({ beschreibung: 'Erste Position' });
  assert.equal(page.xmlOnly.value, true);
  page.hasPdf.value = true;
  assert.equal(page.xmlOnly.value, false);
  page.hasPdf.value = false;
  page.preview.value.pruefbericht.scope = 'hybrid_pdf';
  assert.equal(page.xmlOnly.value, false);
  page.preview.value.filename = 'original.pdf';
  page.preview.value.pruefbericht.scope = 'xml';
  assert.equal(page.xmlOnly.value, false);
  page.preview.value.filename = 'original.xml';
  page.originalUrl.value = '';
  assert.equal(page.xmlOnly.value, false);
});

test('invalid drops preserve manual data and do not request a preview', async t => {
  let previews = 0;
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/preview')) previews++;
    return { required_fields: [] };
  } });
  t.after(() => h.close());
  const page = await h.editor();
  page.form.description = 'Bestehende Angabe';
  const file = new File(['a'], 'original.pdf');
  for (const files of [[file, file], [new File([], 'empty.pdf')], [new File(['no'], 'invoice.txt')], [{ size: 10485761, name: 'large.xml' }]]) {
    await page.dropFile({ dataTransfer: { files } });
    assert.match(page.error.value, files.length > 1 ? /genau eine Rechnung/ : /10 MiB/);
    assert.equal(page.form.description, 'Bestehende Angabe');
    assert.equal(page.file.value, null);
  }
  assert.equal(previews, 0);
});

test('reattaching an unavailable original preserves recovered manual entries and review notes', async () => {
  const h = harness({ kind: 'incoming' }); const p = await h.editor();
  p.file.value = new File(['xml'], 'invoice.xml');
  p.preview.value = { filename: 'invoice.xml', structured: false, suggested: {}, pruefbericht: { status: 'gueltig', issues: [] } };
  p.form.supplier_name = 'Manuell korrigierter Lieferant'; p.form.amount = '123,45';
  p.reviewReason.value = 'Ursprüngliche Prüfung'; p.notes.value = 'Aufbewahren';
  h.storage.confirm = true; await h.guards.leave(); h.close(); h.storage.files.clear();
  const next = harness({ kind: 'incoming', storage: h.storage, fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [], version_number: 1, version_id: 'test' };
    if (url.endsWith('/preview')) return { filename: 'invoice.xml', structured: false, suggested: { supplier_name: 'Extrahierter Wert', amount: '10' }, pruefbericht: { status: 'gueltig', issues: [] } };
    throw Error('Unexpected request');
  } });
  const q = await next.editor();
  await q.selectFile({ target: { files: [new File(['xml'], 'invoice.xml')] } });
  assert.equal(q.form.supplier_name, 'Manuell korrigierter Lieferant'); assert.equal(q.form.amount, '123,45');
  assert.equal(q.reviewReason.value, 'Ursprüngliche Prüfung'); assert.equal(q.notes.value, 'Aufbewahren');
  assert.equal(q.draft.error.value, ''); next.close();
});

test('PDF terms survive draft restoration, are validated and never reduce the submitted payable', async () => {
  const h = harness({ kind: 'incoming' });
  const p = await h.editor();
  p.file.value = new File(['pdf'], 'Skonto.pdf', { type: 'application/pdf' });
  p.preview.value = { filename: 'Skonto.pdf', plain_pdf: true, structured: false, suggested: {}, pruefbericht: { status: 'nicht_unterstuetzt', issues: [] } };
  Object.assign(p.form, { invoice_number: 'PDF-01', invoice_date: '2026-12-17', amount: '1250,00', payment_amount: '1200,00' });
  p.discount.value = [{ percent: '2,5', mode: 'date', term: '2026-12-30' }];
  p.budgetId.value = 1; p.reviewReason.value = 'Am Original geprüft';
  await vue.nextTick(); h.close();
  let submitted;
  const next = harness({ storage: h.storage, kind: 'incoming', fetcher: async (url, options) => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/invoice')) {
      submitted = JSON.parse(options.body.get('data'));
      return { id: 100 };
    }
    throw Error('Unexpected request');
  } });
  const q = await next.editor();
  assert.equal(q.canEnterDiscount.value, true);
  assert.equal(q.discount.value[0].term, '2026-12-30');
  q.discount.value[0].percent = '100'; q.reviewed.value = true;
  await q.save();
  assert.equal(submitted, undefined);
  assert.ok(q.fieldErrors.value.manual_discount);
  q.discount.value[0].percent = '2,5';
  await q.save();
  assert.deepEqual(submitted.manual_discount, { percent: '2.50', deadline: '2026-12-30' });
  assert.equal(submitted.invoice.payment_amount, '1200.00');
  assert.equal(submitted.invoice.amount, '1250.00');
  q.changeKind('credit');
  assert.equal(q.discount.value[0].percent, '');
  assert.equal(q.canEnterDiscount.value, false);
  next.close();
});

test('gross follows through until a manual or extracted payable takes precedence', async t => {
  const h = harness({ kind: 'incoming' });
  t.after(() => h.close());
  const p = await h.editor();
  p.form.amount = '1250,00';
  assert.equal(p.form.payment_amount, '1250,00');
  p.form.amount = '1500';
  assert.equal(p.form.payment_amount, '1500');
  p.form.payment_amount = '500';
  p.payable.input('payment_amount');
  p.form.amount = '500'; p.form.amount = '800';
  assert.equal(p.form.payment_amount, '500');
  p.form.payment_amount = '';
  p.payable.input('payment_amount');
  p.checkField('payment_amount');
  assert.equal(p.form.payment_amount, '800');
  p.populate({ amount: '119.00', payment_amount: '69.00' });
  p.form.amount = '120.00';
  assert.equal(p.form.payment_amount, '69.00');
  p.populate({ amount: '100.00', payment_amount: '0' });
  p.form.amount = '150';
  assert.equal(p.form.payment_amount, '0');
  p.populate({ amount: '200.00' });
  assert.equal(p.form.payment_amount, '200.00');
  p.form.amount = '450,00';
  assert.equal(p.form.payment_amount, '450,00');
});

test('staged PDF terms and a manual payable survive draft restoration together', async () => {
  const h = harness({ kind: 'incoming' });
  const p = await h.editor();
  p.form.amount = '1250';
  p.form.payment_amount = '1000';
  p.payable.input('payment_amount');
  p.discount.value = [{ percent: '2,5', mode: 'days', term: '7' }, { percent: '1,5', mode: 'days', term: '14' }];
  await vue.nextTick(); h.close();
  const next = harness({ kind: 'incoming', storage: h.storage });
  const q = await next.editor();
  q.form.amount = '1500';
  assert.equal(q.form.payment_amount, '1000');
  assert.deepEqual(plain(q.discount.value), plain(p.discount.value));
  next.close();
});

test('missing multipart parts produce one upload message and leave the draft editable', async () => {
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/invoice')) {
      throw { data: { detail: ['datei', 'data'].map(field => ({ type: 'missing', loc: ['body', field] })) } };
    }
    throw Error('Unexpected request');
  } });
  const p = await h.editor();
  p.file.value = new File(['pdf'], 'Test.pdf', { type: 'application/pdf' });
  p.preview.value = { filename: 'Test.pdf', structured: false, suggested: {}, pruefbericht: { status: 'nicht_unterstuetzt', issues: [] } };
  Object.assign(p.form, { amount: '120', payment_amount: '120', invoice_number: 'RE-120', description: 'Testrechnung' });
  p.budgetId.value = 1; p.reviewed.value = true; p.reviewReason.value = 'Mit dem Beleg verglichen';
  await p.save();
  assert.match(p.error.value, /nicht vollständig übertragen/);
  assert.deepEqual(Object.keys(p.fieldErrors.value), []);
  assert.equal(p.draft.dirty.value, true);
  assert.equal(p.form.invoice_number, 'RE-120');
  assert.equal(await p.file.value.text(), 'pdf');
  p.apiError({ data: { detail: [{ loc: ['body', 'invoice', 'amount'] }] } });
  assert.match(p.fieldErrors.value.amount, /Bruttobetrag/);
  h.close();
});

test('incoming server failure retains all data and file; successful save clears both', async () => {
  let accept = false;
  const h = harness({ kind: 'incoming', fetcher: async (url, options) => {
    if (url.endsWith('/requirements')) return { required_fields: [], version_number: 1, version_id: 'test' };
    if (url.endsWith('/incoming-e-invoices/invoice') && options.method === 'POST') {
      if (!accept) throw Error('offline');
      return { id: 100 };
    }
    throw Error('Unexpected request');
  } });
  const p = await h.editor(); p.file.value = new File(['xml'], 'invoice.xml');
  p.preview.value = { structured: false, suggested: {}, pruefbericht: { status: 'gueltig', issues: [] } };
  Object.assign(p.form, { amount: '42.50', invoice_number: 'TEST', description: 'Testrechnung' });
  p.budgetId.value = 1; p.reviewed.value = true; p.reviewReason.value = 'Am Original abgeglichen';
  await p.save();
  assert.equal(h.storage.text.has(h.key), true); assert.equal(p.draft.dirty.value, true);
  accept = true; await p.save();
  assert.equal(h.storage.text.has(h.key), false); assert.equal(h.storage.files.has(h.key), false);
  assert.equal(p.draft.dirty.value, false); h.close();
});

test('a rule preselects the uploaded invoice budget once and the submitted budget remains editable', async () => {
  let submitted;
  const h = harness({ kind: 'incoming', fetcher: async (url, options) => {
    if (url.endsWith('/requirements')) return { required_fields: [], version_number: 1, version_id: 'test' };
    if (url.endsWith('/preview')) return { filename: 'invoice.xml', structured: true, rule_budget_id: 7,
      suggested: { invoice_number: 'RE-7', amount: '10', description: 'Test' }, pruefbericht: { status: 'gueltig' } };
    if (url.endsWith('/invoice')) {
      submitted = JSON.parse(options.body.get('data')).invoice;
      return { id: 100 };
    }
    throw Error('Unexpected request');
  } });
  const p = await h.editor();
  await p.selectFile({ target: { files: [new File(['xml'], 'invoice.xml')] } });
  assert.equal(p.budgetId.value, 7);
  p.budgetId.value = 8;
  await p.checkFile(true);
  assert.equal(p.budgetId.value, 8);
  p.reviewed.value = true;
  await p.save();
  assert.equal(submitted.budget_id, 8);
  assert.ok(!('rule_budget_id' in submitted));
  h.close();
});

test('switching files clears the previous budget and ignores conflicts and incomplete checks', async () => {
  let preview;
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [] };
    if (url.endsWith('/preview')) return { structured: true, suggested: {}, ...preview };
    throw Error('Unexpected request');
  } });
  const p = await h.editor();
  for (const data of [{}, { rule_conflict: true }, { structured: false, rule_budget_id: 7 }]) {
    p.budgetId.value = 3;
    preview = data;
    await p.selectFile({ target: { files: [new File(['xml'], 'replacement.xml')] } });
    assert.equal(p.budgetId.value, null);
  }
  h.close();
});

test('rechecking structured XML preserves corrected fields and a manual payment choice', async () => {
  const h = harness({ kind: 'incoming', fetcher: async url => {
    if (url.endsWith('/requirements')) return { required_fields: [], version_number: 1, version_id: 'test' };
    if (url.endsWith('/preview')) return { filename: 'invoice.xml', structured: true,
      suggested: { amount: '10', iban: 'DE00ZZZ00000000000' }, direct_debit_hint: 'Automatischer Einzug angekündigt',
      pruefbericht: { status: 'gueltig', issues: [] } };
    throw Error('Unexpected request');
  } });
  const p = await h.editor(); p.file.value = new File(['xml'], 'invoice.xml');
  Object.assign(p.form, { amount: '12,50', iban: 'DE89370400440532013000' });
  p.paymentMethod.value = 'transfer';
  await p.checkFile(true);
  assert.equal(p.form.amount, '12,50'); assert.equal(p.form.iban, 'DE89370400440532013000');
  assert.equal(p.paymentMethod.value, 'transfer');
  assert.equal(p.corrections.value.iban.original, 'DE00ZZZ00000000000');
  h.close();
});

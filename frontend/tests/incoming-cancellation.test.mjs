import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createContext, runInContext } from 'node:vm';
import { compileScript, parse } from '@vue/compiler-sfc';
import * as vue from 'vue';
import ts from 'typescript';
import { incomingKind } from '../types/incomingCancellation.ts';
import { journalInvoiceLink, canReverseJournalEntry } from '../utils/budgetJournal.ts';
import * as display from '../utils/invoiceDisplay.ts';

test('manual PDF, positive credit notes and buyer issued originals use the appropriate intake options', () => {
  assert.deepEqual(incomingKind({ metadata: {} }), { initial: 'invoice', fixed: false, allowStandalone: true, allowReference: true });
  const credit = incomingKind({ document_type: '381', metadata: { gesamtbetrag_brutto: '119.00' } });
  assert.equal(credit.initial, 'credit');
  assert.equal(credit.allowReference, true);
  const selfBilled = incomingKind({ document_type: '389' });
  assert.equal(selfBilled.initial, 'credit');
  assert.equal(selfBilled.fixed, true);
  assert.equal(selfBilled.allowReference, false);
  assert.equal(incomingKind({ document_type: '380' }).allowStandalone, false);
});

test('references, corrected invoices and negative originals cannot be booked as standalone income', () => {
  for (const preview of [
    { document_type: '381', metadata: { bezugsrechnung: 'RE-1' } },
    { document_type: '381', metadata: { bezugsrechnungen: [{ nummer: 'RE-1' }] } },
    { document_type: '384' },
    { document_type: '380', metadata: { gesamtbetrag_brutto: '-119.00' } },
  ]) {
    const rules = incomingKind(preview);
    assert.equal(rules.initial, 'correction');
    assert.equal(rules.fixed, true);
    assert.equal(rules.allowStandalone, false);
  }
  assert.equal(incomingKind({ document_type:'380', metadata:{ gesamtbetrag_brutto:'119.00' } }).initial, 'invoice');
});

test('refund journal entries link to the original invoice and cannot be manually reversed', () => {
  const entry = { source:'refund',id:8,invoice_id:42,kind:'expense',amount:'-119.00' };
  assert.equal(journalInvoiceLink(entry), '/rechnungen/RechnungseingangEinzelansicht?id=42');
  assert.equal(canReverseJournalEntry(entry), false);
});

const require = createRequire(import.meta.url);
async function component(canConfirm = true) {
  const { descriptor } = parse(readFileSync(new URL('../components/rechnungen/IncomingCancellationCase.vue',import.meta.url),'utf8'));
  const script = compileScript(descriptor,{ id:'refund-test' }).content;
  const compiled = ts.transpileModule(script,{ compilerOptions:{ module:ts.ModuleKind.CommonJS } }).outputText;
  const calls = [];
  const result = { id:8,version:3,state:'refund_pending',original_invoice_id:42,original_invoice_version:7,
    amount:'119.00',currency:'EUR',can_confirm:canConfirm,can_assign:false,original_paid:true,
    metadata:{},validation_report:{ status:'gueltig',partial_profile:false } };
  const context = createContext({ ...vue, exports:{}, require(name) {
    if (name === '~/utils/invoiceDisplay') return display;
    return require(name);
  }, async $fetch(url,options) {
    if (options?.method === 'POST') {
      calls.push({ url,body:options.body });
      result.state='refunded';result.version++;result.can_confirm=false;
    }
    return structuredClone(result);
  } });
  runInContext(compiled,context);
  const scope = vue.effectScope();
  const state = scope.run(() => context.exports.default.setup({caseId:8},{expose(){},emit(){}}));
  await new Promise(resolve => setImmediate(resolve));
  return { state,calls,stop:()=>scope.stop() };
}

test('opening a refund case does not record repayment or change a budget', async () => {
  const h = await component();
  try { assert.equal(h.state.entry.value.state,'refund_pending');assert.equal(h.calls.length,0); }
  finally { h.stop(); }
});

test('treasury confirmation sends the stored original revision and full refund amount with explicit evidence', async () => {
  const h = await component();
  try {
    h.state.confirmed.value=true;h.state.bookingDate.value='2026-11-05';h.state.reason.value='Synthetic bank reference';
    await h.state.confirm();
    assert.equal(h.calls.length,1);
    assert.equal(h.calls[0].url,'/api/v1/incoming-cancellations/8/confirm-refund');
    assert.deepEqual(JSON.parse(JSON.stringify(h.calls[0].body)),{ version:3,expected_invoice_version:7,confirmed:true,
      received:true,reason:'Synthetic bank reference',amount:'119.00',booking_date:'2026-11-05' });
    assert.equal(h.state.entry.value.state,'refunded');
  } finally { h.stop(); }
});

test('an informational owner view cannot send a treasury confirmation', async () => {
  const h = await component(false);
  try { await h.state.confirm();assert.equal(h.calls.length,0); }
  finally { h.stop(); }
});

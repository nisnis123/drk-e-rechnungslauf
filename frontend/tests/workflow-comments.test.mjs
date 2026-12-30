import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import * as vue from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as budgetWorkflow from '../utils/budgetWorkflow.ts';
import * as presentation from '../utils/workflowPresentation.ts';
import * as dispatch from '../utils/invoiceDispatch.ts';
import * as bankImport from '../services/bankImport.ts';
import * as outgoingDocument from '../services/outgoingDocument.ts';
import * as invoiceDisplay from '../utils/invoiceDisplay.ts';
import * as decimalInput from '../utils/decimalInput.ts';
import * as paymentDates from '../utils/paymentDates.ts';
import * as support from '../utils/supportReference.ts';

const require = createRequire(import.meta.url);
function transpile(source) { return ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText; }
const calls = [], serviceModule = {};
new Function('require', 'exports', transpile(readFileSync(new URL('../services/workflowService.ts', import.meta.url), 'utf8')))(() => ({
  useNuxtApp: () => ({ $api: { post: async (...args) => { calls.push(args); return {}; } } }),
}), serviceModule);

test('workflow requests attach trimmed comments to execution, rejection and payment; empty input stays optional', async () => {
  calls.length = 0;
  const service = serviceModule.useWorkflowService();
  const step = { invoice_version:4, step_id:'BUDGET_APPROVAL', step_position:1 };
  await service.executeNextStep(7, step, '  Bestellt und geliefert.\nGeprüft.  ');
  await service.declineWorkflow(7, 4, 'Falscher Lieferant.');
  await service.completeWorkflow(7, 4, 'Zahlung geprüft.');
  await service.executeNextStep(7, step, ' \n ');
  await service.declineWorkflow(7, 4);
  assert.equal(calls[0][1].comment, 'Bestellt und geliefert.\nGeprüft.');
  assert.equal(calls[0][1].expected_step_id, 'BUDGET_APPROVAL');
  assert.equal(calls[1][1].comment, 'Falscher Lieferant.');
  assert.equal(calls[2][1].comment, 'Zahlung geprüft.');
  assert.deepEqual(calls[2][2], { 'If-Match':'4' });
  assert.equal(Object.hasOwn(calls[3][1], 'comment'), false);
  assert.equal(calls[4][1], undefined);
});

test('payment date reaches the regular workflow and the separate payment confirmation with the revision', async () => {
  calls.length = 0;
  const service = serviceModule.useWorkflowService();
  const day = '2026-12-31';
  await service.executeNextStep('7', { invoice_version:8, step_id:'MARK_AS_PAID', step_position:2 }, '', day);
  await service.completeWorkflow('7', 8, '  Konto geprüft. ', day);
  assert.equal(calls[0][1].payment_date, day);
  assert.equal(calls[0][1].expected_invoice_version, 8);
  assert.deepEqual(calls[1][1], { comment:'Konto geprüft.', payment_date:day });
  assert.deepEqual(calls[1][2], { 'If-Match':'8' });
});

function component(file, resolve = require, globals = {}) {
  const { descriptor } = parse(readFileSync(new URL(file, import.meta.url), 'utf8'));
  const compiled = transpile(compileScript(descriptor, { id:file, inlineTemplate:true }).content);
  const module = {};
  const load = name => name === '~/utils/supportReference' ? support : resolve(name);
  new Function('require', 'exports', ...Object.keys(globals), compiled)(load, module, ...Object.values(globals));
  return module.default;
}
const commentField = component('../components/rechnungen/ActionCommentField.vue');
const helpHint = component('../components/HelpHint.vue');
test('the shared comment field is optional, bounded and escapes text', async () => {
  const html = await renderToString(vue.createSSRApp(commentField, { modelValue:'<script>bad()</script>' }));
  assert.match(html, /Kommentar \(optional\)/);
  assert.match(html, /maxlength="2000"/);
  assert.doesNotMatch(html, /\srequired(?:\s|=|>)/);
  assert.match(html, /&lt;script&gt;bad\(\)&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
});

const step = { invoice_id:7, invoice_version:1, step_id:'BUDGET_APPROVAL', step_position:1,
  description:'Budget prüfen', responsible:'Budgetverantwortung', action:'Freigeben', completed:false, completed_by:null, completed_at:null };
const stepEvidence = component('../components/rechnungen/WorkflowStepEvidence.vue', name =>
  name === '~/utils/invoiceDisplay' ? invoiceDisplay : require(name));
const returnDecision = component('../components/rechnungen/ReturnDecision.vue', name => {
  if (name === '~/services/bankImport') return bankImport;
  if (name === '~/services/outgoingDocument') return outgoingDocument;
  if (name === '~/utils/invoiceDisplay') return invoiceDisplay;
  return require(name);
}, { ref:vue.ref, computed:vue.computed, useId:vue.useId });

const workflowActions = component('../components/rechnungen/WorkflowActions.vue');

async function renderProcess(actions, props = {}, steps = [step], corrections, { today, openMenu, refreshActions } = {}) {
  const scheduled = [];
  const componentFile = '../components/rechnungen/WorkflowStatus.vue';
  const view = component(componentFile, name => {
    if (name === 'vue') return { ...vue, onMounted: callback => vue.onServerPrefetch(async () => { callback();
      await new Promise(setImmediate);
      if (refreshActions) {
        actions = refreshActions;
        assert.equal(scheduled.length, 1);
        await scheduled[0]();
      }
    }) };
    if (name === '~/services/workflowService') return { ...serviceModule, useWorkflowService:() => ({
      getWorkflowsForInvoice:async () => steps.map(item => ({...item})), checkActionRequired:async () => actions, getCurrentAction:async () => 'Freigeben',
    }) };
    if (name === '~/utils/budgetWorkflow') return budgetWorkflow;
    if (name === '~/utils/paymentDates') return today
      ? { ...paymentDates, berlinDay:date => date ? paymentDates.berlinDay(date) : today } : paymentDates;
    if (openMenu && name.endsWith('WorkflowActions.vue')) return {
      __esModule:true, default:props => vue.h(workflowActions, {...props, open:true}),
    };
    if (name === '~/utils/workflowPresentation') return presentation;
    if (name === '~/utils/invoiceDisplay') return invoiceDisplay;
    if (name.endsWith('ActionCommentField.vue')) return { __esModule:true, default:commentField };
    if (name.endsWith('WorkflowStepEvidence.vue')) return { __esModule:true, default:stepEvidence };
    if (name.endsWith('.vue')) return { __esModule:true, default:{ render:() => vue.h('div') } };
    return require(name);
  }, { useBoardName:()=>vue.ref('Ausschuss'), document:{ addEventListener() {}, removeEventListener() {} }, setTimeout:(fn, delay) => {
    if (delay === 2500) scheduled.push(fn);
    return 0;
  }, $fetch:async () => corrections });
  const app = vue.createSSRApp(view, { invoiceId:'7', invoiceNumber:'TEST', version:1, currency:'EUR', outgoing:false, ...props });
  app.component('AppIcon', { render:() => vue.h('svg') });
  app.component('RechnungenReturnDecision', returnDecision);
  for (const name of ['BankManualReturn', 'BudgetInvoiceControl', 'RechnungenInvoiceCreditPdf', 'RechnungenInvoicePreviewDialog',
    'RechnungenInvoiceCreditDialog', 'RechnungenInvoiceWorkflowDialog', 'RechnungenInvoiceSettlementForm', 'RechnungenInvoiceWaiverDecision', 'RechnungenInvoiceCorrections', 'NuxtLink']) {
    app.component(name, { render:() => vue.h('div') });
  }
  return renderToString(app);
}
test('a customer refund shows delivery after approval and before payment, including existing approvals', async () => {
  const steps = [{ ...step, completed:true }, { ...step, step_id:'MARK_AS_PAID', step_position:2, responsible:'Kasse' }];
  const props = { refund:{ kind:'partial', original_number:'RG-1', original_id:'1' } };
  const waiting = await renderProcess({ action:false, paid:false }, props, steps);
  assert.match(waiting, /1 \/ 3.*Rechnung freigeben.*Teilgutschrift versenden.*Aktuell.*Zahlung bestätigen.*Ausstehend/s);
  assert.doesNotMatch(waiting, /Bezahldatum|Zahlung im Konto prüfen/);
  const delivered = await renderProcess({ action:true, paid:false }, { ...props, refundDeliveredAt:'2026-10-10' }, steps);
  assert.match(delivered, /2 \/ 3.*Teilgutschrift versenden.*Erledigt.*Zahlung bestätigen.*Aktuell.*Bezahldatum/s);
  assert.equal(steps[1].step_position, 2);
});

function outgoingTimeline(today, { dueDate = '2027-01-02T00:00:00', reminded = false, pause, wait, closed = false, refreshActions, onStatusChanged } = {}) {
  const steps = ['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED']
    .map((id, index) => ({...step, step_id:id, step_position:index + 1, responsible:'Kasse',
      completed:index === 0 || (index === 1 && reminded) || (index === 4 && closed),
      description:index === 1 ? 'Rechnung versandt; Zahlung noch offen' : ''}));
  return renderProcess({ is_outgoing:true, action:!wait && !pause && !closed, paid:!wait && !closed,
    reminder_wait:wait, reminder_available_from:pause }, { outgoing:true, dueDate, closed, onStatusChanged }, steps, {
    can_record_payment:!closed, balance:{tracked:true,outstanding:closed ? '0' : '119.00',refundable:'0'},
    timeline:[], credits:[], return_review:pause ? {pending:false, pause_until:pause, tasks:[], allowed:[], day:'2026-12-28', fee:'0'} : null,
  }, { today, openMenu:true, refreshActions });
}

test('payment comes first until three calendar days before the deadline, with the same menu', async () => {
  for (const [today, expected] of [['2026-12-29', 'Zahlungseingang bestätigen'],
    ['2026-12-30', 'Erste Erinnerung versenden'], ['2027-01-02', 'Erste Erinnerung versenden'],
    ['2027-01-03', 'Erste Erinnerung versenden']]) {
    const html = await outgoingTimeline(today);
    assert.equal(html.match(/aria-current="step".*?<h4[^>]*>(.*?)<\/h4>/s)?.[1], expected, today);
    assert.equal((html.match(/>Zahlungseingang bestätigen<\/h4>/g) || []).length, 1);
    assert.doesNotMatch(html, /Zweite Zahlungserinnerung versenden|Mahnverfahren dokumentieren/);
    assert.match(html, /Zahlung erfassen.*Weitere Optionen.*Zahlungserinnerung anderweitig versenden.*1\. Erinnerung senden/s);
    if (today === '2026-12-29') {
      assert.match(html, /1 \/ 2/);
      assert.doesNotMatch(html, /Erste Erinnerung versenden/);
    } else {
      assert.match(html, /1 \/ 3/);
    }
  }
});

test('first customer reminder restores later steps even when sent early, closed cases stay closed', async () => {
  const html = await outgoingTimeline('2026-12-29', {reminded:true});
  assert.match(html, /2 \/ 5/);
  assert.match(html, /Erste Erinnerung versenden.*aria-current="step".*Zweite Zahlungserinnerung versenden.*2\. Erinnerung senden.*Mahnverfahren dokumentieren.*Zahlungseingang bestätigen/s);
  assert.doesNotMatch(html, /1\. Erinnerung senden/);
  const closed = await outgoingTimeline('2026-12-29', {closed:true});
  assert.doesNotMatch(closed, /aria-current="step"|Erinnerung versenden|Mahnverfahren dokumentieren|Zahlung erfassen/);
});

test('blocked second reminders focus payment once and show the actual release condition', async () => {
  for (const [options, notice] of [
    [{wait:'delivery'}, /Versand offen.*Mailserver den Versand der ersten bestätigt/s],
    [{wait:'outbox'}, /im Postausgang klären/],
    [{wait:'hold',pause:'2027-01-05'}, /ab dem 05\.01\.2027/],
  ]) {
    const html = await outgoingTimeline('2027-01-04', {reminded:true, ...options});
    assert.match(html, /2 \/ 4/);
    assert.match(html, /aria-current="step".*?<h4[^>]*>Zahlungseingang bestätigen<.*Aktuell.*reminder-notice.*name="info".*Zahlung erfassen/s);
    assert.equal((html.match(/>Zahlungseingang bestätigen<\/h4>/g) || []).length, 1);
    assert.match(html, notice);
    assert.doesNotMatch(html, /Zweite Zahlungserinnerung versenden|2\. Erinnerung senden|weitere Erinnerung versenden|anderweitig versenden/);
  }
});

test('delivery acknowledgement unlocks the second reminder automatically and reloads a changed invoice version', async () => {
  const refreshActions = {is_outgoing:true, action:true, paid:true, invoice_version:1};
  const html = await outgoingTimeline('2026-12-29', {reminded:true, wait:'delivery', refreshActions});
  assert.match(html, /aria-current="step".*?<h4[^>]*>Zweite Zahlungserinnerung versenden<.*2\. Erinnerung senden/s);
  assert.doesNotMatch(html, /reminder-notice|Versand offen/);
  let reloads = 0;
  await outgoingTimeline('2026-12-29', {reminded:true, wait:'delivery', refreshActions:{...refreshActions,invoice_version:2},
    onStatusChanged:() => { reloads++; }});
  assert.equal(reloads, 1);
});

test('missing due dates and reminder pauses preserve payment recording, Berlin calendar includes DST', async () => {
  const missing = await outgoingTimeline('2027-01-15', {dueDate:null});
  assert.match(missing, /Zahlungseingang bestätigen/);
  assert.doesNotMatch(missing, /Erste Erinnerung versenden/);
  const pause = '2027-01-05';
  const early = await outgoingTimeline('2026-12-29', {pause});
  assert.match(early, /Zahlungseingang bestätigen.*Aktuell.*Zahlung erfassen/s);
  const paused = await outgoingTimeline('2027-01-02', {pause});
  assert.match(paused, /Erste Erinnerung versenden.*Pausiert.*Zahlung erfassen/s);
  assert.doesNotMatch(paused, /1\. Erinnerung senden/);
  assert.equal(paymentDates.firstReminderInView('2026-10-27', paymentDates.berlinDay(new Date('2026-10-23T21:59:59Z'))), false);
  assert.equal(paymentDates.firstReminderInView('2026-10-27', paymentDates.berlinDay(new Date('2026-10-23T22:00:00Z'))), true);
});

test('outgoing return decisions replace free text tasks, require a fee choice and respect read-only access', async () => {
  const view = (review, outstanding = '154.70') => renderProcess({ is_outgoing:true }, {outgoing:true},
    [{...step,step_id:'REMINDER_1_SENT'}], {
      return_review:{pending:true,day:'2026-12-18',fee:'2.50',allowed:['clarify'],tasks:['clarify','fee'],can_replace:true,...review},
      balance:{tracked:true,outstanding,refundable:'0'},timeline:[],credits:[],
    });
  const html = await view({});
  assert.match(html,/Wer trägt die Bankgebühr von 2,50/);
  assert.match(html,/154,70/);
  assert.match(html,/Zahlungserinnerung.*Überarbeiten.*Vorgang einstellen/s);
  assert.doesNotMatch(html,/Ergebnis der Prüfung|Prüfung abschließen/);
  const paths = html.match(/<div class="paths"[^>]*>(.*?)<\/div>/s)?.[1] || '';
  assert.equal((paths.match(/<button[^>]*\bdisabled\b/g) || []).length,3, paths);
  assert.doesNotMatch(await view({fee:'0'}), /Wer trägt die Bankgebühr|Bitte zuerst die Gebühr/);
  assert.doesNotMatch(await view({allowed:[]}), /Vorgang einstellen|Weiterberechnen/);
  assert.match(await view({},'0'), /Rückbuchung abschließen/);
  assert.match(await view({pending:false,decision:'remind',delivery:'sent',passed:'2.50'}), /Zahlungserinnerung versendet/);
});

test('only an allowed payment method change opens the menu and a restored transfer warns the cashier', async () => {
  const payment = [{ ...step, step_id:'MARK_AS_PAID' }];
  const permission = { action:true, payment_method_target:'transfer' };
  assert.match(await renderProcess(permission, { paymentMethod:'direct_debit' }, payment), /Weitere Vorgangsaktionen/);
  assert.doesNotMatch(await renderProcess(permission, { closed:true }, payment), /Weitere Vorgangsaktionen/);
  assert.doesNotMatch(await renderProcess(permission, { outgoing:true }, payment), /Weitere Vorgangsaktionen/);
  const restored = await renderProcess({ action:true, transfer_restored:true }, {}, payment);
  assert.match(restored, /Von Lastschrift auf Überweisung umgestellt/);
  assert.doesNotMatch(restored, /Weitere Vorgangsaktionen/);
});

test('an incoming rule alone makes the workflow menu available even for a closed invoice', async () => {
  const props = { closed: true, canCreateRule: true };
  assert.match(await renderProcess({}, props), /Weitere Vorgangsaktionen/);
  assert.doesNotMatch(await renderProcess({}, { ...props, canCreateRule: false }), /Weitere Vorgangsaktionen/);
  assert.doesNotMatch(await renderProcess({}, { ...props, outgoing: true }), /Weitere Vorgangsaktionen/);
});

test('bank posting precedes factual approval and leadership remains a separate active step', async () => {
  const payment = { ...step, step_id:'MARK_AS_PAID', step_position:3, responsible:'Kasse',
    description:'Zahlung im Konto prüfen und anschließend bestätigen.' };
  const lead = { ...step, step_id:'LEAD_APPROVAL', step_position:2, responsible:'Leitung' };
  const entry = { id:'bank-1', kind:'payment', date:'2026-12-18', recorded_at:'2026-12-18T18:16:09',
    actor_name:'Test Kasse', amount:'136.85', early_bank_method:'direct_debit' };
  const data = { balance:{tracked:true,outstanding:'0.00'}, timeline:[entry],
    bank_review:{debit:true,can_verify:false,independent:false} };
  const before = await renderProcess({}, {}, [step,payment],data);
  assert.match(before,/Zahlungsausgang bestätigt[\s\S]*Lastschrift[\s\S]*136,85[\s\S]*Rechnung freigeben/);
  assert.match(before,/1 \/ 3/);
  assert.doesNotMatch(before,/Zahlung bestätigen|type="date"/);
  const approved = {...step,completed:true,completed_at:'2026-12-18T18:16:36'};
  const waiting = await renderProcess({}, {}, [approved,lead,payment],data);
  assert.match(waiting,/Rechnung freigegeben[\s\S]*aria-current="step"[\s\S]*Leitungsfreigabe erteilen[\s\S]*Automatischer Abschluss nach Freigabe/);
  assert.match(waiting,/Die Leitungsfreigabe steht noch aus/);
  assert.match(waiting,/2 \/ 4/);
  assert.doesNotMatch(waiting,/Zahlung bestätigen|Zahlung im Konto prüfen|Kontoauszug bestätigen|type="date"/);
  const closed = await renderProcess({}, {closed:true}, [approved,
    {...lead,completed:true,completed_at:'2026-12-18T18:17:00'},
    {...payment,completed:true,statement_closure:true,completed_at:'2026-12-18T18:17:01',
      completed_by_name:'System · Kontoauszug'}], {...data,bank_review:null});
  assert.match(closed,/Zahlungsausgang bestätigt[\s\S]*Rechnung freigegeben[\s\S]*Leitungsfreigabe erteilt[\s\S]*Vorgang automatisch abgeschlossen[\s\S]*System · Kontoauszug/);
  assert.match(closed,/4 \/ 4/);
  assert.doesNotMatch(closed,/aria-current="step"|Zahlung bestätigen|type="date"/);
});

test('payment confirmation starts with an actual Berlin calendar date, without permanent help text', async () => {
  const today = paymentDates.berlinDay();
  const payment = [{ ...step, step_id:'MARK_AS_PAID' }];
  const actions = { action:true, decline:true, paid:true };
  const html = await renderProcess(actions, {}, payment);
  const input = html.match(/<input[^>]*type="date"[^>]*>/)?.[0] || '';
  assert.ok(input.includes(`value="${today}"`), input);
  assert.ok(input.includes(`max="${today}"`), input);
  assert.match(input, /required/);
  assert.doesNotMatch(html, /Leer lassen für|Das Vorjahr ist|field-error/);
  const invalid = await renderProcess(actions, { documentDate:'2099-12-01' }, payment);
  assert.match(invalid, /aria-invalid="true"/);
  assert.match(invalid, /vor dem Belegdatum \(01\.12\.2099\)/);
  assert.doesNotMatch(await renderProcess({ action:true, decline:true, paid:false }), /type="date"/);
});

test('treasury explicitly chooses a valid discount and sends only the selected index with the payment date', async () => {
  const payment = { ...step, step_id:'MARK_AS_PAID' };
  const today = paymentDates.berlinDay();
  const tier = { index:0, original:'71.96', amount:'70.52', percent:'2.00', deduction:'1.44', deadline:today };
  const actions = { action:true, discount_options:[tier, { ...tier, index:1, deadline:'2001-01-01' }] };
  const html = await renderProcess(actions, {}, [payment]);
  assert.match(html, /71,96.*ohne Skonto/);
  assert.match(html, /70,52.*mit 2 % Skonto/);
  const radios = html.match(/<input[^>]*type="radio"[^>]*>/g);
  assert.match(radios[0], /checked/);
  assert.doesNotMatch(radios[1], /disabled|checked/);
  assert.match(radios[2], /disabled/);
  assert.match(html, /Frist abgelaufen/);
  assert.doesNotMatch(await renderProcess({ ...actions, action:false }, {}, [payment]), /Tatsächlich gezahlt/);
  calls.length = 0;
  const service = serviceModule.useWorkflowService();
  await service.executeNextStep('7', payment, '', today, 0);
  await service.executeNextStep('7', payment, '', today);
  assert.equal(calls[0][1].discount_index, 0);
  assert.equal(calls[0][1].payment_date, today);
  assert.equal(Object.hasOwn(calls[1][1], 'discount_index'), false);
});

test('the payment form also defaults to today for direct recording, outgoing invoices and credits', async () => {
  const view = component('../components/rechnungen/InvoiceSettlementForm.vue', name => {
    if (name === '~/utils/invoiceDisplay') return invoiceDisplay;
    if (name === '~/utils/decimalInput') return decimalInput;
    if (name === '~/utils/paymentDates') return paymentDates;
    return require(name);
  }, { ref:vue.ref, computed:vue.computed, watch:vue.watch, useId:vue.useId });
  for (const props of [{}, {reviewPayment:true}, {reviewPayment:true,supplierCredit:true}]) {
    const html = await renderToString(vue.createSSRApp(view, { invoiceId:'7', version:1, maximum:'119.00', currency:'EUR', payment:true, ...props }));
    const input = html.match(/<input[^>]*type="date"[^>]*>/)?.[0] || '';
    assert.ok(input.includes(`value="${paymentDates.berlinDay()}"`), input);
    assert.doesNotMatch(html, /Das Vorjahr ist|field-error/);
  }
});

function settlementHarness() {
  const file = '../components/rechnungen/InvoiceSettlementForm.vue';
  const { descriptor } = parse(readFileSync(new URL(file, import.meta.url), 'utf8'));
  const module = {}, requests = [];
  const resolve = name => name.endsWith('paymentDates') ? { ...paymentDates, berlinDay:() => '2026-12-31' }
    : name.endsWith('decimalInput') ? decimalInput : name.endsWith('invoiceDisplay') ? invoiceDisplay : require(name);
  new Function('require', 'exports', 'ref', 'computed', 'watch', 'useId', '$fetch',
    transpile(compileScript(descriptor, { id:file }).content))(resolve, module, vue.ref, vue.computed, vue.watch,
    () => 'date', async (_, request) => requests.push(request.body));
  const scope = vue.effectScope();
  const form = (already = false, discount = true, limit = '50.00', overrides = {}) => scope.run(() => module.default.setup({
    invoiceId:'7', version:2, currency:'EUR', maximum:already ? '2.38' : '119.00', payment:true, reviewPayment:true,
    remainderOnly:already, alreadyPaid:already ? '116.62' : '0.00',
    remainderLabel:already ? 'Restbetrag erlassen' : '',
    receiptWaiver:{ limit, last_payment:already ? '2026-12-31' : null },
    receiptDiscount:discount && { percent:'2.00', deadline:'2026-12-30', amount:already ? '0.00' : '116.62',
      deduction:'2.38', last_payment:already ? '2026-12-31' : null },
    ...overrides,
  }, { expose() {}, emit() {} }));
  return { scope, form, requests };
}

test('the discount shortcut respects booking dates, explicit choices and the full amount', async () => {
  const { scope, form, requests } = settlementHarness();
  try {
    const example = form(false, true, '0.00', {
      maximum: '1234.00', documentDate: '2026-12-18',
      receiptDiscount: { amount: '1209.32', deduction: '24.68', deadline: '2026-12-28', percent: '2', last_payment: null },
    });
    example.date.value = '2026-12-18';
    example.fillAmount('1209.32');
    assert.equal(example.amount.value, '1209,32');
    assert.equal(example.useReduction.value, true);
    example.fillAmount('1209.3200');
    assert.equal(example.useReduction.value, true);
    example.fillAmount('1209.3201');
    assert.equal(example.validAmount.value, false);
    example.fillAmount('1234.00');
    assert.equal(example.useReduction.value, false);
    example.fillAmount('1209.32');
    example.useReduction.value = false;
    await example.submit();
    assert.equal(example.remaining.value, 24.68);
    example.editPayment();
    assert.equal(example.useReduction.value, false);
    await example.submit();
    await example.submit();
    assert.equal(requests[0].close_with, undefined);
    for (const day of ['', '2026-12-17', '2026-12-29']) {
      example.date.value = day;
      example.fillAmount('1209.32');
      assert.equal(example.useReduction.value, false, day);
      assert.equal(example.requesting.value, false);
    }
    const partial = form(false, true, '50.00', { receiptWaiver: { limit: '50.00', last_payment: '2026-12-22' } });
    partial.date.value = '2026-12-21';
    partial.fillAmount('116.62');
    assert.equal(partial.useReduction.value, false);
    const previousYear = form(false, true, '50.00', { budgetStartDate: '2025-01-01' });
    previousYear.date.value = '2025-12-30';
    previousYear.fillAmount('116.62');
    assert.equal(previousYear.useReduction.value, true);
    assert.equal(previousYear.dateError.value, '');
  } finally { scope.stop(); }
});

test('taking the discount confirms it only on submission and goodwill still requires confirmation', async () => {
  const { scope, form, requests } = settlementHarness();
  try {
    const regular = form();
    assert.equal(regular.useReduction.value, false);
    regular.date.value = '2026-12-30';
    regular.amount.value = '116,62';
    await regular.submit(); await regular.submit();
    assert.equal(requests[0].close_with, undefined);
    const onTime = form();
    onTime.date.value = '2026-12-30';
    onTime.fillAmount('116.62');
    assert.equal(onTime.useReduction.value, true);
    assert.equal(onTime.remaining.value, 0);
    await onTime.submit();
    assert.equal(onTime.submitLabel.value, 'Skonto gewähren');
    assert.equal(requests.length, 1);
    await onTime.submit();
    assert.equal(requests[1].amount, '116.62');
    assert.equal(requests[1].close_with, 'discount');
    for (const prior of [false, true]) {
      const late = form(prior);
      if (!prior) { late.fillAmount('116.62'); late.useReduction.value = true; }
      await late.submit();
      assert.equal(late.reviewing.value, false);
      late.reason.value = 'Nur einen Banktag verspätet.';
      await late.submit();
      assert.equal(late.missingConfirmation.value, true);
      late.goodwillConfirmed.value = true;
      await late.submit();
      assert.equal(requests.at(-1).kind, prior ? 'remainder' : 'payment');
      assert.equal(requests.at(-1).amount, prior ? '2.38' : '116.62');
      assert.equal(requests.at(-1).close_with, 'goodwill');
      assert.equal(requests.at(-1).booking_date, '2026-12-31');
    }
    assert.equal(requests.length, 4);
    for (const [amount, expected] of [['69.00', 'goodwill'], ['68.99', 'request_waiver']]) {
      const arbitrary = form(false, false);
      arbitrary.fillAmount(amount);
      assert.equal(arbitrary.useReduction.value, false);
      arbitrary.useReduction.value = true;
      arbitrary.reason.value = 'Vereinbarter Restverzicht';
      await arbitrary.submit();
      assert.equal(arbitrary.remaining.value, expected === 'goodwill' ? 0 : 50.01);
      await arbitrary.submit();
      assert.equal(arbitrary.missingConfirmation.value, true);
      arbitrary.goodwillConfirmed.value = true;
      await arbitrary.submit();
      assert.equal(requests.at(-1).amount, amount);
      assert.equal(requests.at(-1).close_with, expected);
    }
    const limited = form(false, true, '0.00');
    limited.fillAmount('116.62');
    limited.useReduction.value = true;
    assert.equal(limited.requesting.value, true);
    limited.date.value = '2026-12-30';
    assert.equal(limited.requesting.value, false);
    assert.equal(limited.timely.value, true);
    const later = form(true, false);
    assert.equal(later.useReduction.value, true);
    assert.equal(later.difference.value, 238);
    assert.equal(later.submitLabel.value, 'Erlass prüfen');
    later.reason.value = 'Rundungsdifferenz erlassen';
    await later.submit();
    assert.equal(later.submitLabel.value, 'Restbetrag erlassen');
    assert.equal(requests.length, 6);
  } finally { scope.stop(); }
});

test('an incoming edit link alone enables the workflow menu even when a budget is still pending', async () => {
  const credit = { supplierCredit: true, incomingEditLink: '/rechnungen/EingangErfassen?id=7' };
  const actions = { action: false, decline: false, paid: false };
  assert.match(await renderProcess(actions, credit), /aria-label="Weitere Vorgangsaktionen"/);
  assert.match(await renderProcess(actions, { ...credit, supplierCredit: false }), /aria-label="Weitere Vorgangsaktionen"/);
  assert.doesNotMatch(await renderProcess(actions, { supplierCredit: true }), /Weitere Vorgangsaktionen/);
  const paused = await renderProcess(actions, { ...credit, awaitingBudget: true }, []);
  assert.match(paused, /Weitere Vorgangsaktionen/);
  assert.match(paused, /Freigabe und Zahlung sind pausiert/);
  assert.doesNotMatch(paused, /Workflow-Schritte/);
});

test('the current process step offers a comment only when the user has an available action', async () => {
  const allowed = await renderProcess({ action:true, decline:true, paid:false });
  assert.match(allowed, /Kommentar \(optional\)/);
  const readOnly = await renderProcess({ action:false, decline:false, paid:false, permission_reason:'Keine Zuständigkeit' });
  assert.doesNotMatch(readOnly, /Kommentar \(optional\)/);
  const closed = await renderProcess({ action:false, decline:false, paid:false }, { closed:true });
  assert.doesNotMatch(closed, /Kommentar \(optional\)/);
});

test('remainder shortcut requires an authorized partial payment with an open, decidable balance', () => {
  const entry = { can_record_payment:true, balance:{paid:'69.00', outstanding:'50.00'}, remainder_action:'goodwill' };
  const label = presentation.remainderActionLabel;
  assert.equal(label(entry), 'Restbetrag erlassen');
  assert.equal(label({...entry,remainder_action:'request_waiver'}), 'Verzicht beantragen');
  assert.equal(label({...entry,remainder_action:'discount'}), 'Skonto gewähren');
  for (const changes of [{can_record_payment:false}, {remainder_action:null}, {waiver_request:{state:'pending'}},
      {balance:{paid:'0.00',outstanding:'50.00'}}, {balance:{paid:'69.00',outstanding:'0.00'}}]) {
    assert.equal(label({...entry,...changes}), '');
  }
});

test('recorded payment, request and approval share shipment evidence formatting and keep the booking date', async () => {
  const sent = {...step,step_id:'SENT2CUSTOMER',completed:true,completed_at:'2026-12-16T08:30:00',completed_by_name:'Test Secretary'};
  const payment = {id:'p',kind:'payment',date:'2026-12-15',amount:'68.99',recorded_at:'2026-12-17T09:32:10',actor_name:'Kasse <Test>'};
  const decisions = [{action:'requested',actor_name:'Test Kasse',recorded_at:'2026-12-17T09:32:11'},
    {action:'approved',actor_name:'Test Leitung',recorded_at:'2026-12-18T10:00:00'}];
  const waiver = {id:'w',kind:'goodwill',date:payment.date,amount:'50.01',actor_name:'Test Leitung',recorded_at:'2026-12-18T10:00:01',decisions};
  const html = await renderProcess({}, {outgoing:true,closed:true}, [sent],
    {credits:[],timeline:[waiver,payment],balance:{goodwill:'50.01',outstanding:'0.00',tracked:true}});
  assert.ok(html.indexOf('Versand bestätigt') < html.indexOf('Zahlung eingegangen'));
  assert.ok(html.indexOf('Zahlung eingegangen') < html.indexOf('Restbetrag erlassen'));
  assert.match(html, /Buchungsdatum 15[.]12[.]2026/);
  assert.match(html, /Zahlung erfasst · Kasse &lt;Test&gt;/);
  assert.match(html, /Verzicht beantragt · Test Kasse/);
  assert.match(html, /Verzicht freigegeben · Test Leitung/);
  assert.equal((html.match(/Test Leitung/g)||[]).length,1);
  assert.equal((html.match(/class="workflow-proof-person"/g)||[]).length,4);
  for (const evidence of [payment,...decisions]) assert.ok(html.includes(invoiceDisplay.invoiceTimestamp(evidence.recorded_at)));
  assert.equal(presentation.correctionEvidence({...waiver,decisions:[]})[0].label,'Verzicht bestätigt');
  assert.equal(presentation.correctionEvidence({...payment,kind:'discount'})[0].label,'Skonto bestätigt');
});

test('a waiver reason appears once under the original decision or request, never under the payment or approval', async () => {
  const sent = {...step,step_id:'SENT2CUSTOMER',completed:true,completed_at:'2026-12-16T08:30:00',completed_by_name:'Test Secretary'};
  const payment = {id:'p',kind:'payment',date:'2026-12-17',amount:'68.99',recorded_at:'2026-12-17T09:32:10',actor_name:'Kasse'};
  const waiver = {...payment,id:'w',kind:'goodwill',amount:'50.01',recorded_at:'2026-12-18T10:00:00',
    waiver_reason:'Nach Rücksprache\n<Begründung & Test>'};
  const approval = [{action:'requested',actor_name:'Kasse',recorded_at:'2026-12-17T09:32:11'},
    {action:'approved',actor_name:'Leitung',recorded_at:'2026-12-18T10:00:00'}];
  for (const decisions of [[], approval]) {
    const html = await renderProcess({}, {outgoing:true,closed:true}, [sent],
      {credits:[],timeline:[payment,{...waiver,decisions}],balance:{goodwill:'50.01',outstanding:'0.00',tracked:true}});
    assert.match(html, /<span>Begründung<\/span><p>Nach Rücksprache\n&lt;Begründung &amp; Test&gt;<\/p>/);
    assert.equal(html.split('Nach Rücksprache').length, 2);
    assert.ok(html.indexOf('Nach Rücksprache') > html.indexOf(decisions.length ? 'Verzicht beantragt · Kasse' : 'Verzicht bestätigt · Kasse'));
    if (decisions.length) assert.ok(html.indexOf('Nach Rücksprache') < html.indexOf('Verzicht freigegeben · Leitung'));
  }
  assert.equal(presentation.correctionEvidence({...waiver,kind:'payment'})[0].text, undefined);
  assert.equal(presentation.correctionEvidence({...waiver,waiver_reason:undefined})[0].text, undefined);
});

test('waiver rejection can be sent empty and its optional text never follows another decision', async () => {
  const file = '../components/rechnungen/InvoiceWaiverDecision.vue';
  const { descriptor } = parse(readFileSync(new URL(file, import.meta.url), 'utf8'));
  const module = {}, requests = [];
  const resolve = name => name.endsWith('invoiceDisplay') ? invoiceDisplay : name.endsWith('workflowPresentation') ? presentation
    : name.endsWith('WorkflowStepEvidence.vue') ? { __esModule:true,default:stepEvidence } : require(name);
  new Function('require', 'exports', 'ref', 'computed', '$fetch', transpile(compileScript(descriptor, {id:file}).content))(
    resolve, module, vue.ref, vue.computed, async (_, request) => requests.push(request.body));
  const form = module.default.setup({ invoiceId:'7', version:4, request:{state:'pending',can_review:true} },
    {expose() {},emit() {}});
  form.selection.value = 'reject';
  await form.decide();
  form.rejectionReason.value = '   ';
  await form.decide();
  form.rejectionReason.value = '  Bitte Restbetrag einfordern.  ';
  await form.decide();
  form.back();
  assert.equal(form.rejectionReason.value, '');
  form.selection.value = 'approve';
  await form.decide();
  assert.deepEqual(requests.map(({decision,reason}) => [decision,reason]), [
    ['reject',undefined],['reject',undefined],['reject','Bitte Restbetrag einfordern.'],['approve',undefined],
  ]);
});

test('the rejection comment belongs to the leader, with no placeholder or payment for a blank refusal', async () => {
  const sent = {...step,step_id:'SENT2CUSTOMER',completed:true,completed_at:'2026-12-16T08:30:00',completed_by_name:'Test Secretary'};
  const requested = {action:'requested',actor_name:'Kasse',recorded_at:'2026-12-17T09:32:11'};
  const rejected = {action:'rejected',actor_name:'Leitung',recorded_at:'2026-12-18T10:00:00'};
  for (const reason of [undefined, 'Bitte Rate einfordern.\n<Intern>']) {
    const event = {id:'w',kind:'waiver_rejected',date:rejected.recorded_at,recorded_at:rejected.recorded_at,amount:'59.00',
      waiver_reason:'Antrag der Kasse',decisions:[requested,{...rejected,rejection_reason:reason}]};
    const html = await renderProcess({}, {outgoing:true}, [sent],
      {credits:[],timeline:[event],balance:{goodwill:'0.00',outstanding:'59.00',tracked:true}});
    assert.match(html,/data-state="rejected"/);
    assert.match(html,/Verzicht abgelehnt · Leitung/);
    assert.ok(html.indexOf('Antrag der Kasse') < html.indexOf('Verzicht abgelehnt · Leitung'));
    assert.doesNotMatch(html,/Buchungsdatum|Restbetrag erlassen/);
    if (reason) {
      assert.match(html,/Begründung der Ablehnung<\/span><p>Bitte Rate einfordern\.\n&lt;Intern&gt;/);
      assert.ok(html.indexOf('Begründung der Ablehnung') > html.indexOf('Verzicht abgelehnt · Leitung'));
    } else assert.doesNotMatch(html,/Begründung der Ablehnung/);
  }
});

test('the timeline shows every saved comment directly at the completed step, as escaped text', async () => {
  const approval = {...step,completed:true,completed_by:2,completed_by_name:'Prüfer Zwei',completed_at:'2026-11-21T12:22:14Z',comments:[
    {id:10,actor_id:1,actor_name:'Prüfer Eins',created_at:'2026-11-21T12:10:00Z',completed_at:null,comment:'Anteil A geprüft.\n<img src=x onerror=alert(1)>'},
    {id:11,actor_id:2,actor_name:'Prüfer Zwei',created_at:'2026-11-21T12:22:15Z',completed_at:'2026-11-21T12:22:14Z',comment:'Anteil B geprüft.'},
  ]};
  const payment = {...step,step_id:'MARK_AS_PAID',step_position:2,responsible:'Kasse',comments:[]};
  const html = await renderProcess({action:false,decline:false,paid:false},{},[approval,payment]);
  assert.match(html,/workflow-proof/);
  assert.match(html,/Prüfer Eins/);assert.match(html,/Prüfer Zwei/);
  assert.match(html,/Anteil A geprüft\.\n&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(html,/<img/);
  assert.ok(html.indexOf('Anteil B geprüft.') < html.indexOf('Zahlung bestätigen'));
  assert.equal((html.match(/Prüfer Zwei/g)||[]).length,1);
  assert.doesNotMatch(html,/<summary>Ablauf erklären|Bestätigt durch:/);
});

test('short labels preserve custom process instructions and special payment states', () => {
  const original = {...step,description:'Kostenstelle und Bestellfreigabe prüfen'};
  assert.equal(presentation.workflowTitle(original),'Rechnung freigeben');
  assert.equal(presentation.workflowDetail(original),original.description);
  assert.equal(presentation.workflowTitle({...step,step_id:'REVIEW_custom',description:'Datenschutz prüfen'}),'Datenschutz prüfen');
  assert.equal(presentation.workflowTitle({...step,step_id:'MARK_AS_PAID'},false,true),'Lastschrifteinzug bestätigen');
  assert.equal(presentation.workflowStateLabel({...step,step_id:'DECLINED',completed:true},false),'Abgelehnt');
  assert.equal(presentation.workflowStateLabel({...step,step_id:'REMINDER_1_SENT'},false),'Optional');
  assert.match(presentation.workflowHelp({outgoing:false,directDebit:true,budgetLock:false,legacy:false}),/Keine|keine Überweisung/);
  assert.equal(presentation.workflowRole({...step,step_id:'PAID',responsible:'SYSTEM'}),'Kasse');
  const pendingBoard={...step,budget_control:true,completed:false};
  const control={history:[{approved_by:1,approved_by_name:'Vorstand',approved_at:'2026-11-20',reason:'Frühere Freigabe'}],budgets:[]};
  assert.deepEqual(presentation.workflowEvidence(pendingBoard,control),[]);
});

test('mail and cancellation dialogs keep the internal comment separate from customer text', async () => {
  const draft = { recipient:'customer@example.org', subject:'Ihre Rechnung', body:'Nachricht an den Kunden',
    expected_invoice_version:4, expected_step_id:'SENT2CUSTOMER', expected_step_position:1,
    email_available:true, email_transport_available:true, attachments:['Rechnung.pdf','Rechnung.xml'], document_format:'xrechnung', invoice_date:'2026-11-21', due_date:'2026-12-21' };
  for (const file of ['InvoiceMailComposer.vue','InvoiceCancellationDialog.vue']) {
    const view = component('../components/rechnungen/' + file, name => {
      if (name === '~/utils/invoiceDispatch') return dispatch;
      if (name === '~/utils/invoiceDisplay') return invoiceDisplay;
      if (name.endsWith('ActionCommentField.vue')) return { __esModule:true, default:commentField };
      if (name.endsWith('HelpHint.vue')) return { __esModule:true, default:helpHint };
      return require(name);
    }, { ref:vue.ref, watch:vue.watch, onMounted:vue.onServerPrefetch, onBeforeUnmount:vue.onBeforeUnmount,
      $fetch:async url => url.endsWith('/cancel-options') ? {cancel:true,cancellation_available:false,invoice_version:4} : {...draft} });
    const context = {};
    const app = vue.createSSRApp(view, {invoiceId:'7',version:4,invoiceNumber:'TEST',stepId:'SENT2CUSTOMER',comment:'Nur intern: Bestellung abgeglichen.'});
    app.component('AppIcon', { render:() => vue.h('svg') });
    await renderToString(app, context);
    const html = context.teleports.body;
    if (file === 'InvoiceMailComposer.vue') {
      assert.match(html, /Kommentar \(optional\)/);
      assert.match(html, /Nur intern: Bestellung abgeglichen\./);
      assert.match(html, /rows="8">Nachricht an den Kunden<\/textarea>/);
    } else {
      assert.match(html, /Grund für den Abbruch <textarea required/);
      assert.match(html, /type="checkbox" required/);
      assert.match(html, /disabled>Workflow intern abbrechen/);
      assert.doesNotMatch(html, /Bestellung abgeglichen|Kommentar \(optional\)/);
    }
  }
});

test('returning to draft requires a separate permission even when someone else must approve', async () => {
  const lead = { ...step, step_id:'LEAD_APPROVAL', responsible:'Leitung' };
  const available = { is_outgoing:true, return_to_draft:true, action:false, paid:false, decline:false };
  const html = await renderProcess(available, {}, [lead]);
  assert.match(html, /Zurück zum Entwurf/);
  assert.doesNotMatch(html, /Kommentar \(optional\)/);
  assert.doesNotMatch(await renderProcess({...available, return_to_draft:false}, {}, [lead]), /Zurück zum Entwurf/);
  assert.doesNotMatch(await renderProcess(available, {draft:true}, [lead]), /Zurück zum Entwurf|aria-current="step"/);
  calls.length = 0;
  await serviceModule.useWorkflowService().returnToDraft('7', 5);
  assert.deepEqual(calls[0], ['/api/v1/workflows/invoice/7/return-to-draft',
    {expected_invoice_version:5, confirmed:true}]);
});

test('the first email uses the prepared version and only transmits actual recipient edits', () => {
  const draft = { recipient:null, subject:'Betreff', body:'Text', expected_invoice_version:5, expected_step_position:2,
    expected_step_id:'SENT2CUSTOMER', email_available:false, email_transport_available:true };
  assert.equal(dispatch.canEmail(draft), true);
  assert.deepEqual(dispatch.deliveryCommand(draft), {expected_invoice_version:5, expected_step_position:2, expected_step_id:'SENT2CUSTOMER'});
  const mail = {subject:'Betreff', body:'Text'};
  assert.deepEqual(dispatch.emailDelivery(draft, ' buchhaltung@example.org '),
    {mail, recipient_email:'buchhaltung@example.org', expected_recipient_email:null});
  const typo = {...draft, recipient:'tipp@example.org'};
  assert.deepEqual(dispatch.emailDelivery(typo, 'tipp@example.org '), {mail});
  assert.deepEqual(dispatch.emailDelivery(typo, 'neu@example.org'), {mail, recipient_email:'neu@example.org', expected_recipient_email:typo.recipient});
  const reminder = {...typo, expected_step_id:'REMINDER_1_SENT'};
  assert.equal(dispatch.canEmail(reminder), false);
  for (const step of [typo, reminder]) {
    assert.equal(dispatch.canEmail({...step, email_available:true, email_transport_available:false}), false);
    assert.equal(dispatch.canEmail({...step, email_available:true, email_transport_available:undefined}), false);
  }
  assert.deepEqual(dispatch.emailDelivery(reminder, 'neu@example.org'), {mail});
  for (const value of ['','falsch','a@b', 'a@@b.de','a..b@example.org','aa@-b.de','ä@example.org','name@example.org\nBcc: other@example.org']) {
    assert.equal(dispatch.validRecipient(value),false,value);
  }
  assert.equal(dispatch.validRecipient('test+rechnung@büro.example.org'),true);
});

async function renderMail(extra, props={}, wide=false) {
  const draft = {recipient:null, subject:'Test', body:'Test', expected_invoice_version:4, expected_step_position:2,
    expected_step_id:'SENT2CUSTOMER', email_available:false, email_transport_available:true, ...extra};
  const view = component('../components/rechnungen/InvoiceMailComposer.vue', name => {
    if (name === '~/utils/invoiceDispatch') return dispatch;
    if (name.endsWith('ActionCommentField.vue')) return {__esModule:true,default:commentField};
    if (name.endsWith('HelpHint.vue')) return {__esModule:true,default:helpHint};
    return require(name);
  }, {ref:vue.ref, onMounted:vue.onServerPrefetch,onBeforeUnmount:vue.onBeforeUnmount,
    window:{ matchMedia:() => ({matches:wide, addEventListener() {}, removeEventListener() {}}) },
    $fetch:async url => url.endsWith('/mail-draft') ? draft : {...draft, expected_invoice_version:5}});
  const ctx = {};
  const app=vue.createSSRApp(view,{invoiceId:'7',invoiceNumber:'TEST',customerName:'Testkunde',version:4,stepId:draft.expected_step_id,leadApproved:true,canReturn:true,...props});
  app.component('AppIcon',{render:()=>vue.h('svg')});
  app.component('RechnungenMailAttachments', component('../components/rechnungen/MailAttachments.vue', require, {computed: vue.computed}));
  await renderToString(app,ctx);
  return ctx.teleports.body;
}

test('the draft lists only the actual attachments and sends explicit per-message overrides', async () => {
  for (const hybrid of [true, false]) {
    const [main, other] = hybrid ? ['Demo.pdf', 'Demo.xml'] : ['Demo.xml', 'Demo.pdf'];
    for (const extra of [true, false]) {
      const draft = { recipient:'test@example.org', subject:'Rechnung', body:'Test', document_format:hybrid ? 'zugferd' : 'xrechnung',
        attachment_options:{ primary:[main], additional:[other], include_additional_file:extra } };
      const html = await renderMail(draft, {}, hybrid);
      assert.ok(html.includes(main));
      assert.equal(html.includes(other), extra);
      assert.ok(html.includes(extra ? '2 Anhänge' : '1 Anhang'));
      assert.ok(html.includes(hybrid ? 'XML-Datei zusätzlich anhängen' : 'PDF-Leseansicht zusätzlich anhängen'));
      assert.match(html, /<details[^>]*><summary[^>]*>Weitere Versandoptionen/);
      assert.equal(dispatch.emailDelivery(draft, draft.recipient).mail.include_additional_file, extra);
      const manual = await renderMail(draft, {manual:true});
      assert.ok(!manual.includes('Weitere Versandoptionen'));
    }
  }
});

test('missing address, disabled transport and an actual reminder are separate dialog states', async () => {
  const empty = await renderMail({});
  assert.match(empty,/Leitungsfreigabe erteilt/);
  assert.match(empty,/Keine E-Mail-Adresse hinterlegt/);
  assert.match(empty,/id="delivery-address"/);
  assert.match(empty,/type="submit"[^>]+disabled/);
  assert.match(empty,/Zurück zum Entwurf/);
  const valid = await renderMail({recipient:'test@example.org', email_available:true});
  assert.doesNotMatch(valid,/type="submit"[^>]+disabled/);
  assert.doesNotMatch(valid,/role="tooltip"/);
  for (const recipient of [null, 'test@example.org']) {
    const reason = 'Der E-Mail-Versand ist nicht möglich, weil kein Rechnungspostfach aktiv ist.';
    const offline = await renderMail({recipient, email_transport_available:false, email_unavailable_reason:reason});
    assert.match(offline,/aria-pressed="false" disabled[^>]*>.*?E-Mail<\/button>/s);
    assert.match(offline,/aria-pressed="true"[^>]*>.*?Anderweitig<\/button>/s);
    assert.match(offline,/popovertarget="[^"]+" aria-label="Erklärung: Warum ist der E-Mail-Versand nicht verfügbar\?"/);
    assert.match(offline,/role="tooltip"/);
    assert.ok(offline.includes(reason));
    assert.match(offline,/Versand dokumentieren/);
    assert.match(offline,/bereits an den Empfänger übermittelt/);
    assert.doesNotMatch(offline,/Die Bestätigung dokumentiert|Es wird keine E-Mail verschickt/);
    assert.doesNotMatch(offline,/Keine E-Mail-Adresse hinterlegt|id="delivery-address"|E-Mail versenden/);
  }
  const disabled = await renderMail({email_transport_available:false, email_unavailable_reason:'Der E-Mail-Versand ist für das Rechnungspostfach deaktiviert.'});
  assert.match(disabled,/Rechnungspostfach deaktiviert/);
  const reminder = await renderMail({expected_step_id:'REMINDER_1_SENT',email_available:true,recipient:'kunde@example.org'});
  assert.match(reminder,/Erste Zahlungserinnerung/);
  assert.doesNotMatch(reminder,/Zurück zum Entwurf|id="delivery-address"/);
  assert.match(await renderMail({},{version:3}), /inzwischen geändert/);
});

test('wide delivery keeps the letter open, with separate internal notes and one set of delivery controls', async () => {
  const draft = {email_transport_available:false, invoice_date:'2026-12-13', due_date:'2026-12-27'};
  const desktop = await renderMail(draft, {comment:'Interne Notiz'}, true);
  const phone = await renderMail(draft);
  for (const html of [desktop, phone]) {
    assert.equal(html.match(/Versandnotiz/g)?.length,1);
    assert.equal(html.match(/Versand dokumentieren/g)?.length,1);
    assert.equal(html.match(/13\.12\.2026/g)?.length,1);
    assert.equal(html.match(/27\.12\.2026/g)?.length,1);
    assert.match(html,/aria-pressed="false" disabled[^>]*>.*?E-Mail<\/button>/s);
    assert.match(html,/Rechnungs-PDF herunterladen/);
    assert.match(html,/E-Rechnungs-XML herunterladen/);
  }
  assert.match(desktop,/<section class="letter"/);
  assert.match(desktop,/<details class="internal" open/);
  assert.match(desktop,/Interne Notiz/);
  assert.match(desktop,/class="date-pair"/);
  assert.doesNotMatch(desktop,/Betreff und Nachricht/);
  assert.match(phone,/<details class="letter"/);
  assert.match(phone,/Betreff und Nachricht/);
  assert.match(phone,/class="dates"/);
  assert.doesNotMatch(phone,/class="internal"|class="date-pair"/);
  const active = await renderMail({}, {}, true);
  assert.match(active,/Keine E-Mail-Adresse hinterlegt/);
  assert.match(active,/type="submit"[^>]+disabled/);
  assert.doesNotMatch(active,/Versandnotiz|class="confirmation"/);
  const reminder = await renderMail({...draft,expected_step_id:'REMINDER_2_SENT'}, {}, true);
  assert.match(reminder,/Zahlungserinnerung als Text/);
  assert.doesNotMatch(reminder,/class="date-pair"|Zurück zum Entwurf/);
});

test('a submitted email cannot return to draft before or after server acknowledgement, even with stale permissions', async () => {
  const queued = {...step,step_id:'SENT2CUSTOMER',completed:true,completed_by:2,completed_at:'2026-12-12T14:00:00Z'};
  const stale = {is_outgoing:true, action:false, return_to_draft:true};
  const steps = [queued,{...step,step_id:'REMINDER_1_SENT',step_position:2}];
  const html = await renderProcess(stale, {awaitingDelivery:true}, steps);
  assert.match(html,/Versand beauftragt/);
  assert.doesNotMatch(html,/Zurück zum Entwurf/);
  assert.doesNotMatch(await renderProcess(stale, {}, steps),/Zurück zum Entwurf/);
  assert.doesNotMatch(html,/Versand bestätigt|aria-current="step"/);
});

test('undeliverable mail offers a repeat delivery and separate mandatory receipt note only while actionable', async () => {
  const sent = {...step, step_id:'SENT2CUSTOMER', completed:true, completed_at:'2026-12-10T12:00:00Z'};
  const reminder = {...step, step_id:'REMINDER_1_SENT', step_position:2};
  const report = {document_id:'document', message_id:'message', recipient:'demo@example.org',
    reason:'Das Postfach ist voll.', at:'2026-12-10T13:00:00Z'};
  const render = (item, action) => renderProcess({action, is_outgoing:true, delivery_failures:[item]}, {}, [sent, reminder]);
  const html = await render(report, true);
  assert.match(html, /Rechnung erneut versenden/);
  assert.match(html, /Postfach ist voll/);
  assert.match(html, /invoices\/7\/originals\/document\/file/);
  assert.match(html, /Pflichtfeld[\s\S]*<textarea[^>]*required/);
  assert.match(html, /disabled>\s*Zugang ohne erneuten Versand bestätigen/);
  assert.doesNotMatch(html, /Zurück zum Entwurf|1. Erinnerung senden/);
  assert.doesNotMatch(await render(report, false), /Rechnung erneut versenden|Pflichtfeld/);
  const queued = await render({...report, retry_id:'queued'}, false);
  assert.match(queued, /Vorgemerkt/);
  assert.doesNotMatch(queued, /Pflichtfeld|Rechnung erneut versenden/);
  const closed = await render({...report, resolution:'received', comment:'Bestätigt <intern>'}, true);
  assert.match(closed, /Bestätigt &lt;intern&gt;/);
  assert.doesNotMatch(closed, /Rechnung erneut versenden|Pflichtfeld/);
});

test('retry composer skips date preparation and preserves the option to correct the address', async () => {
  const requests = [];
  const view = component('../components/rechnungen/InvoiceMailComposer.vue', name => {
    if (name === '~/utils/invoiceDispatch') return dispatch;
    if (name.endsWith('ActionCommentField.vue')) return { __esModule:true, default:commentField };
    if (name.endsWith('HelpHint.vue')) return { __esModule:true, default:helpHint };
    return require(name);
  }, { ref:vue.ref, onMounted:vue.onServerPrefetch, onBeforeUnmount:vue.onBeforeUnmount,
    $fetch:async url => {
      requests.push(url);
      return { recipient:'demo@example.org', subject:'Ihre Rechnung', body:'Anbei', expected_invoice_version:5,
        expected_step_id:'SENT2CUSTOMER', expected_step_position:1, failure_id:'failure', email_transport_available:true,
        attachments:['Rechnung.pdf','Rechnung.xml'], invoice_date:'2026-12-01', due_date:'2026-12-15' };
    } });
  const context = {};
  const app = vue.createSSRApp(view, {invoiceId:'7',version:5,invoiceNumber:'TEST',stepId:'SENT2CUSTOMER',failureId:'failure'});
  app.component('AppIcon', { render:() => vue.h('svg') });
  await renderToString(app, context);
  assert.deepEqual(requests, ['/api/v1/workflows/invoice/7/mail-draft']);
  const html = context.teleports.body;
  assert.match(html, /Rechnung erneut versenden/);
  assert.match(html, /Rechnungsdatum/);
  assert.match(html, /value="demo@example.org"/);
  assert.doesNotMatch(html, /Zurück zum Entwurf|Bei Versand am/);
});

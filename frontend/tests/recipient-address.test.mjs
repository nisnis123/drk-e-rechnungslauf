import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { computed, createSSRApp, h, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as documents from '../services/outgoingDocument.ts';
import * as amounts from '../utils/outgoingAmounts.ts';
import * as budgetDistribution from '../utils/budgetDistribution.ts';
import * as documentFieldValidation from '../utils/documentFieldValidation.ts';
import * as formValidation from '../composables/useInvoiceFormValidation.ts';

import * as invoiceIds from '../utils/invoiceIds.ts';

const file = new URL('../components/rechnungen/NeueRechnung.vue', import.meta.url);
const { descriptor } = parse(readFileSync(file, 'utf8'));
const source = compileScript(descriptor, { id: 'recipient-address-test' }).content;
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const require = createRequire(import.meta.url);
const exports = {};
new Function('require', 'exports', 'ref', 'reactive', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'nextTick', 'useRoute', 'useAccess', 'useInvoiceDraft', compiled)(
  specifier => {
    if (specifier === '~/services/outgoingDocument') return documents;
    if (specifier === '~/utils/outgoingAmounts') return amounts;
    if (specifier === '~/utils/budgetDistribution') return budgetDistribution;
    if (specifier === '~/utils/documentFieldValidation') return documentFieldValidation;
    if (specifier === '~/composables/useInvoiceFormValidation') return formValidation;
    if (specifier === '~/utils/invoiceIds') return invoiceIds;
    return require(specifier);
  }, exports, ref, reactive, computed, watch, onMounted, onBeforeUnmount, nextTick,
  () => ({ query: {} }), () => ({ can: () => true }), () => ({}));

test('changing to a legacy recipient clears the previous department and tracks edits', async () => {
  // Execute the real editor setup in a Vue lifecycle; SSR leaves onMounted's
  // unrelated API loading inactive. Computed payloads and selection are real.
  await renderToString(createSSRApp({
    setup(props, context) {
      const state = exports.default.setup(props, context);
      state.useRecipient({ id: 1, data: { kunde_name: 'Stadtverwaltung Musterstadt',
        kunde_adresszusatz: 'Stabsstelle Musterprojekte und Verwaltung', kunde_adresse: 'Musterweg 3' } });
      assert.equal(state.document.value.kunde_adresszusatz, 'Stabsstelle Musterprojekte und Verwaltung');
      assert.equal(state.recipientChanged.value, false);
      state.useRecipient({ id: 2, data: { kunde_name: 'Alter Adressbucheintrag', kunde_adresse: 'Musterweg 1' } });
      assert.equal(state.form.kunde_adresszusatz, '');
      assert.equal(state.document.value.kunde_adresszusatz, null);
      assert.equal(state.recipientChanged.value, false);
      state.form.kunde_adresszusatz = '  Stadtkasse  ';
      assert.equal(state.document.value.kunde_adresszusatz, 'Stadtkasse');
      assert.equal(state.recipientChanged.value, true);
      return () => h('div');
    },
  }));
});

test('contact preferences are suggestions and cannot leak to a different customer', async () => {
  await renderToString(createSSRApp({
    setup(props, context) {
      const state = exports.default.setup(props, context);
      const data = { kunde_name: 'Beispielstadt', kunde_email: 'stadt@example.org' };
      state.useRecipient({ id: 1, data, delivery_preference: { format: 'xrechnung', include_additional_file: true } });
      assert.equal(state.format.value, 'xrechnung');
      assert.equal(state.extraForRecipient.value, true);
      assert.equal(state.recipientChanged.value, false);
      assert.equal('delivery_preference' in state.document.value, false);
      state.form.kunde_email = 'anderes-postfach@example.org';
      assert.equal(state.extraForRecipient.value, false);
      state.useRecipient({ id: 2, data: { kunde_name: 'Beispielverein', kunde_email: 'verein@example.org' } });
      assert.equal(state.format.value, 'zugferd');
      assert.equal(state.extraForRecipient.value, false);
      return () => h('div');
    },
  }));
});

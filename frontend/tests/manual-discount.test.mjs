import test from 'node:test';
import assert from 'node:assert/strict';
import { discountDraft, discountDrafts, discountSchedule, discountTerm, manualDiscount } from '../utils/manualDiscount.ts';

const form = { amount: '1250,00', payment_amount: '', invoice_date: '2026-12-17' };
const ten = { percent: '2', mode: 'days', term: '10' };

test('PDF tiers are independent alternatives on the same basis and retain their individual cutoff mode', () => {
  const saved = [{ percent: '2.50', deadline: '2026-12-24', days: 7, mode: 'days' },
    { percent: '1.50', deadline: '2026-12-31', days: 14, mode: 'date' }];
  const drafts = discountDrafts(saved);
  const schedule = discountSchedule(drafts, { ...form, payment_amount: '100,00' });
  assert.deepEqual(schedule.value, [{ percent: '2.50', days: 7 }, { percent: '1.50', deadline: '2026-12-31' }]);
  assert.deepEqual(schedule.entries.map(t => t.payable), ['97.50','98.50']);
  assert.equal(discountSchedule(drafts, { ...form, invoice_date: '2026-12-24' }).invalid, 1);
  assert.deepEqual(discountSchedule(discountDrafts(saved[0]), form).value, { percent: '2.50', days: 7 });
  assert.equal(discountSchedule([ten, discountDraft()], form).value, null);
  assert.equal(discountSchedule([ten, discountDraft()], form).invalid, 1);
});

test('optional PDF discount uses the full payable and sends only the terms', () => {
  assert.deepEqual(manualDiscount(discountDraft(), form), { value: null, error: '' });
  assert.deepEqual(manualDiscount(ten, form), {
    value: { percent: '2.00', days: 10 }, error: '', deadline: '2026-12-27', deduction: '25.00', payable: '1225.00',
  });
  const result = manualDiscount({ ...ten, percent: '2,5' }, { ...form, payment_amount: '69,00' });
  assert.equal(result.deduction, '1.73');
  assert.equal(result.payable, '67.27');
  assert.equal(manualDiscount({ ...ten, percent: '2.5' }, { ...form, amount: '999999999999.99' }).payable, '974999999999.99');
});

test('calendar deadlines stay fixed when the invoice date changes, including across DST', () => {
  const stored = { percent: '2.50', deadline: '2026-03-30', days: 2, mode: 'date' };
  const fixed = discountDraft(stored);
  assert.deepEqual(fixed, { percent: '2,5', mode: 'date', term: '2026-03-30' });
  assert.deepEqual(discountTerm(fixed, '2026-03-28'), { days: 2, deadline: '2026-03-30' });
  assert.deepEqual(manualDiscount(fixed, { ...form, invoice_date: '2026-03-29' }).value,
    { percent: '2.50', deadline: '2026-03-30' });
  const days = discountDraft({ ...stored, mode: 'days' });
  assert.equal(discountTerm(days, '2026-03-29').deadline, '2026-03-31');
  assert.equal(discountTerm({ ...ten, term: '0' }, form.invoice_date).deadline, form.invoice_date);
  assert.equal(discountTerm({ ...ten, term: '15' }, form.invoice_date).deadline, '2027-01-01');
});

test('incomplete terms and amounts that cannot be discounted are flagged', () => {
  for (const change of [{ percent: '' }, { percent: '2,222' }, { percent: '100' }, { percent: '0' },
    { term: '' }, { term: '1.5' }, { term: '-1' }, { mode: 'date', term: '2026-12-16' }, { mode: 'date', term: '2027-02-29' }]) {
    assert.ok(manualDiscount({ ...ten, ...change }, form).error);
  }
  for (const change of [{ invoice_date: '' }, { amount: '0.01' }, { payment_amount: '0' }]) {
    assert.ok(manualDiscount(ten, { ...form, ...change }).error);
  }
});

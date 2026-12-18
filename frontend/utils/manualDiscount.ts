export interface DiscountDraft { percent: string; mode: 'days' | 'date'; term: string }
export interface ReviewedDiscount { percent: string; mode: 'days' | 'date'; days: number; deadline: string }
export type ReviewedTerms = ReviewedDiscount | ReviewedDiscount[];
interface Amounts { amount: string; payment_amount: string; invoice_date: string }

export function hasPaymentDiscount(metadata: { skontostaffeln?: unknown; skonto_prozent?: unknown } | null | undefined,
  drafts: DiscountDraft[], percentage?: unknown) {
  return (Array.isArray(metadata?.skontostaffeln) && metadata.skontostaffeln.length > 0) ||
    Number(metadata?.skonto_prozent) > 0 || Number(percentage) > 0 ||
    drafts.some(tier => !!(tier.percent || tier.term));
}

export function discountDraft(saved?: ReviewedDiscount | null): DiscountDraft {
  if (!saved) return { percent: '', mode: 'days', term: '' };
  return { percent: String(Number(saved.percent)).replace('.', ','), mode: saved.mode,
    term: saved.mode === 'date' ? saved.deadline : String(saved.days) };
}

export function discountDrafts(saved?: ReviewedTerms | null): DiscountDraft[] {
  if (Array.isArray(saved)) return saved.length ? saved.map(discountDraft) : [discountDraft()];
  return [discountDraft(saved)];
}

function day(value: string) {
  const date = new Date(value + 'T00:00:00Z');
  return /^\d{4}-\d\d-\d\d$/.test(value) && Number.isFinite(date.getTime()) &&
    date.toISOString().slice(0, 10) === value ? date.getTime() / 86400000 : NaN;
}

export function discountTerm(draft: DiscountDraft, issued: string) {
  const start = day(issued);
  const days = draft.mode === 'date' ? day(draft.term) - start : /^\d{1,4}$/.test(draft.term) ? Number(draft.term) : NaN;
  if (!Number.isFinite(start + days) || days < 0 || days > 9999) return null;
  const deadline = new Date((start + days) * 86400000).toISOString();
  return deadline.startsWith('+') ? null : { days, deadline: deadline.slice(0, 10) };
}

function hundredths(value: string) {
  const parts = /^(\d{1,12})(?:[,.](\d{1,2}))?$/.exec(value);
  return parts ? BigInt(parts[1]! + (parts[2] || '').padEnd(2, '0')) : 0n;
}

function euros(cents: bigint) {
  return String(cents / 100n) + '.' + String(cents % 100n).padStart(2, '0');
}

export function manualDiscount(draft: DiscountDraft, form: Amounts) {
  if (!draft.percent && !draft.term) return { value: null, error: '' };
  const percent = hundredths(draft.percent);
  if (percent <= 0n || percent >= 10000n) return { value: null, error: 'Bitte einen Skontosatz über 0 und unter 100 % mit maximal zwei Nachkommastellen eingeben.' };
  if (!Number.isFinite(day(form.invoice_date))) return { value: null, error: 'Für Skonto bitte das Rechnungsdatum ergänzen.' };
  const term = discountTerm(draft, form.invoice_date);
  if (!term) return { value: null, error: draft.mode === 'date'
    ? 'Bitte ein gültiges Datum ab Rechnungsdatum eingeben.' : 'Bitte die Skontofrist in Tagen eingeben.' };
  const gross = hundredths(form.amount);
  const original = form.payment_amount ? hundredths(form.payment_amount) : gross;
  const deduction = (original * percent + 5000n) / 10000n;
  if (!deduction || deduction >= original || deduction > gross) return { value: null, error: 'Bitte Bruttobetrag und Zahlbetrag vor Skonto prüfen.' };
  return {
    error: '', deadline: term.deadline, deduction: euros(deduction), payable: euros(original - deduction),
    value: { percent: euros(percent), ...(draft.mode === 'days' ? { days: term.days } : { deadline: term.deadline }) },
  };
}

export function discountSchedule(drafts: DiscountDraft[], form: Amounts) {
  const deadlines = new Set<string>();
  const entries = drafts.map(draft => {
    const row = manualDiscount(draft, form);
    if (!row.value) {
      if (!row.error && drafts.length > 1) return { ...row, error: 'Bitte diese Skontostufe ergänzen oder entfernen.' };
    } else if (deadlines.has(row.deadline)) {
      return { ...row, error: 'Bitte für jede Skontostufe eine eigene Frist angeben.' };
    } else deadlines.add(row.deadline);
    return row;
  });
  const invalid = entries.findIndex(entry => entry.error);
  const error = invalid < 0 ? '' : (drafts.length > 1 ? 'Stufe ' + (invalid + 1) + ' · ' : '') + entries[invalid]!.error;
  const values = entries.flatMap(row => row.value ? [row.value] : []);
  return { entries, error, invalid, value: error ? null : values.length > 1 ? values : values[0] ?? null };
}

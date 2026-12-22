import { moneyCents } from './decimalInput.ts';

export const intakeLabels: Record<string, string> = {
  invoice_number: 'Rechnungsnummer', supplier_name: 'Lieferant', amount: 'Bruttobetrag',
  currency: 'Währung', invoice_date: 'Rechnungsdatum', due_date: 'Fällig am', iban: 'IBAN',
  vat_id: 'USt-IdNr. des Ausstellers', payment_amount: 'Zahlbetrag', description: 'Beschreibung', budget_id: 'Budget', notes: 'Interne Notiz',
  reviewed: 'Prüfbestätigung', review_reason: 'Grundlage der manuellen Prüfung', manual_discount: 'Skonto',
};
export function normalizeIban(value: string) { return value.replace(/[\s\u200b\u00ad]/gu, '').toUpperCase(); }
export function ibanError(value: string): string {
  const compact = value.replace(/[\s\u200b\u00ad]/gu, '');
  if (!compact) return '';
  const iban = compact.toUpperCase();
  if (/[^a-zA-Z0-9]/u.test(compact) || !/^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$/.test(iban)) return 'Die IBAN hat ein ungültiges Format. Bitte mit dem Original abgleichen.';
  if (iban.startsWith('DE') && !/^DE[0-9]{20}$/.test(iban)) return 'Eine deutsche IBAN besteht aus DE und genau 20 Ziffern.';
  const numeric = (iban.slice(4) + iban.slice(0, 4)).replace(/[A-Z]/g, c => String(c.charCodeAt(0) - 55));
  return Number(iban.slice(2, 4)) < 2 || Number(iban.slice(2, 4)) > 98 || BigInt(numeric) % 97n !== 1n
    ? 'Die Prüfsumme der IBAN ist falsch. Bitte die IBAN am Original prüfen und korrigieren.' : '';
}
export function validateIncoming(values: Record<string, unknown>, required: string[]) {
  const errors: Record<string, string> = {};
  for (const field of required) {
    const value = values[field];
    if (value == null || String(value).replace(/[\s\u200b\u00ad]/gu, '') === '') errors[field] = `${intakeLabels[field] || field} ist ein Pflichtfeld. Bitte ergänzen.`;
  }
  for (const field of ['amount', 'payment_amount']) {
    const value = values[field];
    if (value != null && value !== '' && !Number.isFinite(moneyCents(String(value)))) errors[field] = 'Bitte einen Betrag ab 0 mit höchstens zwei Nachkommastellen eingeben.';
  }
  if (values.currency && !/^[A-Z]{3}$/.test(String(values.currency))) errors.currency = 'Bitte drei Großbuchstaben angeben, zum Beispiel EUR.';
  const bankError = ibanError(String(values.iban || ''));
  if (bankError) errors.iban = bankError;
  for (const field of ['invoice_date', 'due_date']) {
    if (!values[field]) continue;
    const value = String(values[field]);
    const parsed = new Date(value);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) errors[field] = 'Bitte ein gültiges Datum eingeben.';
  }
  return errors;
}

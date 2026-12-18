import { invoiceDate } from './invoiceDisplay.ts';

const berlin = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' });

export function berlinDay(date = new Date()): string {
  return berlin.format(date);
}

// Both inputs are calendar days. Adding UTC days avoids a shift across DST changes.
export function firstReminderInView(dueDate?: string | null, today = berlinDay()): boolean {
  if (!dueDate) return false;
  const threshold = new Date(today);
  threshold.setUTCDate(threshold.getUTCDate() + 3);
  return Date.parse(dueDate.slice(0, 10)) <= threshold.getTime();
}

export function observeBerlinDay(update: (day: string) => void) {
  const refresh = () => update(berlinDay());
  const timer = window.setInterval(refresh, 60_000);
  document.addEventListener('visibilitychange', refresh);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', refresh);
  };
}

interface PaymentContext {
  documentDate?: string | null;
  budgetStartDate?: string | null;
}

// HTML date inputs provide an ISO calendar date or an empty string for incomplete input.
export function paymentDateError(day: string, today: string, context: PaymentContext, closingPayment = true): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return 'Bitte ein vollständiges, gültiges Datum eingeben.';
  if (day > today) return 'Das Datum darf nicht in der Zukunft liegen.';
  const year = Number(today.slice(0, 4));
  if (day < `${year - 1}-01-01`) return `Das Datum muss im Jahr ${year - 1} oder ${year} liegen.`;
  const documentDay = context.documentDate?.slice(0, 10);
  if (documentDay && day < documentDay) return `Das Datum darf nicht vor dem Belegdatum (${invoiceDate(documentDay)}) liegen.`;
  if (day < `${year}-01-01`) {
    if (!closingPayment) return 'Nur eine abschließende Zahlung darf ins Vorjahr zurückdatiert werden.';
    if (context.budgetStartDate && context.budgetStartDate.slice(0, 4) !== day.slice(0, 4)) {
      return 'Eine Zahlung im Vorjahr ist nur für damals bereits laufende Vorgänge mit einem Vorjahresbudget möglich.';
    }
  }
  return '';
}

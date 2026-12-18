import type { DocumentLine } from '~/services/outgoingDocument';
import type { InvoiceFieldIssue } from '~/composables/useInvoiceFormValidation';
import { lineNet } from './outgoingAmounts.ts';

const numeric = (value: string | null | undefined) => Number(value?.trim().replace(',', '.') || NaN);

export function documentLineIssues(lines: DocumentLine[]): InvoiceFieldIssue[] {
  const issues: InvoiceFieldIssue[] = [];
  for (const [position, line] of lines.entries()) {
    const quantity = numeric(line.menge);
    const rate = numeric(line.umsatzsteuersatz);
    const discount = numeric(line.rabatt_betrag);
    if (quantity <= 0) issues.push({ position, field: 'menge', message: 'Die Menge muss größer als null sein.' });
    if (['E', 'AE', 'K', 'G', 'O'].includes(line.steuerkategorie) && !line.steuerbefreiungsgrund?.trim()) {
      issues.push({ position, field: 'steuerbefreiungsgrund', message: 'Bitte eine Begründung der Steuerbehandlung auswählen oder unter „Sonstiges“ eingeben.' });
    }
    if (line.steuerkategorie === 'S' && (rate <= 0 || rate > 100)) {
      issues.push({ position, field: 'umsatzsteuersatz', message: 'Bitte einen Steuersatz über 0 bis einschließlich 100 % angeben.' });
    }
    if (numeric(line.rabatt_prozent) > 100) {
      issues.push({ position, field: 'rabatt_prozent', message: 'Der Rabatt darf höchstens 100 % betragen.' });
    }
    const net = discount > 0 ? Number(lineNet({ ...line, rabatt_betrag: '0', rabatt_prozent: '0' })) : NaN;
    if (discount > net) {
      issues.push({ position, field: 'rabatt_betrag', message: 'Der Rabatt darf den Positionsbetrag nicht überschreiten.' });
    }
  }
  return issues;
}

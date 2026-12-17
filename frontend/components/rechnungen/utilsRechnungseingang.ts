import type { Invoice, InvoiceListView } from '~/services/invoiceService';
import type { EingangsRechnung, RechnungsFilterTab, RechnungStatus } from './typesRechnungseingang';
import { invoiceMoney, invoiceTotals } from '~/utils/invoiceDisplay';

/**
 * Formatiert ein Datum von ISO-String zu deutschem Format DD.MM.YYYY
 * @param dateString - ISO Datums-String vom Backend
 * @returns Formatiertes Datum im Format DD.MM.YYYY
 */
export function formatDate(dateString: string | null | undefined): string {
  if (!dateString) return '';
  
  try {
    const date = new Date(dateString);
    if (isNaN(date.getTime())) return '';
    
    const day = date.getDate().toString().padStart(2, '0');
    const month = (date.getMonth() + 1).toString().padStart(2, '0');
    const year = date.getFullYear();
    
    return `${day}.${month}.${year}`;
  } catch {
    return '';
  }
}

/**
 * Formatiert einen Währungswert ins deutsche Format
 * @param amount - Numerischer Betrag
 * @returns Formatierter Währungsstring
 */
export function formatCurrency(amount: number | string, currency = 'EUR'): string {
  return invoiceMoney(amount, currency);
}

/**
 * Parst einen deutschen Währungsstring zurück zu einer Zahl
 * @param currencyString - Währungsstring wie "1.234,56 €"
 * @returns Numerischer Wert
 */
export function parseCurrency(currencyString: string): number {
  if (!currencyString) return 0;
  
  // Entferne Währungssymbol und Leerzeichen
  const cleanString = currencyString.replace(/[^\d,.-]/g, '');
  
  // Ersetze deutsches Dezimaltrennzeichen
  const normalizedString = cleanString.replaceAll('.', '').replace(',', '.');
  
  const value = parseFloat(normalizedString);
  return isNaN(value) ? 0 : value;
}

/**
 * Berechnet die Summe aller offenen Rechnungen
 * @param rechnungen - Array von Rechnungen
 * @returns Summe der offenen Beträge
 */
export function calculateOpenAmount(rechnungen: EingangsRechnung[]): string {
  return invoiceTotals(rechnungen.filter(r => r.status === 'offen' && !r.archived)
    .map(r => ({ amount: r.amountExact ?? '', currency: r.waehrung })));
}

/**
 * Formatiert die Dateigröße für die Anzeige
 * @param bytes - Größe in Bytes
 * @returns Formatierte Größe
 */
export function formatFileSize(bytes: number): string {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

/**
 * Mapped API-Rechnung zu Frontend-Format
 * @param invoice - Rechnung vom Backend
 * @returns Rechnung im Frontend-Format
 */
export function mapApiToFrontend(invoice: Invoice): EingangsRechnung {
  let frontendStatus: RechnungStatus = 'offen';
  if (['PAID', 'paid', 'OUT_PAYMENT_RECEIVED_BOOKED', 'OUT_PROCESS_CLOSED'].includes(invoice.status) || invoice.is_paid) {
    frontendStatus = 'bezahlt';
  } else if (invoice.status === 'rejected') {
    frontendStatus = 'abgelehnt';
  } else if (invoice.is_archived || ['ARCHIVED', 'archived'].includes(invoice.status)) {
    frontendStatus = 'archiviert';
  }

  // Erstelle die Posten-Beschreibung mit zusätzlichen Informationen
  let posten = invoice.description || '';
  
  // Füge Lieferant hinzu wenn vorhanden
  if (invoice.supplier_name) {
    posten = `${invoice.supplier_name}: ${posten}`;
  }
  
  return {
    responsibility: invoice.responsibility,
    selfBilled: invoice.is_self_billed,
    supplierCredit: invoice.is_supplier_credit,
    expenseReduction: invoice.expense_reduction,
    id: invoice.id,
    status: frontendStatus,
    datum: formatDate(invoice.invoice_date || invoice.created_at),
    faelligkeit: formatDate(invoice.due_date),
    skontofristen: invoice.discount_deadlines,
    posten: posten,
    rechnungsnummer: invoice.invoice_number || '',
    openAmount: invoice.current_amounts && invoice.current_amounts.outstanding > 0 && invoice.current_amounts.outstanding !== invoice.amount
      ? formatCurrency(invoice.current_amounts.outstanding, invoice.currency || 'EUR') : undefined,
    betrag: formatCurrency(invoice.amount ?? 0, invoice.currency || 'EUR'),
    amountExact: String(invoice.amount ?? '0.00'),
    budgetname: invoice.budget_id ? invoice.budget_id.toString() : '',
    organisationseinheit: invoice.org_unit_name || '',
    pdf_url: invoice.file_path,
    archived: invoice.is_archived || false,
    iban: invoice.iban,
    notes: invoice.notes,
    owner_id: invoice.creator_id,
    // Neue optionale Felder für erweiterte Anzeige
    lieferant: invoice.supplier_name,
    waehrung: invoice.currency,
    nettobetrag: invoice.total_net_amount != null ? formatCurrency(invoice.total_net_amount, invoice.currency || 'EUR') : undefined,
    steuerbetrag: invoice.total_tax_amount != null ? formatCurrency(invoice.total_tax_amount, invoice.currency || 'EUR') : undefined,
    extraktionsquelle: invoice.extraction_source,
    backendStatus: invoice.status, // Original-Status vom Backend speichern
  };
}

/**
 * Erstellt die API-Filter-Parameter basierend auf den Frontend-Filtern
 * @param tabFilter - Aktiver Tab-Filter
 * @param additionalFilters - Zusätzliche Filter
 * @param page - Aktuelle Seite
 * @param pageSize - Seitengröße
 * @returns Parameter-Objekt für die API
 */
interface InvoiceFilterParams {
  page: number;
  page_size: number;
  status?: string;
  is_archived?: boolean;
  min_amount?: number;
  max_amount?: number;
  budget_id?: number;
  org_unit_id?: number;
  search?: string;
  from_date?: string;
  to_date?: string;
  view?: InvoiceListView;
}

export function createApiFilterParams(
  tabFilter: RechnungsFilterTab,
  additionalFilters: { id: string; value: unknown }[],
  page: number,
  pageSize: number
): InvoiceFilterParams {
  const params: InvoiceFilterParams = {
    page,
    page_size: pageSize
  };
  
  params.view = tabFilter;
  
  // Zusätzliche Filter anwenden
  additionalFilters.forEach(filter => {
    switch (filter.id) {
      case 'betrag':
        if (!filter.value || typeof filter.value !== 'object') break;
        if ('from' in filter.value && filter.value.from !== undefined) params.min_amount = Number(filter.value.from);
        if ('to' in filter.value && filter.value.to !== undefined) params.max_amount = Number(filter.value.to);
        break;
      case 'datum':
        if (!filter.value || typeof filter.value !== 'object') break;
        if ('from' in filter.value && filter.value.from) params.from_date = String(filter.value.from);
        if ('to' in filter.value && filter.value.to) params.to_date = String(filter.value.to);
        break;
      case 'budget':
        params.budget_id = Number(filter.value);
        break;
      case 'organisationseinheit':
        params.org_unit_id = Number(filter.value);
        break;
      case 'rechnungsnummer':
      case 'posten':
        params.search = String(filter.value);
        break;
    }
  });
  
  return params;
}

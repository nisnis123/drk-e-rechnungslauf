import { expensePlan, remainingBudget } from '../../utils/budgetTable.ts';
import { budgetMeasure, budgetStatusText } from '../../types/budgetMonitoring.ts';
import type { Budget } from './types';
import { csvCell } from '~/utils/csv';

/**
 * Formatiert ein Datum im deutschen Format (DD.MM.YYYY)
 * @param date Das zu formatierende Datum
 * @returns Formatiertes Datum als String
 */
export function formatDate(date: Date): string {
  if (!date || isNaN(date.getTime())) return '';

  return date.toLocaleDateString('de-DE', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric'
  });
}

/**
 * Extrahiert den numerischen Wert aus einem formatierten Währungsbetrag
 * @param formattedAmount Formatierter Betrag (z.B. "8.000,00 €")
 * @returns Numerischer Wert als Zahl
 */
export function parseCurrency(formattedAmount: string | undefined): number {
  if (!formattedAmount) return 0;
  
  // Entferne alle Zeichen außer Zahlen, Komma und Punkt
  const numericString = formattedAmount
    .replace(/\./g, '')          // Entferne Tausendertrennzeichen
    .replace(',', '.')           // Ersetze Komma durch Punkt für parseFloat
    .replace(/[^\d.-]/g, '');    // Entferne alle nicht-numerischen Zeichen

  return parseFloat(numericString) || 0;
}

/**
 * Kürzt einen Text auf eine bestimmte Länge
 * @param text Der zu kürzende Text
 * @param maxLength Die maximale Länge
 * @returns Der gekürzte Text mit Ellipsis
 */
export function truncateText(text: string, maxLength: number): string {
  if (!text) return '';
  return text.length > maxLength ? text.substring(0, maxLength) + '...' : text;
}

// ========== NEUE EXPORT-FUNKTIONALITÄT ==========

/**
 * Interface für die CSV-Export-Konfiguration
 */
export interface CSVExportConfig {
  headers: string[];
  filename: string;
  dateFormat?: boolean;
}

/**
 * Exportiert Budget-Daten als CSV-Datei
 * @param data Array von zu exportierenden Daten
 * @param config Export-Konfiguration
 * @returns void - Löst den Download automatisch aus
 */
export function exportBudgetsToCSV(
  data: unknown[][],
  config: CSVExportConfig
): void {
  // CSV-Inhalt erstellen
  // Semikolon als Trennzeichen für bessere Kompatibilität mit deutschen Excel-Versionen
  const csvContent = [
    config.headers.map(csvCell).join(';'),
    ...data.map(row => row.map(csvCell).join(';'))
  ].join('\n');
  
  // Blob erstellen mit BOM für korrekte Umlaute
  const blob = new Blob(['\ufeff' + csvContent], { 
    type: 'text/csv;charset=utf-8;' 
  });
  
  // Download initialisieren
  const link = document.createElement('a');
  const url = URL.createObjectURL(blob);
  
  // Dateiname mit optionalem Datum
  const filename = config.dateFormat 
    ? `${config.filename}_${new Date().toISOString().slice(0, 10)}.csv`
    : `${config.filename}.csv`;
  
  // Link-Attribute setzen und Download auslösen
  link.setAttribute('href', url);
  link.setAttribute('download', filename);
  link.style.visibility = 'hidden';
  
  // Link zum DOM hinzufügen, klicken und wieder entfernen
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  
  // URL aufräumen
  URL.revokeObjectURL(url);
}

/**
 * Formatiert einen numerischen Wert für CSV-Export (mit Komma als Dezimaltrennzeichen)
 * @param value Numerischer Wert
 * @param decimals Anzahl der Dezimalstellen (Standard: 2)
 * @returns Formatierter String für CSV
 */
export function formatNumberForCSV(value: number, decimals: number = 2): string {
  return value.toFixed(decimals).replace('.', ',');
}

/**
 * Bereitet Dashboard-Budget-Daten für den CSV-Export vor
 * GEÄNDERT: Angepasst für neue Feldnamen
 * @param budgets Array von Budget-Objekten
 * @param berechneOffenFn Funktion zur Berechnung des offenen Betrags
 * @returns Array von Arrays mit formatierten Daten für CSV
 */
export function prepareDashboardBudgetsForExport(
  budgets: Budget[],
  berechneOffenFn?: (budget: Budget) => number
): unknown[][] {
  return budgets.map(budget => {
    // Beträge parsen und formatieren
    const budgetBetrag = formatNumberForCSV(expensePlan(budget));
    
    const verwendetBetrag = formatNumberForCSV(budget.used_amount ?? 0);
    
    // Offenen Betrag berechnen - entweder mit übergebener Funktion oder Standard
    const offenBetrag = berechneOffenFn 
      ? formatNumberForCSV(berechneOffenFn(budget))
      : formatNumberForCSV(remainingBudget(budget));
    
    // Status bestimmen
    const offenWert = berechneOffenFn 
      ? berechneOffenFn(budget) 
      : (remainingBudget(budget));
    const status = budget.monitoring ? budgetStatusText(budget.monitoring) + ' · ' + budgetMeasure(budget.monitoring) : offenWert < 0 ? 'Überschritten' : 'In Ordnung';
    
    return [
      status,
      budget.organisationseinheit,
      budget.beschreibung,
      budgetBetrag,
      verwendetBetrag,
      offenBetrag,
      budget.outgoing_target == null ? '' : formatNumberForCSV(budget.outgoing_target),
      formatNumberForCSV(budget.incoming_amount ?? 0),
      formatNumberForCSV(budget.outstanding_income_amount ?? 0),
      budget.outstanding_income_count ?? 0,
      budget.unconverted_income_count ?? 0,
    ];
  });
}

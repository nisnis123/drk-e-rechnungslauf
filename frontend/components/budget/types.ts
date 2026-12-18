import type { BudgetMonitoring } from '~/types/budgetMonitoring';
import type { Budget as ApiBudget, BudgetCreate } from '~/services/budgetService';
// components/budget/types.ts

// =================================================================
// 1. GEMEINSAME BUDGET-SCHNITTSTELLE (Interface)
//    Enthält ALLE Felder aus beiden Versionen. Optionale Felder (`?`)
//    stellen sicher, dass beide Arten von Budget-Objekten valide sind.
// =================================================================
export interface Budget {
  is_donation_default?: boolean;
  plan_status?: ApiBudget['plan_status'];
  originalDescription?: string;
  monitoring?: BudgetMonitoring;
  monitoring_enabled?: boolean;
  monitoring_reason?: string | null;
  monitoring_reference?: string | null;
  id: number;
  budgetId: string;
  organisationseinheit: string;
  organisationseinheitId?: number;
  beschreibung: string;
  archived: boolean;
  is_archived?: boolean; //Version für Budgetverwaltung

  // -- Dashboard-spezifische Felder --
  datum?: string;
  end_date?: string;
  total_amount?: number;
  betrag?: string;
  incoming_amount?: number;
  outstanding_income_amount?: number;
  outstanding_income_count?: number;
  unconverted_income_count?: number;
  paid_expense_total?: number;
  open_expense_total?: number;
  unconverted_invoice_count?: number;

  // -- Finanz-Report-spezifische Felder --
  geschaeftsjahr?: string;
  tilgungsbetrag?: string;
  zielbetragAusgang?: string;
  outgoing_target?: number;
  outgoing_amount?: number;
  
  // -- Gemeinsame Felder --
  used_amount?: number;
  remaining_amount?: number; 
}


// =================================================================
// 3. SPEZIFISCHE FUNKTIONEN FÜR DIE FINANZ-TABELLE (Budgettabelle)
//    (Umbenannt mit dem Präfix "FinancialReport")
// =================================================================

export function transformFinancialReportBudgetFromBackend(backendBudget: ApiBudget): Budget {
  let geschaeftsjahr = '';
  if (backendBudget.start_date) {
    geschaeftsjahr = backendBudget.start_date.slice(0, 4);
  }
  return {
    monitoring: backendBudget.monitoring,
    monitoring_enabled: backendBudget.monitoring_enabled,
    monitoring_reason: backendBudget.monitoring_reason,
    monitoring_reference: backendBudget.monitoring_reference,
    id: backendBudget.id,
    budgetId: backendBudget.id.toString(),
    geschaeftsjahr: geschaeftsjahr,
    organisationseinheit: backendBudget.org_unit_name || '',
    organisationseinheitId: backendBudget.org_unit_id,
    beschreibung: backendBudget.name || backendBudget.description || '',
    is_donation_default: backendBudget.is_donation_default,
    plan_status: backendBudget.plan_status,
    originalDescription: backendBudget.description !== backendBudget.name ? backendBudget.description : undefined,
    tilgungsbetrag: backendBudget.total_amount ? backendBudget.total_amount.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €' : '0,00 €',
    zielbetragAusgang: backendBudget.outgoing_target != null ? backendBudget.outgoing_target.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €' : undefined,
    archived: backendBudget.is_archived || false,
    is_archived: backendBudget.is_archived,
    used_amount: backendBudget.used_amount ?? 0,
    remaining_amount: backendBudget.remaining_amount ?? 0,
    outgoing_target: backendBudget.outgoing_target ?? undefined,
    outgoing_amount: backendBudget.outgoing_amount ?? 0,
  };
}

export function parseBudgetAmount(value: string | undefined): number {
    if (!value) return 0;
    const cleanValue = value.replace(/\./g, '').replace(',', '.').replace(/\s/g, '').replace('€', '');
    return Number(cleanValue);
}

export function transformFinancialReportBudgetToBackend(frontendBudget: Budget): BudgetCreate {
    if (!frontendBudget.geschaeftsjahr) throw new Error('Geschäftsjahr ist erforderlich');
    if (!frontendBudget.organisationseinheitId) throw new Error('Organisationseinheit ist erforderlich');
    
    const year = parseInt(frontendBudget.geschaeftsjahr);
    if (isNaN(year)) throw new Error('Ungültiges Geschäftsjahr');

    const startDate = new Date(Date.UTC(year, 0, 1, 0, 0, 0));
    const endDate = new Date(Date.UTC(year, 11, 31, 23, 59, 59));

    const totalAmount = parseBudgetAmount(frontendBudget.tilgungsbetrag);
    const outgoingTarget = parseBudgetAmount(frontendBudget.zielbetragAusgang);

    if (!Number.isFinite(totalAmount) || totalAmount < 0) throw new Error('Tilgungsbetrag muss eine Zahl ab 0 sein');
    if (!Number.isFinite(outgoingTarget) || outgoingTarget < 0) throw new Error('Zielbetrag muss eine Zahl ab 0 sein');

    return {
        monitoring_enabled: frontendBudget.monitoring_enabled ?? true,
        monitoring_reason: frontendBudget.monitoring_reason,
        monitoring_reference: frontendBudget.monitoring_reference,
        name: frontendBudget.beschreibung || 'Unbenanntes Budget',
        description: frontendBudget.originalDescription ?? frontendBudget.beschreibung ?? '',
        total_amount: totalAmount,
        outgoing_target: outgoingTarget,
        start_date: startDate.toISOString(),
        end_date: endDate.toISOString(),
        org_unit_id: frontendBudget.organisationseinheitId,
    };
}

export function createEmptyFinancialReportBudget(geschaeftsjahr: string = ''): Budget {
  return {
    id: 0, budgetId: '', geschaeftsjahr: geschaeftsjahr || new Date().getFullYear().toString(), organisationseinheit: '', beschreibung: '', tilgungsbetrag: '', archived: false
  };
}


// =================================================================
// 4. GEMEINSAME ENUMS, TYPEN UND HELPER
//    (Kombiniert aus beiden Versionen)
// =================================================================
export interface BudgetFilter {
  budgetId?: string;
  organisationseinheit?: string;
  beschreibung?: string;
  archived?: boolean;
  // Dashboard-Filter
  dateFrom?: string;
  dateTo?: string;
  betragFrom?: number;
  betragTo?: number;
  einnahmeOderAusgabe?: string;
  // Finanz-Report-Filter
  yearFrom?: string;
  yearTo?: string;
  tilgungsbetragFrom?: number;
  tilgungsbetragTo?: number;
  zielbetragAusgangFrom?: number;
  zielbetragAusgangTo?: number;
}

export enum BudgetFilterTab {
  ALL = 'all',
  ACTIVE = 'active',
  ARCHIVED = 'archived'
}

export enum BudgetType {
  EINNAHME = 'Einnahme',
  AUSGABE = 'Ausgabe'
}

export interface TabFilterOption {
  value: string;
  label: string;
}

export const statusDisplayMap: Record<string, string> = {
  [BudgetFilterTab.ACTIVE]: 'Aktiv',
  [BudgetFilterTab.ARCHIVED]: 'Archiviert',
  [BudgetType.EINNAHME]: 'Einnahme',
  [BudgetType.AUSGABE]: 'Ausgabe'
};

export function getStatusClass(archived: boolean): string {
  return archived ? 'bg-mittelgrau text-white' : 'bg-green-100 text-green-800';
}

export const DEFAULT_TAB_FILTERS: TabFilterOption[] = [
  { value: BudgetFilterTab.ALL, label: 'Alle' },
  { value: BudgetFilterTab.ACTIVE, label: 'Aktiv' },
  { value: BudgetFilterTab.ARCHIVED, label: 'Archiviert' }
];

export function getAvailableBusinessYears(): string[] {
  const currentYear = Number(new Intl.DateTimeFormat('de-DE', { timeZone:'Europe/Berlin', year:'numeric' }).format(new Date()));
  return [0,1,2,3].map(offset => String(currentYear + offset));
}

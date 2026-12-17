// Typen für den Status die mit Backend-Status einstimmen
export type RechnungStatus = 'offen' | 'bezahlt' | 'abgelehnt' | 'archiviert';

// Backend-Statuswerte für API - alle möglichen Status aus dem Backend
export enum ApiRechnungStatus {
    // Workflow-spezifische Status
    ASSIGNED = 'ASSIGNED',
    PAID = 'PAID',
    CHECKED = 'CHECKED',
    SEND2PAY = 'SEND2PAY',
    CONFIRMED_BY_BUDGET_OWNER = 'CONFIRMED_BY_BUDGET_OWNER',
    INFO_SENT_AND_READY_FOR_PAYMENT = 'INFO_SENT_AND_READY_FOR_PAYMENT',
    CHECKED_BY_BUDGET_OWNER = 'CHECKED_BY_BUDGET_OWNER',
    PENDING_GL_APPROVAL = 'PENDING_GL_APPROVAL',
    APPROVED_BY_GL_INFO_SENT = 'APPROVED_BY_GL_INFO_SENT',
    SEND2PAY_GL_APPROVED = 'SEND2PAY_GL_APPROVED',
    // Ausgangsrechnungs-Status
    OUT_DRAFT_CREATED = 'OUT_DRAFT_CREATED',
    OUT_AWAITING_APPROVAL = 'OUT_AWAITING_APPROVAL',
    OUT_APPROVED_READY_TO_SEND = 'OUT_APPROVED_READY_TO_SEND',
    OUT_SENT_AWAITING_PAYMENT = 'OUT_SENT_AWAITING_PAYMENT',
    OUT_PAYMENT_REMINDER_1_SENT = 'OUT_PAYMENT_REMINDER_1_SENT',
    OUT_PAYMENT_REMINDER_2_SENT = 'OUT_PAYMENT_REMINDER_2_SENT',
    OUT_COLLECTION_PROCESS_ACTIVE = 'OUT_COLLECTION_PROCESS_ACTIVE',
    OUT_PAYMENT_RECEIVED_BOOKED = 'OUT_PAYMENT_RECEIVED_BOOKED',
    OUT_PROCESS_CLOSED = 'OUT_PROCESS_CLOSED',
    // Allgemeine Status
    PENDING = 'pending',
    APPROVED = 'approved',
    REJECTED = 'rejected',
    ARCHIVED = 'archived'
}

export interface EingangsRechnung {
    selfBilled?: boolean;
    supplierCredit?: boolean;
    expenseReduction?: boolean;
    responsibility?: import('~/services/invoiceService').Invoice['responsibility'];
    id: string;
    status: RechnungStatus;
    datum: string;               // Format DD.MM.YYYY (created_at im Backend)
    faelligkeit: string;         // Format DD.MM.YYYY (due_date im Backend)
    skontofristen?: import('~/services/invoiceService').DiscountDeadline[];
    posten: string;              // description im Backend
    rechnungsnummer: string;     // invoice_number im Backend
    openAmount?: string;
    betrag: string;              // Format "1.234,56 €" (amount im Backend)
    amountExact?: string;
    budgetname: string;          // budget_id im Backend (als String)
    organisationseinheit: string;
    pdf_url?: string;
    archived: boolean;           // is_archived im Backend
    // Zusätzliche optionale Felder aus dem Backend
    iban?: string;
    notes?: string;              // Notizen aus dem Backend
    owner_id?: number;           // Besitzer-ID aus dem Backend
    // Neue optionale Felder für erweiterte Anzeige
    lieferant?: string;          // supplier_name im Backend
    waehrung?: string;           // currency im Backend
    nettobetrag?: string;        // total_net_amount im Backend (formatiert)
    steuerbetrag?: string;       // total_tax_amount im Backend (formatiert)
    extraktionsquelle?: string;  // extraction_source im Backend
    // Backend-Status für interne Verarbeitung
    backendStatus?: string;      // Original-Status vom Backend
}

// Enum für Filter-Tabs - nur die gewünschten Tabs
export enum RechnungsFilterTab {
    ALL = 'all',              
    OFFEN = 'offen',
    BEZAHLT = 'bezahlt',
    ARCHIV = 'archiv'            
}

// Filter-Tabs - nur die gewünschten Tabs
export const DEFAULT_TAB_FILTERS = [
    { label: 'Alle', value: RechnungsFilterTab.ALL },
    { label: 'Offen', value: RechnungsFilterTab.OFFEN },
    { label: 'Bezahlt', value: RechnungsFilterTab.BEZAHLT },
    { label: 'Archiv', value: RechnungsFilterTab.ARCHIV }
];

// Mapping für Status-Anzeige
export const statusDisplayMap: Record<RechnungStatus, string> = {
    'offen': 'Offen',
    'bezahlt': 'Bezahlt',
    'abgelehnt': 'Abgelehnt',
    'archiviert': 'Archiviert'
};

/**
 * Bestimmt die CSS-Klasse für einen Rechnungsstatus
 * @param status - Der Status der Rechnung
 * @returns Die entsprechende CSS-Klasse
 */
export function getStatusClass(status: RechnungStatus | boolean): string {
    // Wenn boolean übergeben wird (für BudgetTable Kompatibilität)
    if (typeof status === 'boolean') {
        return status ? 'bg-gray-100 text-gray-700' : 'bg-blue-100 text-blue-700'; // archiviert : aktiv
    }

    switch (status) {
        case 'offen':
            return 'bg-yellow-100 text-yellow-700'; // Gelb für Offen
        case 'bezahlt':
            return 'bg-green-100 text-green-700';   // Grün für Bezahlt
        case 'abgelehnt':
            return 'bg-red-100 text-red-800';
        default:
            return 'bg-gray-100 text-gray-700';     // Grau als Fallback
    }
}

/**
 * Validiert, ob ein Status-Wert gültig ist
 * @param status - Der zu überprüfende Status
 * @returns true wenn der Status gültig ist, sonst false
 */
export function isValidStatus(status: string): status is RechnungStatus {
    return Object.keys(statusDisplayMap).includes(status as RechnungStatus);
}

/**
 * Erzeugt ein leeres Rechnungsobjekt mit Standardwerten
 * @returns Ein neues leeres Rechnungsobjekt
 */
export function createEmptyRechnung(): EingangsRechnung {
    const today = new Date();
    const formattedToday = today.toLocaleDateString('de-DE');
    
    // Fälligkeitsdatum: Heute + 30 Tage
    const dueDate = new Date();
    dueDate.setDate(today.getDate() + 30);
    const formattedDueDate = dueDate.toLocaleDateString('de-DE');
    
    return {
        id: '',
        status: 'offen',
        datum: formattedToday,
        faelligkeit: formattedDueDate,
        posten: '',
        rechnungsnummer: '',
        betrag: '0,00 €',
        budgetname: '',
        organisationseinheit: '',
        archived: false
    };
}

import type { DocumentValidationReport } from '../types/documentValidation';
import { validationOverview } from './eInvoiceGuidance.ts';
import { hitLabels, type DuplicateHit, type DuplicateReport } from './invoiceDuplicates.ts';
import { intakeLabels } from './incomingValidation.ts';
import type { InboxDocument } from '../types/inboxBundle';

export interface IntakeStatus {
  draft?: { dirty: boolean; restored: boolean; savingFile: boolean; error: string };
  inbox?: {
    hasOriginal: boolean; hasForm: boolean; structured?: boolean;
    canIgnore: boolean; canRequest: boolean;
    needsReview?: boolean; request?: InboxDocument['duplicate_request'];
  };
  validation?: DocumentValidationReport;
  pdfSuggestions?: boolean;
  version?: number;
  missingRules?: boolean;
  missingFile?: boolean;
  sessionExpired?: boolean;
  error?: string;
  fields: Record<string, string>;
  bankWarning?: string;
  budgetConflict?: boolean;
  duplicate?: {
    pending: boolean; failed: boolean; blocked: boolean;
    report: DuplicateReport | null; documents: DuplicateHit[];
  };
}

export type IntakeAction = 'compare' | 'retry' | 'login' | 'validation' | 'fields' | 'rules' | 'draft' | 'bank' | 'budget' | 'file' | 'error' | 'attachments' | 'clarification';
export interface IntakeHeaderHandle {
  activate: (action: IntakeAction) => void;
  showErrors: (focusTrigger?: boolean) => void;
}
export interface IntakeMessage {
  action: IntakeAction;
  title: string;
  detail: string;
  link: string;
  severity: 'error' | 'warning' | 'info';
  blocking: boolean;
}

// Display priority is independent of permission to save. A manual PDF or a
// failed local draft write alone never prevents submitting the original.
export function intakeMessages(state: IntakeStatus, blockingOnly = false) {
  const { duplicate, fields, validation, draft, inbox } = state;
  const messages: IntakeMessage[] = [];
  const add = (action: IntakeAction, title: string, detail: string, link: string, severity: IntakeMessage['severity'] = 'error') => {
    const blocking = action === 'compare' ? !!duplicate?.blocked
      : action === 'clarification' ? !inbox?.request?.can_resolve
      : ['retry', 'login', 'file', 'fields', 'rules', 'budget', 'attachments'].includes(action);
    if (blocking || !blockingOnly) messages.push({ action, title, detail, link, severity, blocking });
  };

  if (duplicate && !duplicate.pending) {
    const report = duplicate.report;
    const first = report?.matches[0] ?? duplicate.documents[0];
    if (duplicate.failed) {
      add('retry', 'Dublettenprüfung fehlgeschlagen', 'Die Prüfung ist noch offen.', 'Erneut prüfen');
    } else if (report || first) {
      const reviewed = !!report && !duplicate.blocked;
      const title = reviewed ? 'Treffer geprüft' : report?.hard ? 'Dublette erkannt' : 'Mögliche Dublette';
      const detail = first ? [hitLabels[first.status] || 'Im Posteingang', first.invoice_number].filter(Boolean).join(' · ')
        : 'Treffer außerhalb Ihres Zugriffsbereichs';
      add('compare', title, detail, 'Vergleichen', reviewed ? 'info' : duplicate.blocked ? 'error' : 'warning');
    }
  }
  if (state.sessionExpired) add('login', 'Sitzung abgelaufen', 'Eingaben bleiben in diesem Tab.', 'Anmelden');
  if (inbox?.request) {
    add('clarification', 'Klärung angefordert', 'Rückfrage von ' + inbox.request.actor, 'Details', inbox.request.can_resolve ? 'warning' : 'error');
  }
  if (inbox?.needsReview) add('attachments', 'Anhänge prüfen', 'Die Zuordnung weiterer Anhänge ist noch offen.', 'Zu den Anhängen');
  if (state.missingFile) add('file', 'Original fehlt', 'Bitte dieselbe Datei erneut auswählen.', 'Datei auswählen');
  if (validation) {
    const check = validationOverview(validation);
    if (check.tone === 'error' || (check.tone === 'warning' && !check.plainPdf)) {
      add('validation', check.shortTitle, check.shortHint, 'Prüfbericht', check.tone === 'error' ? 'error' : 'warning');
    }
  }
  const keys = Object.keys(fields);
  if (keys.length) {
    const labels = keys.map(k => intakeLabels[k] || (k === 'budget_distribution' ? 'Budgetverteilung' : 'Rechnungsangabe'));
    add('fields', keys.length === 1 ? 'Angabe korrigieren' : keys.length + ' Angaben korrigieren', labels.join(', '), 'Zu den Feldern');
  }
  if (state.missingRules) add('rules', 'Erfassungsregeln fehlen', state.error || 'Signierte Prozessversion erneut laden.', 'Neu laden');
  if (state.error && !state.sessionExpired && !state.missingFile && !state.missingRules &&
      state.error !== 'Bitte die markierten Rechnungsangaben korrigieren.') {
    add('error', 'Erfassung fehlgeschlagen', state.error, 'Details');
  }
  if (draft?.error && !state.missingFile) add('draft', 'Entwurf ungesichert', draft.error, 'Details');
  if (state.bankWarning) add('bank', 'IBAN nicht übernommen', state.bankWarning, 'Abgleichen', 'warning');
  if (state.budgetConflict && !fields.budget_id) add('budget', 'Budget uneindeutig', 'Mehrere Regeln passen.', 'Auswählen', 'warning');

  return { messages, locked: messages.some(message => message.blocking) };
}

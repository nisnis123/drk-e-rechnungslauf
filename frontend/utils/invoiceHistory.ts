import { auditLabels, auditValue } from './auditDisplay';
import { invoiceDate, invoiceMoney } from './invoiceDisplay';
import { statusDisplayMap } from '../components/rechnungen/types';
import type { SourceCorrections } from './incomingCorrections';

export interface HistoryEntry {
  id: number;
  actor_id: number | null;
  actor_name: string;
  actor_name_source: string;
  action: string;
  created_at: string;
  changes: { field: string; label: string; before: unknown; after: unknown }[];
  data: {
    sent_attachments?: string[];
    duplicate_review?: { kind: string; actor: string; reason?: string | null };
    version?: number; invoice_number?: string; amount?: string; currency?: string;
    budget_id?: number | null; status?: string; action_comment?: string;
    budget_control?: { reason: string };
    routing?: {
      reason?: string; from_budget_id?: number | null; to_budget_id?: number | null;
      withdrawn_mail_id?: string | null;
      previous_workflow: { position: number; description: string; completed: boolean;
        completed_by?: number; completed_by_name?: string; completed_at?: string }[];
    };
    document_data?: { corrections?: SourceCorrections; review_reason?: string;
      source_change?: { from_filename: string; to_filename: string; reason: string } };
  };
}
const titles: Record<string, string> = {
  'duplicate.review': 'Dublettenprüfung dokumentiert',
  'workflow.BUDGET_APPROVAL': 'Rechnung freigegeben',
  'workflow.LEAD_APPROVAL': 'Leitungsfreigabe erteilt',
  'workflow.MARK_AS_PAID': 'Zahlung bestätigt', 'workflow.paid': 'Zahlung bestätigt',
  'budget.limit_approved': 'Sonderfreigabe erteilt',
  'invoice.reassigned': 'Budgetzuordnung korrigiert',
  'invoice.source_changed': 'Rechnungsquelle gewechselt',
};
export function historyTitle(event: HistoryEntry): string {
  return titles[event.action] || auditLabels[event.action] ||
    (event.action.startsWith('workflow.REVIEW_') ? 'Zusätzliche Prüfung bestätigt' : 'Rechnung bearbeitet');
}
export function historyAppearance(event: HistoryEntry) {
  if (['workflow.declined', 'workflow.cancelled', 'workflow.cancelled_with_storno'].includes(event.action)) return { icon: 'close', kind: 'ended' };
  if (event.action === 'budget.limit_approved') return { icon: 'shield', kind: 'approval' };
  if (['workflow.MARK_AS_PAID', 'workflow.paid', 'workflow.PROCESS_CLOSED'].includes(event.action)) return { icon: 'check', kind: 'payment' };
  if (event.action.startsWith('workflow.')) return { icon: 'check', kind: 'approval' };
  if (event.data.routing) return { icon: 'swap', kind: 'routing' };
  if (event.action === 'invoice.update_invoice') return { icon: 'edit', kind: 'edit' };
  return { icon: 'document', kind: 'document' };
}
export const historyChanges = (event: HistoryEntry) => event.changes.filter(change =>
  !['items', 'file_blob_sha256', 'xml_blob_sha256'].includes(change.field));

export function historyValue(field: string, value: unknown, event: HistoryEntry, side: 'before' | 'after' = 'after'): string {
  if (value == null || value === '') return '–';
  if (field === 'status') return statusDisplayMap[String(value)] || auditValue(value);
  if (field === 'payment_method') {
    if (value === 'direct_debit') return 'Lastschrift';
    if (value === 'transfer') return 'Überweisung';
  }
  if (['amount', 'payment_amount', 'incoming_delta', 'outgoing_delta'].includes(field) &&
    (typeof value === 'string' || typeof value === 'number')) {
    const currency = event.changes.find(change => change.field === 'currency')?.[side];
    return invoiceMoney(value, typeof currency === 'string' && currency ? currency : event.data.currency || 'EUR');
  }
  if (['invoice_date', 'due_date'].includes(field)) return invoiceDate(String(value));
  if (field === 'budget_id') return '#' + auditValue(value);
  return auditValue(value);
}
export function historyComments(event: HistoryEntry) {
  return [
    { label: 'Versendete Anhänge', text: event.data.sent_attachments?.join(' · ') },
    { label: 'Kommentar', text: event.data.action_comment },
    { label: 'Dublettenprüfung', text: event.data.duplicate_review?.reason },
    { label: 'Begründung', text: event.data.budget_control?.reason },
    { label: 'Begründung der Zuordnung', text: event.data.routing?.reason },
    { label: 'Begründung des Quellenwechsels', text: event.data.document_data?.source_change?.reason },
  ].filter((note): note is { label: string; text: string } => !!note.text?.trim());
}
function instant(value: string): Date | null {
  const date = new Date(/Z$|[+-]\d{2}:?\d{2}$/.test(value) ? value : value + 'Z');
  return Number.isNaN(date.getTime()) ? null : date;
}
export function historyDay(value: string, timeZone?: string) {
  return instant(value)?.toLocaleDateString('de-DE', { day: 'numeric', month: 'long', year: 'numeric', timeZone }) || 'Zeitpunkt nicht hinterlegt';
}
export function historyTime(value: string, timeZone?: string) {
  return instant(value)?.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone }) || '–';
}
export function historyGroups(events: HistoryEntry[], timeZone?: string) {
  const groups: { key: number; label: string; events: HistoryEntry[] }[] = [];
  for (const event of events) {
    const label = historyDay(event.created_at, timeZone), last = groups.at(-1);
    if (last?.label === label) last.events.push(event);
    else groups.push({ key: event.id, label, events: [event] });
  }
  return groups;
}

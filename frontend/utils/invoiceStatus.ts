export const invoiceStatusGroups = {
  draft: { label: 'Entwurf', icon: 'M4 20l4-1L20 7l-3-3L5 16l-1 4ZM14 7l3 3' },
  review: { label: 'In Prüfung', icon: 'M7 3h10M7 21h10M8 3v4l8 10v4M16 3v4L8 17v4' },
  ready: { label: 'Freigegeben', icon: 'M4 12h16m-6-6 6 6-6 6' },
  waiting: { label: 'Zahlung ausstehend', icon: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3 2' },
  paid: { label: 'Bezahlt', icon: 'm5 12 4 4L19 6' },
  attention: { label: 'Mahnung / Klärung', icon: 'M12 5v9m0 4v1' },
  rejected: { label: 'Abgelehnt', icon: 'm6 6 12 12M18 6 6 18' },
  closed: { label: 'Archiv / Abschluss', icon: 'M4 4h16v5H4zM6 9v11h12V9m-9 4h6' },
  unknown: { label: 'Unbekannt', icon: 'M9 8a3 3 0 1 1 5 2c-2 1-2 2-2 4m0 4v1' },
} as const;

export type InvoiceStatusGroup = keyof typeof invoiceStatusGroups;
interface StatusDescription { group: InvoiceStatusGroup; label: string; description: string }
const status = (group: InvoiceStatusGroup, label: string, description: string): StatusDescription => ({ group, label, description });

export const invoiceStatuses: Record<string, StatusDescription> = {
  OUT_DRAFT_CREATED: status('draft', 'Entwurf erstellt', 'Die Rechnung wurde erfasst und ist noch nicht für den Versand freigegeben.'),
  ASSIGNED: status('review', 'Zugewiesen', 'Die Rechnung wurde zur Bearbeitung zugewiesen. Die Prüfung steht noch aus.'),
  pending: status('review', 'Offen', 'Die Rechnung wartet auf Bearbeitung oder Prüfung.'),
  CHECKED: status('review', 'Sachlich geprüft', 'Die sachliche Prüfung ist abgeschlossen. Weitere Freigaben oder die Zahlungsbearbeitung stehen noch aus.'),
  CONFIRMED_BY_BUDGET_OWNER: status('review', 'Vom Budgetverantwortlichen bestätigt', 'Die Budgetverantwortung hat die Rechnung bestätigt. Die weitere Zahlungsfreigabe steht noch aus.'),
  CHECKED_BY_BUDGET_OWNER: status('review', 'Vom Budgetverantwortlichen geprüft', 'Die Budgetprüfung ist abgeschlossen. Die weitere Freigabe steht noch aus.'),
  PENDING_GL_APPROVAL: status('review', 'Wartet auf Leitungsfreigabe', 'Die Rechnung wartet auf die erforderliche Freigabe durch die Leitung.'),
  OUT_AWAITING_APPROVAL: status('review', 'Wartet auf Freigabe', 'Die Ausgangsrechnung wartet auf die erforderliche Freigabe vor dem Versand.'),
  approved: status('ready', 'Freigegeben', 'Die Rechnung wurde freigegeben. Der nächste Bearbeitungsschritt steht noch aus.'),
  APPROVED_BY_GL_INFO_SENT: status('ready', 'Von der Leitung freigegeben', 'Die Leitung hat die Rechnung freigegeben; die Information zur weiteren Bearbeitung wurde versandt.'),
  SEND2PAY: status('ready', 'Zur Zahlung freigegeben', 'Die Rechnung ist zur Zahlung weitergegeben. Die Zahlung wurde noch nicht bestätigt.'),
  INFO_SENT_AND_READY_FOR_PAYMENT: status('ready', 'Zahlungsbereit', 'Die erforderliche Information wurde versandt. Die Rechnung ist bereit zur Zahlung.'),
  SEND2PAY_GL_APPROVED: status('ready', 'Zahlungsbereit nach Leitungsfreigabe', 'Die Leitung hat die Rechnung freigegeben. Die Zahlung wurde noch nicht bestätigt.'),
  OUT_APPROVED_READY_TO_SEND: status('ready', 'Bereit zum Versand', 'Die Ausgangsrechnung ist freigegeben und kann an den Empfänger versandt werden.'),
  OUT_SENT_AWAITING_PAYMENT: status('waiting', 'Versandt · Zahlung ausstehend', 'Die Rechnung wurde an den Empfänger versandt. Der Zahlungseingang wurde noch nicht verbucht.'),
  OUT_PAYMENT_REMINDER_1_SENT: status('attention', 'Erste Zahlungserinnerung versandt', 'Die erste Zahlungserinnerung wurde versandt. Der Zahlungseingang steht noch aus.'),
  OUT_PAYMENT_REMINDER_2_SENT: status('attention', 'Zweite Zahlungserinnerung versandt', 'Die zweite Zahlungserinnerung wurde versandt. Der Zahlungseingang steht noch aus.'),
  OUT_COLLECTION_PROCESS_ACTIVE: status('attention', 'Inkassoverfahren aktiv', 'Für diese offene Rechnung wurde ein Inkassoverfahren eingeleitet.'),
  OVERDUE: status('attention', 'Überfällig', 'Das Fälligkeitsdatum ist überschritten. Die Zahlung steht noch aus.'),
  PAID: status('paid', 'Bezahlt', 'Die Zahlung der Rechnung wurde bestätigt.'),
  OUT_PAYMENT_RECEIVED_BOOKED: status('paid', 'Zahlungseingang verbucht', 'Die Zahlung des Empfängers ist eingegangen und wurde verbucht.'),
  OUT_PROCESS_CLOSED: status('paid', 'Bezahlt', 'Der Zahlbetrag dieser Ausgangsrechnung ist vollständig ausgeglichen.'),
  rejected: status('rejected', 'Abgelehnt', 'Die Rechnung wurde abgelehnt. Die Begründung finden Sie in den Rechnungsdetails.'),
  archived: status('closed', 'Archiviert', 'Die Rechnung ist archiviert und kann weiterhin eingesehen werden.'),
};
const aliases: Record<string, string> = { offen: 'pending', OPEN: 'pending', paid: 'PAID', bezahlt: 'PAID', abgelehnt: 'rejected', ARCHIVED: 'archived', archiviert: 'archived' };

export function invoiceStatus(value: string, archived = false): StatusDescription {
  const key = Object.hasOwn(aliases, value) ? aliases[value]! : value;
  const current = Object.hasOwn(invoiceStatuses, key) ? invoiceStatuses[key]! : status('unknown', 'Unbekannter Status', `Für den Status „${value || 'nicht angegeben'}“ liegt noch keine Beschreibung vor.`);
  if (!archived || current.group === 'closed') return current;
  if (current.group === 'paid' || current.group === 'rejected')
    return { ...current, label: `${current.label} · archiviert`, description: `${current.description} Die Rechnung ist archiviert.` };
  return { ...invoiceStatuses.archived!, description: `Die Rechnung ist archiviert. Letzter Bearbeitungsstand: ${current.label}.` };
}

export function invoiceStatusLegend(direction: 'incoming' | 'outgoing'): InvoiceStatusGroup[] {
  return direction === 'outgoing'
    ? ['draft', 'review', 'ready', 'waiting', 'paid', 'attention', 'rejected', 'closed']
    : ['review', 'ready', 'paid', 'attention', 'rejected', 'closed'];
}

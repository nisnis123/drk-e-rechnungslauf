import type { DisplayWorkflowStep } from './budgetWorkflow';
import type { InvoiceBudgetControl } from '../types/budgetMonitoring';
import type { CorrectionEvent, InvoiceCorrections, WaiverDecision } from '../types/invoiceCorrection';

export interface WorkflowEvidence {
  key: string; actor: string; at: string; label: string;
  text?: string; textLabel?: string; context?: string;
}
export function remainderActionLabel(entry?: InvoiceCorrections) {
  if (!entry?.can_record_payment || !entry.remainder_action || entry.waiver_request?.state === 'pending'
      || !(Number(entry.balance.paid) > 0 && Number(entry.balance.outstanding) > 0)) return '';
  return { discount: 'Skonto gewähren', goodwill: 'Restbetrag erlassen', request_waiver: 'Verzicht beantragen' }[entry.remainder_action];
}

export function waiverEvidence(decisions: WaiverDecision[] = [], reason?: string): WorkflowEvidence[] {
  const labels = { requested: 'Verzicht beantragt', partially_approved: 'Teilfreigabe erteilt',
    approved: 'Verzicht freigegeben', rejected: 'Verzicht abgelehnt', withdrawn: 'Antrag zurückgezogen' };
  return decisions.map((decision, index) => ({
    key: decision.action + index, label: labels[decision.action], actor: decision.actor_name, at: decision.recorded_at,
    ...(decision.action === 'requested' && reason ? { text: reason, textLabel: 'Begründung' } : {}),
    ...(decision.action === 'rejected' && decision.rejection_reason
      ? { text: decision.rejection_reason, textLabel: 'Begründung der Ablehnung' } : {}),
  }));
}

export function correctionEvidence(event: CorrectionEvent): WorkflowEvidence[] {
  const reason = event.kind === 'goodwill' || event.kind === 'waiver_rejected' ? event.waiver_reason : undefined;
  if (event.decisions?.length) return waiverEvidence(event.decisions, reason);
  if (!event.actor_name || !event.recorded_at) return [];
  const labels = { payment: 'Zahlung erfasst', discount: 'Skonto bestätigt', goodwill: 'Verzicht bestätigt', waiver_rejected: 'Verzicht abgelehnt',
    credit: 'Beleg erstellt', refund: 'Rückzahlung erfasst', offset: 'Verrechnung erfasst',
    return: 'Zahlungsrückgabe erfasst', undo_skonto: 'Skonto zurückgenommen' };
  return [{ key: event.id, actor: event.actor_name, at: event.recorded_at, label: event.early_bank_method ? 'Kontoauszug erfasst' : labels[event.kind],
    ...(reason ? { text: reason, textLabel: 'Begründung' } : {}) }];
}

const titles: Record<string,string> = {
  BUDGET_APPROVAL:'Rechnung freigeben', LEAD_APPROVAL:'Leitungsfreigabe erteilen',
  SENT2CUSTOMER:'Rechnung versenden', REMINDER_1_SENT:'Erste Erinnerung versenden',
  REMINDER_2_SENT:'Zweite Zahlungserinnerung versenden', DUNNING:'Mahnverfahren dokumentieren',
  DECLINED:'Rechnung abgelehnt', CANCELLED:'Workflow abgebrochen', PROCESS_CLOSED:'Zahlungseingang bestätigen',
};
const defaultDescriptions: Record<string,string[]> = {
  BUDGET_APPROVAL:['Budgetverantwortung prüft und gibt die Rechnung frei'],
  LEAD_APPROVAL:['Übergeordnete Leitung prüft und genehmigt die Rechnung'],
  MARK_AS_PAID:['Kasse prüft und bestätigt die Zahlung oder lehnt sie ab','Kassier hat die Rechnung geprüft und bezahlt'],
  PAID:['Rechnung wurde bezahlt'], SENT2CUSTOMER:['Rechnung prüfen und an den Empfänger versenden','Rechnung an Kunde versendet, wartet auf Zahlung'],
  REMINDER_1_SENT:['Rechnung versandt; Zahlung noch offen','1. Zahlungserinnerung versendet'],
  REMINDER_2_SENT:['Erste Zahlungserinnerung versandt','2. Zahlungserinnerung versendet'],
  DUNNING:['Zweite Zahlungserinnerung versandt'], PROCESS_CLOSED:['Zahlungseingang bestätigen und Vorgang abschließen','Rechnungsausgangsprozess abgeschlossen'],
  DECLINED:['Rechnung wurde abgelehnt','Ausgabe durch den Vorstand abgelehnt'],
  CANCELLED:['Workflow intern abgebrochen','Workflow abgebrochen; Stornorechnung zum Versand vorgemerkt'],
};
export function workflowDetail(step:DisplayWorkflowStep) {
  return !step.budget_control && defaultDescriptions[step.step_id] && !defaultDescriptions[step.step_id]!.includes(step.description) ? step.description : '';
}
export function workflowRole(step:DisplayWorkflowStep) {
  if (step.statement_closure) return 'System';
  return step.step_id === 'PAID' && step.responsible === 'SYSTEM' ? 'Kasse' : step.responsible;
}
export function workflowTitle(step: DisplayWorkflowStep, outgoing = false, directDebit = false) {
  if (step.statement_closure) return 'Vorgang automatisch abgeschlossen';
  if (step.budget_control) return step.rejected ? 'Sonderfreigabe abgelehnt' : 'Sonderfreigabe erteilen';
  if (['MARK_AS_PAID','PAID','PROCESS_CLOSED'].includes(step.step_id)) return directDebit ? 'Lastschrifteinzug bestätigen' : outgoing ? 'Zahlungseingang bestätigen' : 'Zahlung bestätigen';
  return titles[step.step_id] || step.description;
}
export function workflowStepState(step: DisplayWorkflowStep, current: boolean) {
  if (step.rejected || step.step_id === 'DECLINED') return 'rejected';
  if (step.step_id === 'CANCELLED') return 'cancelled';
  return step.completed ? 'done' : current ? 'current' : 'pending';
}
export function workflowStateLabel(step: DisplayWorkflowStep, current: boolean) {
  const state = workflowStepState(step,current);
  if (state === 'pending' && ['REMINDER_1_SENT','REMINDER_2_SENT','DUNNING'].includes(step.step_id)) return 'Optional';
  return {done:'Erledigt',current:'Aktuell',pending:'Ausstehend',rejected:'Abgelehnt',cancelled:'Abgebrochen'}[state];
}
export function workflowActionCopy(step: DisplayWorkflowStep, outgoing = false, directDebit = false) {
  if (step.budget_control) return '';
  if (['MARK_AS_PAID','PAID','PROCESS_CLOSED'].includes(step.step_id)) return directDebit
    ? 'Den tatsächlichen Einzug im Konto prüfen und bestätigen. Keine Überweisung tätigen.'
    : outgoing ? 'Zahlungseingang im Konto prüfen und bestätigen.' : 'Zahlung im Konto prüfen und anschließend bestätigen.';
  return ({BUDGET_APPROVAL:'Beleg und Budgetzuordnung prüfen.', LEAD_APPROVAL:'Zusätzliche Freigabe für diese Rechnung.',
    SENT2CUSTOMER:'Rechnungsunterlagen vor dem Versand prüfen.',REMINDER_1_SENT:'Zahlungseingang prüfen oder bei Bedarf die erste Erinnerung versenden.',
    REMINDER_2_SENT:'Zahlungseingang prüfen oder bei Bedarf eine weitere Erinnerung versenden.'} as Record<string,string>)[step.step_id] || step.action;
}
function decisionLabel(step: DisplayWorkflowStep) {
  if (step.statement_closure) return 'Abgeschlossen';
  if (step.rejected || step.step_id === 'DECLINED') return 'Abgelehnt';
  return ({CANCELLED:'Abgebrochen',BUDGET_APPROVAL:'Freigegeben',LEAD_APPROVAL:'Freigegeben',MARK_AS_PAID:'Zahlung bestätigt',PAID:'Zahlung bestätigt',SENT2CUSTOMER:'Versand bestätigt'} as Record<string,string>)[step.step_id] || 'Bestätigt';
}
export function workflowEvidence(step: DisplayWorkflowStep, control?: InvoiceBudgetControl | null): WorkflowEvidence[] {
  if (step.budget_control) {
    if (!step.completed) return [];
    const decisions = control?.rejection ? [control.rejection] : control?.history || [];
    const result: WorkflowEvidence[] = [];
    for (const decision of decisions) {
      const key = decision.approved_by + ':' + decision.approved_at + ':' + decision.reason;
      const budget = 'budget_id' in decision ? control?.budgets.find(b => b.id === decision.budget_id)?.name : '';
      const existing = result.find(row => row.key === key);
      if (existing) { if (budget) existing.context = [existing.context,budget].filter(Boolean).join(' · ');continue; }
      result.push({key,actor:decision.approved_by_name,at:decision.approved_at,
        label:step.rejected ? 'Ausgabe abgelehnt' : 'Einzelausgabe genehmigt',text:decision.reason,textLabel:'Begründung',
        context:decisions.length > 1 ? budget : undefined});
    }
    return result;
  }
  const comments = step.comments || [];
  const result: WorkflowEvidence[] = comments.map(comment => ({key:String(comment.id),actor:comment.actor_name,
    at:comment.completed_at || comment.created_at,label:decisionLabel(step),text:comment.comment,textLabel:'Kommentar'}));
  if (step.completed && !comments.some(comment => comment.completed_at)) result.push({key:'completion',
    actor:step.completed_by_name || (step.completed_by ? 'Historisches Benutzerkonto #' + step.completed_by : 'System'),
    at:step.completed_at,label:decisionLabel(step)});
  return result;
}
export function workflowHelp(options: {boardName?:string;outgoing:boolean;directDebit:boolean;budgetLock:boolean;legacy:boolean}) {
  let text = options.outgoing
    ? 'Die Rechnung wird zuerst freigegeben und versendet. Nach dem Geldeingang bestätigt die Kasse die Zahlung. Erinnerungen und Mahnverfahren sind optional.'
    : options.directDebit
      ? 'Zuerst wird die Rechnung freigegeben. Danach prüft die Kasse den Lastschrifteinzug im Konto und bestätigt ihn hier. Die App löst keine Überweisung aus. Bei Ablehnung muss die Kasse den Einzug blockieren.'
      : 'Die Budgetverantwortung prüft die Rechnung und gibt sie frei. Nach den erforderlichen Freigaben bestätigt die Kasse die Zahlung anhand des Kontos.';
  if (options.legacy) text = 'Dieser Vorgang wird noch nach dem früheren Ablauf bearbeitet. Die angezeigten Schritte zeigen, wer nacheinander prüft und freigibt. ' +
    (options.directDebit ? 'Die Kasse bestätigt danach den tatsächlichen Lastschrifteinzug im Konto. Bei Ablehnung muss sie den Einzug blockieren.' : options.outgoing ? 'Nach dem Versand bestätigt die Kasse den Zahlungseingang. Erinnerungen sind optional.' : 'Die Kasse bestätigt danach die Zahlung im Konto.');
  if (options.budgetLock) text += ' Wegen der Budgetsperre muss '+(options.boardName || 'das oberste Gremium')+' dieser Ausgabe zusätzlich zustimmen. Die Einzelfreigabe hebt die Sperre nicht auf.';
  else text += ' Weitere Freigaben erscheinen als eigene Schritte, wenn sie für diesen Vorgang nötig sind.';
  text += ' Bei mehreren Budgets müssen alle betroffenen Anteile freigegeben sein.';
  return text;
}

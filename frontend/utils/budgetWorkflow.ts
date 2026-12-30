import type { WorkflowStep } from '../services/workflowService';
import type { Invoice } from '../services/invoiceService';
import type { InvoiceBudgetControl } from '../types/budgetMonitoring';

export interface DisplayWorkflowStep extends WorkflowStep { budget_control?: boolean; rejected?: boolean }

/** Delivery has its own evidence on the refund. Never renumber signed steps. */
export function projectRefundDelivery(steps: DisplayWorkflowStep[], refund: Invoice['refund_reference'], deliveredAt?: string) {
  const index = steps.findIndex(step => step.step_id === 'MARK_AS_PAID');
  if (!refund || index < 0) return steps;
  const payment = steps[index]!;
  const delivery: DisplayWorkflowStep = {
    invoice_id: payment.invoice_id, invoice_version: payment.invoice_version,
    step_id: 'REFUND_DELIVERY', step_position: 0,
    description: refund.kind === 'partial' ? 'Teilgutschrift versenden' : 'Stornorechnung versenden',
    responsible: 'Kasse oder Budgetverantwortung', action: 'Beleg prüfen und versenden',
    completed: !!deliveredAt, completed_at: deliveredAt || '', completed_by: 0,
  };
  return [...steps.slice(0, index), delivery, ...steps.slice(index)];
}

/** Project independent board evidence into the UI without changing signed commands. */
export function projectBudgetWorkflow(steps: WorkflowStep[], control?: InvoiceBudgetControl | null, boardName='Oberstes Gremium'): DisplayWorkflowStep[] {
  const native = [...steps].sort((a, b) => (a.execution_order ?? a.step_position) - (b.execution_order ?? b.step_position));
  if (!control || !native.length || (!control.rows.length && !control.history.length && !control.rejection)) return native;
  const pending = control.rows.some(row => row.required);
  const evidence = control.rejection || control.history[0];
  const completed = !pending && !!evidence;
  const first = native[0]!;
  const virtual: DisplayWorkflowStep = {
    ...first, step_id: 'BUDGET_LIMIT_APPROVAL', step_position: 0,
    review_exchange: [], review_checklist: [], review_comment_required: false,
    description: control.rejection ? boardName+' hat die Ausgabe abgelehnt' : 'Zusätzliche Freigabe durch '+boardName+' wegen Budgetsperre',
    responsible: boardName, action: 'Einzelausgabe genehmigen oder ablehnen', completed,
    completed_by: completed ? evidence!.approved_by : 0,
    completed_by_name: completed ? evidence!.approved_by_name : null,
    completed_at: completed ? evidence!.approved_at : '', comments: [], budget_control: true, rejected: !!control.rejection,
  };
  const visible = control.rejection ? native.filter(step => step.step_id !== 'DECLINED') : native;
  const payment = visible.findIndex(step => ['MARK_AS_PAID', 'PAID'].includes(step.step_id));
  visible.splice(payment < 0 ? visible.length : payment, 0, virtual);
  return visible;
}

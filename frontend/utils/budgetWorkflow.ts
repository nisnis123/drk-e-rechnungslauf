import type { WorkflowStep } from '../services/workflowService';
import type { InvoiceBudgetControl } from '../types/budgetMonitoring';

export interface DisplayWorkflowStep extends WorkflowStep { budget_control?: boolean; rejected?: boolean }

/** Project independent board evidence into the UI without changing signed commands. */
export function projectBudgetWorkflow(steps: WorkflowStep[], control?: InvoiceBudgetControl | null): DisplayWorkflowStep[] {
  const native = [...steps].sort((a, b) => a.step_position - b.step_position);
  if (!control || !native.length || (!control.rows.length && !control.history.length && !control.rejection)) return native;
  const pending = control.rows.some(row => row.required);
  const evidence = control.rejection || control.history[0];
  const completed = !pending && !!evidence;
  const first = native[0]!;
  const virtual: DisplayWorkflowStep = {
    ...first, step_id: 'BUDGET_LIMIT_APPROVAL', step_position: 0,
    description: control.rejection ? 'Vorstand hat die Ausgabe abgelehnt' : 'Zusätzliche Vorstandfreigabe wegen Budgetsperre',
    responsible: 'Vorstand', action: 'Einzelausgabe genehmigen oder ablehnen', completed,
    completed_by: completed ? evidence!.approved_by : 0,
    completed_by_name: completed ? evidence!.approved_by_name : null,
    completed_at: completed ? evidence!.approved_at : '', comments: [], budget_control: true, rejected: !!control.rejection,
  };
  const visible = control.rejection ? native.filter(step => step.step_id !== 'DECLINED') : native;
  const payment = visible.findIndex(step => ['MARK_AS_PAID', 'PAID'].includes(step.step_id));
  visible.splice(payment < 0 ? visible.length : payment, 0, virtual);
  return visible;
}

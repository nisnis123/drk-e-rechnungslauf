import { useNuxtApp } from '#app';
import type { ApiClient } from '~/composables/useApi';

export interface WorkflowComment {
  id: number;
  actor_id: number | null;
  actor_name: string;
  created_at: string;
  completed_at: string | null;
  comment: string;
}

export interface WorkflowStep {
  execution_order?: number;
  temporary_review_access?: boolean;
  review_checklist?: string[];
  review_comment_required?: boolean;
  review_exchange?: { kind: 'ask'|'reply'|'withdraw'; text: string; actor: number; at: string }[];
  statement_closure?: boolean;
  comments?: WorkflowComment[];
  invoice_version: number;
  process_version_number?: number | null;
  invoice_id: string;
  step_id: string;
  step_position: number;
  description: string;
  responsible: string;
  action: string;
  completed: boolean;
  completed_by: number;
  completed_by_name?: string | null;
  completed_at: string;
}

export interface DeliveryFailure {
  message_id: string;
  document_id: string;
  recipient: string;
  reason: string;
  at: string;
  resolution?: 'received' | 'manual' | 'email' | null;
  resolved_at?: string | null;
  comment?: string | null;
  retry_id?: string | null;
  retry_recipient?: string | null;
  manual_note?: string | null;
  actor_name?: string | null;
}

export interface PaymentDiscount {
  index: number;
  percent: string;
  deadline: string;
  amount: string;
  original: string;
  deduction: string;
}

export interface ActionRequiredResponse {
  review_message?: 'ask' | 'reply' | 'withdraw' | null;
  reminder_wait?: 'delivery' | 'outbox' | 'hold' | null;
  reminder_available_from?: string | null;
  payment_method_target?: 'transfer' | 'direct_debit' | null;
  transfer_restored?: boolean;
  discount_options?: PaymentDiscount[];
  delivery_failures?: DeliveryFailure[];
  informational?: boolean;
  current_step_action?: string | null;
  action: boolean;
  decline: boolean;
  paid?: boolean; // Optional field for "paid" permission
  permission_reason?: string;
  invoice_version?: number | null;
  return_to_draft?: boolean;
  cancel?: boolean;
  cancelled?: boolean;
  cancellation_mode?: string | null;
  cancellation_number?: string | null;
  cancellation_delivery_state?: string | null;
  is_outgoing?: boolean;
}

/** Derive labels from the same freshly authorized responses used by the view. */
export function describeNextStep(workflows: WorkflowStep[], actionRequiredResponse: ActionRequiredResponse) {
  // Determine if this is an outgoing invoice based on workflow steps
  const isOutgoing = actionRequiredResponse.is_outgoing || workflows.some(step => step.step_id === 'SENT2CUSTOMER');

  // Find current step
  const currentStep = workflows.find(step => !step.completed);
  const allCompleted = workflows.length > 0 && workflows.every(step => step.completed);

  let nextStepLabel = 'Nächsten Schritt ausführen';
  const canComplete = actionRequiredResponse.paid ?? false;
  const declineLabel = isOutgoing ? 'Workflow abbrechen' : currentStep?.step_id === 'MARK_AS_PAID' ? 'Zahlung ablehnen' : 'Rechnung ablehnen';
  let completeLabel = 'Als abgeschlossen markieren';

  if (currentStep && actionRequiredResponse.action) {
    // Use the exact action from the current step as shown in workflow visualization
    nextStepLabel = actionRequiredResponse.current_step_action || currentStep.action || currentStep.description;

    if (isOutgoing) {
      completeLabel = 'Rechnung als bezahlt markieren';
    } else {
      // For incoming invoices
      completeLabel = 'Rechnung als verarbeitet markieren';
    }
  }

  return {
    reviewMessage: actionRequiredResponse.review_message,
    reminderWait: actionRequiredResponse.reminder_wait ?? null,
    reminderAvailableFrom: actionRequiredResponse.reminder_available_from ?? null,
    canExecute: actionRequiredResponse.action && !allCompleted, // Use API response
    canDecline: isOutgoing ? !!actionRequiredResponse.cancel : actionRequiredResponse.decline && !allCompleted,
    canReturn: !!(isOutgoing && actionRequiredResponse.return_to_draft &&
      !workflows.some(step => step.step_id === 'SENT2CUSTOMER' && step.completed)),
    canCancel: isOutgoing && !!actionRequiredResponse.cancel,
    cancelled: !!actionRequiredResponse.cancelled,
    cancellationMode: actionRequiredResponse.cancellation_mode || '',
    cancellationNumber: actionRequiredResponse.cancellation_number || '',
    cancellationDeliveryState: actionRequiredResponse.cancellation_delivery_state || '',
    canComplete: canComplete && !allCompleted, // Use API response
    nextStepLabel,
    declineLabel,
    completeLabel,
    isOutgoing,
    permissionReason: actionRequiredResponse.permission_reason || ""
  };
}

export const useWorkflowService = () => {
  const nuxtApp = useNuxtApp();
  const api = nuxtApp.$api as ApiClient;

  // Get all workflows
  const getWorkflows = async (): Promise<WorkflowStep[]> => {
    return await api.get<WorkflowStep[]>("/api/v1/workflows/");
  };
  // Check if action is required for an invoice
  const checkActionRequired = async (invoiceId: string): Promise<ActionRequiredResponse> => {
    return await api.get<ActionRequiredResponse>(`/api/v1/workflows/invoice/${invoiceId}/actionrequired/`);
  };

  // Get current action for an invoice
  const getCurrentAction = async (invoiceId: string): Promise<string> => {
    return await api.get<string>(`/api/v1/workflows/invoice/${invoiceId}/current-action`);
  };

  // Get workflows for a specific invoice
  const getWorkflowsForInvoice = async (invoiceId: string): Promise<WorkflowStep[]> => {
    return await api.get<WorkflowStep[]>(`/api/v1/workflows/invoice/${invoiceId}`);
  };

  // Execute next step in workflow
  const executeNextStep = async (invoiceId: string, step: WorkflowStep | undefined, comment = '', paymentDate?: string, discountIndex?: number, reviewItems?: string[]): Promise<WorkflowStep> => {
    if (!step) throw new Error('Bitte die Rechnung neu laden. Es ist kein offener Schritt bekannt.');
    return await api.post<WorkflowStep>(`/api/v1/workflows/invoice/${invoiceId}/execute`, {
      expected_invoice_version: step.invoice_version,
      expected_step_id: step.step_id,
      ...(reviewItems?.length ? { review_items: reviewItems } : {}),
      expected_step_position: step.step_position,
      ...(paymentDate ? { payment_date: paymentDate } : {}),
      ...(discountIndex != null ? { discount_index: discountIndex } : {}),
      ...(comment.trim() ? { comment: comment.trim() } : {}),
    });
  };
  const returnToDraft = (invoiceId: string, version: number) =>
    api.post<{ status: string; version: number }>(`/api/v1/workflows/invoice/${invoiceId}/return-to-draft`, {
      expected_invoice_version: version, confirmed: true,
    });

  // Decline workflow
  const declineWorkflow = async (invoiceId: string, version: number | undefined, comment = ''): Promise<string> => {
    if (!version) throw new Error('Bitte die Rechnung neu laden.');
    return await api.post<string>(`/api/v1/workflows/invoice/${invoiceId}/decline`, comment.trim() ? { comment: comment.trim() } : undefined, { 'If-Match': String(version) });
  };

  // Mark invoice as paid
  const markInvoiceAsPaid = async (invoiceId: string, version: number | undefined, comment = '', paymentDate?: string): Promise<string> => {
    if (!version) throw new Error('Bitte die Rechnung neu laden.');
    return await api.post<string>(`/api/v1/workflows/invoice/${invoiceId}/paid`, paymentDate || comment.trim() ? {
      ...(paymentDate ? { payment_date: paymentDate } : {}),
      ...(comment.trim() ? { comment: comment.trim() } : {}),
    } : undefined, { 'If-Match': String(version) });
  };

  // Complete workflow - mark as finished
  const completeWorkflow = async (invoiceId: string, version: number | undefined, comment = '', paymentDate?: string): Promise<string> => {
    return await markInvoiceAsPaid(invoiceId, version, comment, paymentDate);
  };
  // Get next step information
  const getNextStepInfo = async (invoiceId: string): Promise<{
    canExecute: boolean;
    canDecline: boolean;
    canComplete: boolean;
    canReturn: boolean;
    canCancel: boolean;
    cancelled: boolean;
    cancellationMode: string;
    cancellationNumber: string;
    cancellationDeliveryState: string;
    nextStepLabel: string;
    declineLabel: string;
    completeLabel: string;
    isOutgoing: boolean;
    permissionReason: string;
  }> => {
    try {
      const [workflows, actionRequiredResponse] = await Promise.all([
        getWorkflowsForInvoice(invoiceId),
        checkActionRequired(invoiceId),
      ]);

      return describeNextStep(workflows, actionRequiredResponse);
    } catch {
      return {
        canExecute: false,
        canDecline: false,
        canComplete: false,
        canReturn: false,
        canCancel: false,
        cancelled: false,
        cancellationMode: '',
        cancellationNumber: '',
        cancellationDeliveryState: '',
        nextStepLabel: 'Nächsten Schritt ausführen',
        declineLabel: 'Workflow abbrechen',
        completeLabel: 'Als abgeschlossen markieren',
        isOutgoing: false,
        permissionReason: "Die verfügbaren Aktionen konnten nicht geladen werden."
      };
    }
  };
  return {
    getWorkflows,
    checkActionRequired,
    getCurrentAction,
    getWorkflowsForInvoice,
    executeNextStep,
    returnToDraft,
    declineWorkflow,
    markInvoiceAsPaid,
    completeWorkflow,
    getNextStepInfo,
  };
};

export default useWorkflowService;

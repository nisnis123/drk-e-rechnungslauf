import { intakeLabels, validateIncoming } from '~/utils/incomingValidation';

type Conditions = { payment_method: string; kind: string; fields: string[] };
export function useIncomingRequirements(context?: () => { kind: string; method: string }) {
  const requirements = ref<{ required_fields: string[]; version_number: number; version_id: string; conditional_fields?: Conditions[]; base_fields?: string[] } | null>(null);
  const fieldErrors = ref<Record<string, string>>({});
  function linkPayable(form: { amount: string; payment_amount: string }) {
    const overridden = ref(false);
    function sync() {
      if (overridden.value) return;
      form.payment_amount = form.amount;
      delete fieldErrors.value.payment_amount;
    }
    watch(() => form.amount, sync, { flush: 'sync' });
    function initialize(manual?: boolean) {
      const different = Number(form.payment_amount.replace(',', '.')) !== Number(form.amount.replace(',', '.'));
      overridden.value = !!form.payment_amount && (different || !!manual);
      sync();
    }
    function input(field: string) {
      if (field === 'payment_amount') overridden.value = !!form.payment_amount;
      Reflect.deleteProperty(fieldErrors.value, field);
      delete fieldErrors.value.manual_discount;
    }
    return { overridden, initialize, input, sync };
  }
  async function loadRequirements(invoiceId?: string | null) {
    requirements.value = await $fetch<NonNullable<typeof requirements.value>>('/api/v1/incoming-e-invoices/requirements', { query: invoiceId ? { invoice_id: invoiceId } : {} });
  }
  const effective = computed(() => {
    const policy = requirements.value;
    if (!context || !policy?.conditional_fields) return policy?.required_fields || [];
    const { method, kind } = context();
    const matching = policy.conditional_fields.filter(rule =>
      ['any', method].includes(rule.payment_method) && ['any', kind].includes(rule.kind));
    return [...new Set([...(policy.base_fields || []), ...matching.flatMap(rule => rule.fields)])];
  });
  function required(field: string) { return effective.value.includes(field); }
  function validate(values: Record<string, unknown>, reviewed: boolean, reason: string, structured: boolean) {
    fieldErrors.value = validateIncoming(values, effective.value);
    if (!values.budget_id) fieldErrors.value.budget_id = 'Bitte ein zugängliches Budget auswählen.';
    if (!reviewed) fieldErrors.value.reviewed = 'Bitte die Angaben am Original prüfen und die Prüfung bestätigen.';
    if (!structured && reason.trim().length < 10) fieldErrors.value.review_reason = 'Bitte die manuelle Prüfung mit mindestens 10 Zeichen beschreiben.';
    return requirements.value !== null && !Object.keys(fieldErrors.value).length;
  }
  function apiError(e: unknown) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    if (detail && typeof detail === 'object' && 'field_errors' in detail) {
      fieldErrors.value = (detail as { field_errors: Record<string, string> }).field_errors;
      return 'Bitte die markierten Rechnungsangaben korrigieren.';
    }
    if (Array.isArray(detail)) {
      // The multipart envelope is not a pair of user-editable invoice fields.
      if (detail.some(issue => issue.loc?.[0] === 'body' && issue.loc.length === 2 && ['datei', 'data'].includes(issue.loc[1]))) {
        fieldErrors.value = {};
        return 'Die Datei oder die Erfassungsdaten konnten nicht vollständig übertragen werden. Ihre Eingaben bleiben erhalten. Bitte versuchen Sie es erneut.';
      }
      for (const issue of detail) {
        if (issue.loc?.includes('manual_discount')) {
          fieldErrors.value.manual_discount = 'Bitte Skontosätze und Fristen prüfen.';
          continue;
        }
        const name = String(issue.loc?.at(-1) || 'invoice');
        fieldErrors.value[name] = name === 'iban' ? String(issue.msg).replace(/^Value error, /, '')
          : `${intakeLabels[name] || 'Rechnungsangabe'}: Bitte einen gültigen Wert eingeben.`;
      }
      return 'Bitte die markierten Rechnungsangaben korrigieren.';
    }
    return typeof detail === 'string' ? detail : 'Die Anfrage konnte nicht abgeschlossen werden. Bitte erneut versuchen.';
  }
  return { requirements, fieldErrors, loadRequirements, required, validate, apiError, linkPayable };
}

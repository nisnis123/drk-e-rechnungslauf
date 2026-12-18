import { nextTick, onBeforeUnmount, ref, shallowRef, useId, type Ref } from 'vue';

type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
export interface InvoiceFieldIssue { field?: string; position?: number; message: string }
interface DisplayIssue { id: string; label?: string; message: string; control?: Control }

const documentFields: Record<string, string> = {
  leistung_beginn: 'service_start', leistung_ende: 'service_end', faelligkeitsdatum: 'due_date',
  kundennummer: 'buyer_reference', betreff: 'subject',
};

export function invoiceApiIssues(error: unknown): InvoiceFieldIssue[] {
  const detail = (error as { data?: { detail?: unknown } })?.data?.detail;
  if (!Array.isArray(detail)) {
    if (!detail || typeof detail !== 'object' || !('field_errors' in detail) || !detail.field_errors || typeof detail.field_errors !== 'object') return [];
    return Object.entries(detail.field_errors).map(([field, message]) => ({ field, message: String(message) }));
  }
  return detail.flatMap(issue => {
    if (typeof issue?.msg !== 'string' || !Array.isArray(issue.loc)) return [];
    const index = issue.loc.findIndex((key: unknown) => key === 'posten' || key === 'lines');
    const last = issue.loc.at(-1);
    const field = typeof last === 'string' && !['body', 'document', 'supplier', 'lines', 'posten'].includes(last) ? last : undefined;
    let message = issue.msg.replace(/^Value error, /, '');
    if (issue.type === 'missing' || issue.type === 'string_too_short') message = 'Bitte ausfüllen.';
    if (issue.type === 'string_type') {
      message = field === 'rechnungsnummer'
        ? 'Die Rechnungsnummer fehlt oder ist ungültig. Bitte die Dokumente erneut erzeugen und prüfen.'
        : 'Bitte einen gültigen Text eingeben.';
    }
    return [{ field, position: index >= 0 && typeof issue.loc[index + 1] === 'number' ? issue.loc[index + 1] : undefined, message }];
  });
}

function fieldKey(control: Control) {
  return control.name || control.closest<HTMLElement>('[data-invoice-field]')?.dataset.invoiceField;
}

function fieldLabel(control: Control) {
  const aria = control.getAttribute('aria-label');
  if (aria) return aria;
  const label = control.labels?.[0]?.cloneNode(true) as HTMLElement | undefined;
  label?.querySelectorAll('input,textarea,select,.subtle,.field-error').forEach(element => element.remove());
  return label?.textContent?.trim().replace(/\s*\*$/, '').replace(/\s+/g, ' ') || undefined;
}

function nativeMessage(control: Control) {
  const state = control.validity;
  if (state.customError) return control.validationMessage;
  if (state.valueMissing || (control.required && !(control instanceof HTMLInputElement && /^(checkbox|radio)$/.test(control.type)) && !control.value.trim())) return 'Bitte ausfüllen.';
  if (state.typeMismatch && control instanceof HTMLInputElement && control.type === 'email') return 'Bitte eine gültige E-Mail-Adresse eingeben.';
  if (state.patternMismatch) return 'Bitte das vorgegebene Format einhalten.';
  return state.valid ? '' : control.validationMessage;
}

function reveal(control: Control) {
  for (let parent = control.parentElement; parent; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) parent.open = true;
  }
}

export function useInvoiceFormValidation(form: Ref<HTMLFormElement | null>, rules: () => InvoiceFieldIssue[] = () => []) {
  const uid = useId();
  const issues = shallowRef<DisplayIssue[]>([]);
  const summary = ref<HTMLElement | null>(null);
  const marks = new Map<Control, { invalid: string | null; description: string | null }>();
  let submitted = false;
  let server: InvoiceFieldIssue[] = [];

  function clearMarks() {
    for (const [control, attributes] of marks) {
      control.removeAttribute('data-invoice-invalid');
      if (attributes.invalid === null) control.removeAttribute('aria-invalid');
      else control.setAttribute('aria-invalid', attributes.invalid);
      if (attributes.description === null) control.removeAttribute('aria-describedby');
      else control.setAttribute('aria-describedby', attributes.description);
    }
    marks.clear();
  }

  function collect() {
    clearMarks();
    const controls = Array.from(form.value?.elements || []).filter((control): control is Control =>
      (control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement) && !control.matches(':disabled'));
    const lines = [...form.value?.querySelectorAll('[data-invoice-line]') || []];
    const entries: DisplayIssue[] = [];
    function add(message: string, control?: Control, label?: string) {
      if (!message || entries.some(previous => previous.control === control && previous.message === message)) return;
      const id = `${uid}-error-${entries.length + 1}`;
      entries.push({ id, label: control ? fieldLabel(control) || label : label, message, control });
      if (!control) return;
      if (!marks.has(control)) marks.set(control, { invalid: control.getAttribute('aria-invalid'), description: control.getAttribute('aria-describedby') });
      control.setAttribute('data-invoice-invalid', '');
      control.setAttribute('aria-invalid', 'true');
      control.setAttribute('aria-describedby', [control.getAttribute('aria-describedby'), id].filter(Boolean).join(' '));
      reveal(control);
    }
    const domainIssues = [...rules(), ...server];
    const mapped = new Set<Control>();
    for (const { field, position, message } of domainIssues) {
      const row = position === undefined ? undefined : lines[position];
      const candidates = position === undefined ? controls : controls.filter(control => row?.contains(control));
      const keys = [field, field && documentFields[field]].filter(Boolean);
      const control = field ? candidates.find(item => keys.includes(fieldKey(item)) && item.willValidate) : undefined;
      if (control) mapped.add(control);
      add(message, control, position === undefined ? undefined : `Position ${position + 1}`);
    }
    for (const control of controls) {
      if (control.willValidate && !mapped.has(control)) add(nativeMessage(control), control);
    }
    issues.value = entries;
    return entries.length === 0;
  }

  function validate(errors: InvoiceFieldIssue[] = []) {
    submitted = true;
    server = errors;
    if (collect()) return true;
    void nextTick(() => summary.value?.focus());
    return false;
  }

  async function refresh(event?: Event) {
    if (!submitted) return;
    if (event) {
      const control = event.target as Control;
      const field = fieldKey(control);
      const lines = [...form.value?.querySelectorAll('[data-invoice-line]') || []];
      const position = lines.indexOf(control.closest('[data-invoice-line]')!);
      server = server.filter(issue => {
        if (issue.position !== undefined && position !== issue.position) return true;
        return Boolean(issue.field && issue.field !== field && documentFields[issue.field] !== field);
      });
    }
    await nextTick();
    collect();
  }

  function focus(issue: DisplayIssue) {
    if (!issue.control?.isConnected) return;
    reveal(issue.control);
    issue.control.focus();
  }

  onBeforeUnmount(clearMarks);
  function setSummary(element: unknown) {
    summary.value = element instanceof HTMLElement ? element : null;
  }
  return { issues, setSummary, validate, refresh, focus };
}

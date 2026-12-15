export interface AttachmentOptions {
  primary: string[];
  additional: string[];
  include_additional_file: boolean;
}

export interface DeliveryPreference {
  format: 'zugferd' | 'xrechnung' | null;
  include_additional_file: boolean;
}

export interface DeliveryDraft {
  file_name: string;
  xml_name: string;
  attachment_options: AttachmentOptions;
  recipient: string | null;
  failure_id?: string | null;
  subject: string;
  body: string;
  attachments: string[];
  expected_invoice_version: number;
  expected_step_id: string;
  expected_step_position: number;
  email_available: boolean;
  email_transport_available: boolean;
  local_mailpit?: boolean;
  email_unavailable_reason: string | null;
  document_format: string;
  dispatch_data?: { date_mode: string };
  invoice_date: string | null;
  due_date: string | null;
}

export function deliveryCommand(draft: DeliveryDraft) {
  const { expected_invoice_version, expected_step_id, expected_step_position } = draft;
  return { expected_invoice_version, expected_step_id, expected_step_position };
}

export function canEmail(draft: DeliveryDraft) {
  return draft.email_transport_available === true &&
    (draft.expected_step_id === 'SENT2CUSTOMER' || draft.email_available);
}

// Allow international domain names. The server validates and normalizes the envelope.
export function validRecipient(value: string) {
  const [local, domain, extra] = value.trim().split('@');
  return !!local && !!domain && extra === undefined && local.length <= 64 && value.trim().length <= 254 &&
    /^[a-z0-9!#$%&'*+/=?^_`{|}~.-]+$/i.test(local) && !/(^\.|\.$|\.\.)/.test(local) &&
    domain.includes('.') && domain.split('.').every(label =>
      /^[\p{L}\p{N}][\p{L}\p{N}\p{M}-]{0,62}$/u.test(label) && !label.endsWith('-'));
}

export function emailDelivery(draft: DeliveryDraft, recipient: string) {
  const address = recipient.trim();
  const changed = draft.expected_step_id === 'SENT2CUSTOMER' && address !== draft.recipient;
  return {
    mail: { subject: draft.subject, body: draft.body,
      ...(draft.attachment_options && { include_additional_file: draft.attachment_options.include_additional_file }) },
    ...(changed ? { recipient_email: address, expected_recipient_email: draft.recipient } : {}),
  };
}

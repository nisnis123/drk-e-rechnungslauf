import type { BundleOriginal } from '../types/inboxBundle';
import type { AttachmentFiles } from '../utils/inboxFolders';

export const examples = [
  'Zahlungserinnerung und PDF/A-Hinweis',
  'Zwei E-Rechnungen und ein Lieferschein',
  'Zwei einfache PDFs',
  'ZUGFeRD und identische XML',
  'ZUGFeRD und Lieferschein',
  'Technische Prüfung wiederholen',
  'Eine Rechnung mit drei Anlagen',
  'Drei ZUGFeRD-Rechnungen und vier PDFs',
];

export function attachmentCase(index: number, retried = false): AttachmentFiles {
  const files: AttachmentFiles = { pending: [], targets: [], companions: [] };
  const ref = 'MAPPE-' + String(index + 1).padStart(2, '0');
  const number = index === 7 ? ref + '-A' : ref;
  function file(name: string, kind: string): BundleOriginal {
    const xml = kind === 'xml';
    const filename = name + (xml ? '.xml' : '.pdf');
    return { id: filename, version: 1, filename, media_type: xml ? 'application/xml' : 'application/pdf',
      kind, related_to: null, invoice_id: null, role: 'primary', evidence: [],
      metadata: kind === 'pdf' ? {} : { rechnungsnummer: name, gesamtbetrag_brutto: '119.00' } };
  }
  const invoice = file(number, [1, 5, 6].includes(index) ? 'xml' : 'zugferd');
  if (index !== 2) files.targets.push(invoice);
  if (index === 0) {
    invoice.kind = 'uncertain';
    invoice.validation_report = { status: 'ungueltig', scope: 'hybrid_pdf', xml_valid: true, pdfa_valid: false, issues: [
      { severity: 'error', code: 'PDF_A_FONT_NOT_EMBEDDED', message: 'Schrift nicht eingebettet.' },
    ] };
    files.pending.push(invoice);
  }
  if (index === 1) files.targets.push(file(ref + '-B', 'xml'));
  if (index === 3) files.companions.push({ ...file(number, 'xml'), related_to: invoice.id, role: 'alternative' });
  if (index === 7) files.targets.push(file(ref + '-B', 'zugferd'), file(ref + '-C', 'zugferd'));
  const extras = [
    ['Zahlungserinnerung'], ['Lieferschein'], ['Rechnung', 'Arbeitsbericht'], ['Lieferschein'],
    ['Lieferschein'], ['Leistungsnachweis'], ['Lieferschein', 'Auftrag', 'Leistungsnachweis'],
    ['Lieferschein', 'Stundenzettel', 'Auftrag', 'Leistungsnachweis'],
  ][index]!;
  extras.forEach((name, i) => {
    const suffix = index === 7 ? '-' + 'ABAC'[i] : '';
    const extra = file(name + '-' + ref + suffix, 'pdf');
    if (index === 5 && !retried) {
      extra.can_retry = true;
      extra.kind = 'uncertain';
    } else {
      if (![1, 2, 7].includes(index)) extra.suggested_target_id = invoice.id;
      files.targets.push(extra);
    }
    files.pending.push(extra);
  });
  return files;
}

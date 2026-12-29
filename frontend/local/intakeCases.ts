import type { IntakeStatus } from '../utils/intakeMessages';
import type { DuplicateReport } from '../utils/invoiceDuplicates';

export const cases = {
  alle: 'Alle acht Meldungen',
  pdf: 'PDF ohne Rechnungs-XML',
  xml: 'Gültige E-Rechnung',
  fehler: 'XML mit fehlerhafter Steuersumme',
  teilprofil: 'E-Rechnung mit Teilprofil',
  pdfa: 'XML gültig, PDF/A fehlerhaft',
  bezahlt: 'Dublette · bereits bezahlt',
  offen: 'Dublette · in Bearbeitung',
  abgelehnt: 'Dublette · abgelehnt',
  geschuetzt: 'Treffer außerhalb des Zugriffsbereichs',
  ausfall: 'Dublettenprüfung nicht erreichbar',
  sitzung: 'Sitzung abgelaufen',
  felder: 'Pflichtfelder fehlen',
  regeln: 'Erfassungsregeln nicht verfügbar',
  speicher: 'Browserspeicher nicht verfügbar',
  entwurf: 'Entwurf wiederhergestellt',
  original: 'Lokales Original fehlt',
  iban: 'Ungültige IBAN aus der Texterkennung',
  budget: 'Mehrere Budgetregeln passen',
  upload: 'Ungültiger Dateityp',
};
export type CaseKey = keyof typeof cases;

function duplicate(status: 'paid' | 'open' | 'rejected', restricted = false): NonNullable<IntakeStatus['duplicate']> {
  const current = { supplier_name: 'Nordlicht GmbH', invoice_number: 'RE-2026-184', amount: '129.00', currency: 'EUR', invoice_date: '2026-12-14' };
  const hard = status === 'paid' && !restricted;
  const report: DuplicateReport = {
    current, restricted, hard, blocked: true, fingerprint: 'local-example',
    choices: restricted || hard ? [] : status === 'rejected' ? ['correction'] : ['independent'],
    matches: restricted ? [] : [{
      ...current, id: '', status, evidence: hard ? 'file' : 'supplier', created_at: '2026-12-15T10:00:00Z',
      paid_amount: hard ? current.amount : undefined, payment_date: hard ? '2026-12-16' : undefined,
      reason: status === 'rejected' ? 'Leistungszeitraum fehlte im Original.' : undefined,
    }],
  };
  return { report, documents: [], pending: false, failed: false, blocked: true };
}

// Fresh objects per scenario. No local storage, invoice API or live record identifiers.
type LocalIntake = IntakeStatus & { draft: NonNullable<IntakeStatus['draft']> };
export function intakeCase(key: CaseKey): LocalIntake {
  const state: LocalIntake = {
    draft: { dirty: true, restored: false, savingFile: false, error: '' }, version: 1, fields: {},
    validation: { status: 'nicht_unterstuetzt', issues: [{ code: 'PDF_WITHOUT_INVOICE_XML', severity: 'information', message: 'Keine eingebettete Rechnungs-XML.' }] },
  };
  const all = key === 'alle';
  if (key === 'xml' || key === 'teilprofil') state.validation = { status: 'gueltig', scope: 'xml', partial_profile: key === 'teilprofil', issues: [] };
  if (key === 'pdfa') state.validation = { status: 'ungueltig', scope: 'hybrid_pdf', pdfa_valid: false, xml_valid: true, issues: [
    { severity: 'error', code: 'PDF_A_NONCOMPLIANT', message: 'PDF/A-3 konnte nicht bestätigt werden.' },
  ] };
  if (all || key === 'fehler') state.validation = { status: 'ungueltig', scope: 'hybrid_pdf', xml_valid: false, issues: [
    { severity: 'error', code: 'BR-CO-14', message: 'Die Steuersumme weicht von der Summe der Steuerbeträge ab.' },
  ] };
  if (all || key === 'bezahlt') state.duplicate = duplicate('paid');
  if (key === 'offen' || key === 'geschuetzt') state.duplicate = duplicate('open', key === 'geschuetzt');
  if (key === 'abgelehnt') state.duplicate = duplicate('rejected');
  if (key === 'ausfall') state.duplicate = { pending: false, failed: true, blocked: true, documents: [], report: null };
  if (all || key === 'sitzung') state.sessionExpired = true;
  if (all || key === 'felder') state.fields = { due_date: 'Bitte das Fälligkeitsdatum ergänzen.', description: 'Bitte eine Beschreibung angeben.' };
  if (all || key === 'regeln') { state.missingRules = true; state.version = undefined; }
  if (all || key === 'speicher') state.draft.error = 'Browserspeicher nicht verfügbar. Diesen Tab geöffnet lassen.';
  if (key === 'entwurf' || key === 'original') state.draft.restored = true;
  if (key === 'original') state.missingFile = true;
  if (all || key === 'iban') state.bankWarning = 'Prüfsumme ungültig. Mit den Lieferantendaten abgleichen.';
  if (all || key === 'budget') state.budgetConflict = true;
  if (key === 'upload') { state.validation = undefined; state.error = 'Bitte eine PDF- oder XML-Datei zwischen 1 Byte und 10 MiB auswählen.'; }
  return state;
}

import type { DocumentValidationReport } from '../types/documentValidation';

type ValidationIssue = DocumentValidationReport['issues'][number];
export type InvoiceContext = 'incoming' | 'outgoing';
export type IssueLevel = 'error' | 'warning' | 'information';
export interface IssueGuidance { level: IssueLevel; title: string; explanation: string; action: string }

export function issueLevel(severity: string): IssueLevel {
  if (severity === 'warning') return 'warning';
  if (['information', 'info', 'notice'].includes(severity)) return 'information';
  // An unknown severity must never turn a possible failure into an optional hint.
  return 'error';
}

const pdfaCodes = new Set(['PDF_A_NONCOMPLIANT', 'PDF_A_FONT_NOT_EMBEDDED', 'PDF_A_LINK_FLAGS_MISSING']);

function checkedXml(report: DocumentValidationReport) {
  return report.status === 'ungueltig' && report.scope === 'hybrid_pdf' && report.xml_valid === true && report.pdfa_valid === false;
}

export function pdfaOnly(report?: DocumentValidationReport) {
  if (!report || !checkedXml(report) || report.partial_profile || report.issues_truncated) return false;
  const issues = (report.issues || []).filter(issue => issueLevel(issue.severity) !== 'information');
  return issues.length > 0 && issues.every(issue => issue.severity === 'error' && pdfaCodes.has(issue.code));
}

function displayLevel(issue: ValidationIssue, report: DocumentValidationReport, context: InvoiceContext): IssueLevel {
  if (context === 'incoming' && checkedXml(report)) {
    if (pdfaCodes.has(issue.code) && pdfaOnly(report)) return 'information';
    if (issue.code.startsWith('PDF_A_') || issue.code === 'PDF_XML_EMBEDDING_INVALID') return 'warning';
  }
  return issueLevel(issue.severity);
}

export function explainInvoiceIssue(issue: ValidationIssue, report: DocumentValidationReport, context: InvoiceContext = 'incoming'): IssueGuidance {
  const outgoing = context === 'outgoing';
  const level = displayLevel(issue, report, context);
  const en16931 = report.profile === 'urn:cen.eu:en16931:2017';
  const retry = outgoing
    ? 'Nach der Korrektur „Dokumente erzeugen und prüfen“ erneut ausführen.'
    : 'Bitten Sie den Rechnungssteller um eine korrigierte Datei und laden Sie diese erneut hoch. Änderungen in der Erfassungsmaske ändern die Originaldatei nicht.';
  const guidance = (title: string, explanation: string, action: string): IssueGuidance => ({ level, title, explanation, action });

  if (issue.code === 'PEPPOL-EN16931-R008') {
    // Match this exact empty container, not children or unrelated empty fields.
    // CII requires the container even when no delivery address/date was supplied.
    const emptyDelivery = /\/(?:[\w.*-]+:)?ApplicableHeaderTradeDelivery(?:\[[^\]]*\])*$/.test(issue.location || '');
    if (level === 'warning' && en16931 && emptyDelivery) return guidance(
      'Keine gesonderten Lieferangaben',
      'Der technische Abschnitt für Lieferangaben ist leer. ZUGFeRD verlangt diesen Abschnitt auch dann, wenn kein Lieferdatum und keine abweichende Lieferanschrift angegeben sind. Das Prüfprogramm meldet dies als Warnung.',
      outgoing
        ? 'Prüfen Sie, ob Leistungszeitraum oder Lieferdatum zutreffen und erfasst sind. Ein vorhandenes Lieferdatum können Sie unter „Lieferdatum und abweichende Lieferanschrift“ ergänzen. Ein zusätzliches Datum nur zum Entfernen dieser Warnung ist nicht erforderlich.'
        : 'Prüfen Sie am Original, ob die Leistung und ihr Zeitpunkt nachvollziehbar sind. Dieser technische Hinweis allein erfordert keine neue Rechnung.',
    );
    return guidance(
      'Leeres Datenfeld in der Rechnungsdatei',
      'Die XML-Datei enthält ein Feld ohne Inhalt. Das betrifft die technische Datei; gemeint ist nicht automatisch ein leeres Eingabefeld in dieser Maske.',
      outgoing
        ? 'Prüfen Sie die optionalen Angaben und erzeugen Sie die Dokumente erneut. Bleibt der Hinweis bestehen, geben Sie die technischen Details an Ihren Administrator weiter.'
        : 'Lassen Sie den Rechnungssteller das leere Feld in seiner Rechnungssoftware ergänzen oder entfernen. Die technischen Details nennen die betroffene Stelle.',
    );
  }
  if (issue.code === 'BR-DE-21') {
    // This rule is optional for EN16931, but an error for XRechnung must remain actionable.
    if (level === 'information' && en16931 && (report.status === 'gueltig' || pdfaOnly(report)) && !report.partial_profile) return guidance(
      'Zusätzlicher Hinweis zum Format XRechnung',
      'Die Datei verwendet das geprüfte ZUGFeRD-/EN16931-Profil. Das Prüfprogramm vergleicht zusätzlich mit XRechnung, das eine andere Formatkennung verwendet.',
      'Für diese ZUGFeRD-Rechnung ist keine Änderung nötig. Nur wenn der Empfänger ausdrücklich XRechnung verlangt, muss eine Rechnung in diesem Format erstellt werden.',
    );
    return guidance(
      'Formatkennung der Rechnung prüfen',
      'Die technische Kennung der Datei passt nicht zur geprüften XRechnung-Regel.',
      outgoing ? `Wählen Sie das vom Empfänger benötigte Rechnungsformat. ${retry}` : retry,
    );
  }
  if (issue.code === 'BR-DE-15') return guidance(
    'Käuferreferenz oder Leitweg-ID nicht angegeben',
    level === 'information' && en16931 && (report.status === 'gueltig' || pdfaOnly(report)) && !report.partial_profile
      ? 'Die zusätzliche XRechnung-Prüfung erwartet eine Käuferreferenz. Für dieses geprüfte ZUGFeRD-Profil ist sie technisch nicht verpflichtend.'
      : 'Das angegebene XRechnung-Profil verlangt eine Käuferreferenz (BT-10). Bei öffentlichen Auftraggebern ist das häufig die Leitweg-ID; außerhalb dieses Bereichs kann eine vereinbarte interne Referenz verwendet werden.',
    outgoing
      ? 'Falls der Empfänger eine Referenz vorgibt, übernehmen Sie diese unter „Zusätzliche Empfängerangaben“ in „Käuferreferenz / Leitweg-ID“. Für XRechnung ist das Feld erforderlich. Erfragen Sie die richtige Kennung beim Empfänger.'
      : level === 'information'
        ? 'Prüfen Sie, ob Ihre Organisation eine Käuferreferenz vereinbart hat, und gleichen Sie diese bei Bedarf ab.'
        : 'Teilen Sie dem Rechnungssteller die zutreffende Käuferreferenz mit und bitten Sie um eine korrigierte XRechnung. Eine Leitweg-ID ist außerhalb öffentlicher Aufträge nicht automatisch erforderlich.',
  );
  if (issue.code === 'XML_VALIDATED_SEPARATELY') return guidance(
    'Eingebettete XML separat geprüft',
    report.xml_valid
      ? 'Die XML wurde aus dem unveränderten PDF ausgelesen und hat ihre eigene technische Prüfung bestanden. Das PDF bleibt wegen seiner Formatmängel ohne vollständige technische Freigabe.'
      : 'Die XML wurde aus dem unveränderten PDF ausgelesen und separat geprüft. Ihre technische Gültigkeit ist nicht bestätigt; beachten Sie auch die XML-Prüfmeldungen.',
    report.status === 'fehler' ? 'Wiederholen Sie die technische Prüfung. Erst eine abgeschlossene Prüfung erlaubt die Erfassung.'
      : outgoing ? 'Korrigieren Sie das PDF und prüfen Sie die vollständigen Versanddokumente erneut.'
      : 'Gleichen Sie die übernommenen Daten mit dem sichtbaren PDF ab und dokumentieren Sie die Grundlage der manuellen Prüfung.',
  );
  if (issue.code.startsWith('PDF_A_') || issue.code === 'PDF_XML_EMBEDDING_INVALID') {
    const correction = level === 'information' && !outgoing
      ? 'Der Hinweis betrifft die Darstellung und Archivierung der PDF-Datei. Die eingebetteten Rechnungsdaten haben die technische Prüfung bestanden.'
      : report.status === 'fehler'
      ? 'Wiederholen Sie die technische Prüfung. Solange sie nicht abgeschlossen ist, bleibt die Erfassung gesperrt.'
      : outgoing
      ? 'Erzeugen Sie das PDF erneut. Bleibt der Fehler bestehen, geben Sie die technischen Details an Ihren Administrator weiter.'
      : 'Prüfen Sie die Rechnungsangaben am sichtbaren PDF und dokumentieren Sie die Grundlage der manuellen Prüfung. So kann die Rechnung erfasst werden. Bitten Sie den Rechnungssteller um ein PDF/A-3-konformes Original.';
    if (issue.code === 'PDF_A_XMP_MISSING') return guidance(
      'Erforderliche PDF-Metadaten fehlen',
      'Im PDF fehlen die für die hybride E-Rechnung erforderlichen XMP-Metadaten. Die eingebettete XML wird deshalb unabhängig davon geprüft.', correction);
    if (issue.code === 'PDF_XML_EMBEDDING_INVALID') return guidance(
      'XML ist im PDF nicht korrekt gekennzeichnet',
      'Das PDF ist nicht vollständig als hybride E-Rechnung gekennzeichnet. Die enthaltene XML konnte über einen getrennten Einleseweg ausgelesen und separat geprüft werden.', correction);
    if (issue.code === 'PDF_A_FONT_NOT_EMBEDDED') return guidance(
      'Schriften fehlen im PDF',
      'Mindestens eine Schrift ist nicht eingebettet. Deshalb kann das PDF auf anderen Geräten anders aussehen und besteht die PDF/A-Prüfung nicht.', correction);
    if (issue.code === 'PDF_A_LINK_FLAGS_MISSING') return guidance(
      'Link-Eigenschaften im PDF fehlen',
      'Einem Link fehlen vorgeschriebene Angaben zur Darstellung und zum Drucken. Das ist ein Fehler des PDF-Formats, kein nachgewiesener Fehler der Rechnungsbeträge.', correction);
    return guidance(
      issue.code === 'PDF_A_NOT_CONFIRMED' ? 'PDF/A-Nachweis fehlt' : 'PDF/A-Anforderungen nicht erfüllt',
      report.xml_valid
        ? 'Die eingebettete Rechnungs-XML hat ihre technische Prüfung bestanden. Der PDF-Teil ist jedoch nicht als PDF/A-3 bestätigt; die Gesamtdatei ist deshalb nicht technisch freigegeben.'
        : 'Für eine hybride E-Rechnung müssen sowohl die XML als auch der PDF/A-3-Teil die technische Prüfung bestehen. Für den PDF-Teil fehlt dieser Nachweis.', correction);
  }
  if (issue.code === 'BR-DE-TMP-32') return guidance(
    'Lieferdatum oder Leistungszeitraum fehlt',
    'Die strukturierten Rechnungsdaten geben nicht an, wann geliefert oder die Leistung erbracht wurde.',
    outgoing
      ? 'Tragen Sie den tatsächlichen Leistungszeitraum oder das tatsächliche Lieferdatum ein. Erzeugen und prüfen Sie die Dokumente anschließend erneut.'
      : 'Prüfen Sie den Leistungszeitpunkt im Original. Falls er fehlt, klären Sie ihn mit dem Rechnungssteller und bitten Sie um eine Ergänzung.',
  );
  if (issue.code === 'PDF_WITHOUT_INVOICE_XML') return guidance(
    'Rechnungsdaten aus dem PDF erfassen',
    'Dieses PDF enthält keine eingebetteten strukturierten Rechnungsdaten.',
    'Übernehmen und kontrollieren Sie die Angaben anhand des sichtbaren Dokuments.',
  );
  if (issue.code === 'VALIDATOR_UNAVAILABLE') return guidance(
    'Prüfdienst derzeit nicht verfügbar',
    'Die technische Prüfung konnte nicht beendet werden. Daraus lässt sich noch kein Fehler in Ihren Rechnungsangaben ableiten.',
    'Versuchen Sie die Prüfung erneut. Bleibt der Dienst nicht erreichbar, wenden Sie sich mit den technischen Details an Ihren Administrator.',
  );
  if (['PROFILE_UNSUPPORTED', 'FORMAT_UNSUPPORTED'].includes(issue.code)) return guidance(
    'Rechnungsformat wird noch nicht unterstützt',
    'Für das erkannte Format oder Profil ist keine passende technische Prüfung verfügbar.',
    outgoing
      ? 'Wählen Sie ZUGFeRD oder XRechnung und erzeugen Sie die Dokumente erneut. Bleibt die Meldung bestehen, wenden Sie sich an Ihren Administrator.'
      : 'Bitten Sie den Rechnungssteller um eine Datei im unterstützten Format ZUGFeRD/EN16931 oder XRechnung.',
  );
  return guidance(
    level === 'error' ? 'Rechnungsdatei muss geprüft werden' : level === 'warning' ? 'Angabe in der Rechnungsdatei prüfen' : 'Zusätzlicher technischer Hinweis',
    level === 'error'
      ? 'Eine technische Prüfung konnte nicht erfolgreich abgeschlossen werden. Die Datei ist damit noch nicht als gültige E-Rechnung bestätigt.'
      : 'Das Prüfprogramm meldet eine Besonderheit. Für diese Prüfregel liegt noch keine vereinfachte Erklärung vor.',
    level === 'error'
      ? (outgoing ? 'Prüfen Sie die Rechnungsangaben. Bleibt der Fehler nach erneutem Erzeugen bestehen, geben Sie die technischen Details an Ihren Administrator weiter.' : retry)
      : 'Öffnen Sie die technischen Details. Wenn die Meldung unklar bleibt, kann Ihr Administrator oder der Rechnungssteller sie mit der Prüfkennung zuordnen.',
  );
}

export function validationOverview(report: DocumentValidationReport, context: InvoiceContext = 'incoming') {
  const counts = { error: 0, warning: 0, information: 0 };
  for (const issue of report.issues || []) counts[displayLevel(issue, report, context)]++;
  const plainPdf = report.issues?.some(issue => issue.code === 'PDF_WITHOUT_INVOICE_XML');
  const passed = report.status === 'gueltig' && !counts.error;
  const pdfOnlyFailure = checkedXml(report) && (context === 'outgoing' || !counts.error);
  const informational = context === 'incoming' && pdfaOnly(report);
  const title = pdfOnlyFailure ? 'XML geprüft · PDF/A-Anforderungen nicht erfüllt'
    : counts.error ? (report.status === 'fehler' ? 'Prüfung nicht abgeschlossen' : 'Fehler in der E-Rechnung')
    : plainPdf ? 'PDF ohne strukturierte Rechnungsdaten'
    : passed ? (report.partial_profile ? 'Teilprofil technisch geprüft' : 'Technische Prüfung bestanden')
    : report.status === 'ungueltig' ? 'Fehler in der E-Rechnung'
    : report.status === 'nicht_unterstuetzt' ? 'Profil noch nicht unterstützt' : 'Prüfung nicht abgeschlossen';
  const tone = informational ? 'info' : report.status === 'fehler' || (pdfOnlyFailure && context === 'incoming') ? 'warning'
    : counts.error || report.status === 'ungueltig' ? 'error'
    : passed && !report.partial_profile && !counts.warning ? 'success' : 'warning';
  const shortTitle = informational ? 'XML geprüft · PDF/A-Hinweis' : report.status === 'fehler' ? 'Prüfung nicht abgeschlossen'
    : pdfOnlyFailure ? (context === 'incoming' ? 'XML geprüft · PDF manuell prüfen' : 'XML geprüft · PDF/A fehlerhaft')
    : counts.error || report.status === 'ungueltig' ? 'Technische Fehler'
    : plainPdf ? 'PDF · Manuell prüfen'
    : report.partial_profile ? 'Teilprofil · Angaben ergänzen'
    : passed ? (counts.warning ? 'Technisch geprüft · Hinweise' : 'Technisch geprüft')
    : 'Technische Prüfung offen';
  const shortHint = informational ? 'Abweichung im PDF-Format' : report.status === 'fehler' ? 'Bitte erneut versuchen'
    : pdfOnlyFailure ? (context === 'incoming' ? 'Prüfung am Original dokumentieren' : 'PDF-Format vor Versand korrigieren')
    : counts.error ? `${counts.error} Fehler · Original klären`
    : plainPdf ? 'Keine eingebettete Rechnungs-XML'
    : report.status === 'ungueltig' ? 'Originaldatei prüfen'
    : counts.warning ? `${counts.warning} ${counts.warning === 1 ? 'Warnung' : 'Warnungen'} prüfen`
    : passed && !report.partial_profile ? 'Angaben mit dem Original abgleichen'
    : 'Details zur Prüfung ansehen';
  return { counts, plainPdf, pdfOnlyFailure, passed, title, tone, shortTitle, shortHint } as const;
}

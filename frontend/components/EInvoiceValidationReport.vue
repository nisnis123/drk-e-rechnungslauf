<script setup lang="ts">
import type { DocumentValidationReport } from '~/types/documentValidation';
import { explainInvoiceIssue, validationOverview, type InvoiceContext, type IssueLevel } from '~/utils/eInvoiceGuidance';
const props = withDefaults(defineProps<{ report: DocumentValidationReport; context?: InvoiceContext; compact?: boolean; pdfSuggestions?: boolean }>(), { context: 'incoming', compact: false });
const overview = computed(() => validationOverview(props.report, props.context));
const groups = computed(() => {
  const items = (props.report.issues || []).map(issue => ({ ...explainInvoiceIssue(issue, props.report, props.context), original: issue }));
  return ([
    { level: 'error', label: 'Fehler beheben', singular: 'Fehler', plural: 'Fehler' },
    { level: 'warning', label: 'Bitte prüfen', singular: 'Warnung', plural: 'Warnungen' },
    { level: 'information', label: 'Zur Information', singular: 'Hinweis', plural: 'Hinweise' },
  ] as const).map(group => ({ ...group, items: items.filter(item => item.level === group.level) })).filter(group => group.items.length);
});
const severityNames: Record<IssueLevel, string> = { error: 'Fehler', warning: 'Warnung', information: 'Hinweis' };
const checkedAt = computed(() => {
  const date = new Date(props.report.checked_at || '');
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('de-DE');
});
</script>

<template>
  <component :is="compact ? 'details' : 'section'" class="invoice-validation" :class="[`invoice-validation--${overview.tone}`, { 'invoice-validation--compact': compact }]" aria-label="Technische Rechnungsprüfung">
    <summary v-if="compact" class="validation-signal">
      <span class="signal-light" aria-hidden="true"><AppIcon :name="overview.tone === 'info' ? 'info' : overview.tone === 'success' ? 'check' : overview.tone === 'error' ? 'close' : 'alert'" /></span>
      <span class="signal-copy">
        <strong>{{ overview.shortTitle }}</strong>
        <span>{{ overview.shortHint }}<template v-if="pdfSuggestions"> · Vorschläge aus dem PDF-Text am Original prüfen.</template></span>
      </span>
      <span class="signal-action">Details <AppIcon name="chevron" /></span>
    </summary>
    <div class="validation-content">
    <header class="validation-heading">
      <p class="invoice-validation__eyebrow">{{ overview.plainPdf ? 'Originalprüfung · PDF' : 'E-Rechnungsprüfung · ' + (report.scope === 'hybrid_pdf' ? 'PDF und XML' : 'XML') }}</p>
      <h2>{{ overview.title }}</h2>
      <p v-if="report.partial_profile"><strong>Dieses Profil enthält nur einen Teil der Rechnungsdaten.</strong> Prüfen und ergänzen Sie die fehlenden Angaben anhand des PDFs.</p>
      <p v-if="overview.passed">{{ context === 'outgoing' ? 'Die erzeugte Datei' : 'Die Originaldatei' }} hat die unterstützten technischen Prüfungen bestanden. Inhalt, Beträge und Kontoverbindung müssen weiterhin sachlich geprüft werden.</p>
      <p v-else-if="overview.plainPdf">Erfassen und prüfen Sie die Rechnungsangaben anhand des sichtbaren PDFs.</p>
      <p v-else-if="report.status === 'fehler'">Die Prüfung konnte nicht abgeschlossen werden. Versuchen Sie es erneut. Das bedeutet noch nicht, dass Ihre Rechnungsangaben fehlerhaft sind.</p>
      <p v-else-if="overview.tone === 'info'">Die eingebettete XML hat die technische Prüfung bestanden. Der Hinweis betrifft nur das PDF/A-3-Format. Die Prüfung am Original bleibt erforderlich.</p>
      <p v-else-if="overview.pdfOnlyFailure">{{ context === 'incoming' ? 'Die Rechnungs-XML ist technisch geprüft. Die PDF-Datei erfüllt die PDF/A-3-Anforderungen nicht. Gleichen Sie die übernommenen Angaben mit dem sichtbaren PDF ab und dokumentieren Sie die Grundlage der manuellen Prüfung, um die Rechnung zu erfassen.' : 'Die Rechnungs-XML ist technisch geprüft. Korrigieren Sie die PDF-Formatfehler und erzeugen und prüfen Sie die Versanddokumente erneut.' }}</p>
      <p v-else-if="report.status === 'ungueltig' || overview.counts.error">{{ context === 'outgoing' ? 'Bitte beheben Sie die Fehler und erzeugen und prüfen Sie die Dokumente anschließend erneut.' : 'Klären Sie die Fehler mit dem Rechnungssteller. Änderungen in der Erfassungsmaske beheben keine Fehler der Originaldatei.' }}</p>
      <p v-else>Die technische Gültigkeit dieser Datei ist noch nicht bestätigt. Prüfen Sie die Hinweise und wiederholen Sie die Prüfung bei einem technischen Fehler.</p>
      <p v-if="overview.passed && !report.partial_profile && overview.counts.warning" class="warning-note">Die Warnungen unten verhindern die technische Freigabe nicht. Bitte prüfen Sie die jeweils genannten Angaben.</p>
    </header>
    <div v-if="groups.length" class="issue-groups">
      <details v-for="group in groups" :key="group.level" class="issue-group" :class="`issue-group--${group.level}`" :open="group.level !== 'information'">
        <summary><span>{{ group.label }}</span><span class="issue-count">{{ group.items.length }} {{ group.items.length === 1 ? group.singular : group.plural }}</span></summary>
        <ul>
          <li v-for="(item, index) in group.items" :key="index">
            <h3>{{ item.title }}</h3>
            <p>{{ item.explanation }}</p>
            <p class="next-step"><strong>{{ item.level === 'information' ? 'Was bedeutet das für Sie?' : 'Was ist zu tun?' }}</strong> {{ item.action }}</p>
            <details class="technical-details">
              <summary>Technische Details</summary>
              <dl><dt>Prüfkennung</dt><dd>{{ item.original.code }}</dd><dt>Einstufung</dt><dd>{{ severityNames[item.level] }} ({{ item.original.severity }})</dd></dl>
              <p class="raw-message">{{ item.original.message }}</p>
              <template v-if="item.original.location"><p><strong>Stelle in der Datei</strong></p><code>{{ item.original.location }}</code></template>
            </details>
          </li>
        </ul>
      </details>
      <p v-if="report.issues_truncated">Es werden {{ report.issues.length }} von {{ report.issue_count ?? 'weiteren' }} Prüfmeldungen angezeigt. Beheben Sie zuerst die Fehler und prüfen Sie die Datei erneut.</p>
    </div>
    <details class="validation-method">
      <summary>Prüfverfahren und Zeitpunkt</summary>
      <dl>
        <dt>Verwendeter Regelstand</dt><dd>{{ report.rules_version || 'Nicht verfügbar' }}</dd>
        <dt>Prüfprogramm</dt><dd>{{ report.engine || 'Formaterkennung' }} {{ report.engine_version }}</dd>
        <dt>Zeitpunkt</dt><dd>{{ checkedAt || 'Nicht verfügbar' }}</dd>
        <template v-if="report.xml_valid != null"><dt>Rechnungs-XML</dt><dd>{{ report.xml_valid ? 'Technische Prüfung bestanden' : 'Nicht bestätigt' }}</dd></template>
        <template v-if="report.pdfa_valid != null"><dt>PDF/A-3</dt><dd>{{ report.pdfa_flavour ? report.pdfa_flavour.toUpperCase() + ' · ' : '' }}{{ report.pdfa_valid ? 'Bestätigt' : 'Nicht bestätigt' }}</dd></template>
        <template v-if="report.embedded_xml_report"><dt>Separate XML-Prüfung</dt><dd>{{ report.embedded_xml_report.engine }} {{ report.embedded_xml_report.engine_version }} · {{ report.embedded_xml_report.rules_version }}</dd><dt>Geprüfte XML (SHA-256)</dt><dd><code>{{ report.embedded_xml_report.input_sha256 }}</code></dd></template>
      </dl>
      <p>Der Bericht gilt für die geprüfte Datei. Werden Rechnungsdaten danach geändert, müssen die Dokumente erneut erzeugt bzw. die korrigierte Originaldatei erneut geprüft werden.</p>
    </details>
    </div>
  </component>
</template>

<style scoped>
.invoice-validation{--report-line:var(--warning-line);--report-bg:var(--warning-bg);--report-text:var(--warning-text);border:1px solid var(--line);border-top:4px solid var(--report-line);border-radius:12px;background:var(--surface);color:var(--text);overflow-wrap:anywhere;min-width:0;overflow:hidden}
.invoice-validation--compact{border-top:1px solid var(--line)}.validation-signal{display:flex;align-items:center;gap:12px;list-style:none;padding:10px 14px;min-height:54px;margin:0;font-weight:400}.validation-signal::-webkit-details-marker{display:none}.validation-signal:hover{background:var(--surface-subtle)}.validation-signal:focus-visible{outline:2px solid var(--accent);outline-offset:-3px;border-radius:10px}.signal-light{display:grid;place-items:center;flex-shrink:0;width:26px;height:26px;border:1px solid var(--report-line);border-radius:50%;color:var(--report-text);background:var(--report-bg)}.signal-light svg{width:16px;height:16px;stroke-width:2.5}.signal-copy{display:flex;align-items:baseline;gap:6px 14px;flex-wrap:wrap;flex:1;min-width:0;line-height:1.45}.signal-copy strong{font-size:.875rem}.signal-copy>span{font-size:.8rem;color:var(--muted)}.signal-action{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:.8rem;white-space:nowrap}.signal-action svg{width:16px;height:16px;transition:transform .15s}details[open]>.validation-signal .signal-action svg{transform:rotate(180deg)}details[open]>.validation-content{border-top:1px solid var(--line)}
.invoice-validation--info{--report-line:var(--info-line);--report-bg:var(--info-bg);--report-text:var(--info-text)}
.issue-group--information .issue-count{color:var(--info-text);background:var(--info-bg)}
.invoice-validation--success{--report-line:var(--success-line);--report-bg:var(--success-bg);--report-text:var(--success-text)}.invoice-validation--error{--report-line:var(--danger-line);--report-bg:var(--danger-bg);--report-text:var(--danger-text)}
.validation-heading{padding:18px 20px;background:var(--report-bg);color:var(--report-text)}h2{font-size:1.1rem;font-weight:700;margin:4px 0 8px}h3{font-family:inherit;font-size:.95rem;font-weight:700;margin:0 0 6px}p{margin:5px 0;line-height:1.6;font-size:.9rem}.invoice-validation__eyebrow{font-size:.8rem;font-weight:600}.warning-note{margin-top:12px}
.issue-groups{padding:4px 20px}.issue-group{border-bottom:1px solid var(--line)}.issue-group:last-of-type{border:0}summary{min-height:44px;padding:12px 0;cursor:pointer;font-size:.875rem;font-weight:600}.issue-count{display:inline-block;margin-left:12px;border-radius:20px;background:var(--surface-subtle);color:var(--muted);padding:3px 9px;font-size:.75rem;white-space:nowrap}.issue-group--warning .issue-count{color:var(--warning-text);background:var(--warning-bg)}.issue-group--error .issue-count{color:var(--danger-text);background:var(--danger-bg)}
ul{list-style:none;padding:0;margin:0}li{padding:4px 0 14px}li+li{padding-top:16px;border-top:1px solid var(--line)}.next-step{margin-top:10px}.next-step strong{display:block;font-size:.8rem;margin-bottom:2px}.technical-details{color:var(--muted)}.technical-details summary{font-size:.8rem;font-weight:400;padding:10px 0}.technical-details p,.technical-details dl,.technical-details code{font-size:.8rem}.raw-message{white-space:pre-wrap}code{display:block;overflow-wrap:anywhere;white-space:normal}
.validation-method{padding:0 20px;border-top:1px solid var(--line)}.validation-method[open]{padding-bottom:16px}.validation-method>p{color:var(--muted);font-size:.8rem}dl{display:grid;grid-template-columns:minmax(90px,150px) minmax(0,1fr);gap:8px;margin:10px 0;font-size:.85rem}dt{font-weight:600}dd{margin:0}
@media(max-width:480px){.validation-heading{padding:16px}.issue-groups,.validation-method{padding-left:16px;padding-right:16px}dl{grid-template-columns:minmax(0,1fr);gap:4px}dd{margin-bottom:6px}.issue-count{margin-left:6px}}
</style>

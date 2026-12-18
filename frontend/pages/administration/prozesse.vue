<template>
  <div class="workspace-page process-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration · Abläufe</p><h1 class="page-title">Rechnungsprozesse</h1></div>
      <template #description><p class="page-description">Prüfschritte und Zuständigkeiten gemeinsam nachvollziehbar gestalten. Erst Ihre Signatur macht eine Version verwendbar.</p></template>
      <template #actions><NuxtLink to="/help" class="secondary-button">Hilfe</NuxtLink></template>
    </WorkspacePageHeader>
    <AdminBudgetYearSetting class="process-setting" />
    <AdminSelfBillingSetting class="process-setting" />
    <p v-if="error" class="error-box" role="alert">{{ error }} <NuxtLink v-if="route.query.error && state?.can_edit_process" to="/administration/ereignisse">Sicherheitsereignisse ansehen →</NuxtLink></p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="!state && busy" role="status">Prozessverwaltung wird geladen …</p>
    <button v-if="!state && !busy" class="secondary-button" @click="run(load)">Erneut versuchen</button>
    <template v-if="state">
      <div class="version-overview">
        <section class="surface-card version-card"><span class="status-dot" :class="{ ready: state.active?.integrity_valid }" /><div><p class="page-eyebrow">Aktiver Prozess</p><h2>{{ state.active ? `Version ${state.active.number}` : 'Noch nicht freigegeben' }}</h2><p>{{ state.active?.integrity_valid ? `Signiert von ${state.active.editor_name} · ${date(state.active.attestation?.signed_at)}` : state.active ? 'Signaturprüfung fehlgeschlagen. Verarbeitung gesperrt.' : 'Erstellen Sie den Standardprozess, prüfen Sie die Zuständigkeiten und signieren Sie ihn.' }}</p></div><button v-if="state.active" class="text-button" @click="viewActive">Ansehen</button></section>
        <section class="surface-card version-card draft-card"><div><p class="page-eyebrow">Nächste Version</p><h2>{{ state.draft ? `Entwurf ${state.draft.number}` : 'Änderung vorbereiten' }}</h2><p>{{ state.draft ? `Zuletzt bearbeitet von ${state.draft.editor_name}. Noch nicht verwendbar.` : 'Bearbeiten Sie eine neue Version. Laufende Rechnungen behalten ihren bisherigen Prozess.' }}</p></div><button v-if="state.draft" class="secondary-button" :disabled="busy" @click="viewDraft">Entwurf öffnen</button><button v-else-if="state.can_edit_process || state.can_edit_thresholds" class="primary-button" :disabled="busy" @click="createDraft">{{ state.active?.document.policy_version === 3 ? 'Neue Version anlegen' : 'Neuen Standard vorbereiten' }}</button></section>
      </div>
      <p v-if="state.can_edit_process && state.active && state.active.document.policy_version !== 3" class="notice">Der aktive Prozess verwendet noch die bisherigen Freigaberegeln. Bereiten Sie den neuen Standard vor, ergänzen Sie gegebenenfalls Ihre zusätzlichen Prüfungen und signieren Sie ihn. Laufende Rechnungen behalten ihre signierte Version.</p>
      <p v-if="!state.can_edit_process && !state.can_edit_thresholds" class="notice">Ein Admin muss zuerst den aktuellen Standard aktivieren oder den gemeinsamen Entwurf mit weiteren Prozessänderungen abschließen. Danach können Sie die Wertgrenzen bearbeiten.</p>
      <template v-if="document && viewed">
        <section v-if="canEditProcess && document.policy_version !== 3" class="surface-card general"><h3>Neuen Standard übernehmen</h3><p>Der bisherige Entwurf wird ersetzt. Übernehmen Sie zusätzliche Prüfungen anschließend bewusst in die neuen Pfade. Die Pflichtfelder bleiben erhalten; die aktive Version wird nicht verändert.</p><button class="secondary-button" :disabled="busy" @click="resetStandard">Entwurf durch neuen Standard ersetzen</button></section>
        <section class="surface-card editor-heading"><div><span class="badge">{{ editable ? 'Entwurf' : 'Signierte Version' }} {{ viewed.number }}</span><strong v-if="dirty" class="unsaved" role="status">Ungespeicherte Änderungen</strong><h2>{{ document.title }}</h2><p v-if="!editable">Diese Version ist unveränderlich. Änderungen beginnen in einem neuen Entwurf.</p><p v-else-if="canEditProcess">Wählen Sie links den passenden Rechnungsfall. Öffnen Sie einen Schritt, um Beschreibung und Zuständigkeit zu bearbeiten.</p><p v-else>Ändern Sie die Wertgrenzen und prüfen Sie die zugehörigen Rechnungsfälle.</p></div><button v-if="canEdit" class="primary-button" :disabled="busy || !normalizedThresholds || !normalizedWaiverLimit" @click="save">{{ busy ? 'Bitte warten …' : 'Entwurf speichern' }}</button></section>
        <details v-if="canEditProcess" class="surface-card general"><summary>Bezeichnung und Änderungsnotiz</summary><label class="form-field">Prozessname<input v-model="document.title" maxlength="100" :disabled="busy"></label><label class="form-field">Was ändert sich und warum?<textarea v-model="document.note" maxlength="2000" rows="3" :disabled="busy" /></label></details>
        <section class="surface-card general threshold-settings" aria-labelledby="threshold-title">
          <h3 id="threshold-title">Wertgrenzen für EUR-Rechnungen</h3>
          <p class="subtle">Admin und Kassier können diese Grenzen ändern. Sie gelten nach Speichern, erneuter Anmeldung und Signatur für neue Rechnungen. Laufende Rechnungen behalten ihre bisherigen Wertgrenzen.</p>
          <div class="threshold-inputs">
            <label class="form-field">Leitungsinformation ab (EUR)
              <input :value="thresholds.leadership_information_eur_from" type="text" inputmode="decimal" maxlength="15" :disabled="!canEditThresholds || busy" :aria-invalid="!normalizedThresholds" aria-describedby="threshold-help" @input="setThreshold('leadership_information_eur_from', ($event.target as HTMLInputElement).value)">
              <small>Ab diesem Betrag einschließlich wird die übergeordnete Leitung informiert.</small>
            </label>
            <label class="form-field">Zusätzliche Leitungsfreigabe über (EUR)
              <input :value="thresholds.leadership_approval_eur_above" type="text" inputmode="decimal" maxlength="15" :disabled="!canEditThresholds || busy" :aria-invalid="!normalizedThresholds" aria-describedby="threshold-help" @input="setThreshold('leadership_approval_eur_above', ($event.target as HTMLInputElement).value)">
              <small>Erst oberhalb dieses Betrags ist die zusätzliche Freigabe erforderlich.</small>
            </label>
          </div>
          <p id="threshold-help" class="subtle">Positive Beträge mit höchstens zwei Nachkommastellen, ohne Tausendertrennzeichen (z. B. 750,50). Die Informationsgrenze muss kleiner als die Freigabegrenze sein. Ausnahmen für Kasse, Wahlamtsbudgets und Fremdwährungen bleiben bestehen.</p>
          <p v-if="!normalizedThresholds" class="error-box" role="alert">Bitte gültige Wertgrenzen eingeben; die Informationsgrenze muss kleiner als die Freigabegrenze sein.</p>
          <p v-if="document.policy_version !== 3" class="subtle">Für anpassbare Wertgrenzen muss ein Admin zuerst den aktuellen Standard vorbereiten.</p>
        </section>
        <section v-if="document.policy_version===3" class="surface-card general waiver-setting">
          <div>
            <p class="page-eyebrow">Bankimport · Vier-Augen-Prinzip</p>
            <h3>Zahlungsabschluss per Kontoauszug</h3>
            <p class="subtle">Nach vollständiger Freigabe darf die Person, die das Budget freigegeben hat, den Zahlungsausgleich über einen Kontoauszug erfassen. Der Verlauf dokumentiert die importierende Person und den Kontoauszug als Nachweis. Wer die Überweisung ausgeführt hat, bleibt offen.</p>
            <p class="subtle">Bei deaktivierter Option muss eine andere Person aus der Kasse bestätigen, auch bei manueller Zahlung und zusätzlicher Leitungsfreigabe. Die Einstellung gilt nach Signatur für neue Rechnungen.</p>
          </div>
          <label><input v-model="document.bank_statement_closure" type="checkbox" :disabled="!canEditProcess || busy" @change="confirm=false"> Abschluss durch Kontoauszug erlauben</label>
        </section>
        <section v-if="document.policy_version===3" class="surface-card general waiver-setting" aria-labelledby="allocation-title">
          <div>
            <p class="page-eyebrow">Bankimport</p>
            <h3 id="allocation-title">Vollständige Zuordnung</h3>
            <p id="allocation-help" class="subtle">Ist die Option aktiv, wird „Auswahl prüfen“ erst freigeschaltet, wenn alle buchbaren Umsätze des gewählten Kontos zugeordnet sind. Ausgeschlossene Umsätze und bestätigte Dopplungen zählen nicht mit.</p>
            <p class="subtle">Ohne diese Pflicht kann die Kasse einzelne Umsätze offen lassen. Die Regel gilt nach Signatur für den gesamten Bankimport.</p>
          </div>
          <label><input v-model="document.bank_require_allocation" type="checkbox" aria-describedby="allocation-help" :disabled="!canEditProcess || busy" @change="confirm=false"> Alle buchbaren Umsätze zuordnen</label>
        </section>
        <section class="surface-card general waiver-setting" aria-labelledby="waiver-title">
          <div>
            <p class="page-eyebrow">Ausgangsrechnungen</p>
            <h3 id="waiver-title">Verzicht auf Restbeträge</h3>
            <p id="waiver-help" class="subtle">Bis einschließlich dieser Grenze darf die Kasse einen Restbetrag selbst erlassen. Darüber entscheidet die zuständige Leitung. Das gilt auch bei abgelaufenem Skonto.</p>
            <p class="subtle">Nur die Administration kann die Grenze ändern. Sie gilt nach Signatur für neue EUR-Rechnungen. Bei 0,00 EUR muss die Leitung jeden Verzicht freigeben.</p>
          </div>
          <label class="form-field">Kassengrenze (EUR)
            <input
:value="waiverLimit.replace('.', ',')" type="text" inputmode="decimal" maxlength="15"
              :disabled="!canEditProcess || document.policy_version !== 3 || busy" :aria-invalid="!normalizedWaiverLimit"
              aria-describedby="waiver-help" @input="setWaiverLimit(($event.target as HTMLInputElement).value)">
            <small v-if="!normalizedWaiverLimit" class="field-error" role="alert">Betrag ab 0 mit höchstens zwei Nachkommastellen eingeben.</small>
            <small v-else class="subtle">Standardwert 50,00 EUR</small>
          </label>
        </section>
        <section class="surface-card general"><h3>Pflichtfelder beim Rechnungseingang</h3><p class="subtle">Diese Regeln gelten für neue Eingangsrechnungen nach der Signatur. Laufende Rechnungen behalten ihre Prozessversion. Auch optionale IBANs müssen eine gültige Prüfsumme haben.</p><p>Immer erforderlich: {{ Object.values(state.fixed_incoming_fields).join(', ') }}.</p><fieldset :disabled="!canEditProcess || busy"><legend>Zusätzlich erforderlich</legend><label v-for="(label, field) in state.incoming_fields" :key="field" class="check"><input type="checkbox" :checked="document.incoming_required_fields?.includes(field)" @change="setRequired(field, ($event.target as HTMLInputElement).checked)"><span>{{ label }}</span></label></fieldset></section>
        <div class="process-layout">
          <aside class="surface-card paths"><h3>1. Rechnungsfall wählen</h3><p class="subtle">Betrag, Währung, Wahlamtsbudget und die Rolle bei der Erstellung bestimmen den Pfad.</p><div class="path-start"><AppIcon name="document" /> Rechnung erfasst</div><div class="path-line" aria-hidden="true" /><nav aria-label="Prozesspfade"><button v-for="(candidate, index) in document.branches" :key="candidate.key" :class="{ selected: selected === index }" :aria-current="selected === index ? 'step' : undefined" @click="selected = index"><span class="path-symbol">{{ candidate.key.startsWith('OUTGOING_') ? '↗' : '↙' }}</span><span><strong>{{ conditions[candidate.key]?.title }}</strong><small>{{ conditions[candidate.key]?.detail }}</small><small>{{ candidate.steps.length }} Schritte</small></span><span aria-hidden="true">›</span></button></nav><div class="fixed-policy"><strong>Verbindliche Freigabe</strong><p><template v-if="(document.policy_version || 1) >= 2">Eingang: Budgetfreigabe und Zahlung durch verschiedene Personen.<br>EUR: ab {{ lowerLabel }} EUR Information, über {{ upperLabel }} EUR Leitungsfreigabe.<br>EUR-Ausgänge der Kasse: direkt in jeder Höhe.<br><template v-if="document.policy_version === 3">EUR-Ausgänge aus Wahlamtsbudgets: Budgetverantwortung und zuständige Vorgesetzte versenden direkt in jeder Höhe.<br></template>Fremdwährungen: immer zwei Personen.</template><template v-else>Bisheriger Standard: Eingang immer, Ausgang ab 500 EUR mit unabhängiger Freigabe.</template></p></div></aside>
          <section v-if="branch" class="surface-card flow"><header><p class="page-eyebrow">2. Ablauf {{ canEditProcess ? 'bearbeiten' : 'ansehen' }}</p><h3>{{ conditions[branch.key]?.title }}</h3><p>{{ conditions[branch.key]?.detail }}</p><span class="badge">{{ branch.key.startsWith('OUTGOING_') ? 'Freigabe vor Versand' : 'Vier-Augen-Prinzip' }}</span></header>
            <ol class="step-flow">
              <li v-for="(step, index) in branch.steps" :key="step.id" class="flow-item">
                <span class="step-number" aria-hidden="true">{{ index + 1 }}</span>
                <details class="step-card"><summary><span><small>{{ step.id.startsWith('REVIEW_') ? 'Zusätzliche Prüfung' : stageName(step.id) }}</small><strong>{{ step.action }}</strong><span class="responsibilities">{{ responsibility(step) }}</span></span><span class="expand" aria-hidden="true">⌄</span></summary>
                  <div class="step-body"><label class="form-field">Beschreibung<textarea v-model="step.description" rows="2" maxlength="300" :disabled="!canEditProcess || busy" /></label><label class="form-field">Aktion im Rechnungsprozess<input v-model="step.action" maxlength="50" :disabled="!canEditProcess || busy"></label>
                    <fieldset :disabled="!canEditProcess || busy || ((document.policy_version || 1) >= 2 ? !step.id.startsWith('REVIEW_') : treasuryOnly(step.id))"><legend>Wer darf diesen Schritt ausführen?</legend><p class="subtle">Eine der ausgewählten Zuständigkeiten genügt. Der Zugriff auf die Rechnung bleibt zusätzlich erforderlich.</p><label v-for="role in state.roles" :key="role.id" class="check"><input v-model="step.role_ids" type="checkbox" :value="role.id"><span>{{ role.name }}<small>Verknüpfte App-Rolle · über SCIM zuweisbar</small></span></label><label v-for="(label, relation) in state.relations" :key="relation" class="check"><input v-model="step.relations" type="checkbox" :value="relation"><span>{{ label }}<small>Aus der jeweiligen Rechnung und Organisation ermittelt</small></span></label></fieldset>
                    <p v-if="treasuryOnly(step.id)" class="subtle">Verbindliche Zuständigkeit; zusätzliche Prüfungen können frei zugeordnet werden.</p>
                    <div v-if="canEditProcess && step.id.startsWith('REVIEW_')" class="step-tools"><button type="button" class="secondary-button" :disabled="busy || index === 0" @click="move(index, -1)">↑ Nach oben</button><button type="button" class="secondary-button" :disabled="busy || index >= branch.steps.length - 2" @click="move(index, 1)">↓ Nach unten</button><button type="button" class="text-button danger" :disabled="busy" @click="remove(index)">Prüfung entfernen</button></div>
                    <p v-else class="subtle">Verbindlicher Finanzschritt. Die Reihenfolge schützt Freigabe, Versand und Zahlung.</p>
                  </div>
                </details>
                <button v-if="canEditProcess && index < branch.steps.length - 1 && branch.steps.length < 20" class="insert-step" :disabled="busy" :aria-label="`Zusätzliche Prüfung nach Schritt ${index + 1} einfügen`" @click="insert(index)">＋ Prüfung einfügen</button>
              </li>
            </ol>
            <div class="flow-finish"><span aria-hidden="true">✓</span> Vorgang abgeschlossen</div>
          </section>
        </div>
        <section v-if="canEdit" class="surface-card signing"><p class="page-eyebrow">3. Prüfen und freigeben</p><h2>Ihre Signatur bestätigt genau diese Version.</h2><ol class="sign-stages"><li :class="{ done: !dirty }">Entwurf speichern</li><li :class="{ done: state.reauthenticated && !dirty }">Erneut anmelden</li><li>Signieren und aktivieren</li></ol><details><summary>Änderungen gegenüber der aktiven Version ({{ changes.length }})</summary><ul><li v-for="change in changes" :key="change">{{ change }}</li></ul></details><p>Die zuletzt bearbeitende Person (Admin oder Kassier) meldet sich beim aktiven Anmeldedienst erneut mit Passwort oder Passkey an. Jede weitere Änderung macht diese Bestätigung ungültig.</p>
          <p v-if="viewed.editor_id !== state.current_user_id" class="notice">Dieser Entwurf wurde zuletzt von einer anderen Person bearbeitet. Prüfen und speichern Sie ihn selbst, bevor Sie ihn signieren.</p>
          <div v-if="state.reauthenticated && !dirty && viewed.editor_id === state.current_user_id" class="signature-confirm"><label class="check"><input v-model="confirm" type="checkbox" :disabled="busy"><span>Ich habe Version {{ viewed.number }} einschließlich aller {{ document.branches.length }} Pfade, Rollen, Wertgrenzen und Pflichtfelder geprüft und gebe sie zur Verwendung frei.</span></label><button class="primary-button" :disabled="busy || !confirm" @click="sign">Version {{ viewed.number }} signieren und aktivieren</button></div>
          <button v-else class="primary-button" :disabled="busy || dirty || viewed.editor_id !== state.current_user_id" @click="reauthenticate">Mit Passwort oder Passkey bestätigen</button><p v-if="dirty" class="subtle">Bitte zuerst alle Änderungen speichern.</p>
        </section>
        <section v-else-if="viewed.attestation" class="surface-card signature-info"><h3>Signaturnachweis</h3><p>{{ viewed.integrity_valid ? '✓ Inhalt und Rollenverknüpfungen erfolgreich geprüft.' : 'Die Signatur ist ungültig. Diese Version darf nicht verwendet werden.' }}</p><p>{{ viewed.editor_name }} · {{ date(viewed.attestation.signed_at) }}</p><details><summary>Technischer Nachweis</summary><p>SHA-256 des Prozessinhalts:<br><code>{{ viewed.attestation.document_sha256 }}</code></p><p>Schlüsselfingerabdruck:<br><code>{{ viewed.attestation.key_id }}</code></p></details></section>
      </template>
      <section v-if="state.can_edit_process && state.legacy.total" class="surface-card legacy"><h2>Vorhandene Prozesse übernehmen</h2><p>{{ state.legacy.total }} offene Rechnungen verwenden noch einen bisherigen Prozess ohne Signatur. Sie bleiben für Freigaben gesperrt, bis eine geprüfte Übernahme erfolgt.</p><p>{{ state.legacy.compatible_ids.length }} Prozesse stimmen in Schritten und Zuständigkeiten mit {{ state.active ? 'der aktiven Version' : 'dem Standardprozess' }} überein. Vorhandene Prüfungen und deren Personen bleiben dokumentiert.</p><p v-if="state.legacy.incompatible_ids.length" class="error-box">{{ state.legacy.incompatible_ids.length }} Prozesse weichen ab und benötigen eine gesonderte Prüfung. Sie werden nicht automatisch umgeschrieben.</p><button v-if="state.active?.integrity_valid && state.legacy.compatible_ids.length" class="secondary-button" :disabled="busy" @click="adopt">{{ state.legacy.compatible_ids.length }} übereinstimmende Prozesse übernehmen</button><p v-else class="subtle">Signieren Sie zuerst einen passenden Prozess.</p></section>
      <section v-if="state.history.length" class="surface-card version-history"><h2>Signierte Versionen</h2><ul><li v-for="version in state.history" :key="version.id"><button class="text-button" :disabled="busy" @click="viewVersion(version.id)">Version {{ version.number }} · {{ version.title }}</button><span>{{ date(version.signed_at) }}</span></li></ul></section>
    </template>
  </div>
</template>
<script setup lang="ts">
import { invoiceMoney } from '~/utils/invoiceDisplay';
import { defaultWaiverLimit, parseThreshold, defaultThresholds, thresholdLabel, validThresholds, type ProcessThresholds } from '~/utils/processThresholds';
definePageMeta({ middleware: ['auth'] });
interface Step { id: string; description: string; action: string; role_ids: number[]; relations: string[] }
interface Branch { key: string; name: string; steps: Step[] }
interface ProcessDocument { policy_version?: number; title: string; note: string; branches: Branch[]; incoming_required_fields?: string[]; thresholds?: ProcessThresholds; waiver_limit_eur?: string; bank_statement_closure?: boolean; bank_require_allocation?: boolean }
interface Version { id: string; number: number; revision: number; state: string; document: ProcessDocument; editor_id: number; editor_name: string; integrity_valid: boolean; attestation?: { signed_at: string; document_sha256: string; key_id: string } }
interface State { can_edit_process: boolean; can_edit_thresholds: boolean; incoming_fields: Record<string, string>; fixed_incoming_fields: Record<string, string>; revision: number; active: Version | null; draft: Version | null; history: { id: string; number: number; title: string; signed_at: string }[]; roles: { id: number; code: string; name: string }[]; relations: Record<string, string>; current_user_id: number; reauthenticated: boolean; legacy: { total: number; compatible_ids: string[]; incompatible_ids: string[] } }
const base = '/api/v1/admin/processes';
const state = ref<State | null>(null); const viewed = ref<Version | null>(null); const document = ref<ProcessDocument | null>(null);
const busy = ref(false); const error = ref(''); const notice = ref(''); const selected = ref(0); const confirm = ref(false);
const route = useRoute();
const thresholds = computed(() => document.value?.thresholds || defaultThresholds);
const waiverLimit = computed(() => document.value?.waiver_limit_eur ?? defaultWaiverLimit);
const normalizedWaiverLimit = computed(() => parseThreshold(waiverLimit.value, true));
const normalizedThresholds = computed(() => validThresholds(thresholds.value));
const lowerLabel = computed(() => thresholdLabel(thresholds.value.leadership_information_eur_from));
const upperLabel = computed(() => thresholdLabel(thresholds.value.leadership_approval_eur_above));
const conditions = computed<Record<string, { title: string; detail: string }>>(() => ({
  INCOMING_LOW: { title: `Eingang · unter ${lowerLabel.value} EUR`, detail: 'Budgetfreigabe → Kasse bestätigt die Zahlung oder lehnt ab. Zwei verschiedene Personen.' },
  INCOMING_MEDIUM: { title: `Eingang · ${lowerLabel.value} bis ${upperLabel.value} EUR`, detail: 'Budgetfreigabe mit Information an die übergeordnete Leitung → Zahlungsbestätigung der Kasse.' },
  INCOMING_HIGH: { title: `Eingang · über ${upperLabel.value} EUR`, detail: 'Budgetfreigabe → zusätzliche Leitungsfreigabe → Zahlungsbestätigung der Kasse.' },
  INCOMING_FOREIGN: { title: 'Eingang · Fremdwährung', detail: 'Budgetfreigabe → Zahlungsbestätigung durch eine andere Person in der Kasse. Keine automatische Währungsumrechnung.' },
  OUTGOING_DIRECT: { title: `Ausgang · bis ${upperLabel.value} EUR`, detail: `Budgetverantwortung oder Kasse versendet direkt. Ab einschließlich ${lowerLabel.value} EUR Information an die übergeordnete Leitung.` },
  OUTGOING_HIGH: { title: `Ausgang · über ${upperLabel.value} EUR`, detail: 'Übergeordnete Leitung gibt frei → Budgetverantwortung oder Kasse versendet.' },
  OUTGOING_TREASURY: { title: 'Ausgang · Kasse erstellt', detail: 'Die Kasse erstellt und versendet EUR-Rechnungen jeder Höhe direkt. Zusätzliche konfigurierte Prüfungen gelten weiter.' },
  OUTGOING_ELECTED: { title: 'Ausgang · Wahlamtsbudget (EUR)', detail: `Budgetverantwortliche, zuständige Vorgesetzte oder Kasse versenden direkt in jeder Höhe. Ab ${lowerLabel.value} EUR wird eine vorhandene übergeordnete Leitung informiert.` },
  OUTGOING_FOREIGN: { title: 'Ausgang · Fremdwährung', detail: 'Erstprüfung → Versand durch eine andere berechtigte Person. Gilt auch für die Kasse.' },
  LESS500: { title: 'Eingang · einfacher Prüfweg', detail: 'Unter 500 EUR; bei Wahlamt auch 500 bis 1.000 EUR.' },
  BETWEEN500AND1000: { title: 'Eingang · mittlerer Betrag', detail: '500 bis 1.000 EUR, Organisation ohne Wahlamt.' },
  MORE1000_VOTED: { title: 'Eingang · höherer Betrag', detail: 'Über 1.000 EUR, Organisation mit Wahlamt.' },
  MORE1000_NOT_VOTED: { title: 'Eingang · mit Leitungsfreigabe', detail: 'Über 1.000 EUR, Organisation ohne Wahlamt.' },
  OUTGOING_INVOICE: { title: 'Ausgang · Versand und Zahlung', detail: 'Alle Beträge; unabhängige Freigabe ab 500 EUR, bei Fremdwährung immer.' },
}));
const editable = computed(() => viewed.value?.state === 'draft' && viewed.value.id === state.value?.draft?.id);
const canEditThresholds = computed(() => editable.value && document.value?.policy_version === 3 && (state.value?.can_edit_process || state.value?.can_edit_thresholds));
const canEditProcess = computed(() => editable.value && state.value?.can_edit_process);
const canEdit = computed(() => canEditProcess.value || canEditThresholds.value);
const dirty = computed(() => editable.value && JSON.stringify(document.value) !== JSON.stringify(viewed.value?.document));
const branch = computed(() => document.value?.branches[selected.value]);
const changes = computed(() => {
  if (!document.value) return [];
  const previous = state.value?.active?.document;
  if (!previous) return ['Erstfreigabe aller Standardpfade und ihrer Zuständigkeiten.'];
  const result: string[] = [];
  if (previous.bank_statement_closure !== document.value.bank_statement_closure) {
    result.push('Zahlungsabschluss durch Kontoauszug ' + (document.value.bank_statement_closure ? 'zugelassen.' : 'deaktiviert. Jede Zahlung erfordert eine andere Person aus der Kasse.'));
  }
  if (!!previous.bank_require_allocation !== !!document.value.bank_require_allocation) {
    result.push(document.value.bank_require_allocation
      ? 'Bankimport erfordert die vollständige Zuordnung aller buchbaren Umsätze.'
      : 'Beim Bankimport dürfen wieder Umsätze offen bleiben.');
  }
  const previousLimit = parseThreshold(previous.waiver_limit_eur ?? defaultWaiverLimit, true);
  if (normalizedWaiverLimit.value && previousLimit !== normalizedWaiverLimit.value) {
    result.push('Kassengrenze für Restverzicht von ' + invoiceMoney(previousLimit) + ' auf ' + invoiceMoney(normalizedWaiverLimit.value) + ' geändert.');
  }
  const oldThresholds = previous.thresholds || defaultThresholds;
  for (const [field, label] of [['leadership_information_eur_from', 'Leitungsinformation ab'], ['leadership_approval_eur_above', 'Leitungsfreigabe über']] as const) {
    if (Number(oldThresholds[field]) !== Number(thresholds.value[field].replace(',', '.'))) result.push(`${label}: ${thresholdLabel(oldThresholds[field])} EUR → ${thresholdLabel(thresholds.value[field])} EUR.`);
  }
  if (JSON.stringify([...(previous.incoming_required_fields || [])].sort()) !== JSON.stringify([...(document.value.incoming_required_fields || [])].sort())) result.push('Pflichtfelder beim Rechnungseingang geändert: ' + (document.value.incoming_required_fields?.map(f => state.value?.incoming_fields[f]).join(', ') || 'keine zusätzlichen Pflichtfelder') + '.');
  if (previous.title !== document.value.title) result.push('Prozessname geändert.');
  if (previous.note !== document.value.note) result.push('Änderungsnotiz angepasst.');
  for (const current of document.value.branches) {
    const old = previous.branches.find(b => b.key === current.key);
    if (JSON.stringify(old) !== JSON.stringify(current)) result.push(`${conditions.value[current.key]?.title}: Schritte, Beschreibungen oder Zuständigkeiten geändert.`);
  }
  return result.length ? result : ['Inhalt unverändert; erneute Freigabe als neue Version.'];
});
function setWaiverLimit(value: string) {
  if (!document.value || !canEditProcess.value) return;
  document.value.waiver_limit_eur = value;
  confirm.value = false;
}
function setThreshold(field: keyof ProcessThresholds, value: string) {
  if (!document.value || !canEditThresholds.value) return;
  document.value.thresholds = { ...thresholds.value, [field]: value };
  confirm.value = false;
}
function setRequired(field: string, checked: boolean) { if (!document.value || !canEditProcess.value) return; const selected = new Set(document.value.incoming_required_fields || []); if (checked) selected.add(field); else selected.delete(field); document.value.incoming_required_fields = [...selected].sort(); confirm.value = false; }
function choose(v: Version | null) { viewed.value = v; document.value = v ? JSON.parse(JSON.stringify(v.document)) : null; confirm.value = false; }
function canLeaveDraft() { return !dirty.value || window.confirm('Ungespeicherte Änderungen verwerfen?'); }
function viewActive() { if (canLeaveDraft()) choose(state.value!.active); }
function viewDraft() { if (canLeaveDraft()) choose(state.value!.draft); }
async function load() { state.value = await $fetch<State>(base); choose(state.value.draft || state.value.active); }
async function run(work: () => Promise<void>) { busy.value = true; error.value = ''; notice.value = ''; try { await work(); } catch (e) { const detail = (e as { data?: { detail?: unknown } }).data?.detail; error.value = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map(x => x.msg).join(' · ') : 'Die Aktion konnte nicht abgeschlossen werden. Bitte erneut laden und den Stand prüfen.'; } finally { busy.value = false; } }
function createDraft() { return run(async () => { await $fetch(base + '/draft', { method: 'POST', body: { revision: state.value!.revision, fresh_standard: state.value!.active?.document.policy_version !== 3 } }); await load(); }); }
function resetStandard() { if (!window.confirm('Den bisherigen Entwurf durch den neuen Standard ersetzen? Zusätzliche Prüfungen müssen danach wieder ergänzt werden.')) return; return run(async () => { await $fetch(base + '/draft/' + viewed.value!.id + '/standard', { method:'POST', body:{ revision:viewed.value!.revision, confirm:true } }); selected.value=0; await load(); }); }
function save() {
  return run(async () => {
    if (!normalizedThresholds.value || !normalizedWaiverLimit.value || !document.value || !viewed.value) return;
    const payload = { ...document.value };
    if (canEditProcess.value) {
      payload.waiver_limit_eur = normalizedWaiverLimit.value;
      if (payload.policy_version === 3) payload.bank_statement_closure ??= false;
    }
    if (payload.thresholds) payload.thresholds = normalizedThresholds.value;
    const v = await $fetch<Version>(base + '/draft/' + viewed.value.id, {
      method: 'PUT', body: { revision: viewed.value.revision, document: payload },
    });
    state.value!.draft = v;
    state.value!.reauthenticated = false;
    choose(v);
    notice.value = 'Entwurf gespeichert. Er kann jetzt nach erneuter Anmeldung signiert werden.';
  });
}
function reauthenticate() { return run(async () => { const result = await $fetch<{ url: string }>(base + '/draft/' + viewed.value!.id + '/reauthenticate', { method: 'POST', body: { revision: viewed.value!.revision } }); window.location.assign(result.url); }); }
function sign() { return run(async () => { await $fetch(base + '/draft/' + viewed.value!.id + '/sign', { method: 'POST', body: { revision: viewed.value!.revision, confirm: confirm.value } }); await load(); notice.value = 'Prozess signiert und aktiviert. Neue Rechnungen verwenden diese Version.'; }); }
function adopt() { return run(async () => { const result = await $fetch<{ adopted: number }>(base + '/adopt-legacy', { method: 'POST', body: { version_id: state.value!.active!.id, invoice_ids: state.value!.legacy.compatible_ids, confirm: true } }); await load(); notice.value = `${result.adopted} bestehende Prozesse nachvollziehbar übernommen.`; }); }
function viewVersion(id: string) { if (canLeaveDraft()) return run(async () => choose(await $fetch<Version>(base + '/versions/' + id))); }
function responsibility(step: Step) { return [...step.role_ids.map(id => state.value?.roles.find(r => r.id === id)?.name || 'Unbekannte Rolle'), ...step.relations.map(r => state.value?.relations[r] || r)].join(' · '); }
function treasuryOnly(id: string) { return ['MARK_AS_PAID', 'SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED'].includes(id); }
function stageName(id: string) { if (id === 'BUDGET_APPROVAL') return 'Budgetfreigabe'; if (id === 'LEAD_APPROVAL') return 'Leitungsfreigabe'; if (id === 'FOREIGN_REVIEW') return 'Erstprüfung (Fremdwährung)'; return ['SEND2CHECK', 'SEND2CHECK51', 'ASSIGNED', 'PENDIG'].includes(id) ? 'Erstprüfung' : ['INVOICE_OK', 'INVOICE_OK_NOTIFY', 'CHECKED_BY_BUDGET_OWNER2GL'].includes(id) ? 'Unabhängige Freigabe' : id === 'MARK_AS_PAID' ? 'Zahlung' : id === 'SENT2CUSTOMER' ? 'Freigabe und Versand' : 'Verbindlicher Prozessschritt'; }
function insert(index: number) { branch.value!.steps.splice(index + 1, 0, { id: 'REVIEW_' + crypto.randomUUID().replaceAll('-', '').slice(0, 16), description: 'Zusätzliche sachliche Prüfung', action: 'Zusatzprüfung bestätigen', role_ids: [], relations: ['budget_owner'] }); confirm.value = false; }
function remove(index: number) { branch.value!.steps.splice(index, 1); confirm.value = false; }
function move(index: number, delta: number) { const steps = branch.value!.steps; const target = index + delta; if (target < 0 || target >= steps.length - 1) return; const step = steps.splice(index, 1)[0]!; steps.splice(target, 0, step); confirm.value = false; }
function date(value?: string) { return value ? new Date(value + 'Z').toLocaleString('de-DE') : '—'; }
function warnUnload(event: BeforeUnloadEvent) { if (dirty.value) { event.preventDefault(); event.returnValue = ''; } }
onBeforeRouteLeave(() => canLeaveDraft());
onMounted(async () => {
  window.addEventListener('beforeunload', warnUnload);
  await run(load);
  if (route.query.error) error.value = route.query.error === 'microsoft_auth_time'
    ? 'Microsoft hat den Zeitpunkt der erneuten Anmeldung nicht mitgeliefert. Öffnen Sie im Entra-Portal die App-Registrierung für die Anmeldung → Tokenkonfiguration → Optionalen Anspruch hinzufügen → ID → auth_time → Hinzufügen. Danach hier erneut mit Passwort oder Passkey bestätigen. Die Prozessversion muss nicht neu erstellt werden.'
    : route.query.error === 'reauth_exchange'
      ? 'Die App konnte die Anmeldebestätigung nicht vom Anmeldedienst abrufen oder dessen Antwort nicht verarbeiten. Der neue Prozess bleibt unbestätigt. Öffnen Sie das neueste Sicherheitsereignis „Erneute Anmeldung zur Prozessfreigabe fehlgeschlagen“ für die genaue Fehlerkategorie.'
      : 'Die erneute Anmeldung wurde nicht bestätigt. Der neue Prozess bleibt unbestätigt. Das neueste Sicherheitsereignis zeigt, welcher Prüfschritt fehlgeschlagen ist. Verwenden Sie beim nächsten Versuch dasselbe Konto mit Admin- oder Kassierberechtigung.';
});
onBeforeUnmount(() => window.removeEventListener('beforeunload', warnUnload));
</script>
<style scoped>
.process-setting{margin-block-end:20px}
.waiver-setting { display:grid; grid-template-columns:minmax(0,1fr) minmax(180px,240px); align-items:center; gap:24px; }
.waiver-setting h3 { margin:4px 0 0; font-size:18px; font-weight:700; }
.waiver-setting p.subtle { margin:8px 0 0; line-height:1.55; }
.waiver-setting small { font-weight:400; }
@media(max-width:700px) { .waiver-setting { grid-template-columns:1fr; gap:14px; } }
.threshold-inputs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:24px}.threshold-settings h3{font-size:18px;font-weight:700}.threshold-settings p{margin-top:12px}.threshold-inputs small{font-weight:400;color:var(--muted);line-height:1.6}
.version-overview{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:24px}.version-card{padding:24px;display:flex;align-items:flex-start;gap:14px}.version-card>div{flex:1;min-width:0}.version-card h2,.editor-heading h2{font-size:21px;margin:7px 0}.version-card p:not(.page-eyebrow),.editor-heading p{line-height:1.65;color:var(--muted);font-size:13px}.version-card>button{align-self:center}.status-dot{width:12px;height:12px;background:#cf912f;border-radius:50%;margin-top:6px;flex-shrink:0}.status-dot.ready{background:#358268}.draft-card{border-top:3px solid var(--accent-line)}.editor-heading{padding:24px;display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:16px}.unsaved{font-size:12px;color:var(--warning-text);margin-left:12px}.general{padding:18px 24px;margin-bottom:20px}.general[open]{display:grid;gap:16px}summary{cursor:pointer}.general summary,.signing summary,.signature-info summary{font-weight:650}.process-layout{display:grid;grid-template-columns:330px minmax(0,1fr);gap:24px;align-items:start}.paths{padding:24px;position:sticky;top:20px}.paths h3,.flow h3{font-size:18px;font-weight:700}.path-start{border:1px solid var(--line);background:var(--surface-subtle);border-radius:10px;padding:14px;display:flex;gap:10px;align-items:center;margin-top:24px;font-size:13px;font-weight:600}.path-start svg{width:20px;height:20px}.path-line{width:1px;height:20px;background:var(--surface-subtle);margin-left:24px}.paths nav{display:grid;gap:9px}.paths nav button{display:flex;gap:10px;align-items:center;width:100%;padding:13px 12px;text-align:left;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--muted)}.paths nav button.selected{border-color:var(--accent-line);background:var(--surface-subtle);box-shadow:inset 3px 0 #bd2131;color:var(--accent-text)}.paths nav button>span:nth-child(2){flex:1}.paths nav strong{display:block;font-size:12px}.paths nav small{display:block;line-height:1.55;font-size:11px;margin-top:4px}.path-symbol{font-size:20px}.fixed-policy{margin-top:22px;padding-top:20px;border-top:1px solid var(--line);font-size:12px}.fixed-policy p{line-height:1.8;color:var(--muted)}.flow{padding:28px}.flow header{padding-bottom:24px;border-bottom:1px solid var(--line)}.flow header p:not(.page-eyebrow){font-size:13px;line-height:1.7;color:var(--muted);margin:8px 0 12px}.step-flow{list-style:none;padding:22px 0 0 35px;margin:0}.flow-item{position:relative;padding:0 0 32px 24px;border-left:2px solid var(--line)}.flow-item:last-child{padding-bottom:24px}.step-number{position:absolute;left:-17px;top:15px;border:1px solid var(--line);background:var(--surface);border-radius:50%;width:32px;height:32px;display:grid;place-items:center;color:var(--accent-text);font-size:12px;font-weight:700}.step-card{border:1px solid var(--line);border-radius:12px;background:var(--surface)}.step-card[open]{border-color:var(--accent-line);box-shadow:0 4px 16px #6d142c08}.step-card>summary{list-style:none;display:flex;gap:16px;justify-content:space-between;align-items:center;padding:18px 20px}.step-card>summary::-webkit-details-marker{display:none}.step-card summary small{font-size:10px;color:var(--accent-text);text-transform:uppercase;font-weight:650;letter-spacing:.07em}.step-card summary strong{display:block;font-size:15px;margin:6px 0}.responsibilities{display:block;font-size:12px;color:var(--muted);line-height:1.6}.expand{font-size:20px}.step-body{padding:0 20px 20px;border-top:1px solid var(--line)}.form-field{margin-top:16px;display:grid;gap:8px}.form-field input,.form-field textarea{width:100%;min-width:0}.step-body fieldset{margin-top:22px;border:0;padding:0}.step-body legend{font-weight:700;font-size:13px}.check{display:flex;gap:10px;align-items:flex-start;margin:12px 0;font-size:13px;line-height:1.6}.check input{width:17px;height:17px;margin-top:3px;flex-shrink:0}.check small{display:block;font-size:11px;color:var(--muted)}.check span{min-width:0}.step-tools{display:flex;flex-wrap:wrap;gap:8px;margin-top:20px}.danger{color:var(--danger-text)}.insert-step{display:block;margin:13px auto -13px;font-size:11px;color:var(--accent-text);background:var(--surface);border:1px dashed var(--line);padding:6px 12px;border-radius:20px}.flow-finish{margin-left:20px;color:var(--muted);font-size:12px;display:flex;gap:12px;align-items:center}.flow-finish span{display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:var(--surface-subtle);color:var(--success-text)}.signing,.signature-info,.legacy,.version-history{padding:28px;margin-top:24px}.signing h2,.legacy h2,.version-history h2{font-size:20px;margin:8px 0 18px}.signing p,.legacy p,.signature-info p{font-size:13px;line-height:1.8;color:var(--muted)}.sign-stages{display:flex;gap:10px;list-style:decimal inside;padding:0;margin:20px 0 24px}.sign-stages li{flex:1;background:var(--surface-subtle);padding:13px;border-radius:9px;font-size:12px;color:var(--muted)}.sign-stages li.done{background:var(--surface-subtle);color:var(--success-text)}.signing details{background:var(--surface-subtle);padding:16px;border-radius:10px;font-size:13px;margin-bottom:20px}.signing details ul{padding-left:20px;line-height:1.8}.signature-confirm{border-top:1px solid var(--line);padding-top:12px}.notice{background:var(--surface-subtle);color:var(--success-text);padding:18px;border-radius:10px;margin-bottom:20px;font-size:13px}.signature-info code{overflow-wrap:anywhere;font-size:11px}.version-history ul{padding:0;list-style:none}.version-history li{display:flex;justify-content:space-between;gap:15px;padding:12px 0;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}.text-button{border:0;background:none;color:var(--accent-text);cursor:pointer;font-weight:650;text-align:left}.primary-button:disabled,.secondary-button:disabled,button:disabled{opacity:.5;cursor:not-allowed}input:disabled,textarea:disabled{color:var(--muted);background:var(--surface-subtle)}button:focus-visible,summary:focus-visible{outline:3px solid #bd213177;outline-offset:3px}.subtle{line-height:1.7}.step-card summary strong,.responsibilities,.version-card p,.editor-heading h2{overflow-wrap:anywhere}.step-card summary>span:first-child{min-width:0}.insert-step{min-height:44px}
@media(max-width:1100px){.version-overview{grid-template-columns:1fr}.process-layout{grid-template-columns:280px minmax(0,1fr)}.paths,.flow{padding:20px}.paths nav button{padding:10px}.step-flow{padding-left:18px}.flow-item{padding-left:22px}.flow-finish{margin-left:3px}}
@media(max-width:760px){.process-layout{grid-template-columns:1fr}.paths{position:static}.paths nav{grid-template-columns:1fr 1fr}.path-start,.path-line{display:none}.paths nav{margin-top:18px}.fixed-policy{margin-top:16px}.version-card{flex-wrap:wrap;padding:20px}.version-card>button{width:100%}.editor-heading{align-items:flex-start;flex-direction:column;padding:20px}.editor-heading>button{width:100%}.flow{padding:18px 12px}.flow header{padding:0 8px 18px}.step-card>summary{padding:15px 12px}.step-body{padding:0 12px 16px}.signing,.signature-info,.legacy,.version-history{padding:20px}.sign-stages{flex-direction:column;gap:6px}.signing>.primary-button,.signature-confirm>button,.legacy>button{width:100%}.version-history li{flex-direction:column;gap:5px}}
@media(max-width:440px){.paths nav{grid-template-columns:1fr}.flow-item{padding-left:17px}.step-flow{padding-left:17px}.step-card summary strong{font-size:14px}.unsaved{display:block;margin:8px 0 0}}
</style>

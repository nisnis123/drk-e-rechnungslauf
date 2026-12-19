<script setup lang="ts">
import {
  invalidStage, monitoringActive, monitoringStages, normalizedPolicy, policyChanges, policyFields, thresholdError,
  type BudgetPolicy, type StageKey,
} from '~/utils/budgetMonitoring';

definePageMeta({ middleware: ['auth'] });
interface Preview { affected: number; locked_before: number; locked_after: number }
const endpoint = '/api/v1/admin/budget-monitoring';
const api = useApi();
const boardName = useBoardName();
const saved = ref<BudgetPolicy>();
const form = ref<BudgetPolicy>();
const proposal = computed(() => form.value && normalizedPolicy(form.value));
const changes = computed(() => saved.value && proposal.value ? policyChanges(saved.value, proposal.value) : []);
const dirty = computed(() => changes.value.length > 0);
const percentError = computed(() => proposal.value && thresholdError(proposal.value));
const valid = computed(() => !!proposal.value?.zero_limit && !percentError.value);
const preview = ref<Preview>();
const help = ref(false);
const reason = ref('');
const confirmed = ref(false);
const busy = ref(false);
const error = ref('');
const conflict = ref(false);
const notice = ref('');
const heading = ref<HTMLElement>();
const canSave = computed(() => !!preview.value && confirmed.value && reason.value.trim().length >= 3 && !busy.value && !conflict.value);
const hints = computed(() => ({
  yellow: 'Vorwarnung und Hinweis an ' + boardName.value + '.',
  orange: 'Die Überschreitung wird an ' + boardName.value + ' gemeldet.',
  red: 'Zahlung erst nach zusätzlicher Freigabe durch ' + boardName.value + '.',
}));
const inactiveHint = computed(() => {
  const policy = form.value;
  if (!policy) return '';
  if (!monitoringActive(policy)) return (policy.enabled ? 'Alle Stufen sind aus. ' : '') +
    'Ampelwarnungen und Ampelsperren entfallen. Die regulären Rechnungsfreigaben bleiben bestehen.';
  return !policy.red_enabled ? 'Ohne Rot entfällt auch die Sperre bei Budgets mit 0 € Plan.' : '';
});

function moveHandle(key: StageKey, value: string) {
  if (form.value && !busy.value) form.value[key] = value;
}
function focusHeading() {
  nextTick(() => heading.value?.focus());
}
function back() {
  help.value = false;
  preview.value = undefined;
  confirmed.value = false;
  if (!conflict.value) error.value = '';
  focusHeading();
}
function reset(policy: BudgetPolicy) {
  saved.value = normalizedPolicy(policy);
  form.value = policyFields(policy);
  reason.value = '';
  notice.value = '';
  conflict.value = false;
  error.value = '';
  preview.value = undefined;
  confirmed.value = false;
}
function report(e: unknown, fallback: string) {
  const problem = e as { statusCode?: number; message?: string };
  conflict.value = problem.statusCode === 409;
  error.value = problem.message || fallback;
}
async function load() {
  if (busy.value || !canLeave()) return;
  busy.value = true;
  try { reset(await api.get<BudgetPolicy>(endpoint)); }
  catch (e) { report(e, 'Die Regeln konnten nicht geladen werden.'); }
  finally { busy.value = false; }
}
async function review() {
  if (busy.value || !valid.value || !proposal.value || conflict.value) return;
  busy.value = true;
  error.value = '';
  try {
    preview.value = await api.post<Preview>(endpoint + '/preview', proposal.value);
    focusHeading();
  } catch (e) { report(e, 'Die Auswirkungen konnten nicht geprüft werden.'); }
  finally { busy.value = false; }
}
async function save() {
  if (!canSave.value || !proposal.value || !valid.value || !dirty.value) return;
  busy.value = true;
  error.value = '';
  try {
    const policy = await api.put<BudgetPolicy>(endpoint, { ...proposal.value, reason: reason.value.trim() });
    reset(policy);
    notice.value = 'Regelversion ' + policy.revision + ' gespeichert. Die Budgetampel ist ' +
      (monitoringActive(policy) ? 'aktiv.' : 'inaktiv.');
    focusHeading();
  } catch (e) { report(e, 'Die Regeln konnten nicht gespeichert werden.'); }
  finally { busy.value = false; }
}
watch(form, () => {
  preview.value = undefined;
  confirmed.value = false;
  notice.value = '';
  if (!conflict.value) error.value = '';
}, { deep: true, flush: 'sync' });

function canLeave() { return !dirty.value || window.confirm('Ungespeicherte Änderungen verwerfen?'); }
function unload(event: BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = ''; }
}
onBeforeRouteLeave(canLeave);
onMounted(() => {
  window.addEventListener('beforeunload', unload);
  load();
});
onBeforeUnmount(() => window.removeEventListener('beforeunload', unload));
</script>

<template>
  <div class="workspace-page budget-page">
    <WorkspacePageHeader>
      <div class="spread">
        <div>
          <div class="row">
            <h1 class="page-title">Budgetampel</h1>
            <span v-if="saved" class="version" :class="{ active: monitoringActive(saved) }">
              {{ monitoringActive(saved) ? 'Aktiv' : 'Inaktiv' }} · V{{ saved.revision }}
            </span>
            <span v-if="dirty" class="pending">Geändert</span>
          </div>
          <p class="page-description">Vereinsweite Regeln für Ausgabenbudgets</p>
        </div>
        <div v-if="form && !preview && !help" class="row">
          <button type="button" class="link help-button" aria-label="Hilfe zur Budgetampel" :disabled="busy" @click="help = true; focusHeading()">
            <AppIcon name="help" />
          </button>
          <label class="row master">
            <input v-model="form.enabled" type="checkbox" class="switch" role="switch" :disabled="busy">
            Vereinsweit aktiv
          </label>
        </div>
      </div>
    </WorkspacePageHeader>

    <p v-if="error" role="alert" class="error-box spread">
      {{ error }}
      <button v-if="!form || conflict" class="secondary-button" :disabled="busy" @click="load">Neu laden</button>
    </p>
    <p v-if="notice" role="status" class="success row"><AppIcon name="checked" />{{ notice }}</p>
    <p v-if="!form && busy" role="status">Die Regeln werden geladen …</p>

    <section v-if="form && saved && proposal" class="surface-card">
      <div v-if="help" class="panel">
        <div class="spread">
          <h2 ref="heading" tabindex="-1">Wie greift die Budgetampel?</h2>
          <button class="link" @click="back"><AppIcon name="arrow" class="back" />Zurück</button>
        </div>
        <div class="topic">
          <AppIcon name="signal" />
          <div><strong>Welche Stufe zählt?</strong>
            <p>Zur Belastung zählen bezahlte Ausgaben und offene Eingangsrechnungen. Jede Stufe gilt ab ihrem Grenzwert. Die höchste erreichte aktive Stufe zählt. Bei einem Ausgabenplan von 0 € gilt nur die feste Sperrgrenze.</p>
          </div>
        </div>
        <div class="topic">
          <AppIcon name="mail" />
          <div><strong>Gelb und Orange</strong>
            <p>Hinweise gehen je Budget gebündelt an {{ boardName }}. Sie erscheinen in der nächsten E-Mail oder zum eingestellten Informationstermin.</p>
          </div>
        </div>
        <div class="topic">
          <AppIcon name="lock" />
          <div><strong>Rot und Budgets mit 0 € Plan</strong>
            <p>Bei einer neuen Sperre erhalten Budgetverantwortliche und {{ boardName }} eine verpflichtende Meldung. Die Zahlung braucht eine zusätzliche Freigabe durch das Gremium. Ohne Rot entfallen beide Sperrgrenzen.</p>
          </div>
        </div>
        <div class="topic">
          <AppIcon name="shield" />
          <div><strong>Änderungen und Ausnahmen</strong>
            <p>Administration und Kasse können die Regeln ändern. Sind alle Stufen aus, ist die Ampel inaktiv. Die Werte bleiben erhalten. Die regulären Rechnungsfreigaben und die Regeln für vorläufige Haushalte gelten weiter.</p>
          </div>
        </div>
      </div>

      <form v-else-if="preview" @submit.prevent="save">
        <div class="panel">
          <div class="spread">
            <h2 ref="heading" tabindex="-1">Auswirkungen prüfen</h2>
            <button type="button" class="link" :disabled="busy" @click="back"><AppIcon name="arrow" class="back" />Zurück zu den Regeln</button>
          </div>
          <div class="summary">
            <div class="comparison">
              <strong>Änderungen gegenüber V{{ saved.revision }}</strong>
              <span v-if="!dirty">Die Regeln sind unverändert.</span>
              <div v-for="change in changes" :key="change.label" class="spread">
                <span>{{ change.label }}</span><strong>{{ change.from }} → {{ change.to }}</strong>
              </div>
            </div>
            <div class="comparison">
              <strong>Vorschau für nicht archivierte Budgets</strong>
              <div class="counts">
                <div><b>{{ preview.affected }}</b>Wechsel der Stufe</div>
                <div><b>{{ preview.locked_before }} → {{ preview.locked_after }}</b>Gesperrte Budgets</div>
              </div>
            </div>
          </div>
          <template v-if="dirty">
            <p class="information"><AppIcon name="info" />Offene Vorgänge werden neu geprüft. Bestehende Einzelfreigaben müssen erneut bestätigt werden. Abgeschlossene Rechnungen und ihre signierten Prozesse bleiben unverändert.</p>
            <label class="form-field">Begründung der Änderung
              <textarea v-model="reason" rows="2" minlength="3" maxlength="1000" required :disabled="busy" placeholder="Warum ändern Sie die Regeln? (mindestens 3 Zeichen)" />
            </label>
            <label class="check"><input v-model="confirmed" type="checkbox" required :disabled="busy">Ich habe die Auswirkungen geprüft.</label>
          </template>
        </div>
        <footer v-if="dirty">
          <button type="submit" class="primary-button" :disabled="!canSave"><AppIcon name="check" />{{ busy ? 'Wird gespeichert …' : 'Regeln speichern' }}</button>
        </footer>
      </form>

      <form v-else @submit.prevent="review">
        <div class="panel">
          <div class="spread">
            <div class="row">
              <h2 ref="heading" tabindex="-1">Belastung in Prozent</h2>
              <HelpHint
                icon="info" label="Belastung in Prozent"
                text="Bezahlte Ausgaben und offene Eingangsrechnungen zählen zur Belastung. Es gilt die höchste aktive Stufe, deren Grenze erreicht ist. Mit den Pfeiltasten ändern Sie den Wert um einen Prozentpunkt, mit Umschalt um fünf." />
            </div>
            <span v-if="monitoringActive(form) && !percentError" class="instruction row">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2 12h20m-5-5 5 5-5 5M7 7l-5 5 5 5" /></svg>
              Grenzen ziehen oder Werte eingeben
            </span>
          </div>
          <AdminBudgetThresholdScale :policy="proposal" @change="moveHandle" />
          <div class="tiles">
            <div
              v-for="stage in monitoringStages" :key="stage.key" class="tile"
              :class="[stage.key, { inactive: !form.enabled || !form[stage.flag] }]">
              <label class="spread">
                <strong>{{ stage.title }}</strong>
                <input v-model="form[stage.flag]" type="checkbox" role="switch" class="switch" :aria-label="stage.color + ' aktiv'" :disabled="busy || !form.enabled">
              </label>
              <label class="spread number">
                {{ stage.color }} ab
                <span class="unit">
                  <input
                    v-model="form[stage.key]" type="text" inputmode="decimal" autocomplete="off"
                    :aria-label="stage.color + ' ab (%)'" :aria-invalid="invalidStage(proposal, stage.key)" :aria-describedby="percentError ? 'percent-error' : undefined"
                    :disabled="busy || ((!form.enabled || !form[stage.flag]) && !invalidStage(proposal, stage.key))">
                  <span aria-hidden="true">%</span>
                </span>
              </label>
              <small>{{ !form.enabled || !form[stage.flag] ? 'Diese Stufe wird übersprungen.' : hints[stage.key] }}</small>
            </div>
          </div>
          <p v-if="percentError" id="percent-error" role="alert" class="invalid">{{ percentError }}</p>
          <label class="spread zero" :class="{ inactive: !form.enabled || !form.red_enabled }">
            <span class="row">
              <span class="coin" aria-hidden="true">€</span>
              <span><strong>Budgets mit 0 € Plan</strong>
                <small>{{ form.enabled && form.red_enabled ? 'Feste Sperrgrenze ab' : 'Sperre ausgeschaltet' }}</small>
              </span>
            </span>
            <span class="unit">
              <input
                v-model="form.zero_limit" type="text" inputmode="decimal" autocomplete="off"
                aria-label="Sperrgrenze für Budgets mit 0 € Plan (EUR)" :aria-invalid="!proposal.zero_limit"
                :aria-describedby="!proposal.zero_limit ? 'zero-error' : undefined"
                :disabled="busy || ((!form.enabled || !form.red_enabled) && !!proposal.zero_limit)">
              <span aria-hidden="true">€</span>
            </span>
          </label>
          <p v-if="!proposal.zero_limit" id="zero-error" role="alert" class="invalid">Geben Sie einen positiven Eurobetrag mit höchstens 16 Vor- und zwei Nachkommastellen ein.</p>
          <p v-if="inactiveHint" role="status" class="information"><AppIcon name="info" />{{ inactiveHint }}</p>
        </div>
        <footer>
          <button type="button" class="link mail" :disabled="busy" @click="help = true; focusHeading()"><AppIcon name="mail" />Benachrichtigungen</button>
          <button v-if="dirty" type="button" class="link" :disabled="busy" @click="conflict ? load() : reset(saved)">Verwerfen</button>
          <button type="submit" class="primary-button" :disabled="busy || !valid || conflict">
            {{ busy ? 'Wird geprüft …' : 'Auswirkungen prüfen' }}<AppIcon name="arrow" />
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.budget-page { color:var(--text); font-size:14px; line-height:1.55; overflow-wrap:anywhere; container-type:inline-size }
.budget-page :deep(.yellow) { --stage:#f4c740 }
.budget-page :deep(.orange) { --stage:#ed8839 }
.budget-page :deep(.red) { --stage:#d54556 }
.surface-card { --pad:clamp(18px,2.4cqi,32px) }
.panel { display:grid; grid-template-columns:minmax(0,1fr); gap:18px; padding:var(--pad) }
.row,.spread,footer,.link,.version,.information,.check,.topic { display:flex; align-items:center; gap:10px }
.row,.spread,footer { flex-wrap:wrap }
.spread { justify-content:space-between }
h2 { color:var(--heading); margin:0; font-size:21px; line-height:1.3; letter-spacing:-.02em; outline:none }
p { margin:0 }
.page-description { margin-top:5px }
small,.pending,.instruction,.number,.counts { color:var(--muted); font-size:13px }
small { display:block; font-size:12.5px; line-height:1.55 }
.version { padding:4px 11px; gap:7px; color:var(--muted); background:var(--surface-subtle); border:1px solid var(--line); font-size:12px; font-weight:600; border-radius:20px }
.version::before { content:""; width:7px; height:7px; border-radius:50%; background:currentColor }
.version.active { color:var(--success-text); background:var(--success-bg); border-color:var(--success-line) }
.master,.tile label:first-child { cursor:pointer; min-height:32px }
.master { font-weight:600; font-size:13px }
input.switch { cursor:pointer; appearance:none; -webkit-appearance:none; padding:3px; width:38px; height:22px; background:var(--muted); border:0; border-radius:20px; margin:0; flex:none }
.switch::before { content:""; display:block; width:16px; height:16px; border-radius:50%; background:var(--surface); box-shadow:0 1px 3px #16233040 }
.switch:checked { background:var(--accent) }
.switch:checked::before { transform:translateX(16px); background:var(--on-accent) }
.switch:disabled,button:disabled { opacity:.55; cursor:default }
:is(input,button,textarea):focus-visible { outline:2px solid var(--accent-text); outline-offset:3px }
button svg,.information svg,.success svg,.instruction svg { width:17px; height:17px; flex:none }
button { font-size:13px; font-weight:600 }
.link { padding:4px 0; min-height:40px; background:none; border:none; color:var(--accent-text); gap:7px }
.link:hover { text-decoration:underline; text-underline-offset:4px }
.help-button { color:var(--muted); justify-content:center; width:34px }
.help-button svg { width:21px; height:21px }
.help-button:hover { color:var(--accent-text) }
.tiles,.summary,.counts { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:16px }
.tile { display:grid; grid-template-columns:minmax(0,1fr); grid-template-rows:auto auto 1fr; gap:12px; padding:clamp(14px,1.5cqi,22px); border:1px solid var(--line); border-radius:11px; box-shadow:inset 0 3px var(--stage) }
.tile strong { display:flex; align-items:center; gap:9px }
.tile strong::before { content:""; width:10px; height:10px; flex:none; border-radius:50%; background:var(--stage) }
.budget-page .inactive { --stage:var(--line); color:var(--muted) }
.number { font-weight:500; flex-wrap:nowrap; white-space:nowrap }
.unit { position:relative; font-size:14px; font-weight:500; width:130px; max-width:100%; min-width:0 }
.unit input { width:100%; min-width:0; height:44px; padding:0 32px 0 10px; border-radius:8px; border:1px solid var(--field-border); text-align:right; color:var(--text); background:var(--surface); font-variant-numeric:tabular-nums }
.unit input:disabled { background:var(--surface-subtle); border-color:var(--line); color:var(--muted) }
.unit input[aria-invalid=true] { border-color:var(--danger-text) }
.unit span { position:absolute; right:12px; top:50%; transform:translateY(-50%); pointer-events:none; color:var(--muted); font-size:13px }
.zero,.comparison { background:var(--surface-subtle); padding:14px 18px; border-radius:10px }
.zero .row { flex-wrap:nowrap; gap:14px }
.coin,.topic svg { display:grid; place-items:center; width:36px; height:36px; border-radius:9px; color:var(--accent-text); background:var(--accent-soft); font-size:20px; font-weight:600; flex:none }
footer { justify-content:flex-end; padding:14px var(--pad); border-top:1px solid var(--line); gap:12px 22px }
.mail { margin-right:auto }
.invalid { font-size:13px; color:var(--danger-text) }
.information,.success,.check { font-size:13px; align-items:flex-start }
.information,.success { padding:12px 16px; border-radius:9px; background:var(--info-bg); color:var(--info-text) }
.information svg,.success svg { margin-top:2px }
.success { background:var(--success-bg); color:var(--success-text) }
.success,.error-box { margin-bottom:18px }
.back { transform:rotate(180deg) }
.topic { align-items:flex-start; padding-top:18px; border-top:1px solid var(--line); gap:16px }
.topic svg { padding:8px }
.topic p { color:var(--muted); margin-top:4px; max-width:90ch; font-size:13px }
.summary,.counts { grid-template-columns:repeat(2,minmax(0,1fr)) }
.comparison { display:grid; align-content:start; gap:10px; font-size:13px; padding:20px; font-variant-numeric:tabular-nums }
.comparison .spread { gap:3px 12px }
.counts b { display:block; color:var(--heading); font-size:22px; font-weight:600 }
textarea { font-size:14px; resize:vertical }
.check input { margin-top:2px; flex:none }
@container (max-width:820px) {
  .tiles { gap:10px }
  .tile { padding:12px }
  .tile strong { font-size:13px; gap:6px }
  .unit { width:108px }
  .tile .spread { gap:6px }
}
@container (max-width:630px) {
  .tiles,.summary { grid-template-columns:minmax(0,1fr) }
  .tile { gap:9px; padding:12px 16px }
  .tile strong { font-size:14px }
  .panel { gap:14px }
  .spread { gap:6px }
  .unit { width:130px }
  .zero { padding:14px 16px }
  .instruction { font-size:12px }
  h2 { font-size:18px }
}
@container (max-width:490px) {
  .surface-card { --pad:14px }
  .zero .unit { margin-left:auto }
  footer { gap:6px 12px; flex-wrap:wrap }
  .primary-button { width:100% }
  .comparison { padding:14px }
  .counts { gap:8px; font-size:12px }
  .counts b { font-size:18px }
  .tile { padding:12px }
  .unit input { font-size:16px }
}
@media (forced-colors:active) {
  input.switch { appearance:auto }
  .switch::before { display:none }
}
</style>

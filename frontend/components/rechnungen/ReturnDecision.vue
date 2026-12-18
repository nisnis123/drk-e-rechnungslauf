<script setup lang="ts">
import type { InvoiceBalance, ReturnReview } from '~/types/invoiceCorrection';
import { invoiceDate } from '~/utils/invoiceDisplay';
import { cents, euros } from '~/services/bankImport';
import { documentError } from '~/services/outgoingDocument';

interface Reminder {
  recipient: string | null;
  subject: string;
  body: string;
  unavailable?: string;
  local_mailpit: boolean;
  attachment_options: { primary: string[]; additional: string[] };
}
const props = defineProps<{
  invoiceId: string; invoiceNumber: string; version: number;
  review: ReturnReview; balance: InvoiceBalance; pause: string;
}>();
const emit = defineEmits<{ saved: [] }>();
const passFee = ref<boolean | null>(null);
const fee = computed(() => cents(props.review.fee || '0'));
const open = computed(() => cents(props.balance.outstanding));
const ready = computed(() => !fee.value || passFee.value !== null);
const total = computed(() => open.value + (passFee.value ? fee.value : 0));
const dialog = ref<'remind' | 'stop'>();
const draft = ref<Reminder>();
const note = ref('');
const extra = ref(true);
const manual = ref(false);
const evidence = ref('');
const error = ref('');
const busy = ref(false);
const group = useId();
const result = computed(() => ({
  remind: {
    queued: 'Zahlungserinnerung im Postausgang', sent: 'Zahlungserinnerung versendet',
    cancelled: 'Versand der Erinnerung zurückgenommen', manual: 'Anderweitiger Versand dokumentiert',
  }[props.review.delivery || 'queued'], stop: 'Vorgang eingestellt',
  replace: 'Rechnung ersetzt', settled: 'Erneut bezahlt'
})[props.review.decision || 'settled']);
function close() {
  if (busy.value) return;
  dialog.value = undefined;
  error.value = '';
}
async function submit(action: 'preview' | 'remind' | 'stop' | 'settled') {
  if (busy.value || (!ready.value && action !== 'settled')) return;
  busy.value = true;
  error.value = '';
  try {
    const mail = action === 'remind' && draft.value ? {
      subject: draft.value.subject, body: draft.value.body, include_additional_file: extra.value,
    } : undefined;
    const response = await $fetch<Reminder>('/api/v1/invoice-corrections/invoice/' + props.invoiceId + '/return-decision', {
      method: 'POST', body: { action, version: props.version, confirmed: action !== 'preview',
        pass_fee: passFee.value, mail, manual: action === 'remind' && manual.value,
        note: action === 'stop' ? note.value.trim() : manual.value ? evidence.value.trim() : '' },
    });
    if (action === 'preview') {
      draft.value = response;
      manual.value = !!response.unavailable;
      extra.value = true;
      dialog.value = 'remind';
    } else {
      dialog.value = undefined;
      emit('saved');
    }
  } catch (e) { error.value = documentError(e); }
  finally { busy.value = false; }
}
function revise() {
  if (!ready.value || !props.review.can_replace) return;
  return navigateTo({ path: '/rechnungen/NeueRechnung', query: {
    rueckbuchung: props.invoiceId, version: String(props.version), gebuehr: passFee.value ? 'ja' : 'nein',
  } });
}
</script>

<template>
  <section class="return-choice" aria-label="Rückbuchung">
    <div class="summary">
      <span class="mark"><AppIcon name="undo" /></span>
      <div>
        <h3>{{ review.pending ? 'Rückbuchung' : result }}</h3>
        <p>Rückgabe vom {{ invoiceDate(review.day) }}
          <template v-if="!review.pending && Number(review.passed)"> · {{ euros(cents(review.passed!)) }} Gebühr weiterberechnet</template>
        </p>
      </div>
      <div v-if="review.pending" class="total" aria-live="polite">
        <p>{{ passFee ? euros(open) + ' + ' + euros(fee) : 'Offen' }}</p>
        <strong>{{ euros(total) }}</strong>
      </div>
    </div>
    <template v-if="!review.pending">
      <NuxtLink v-if="review.replacement_id" :to="'/rechnungen/RechnungsDetails?id=' + review.replacement_id">Ersatzrechnung {{ review.replacement_number }} öffnen</NuxtLink>
      <p v-if="pause && review.decision === 'remind'">Weitere Mahnungen sind ab {{ invoiceDate(pause) }} möglich.</p>
    </template>
    <p v-else-if="!review.allowed.length">Die Kasse oder die zuständigen Budgetverantwortlichen entscheiden über das weitere Vorgehen.</p>
    <template v-else-if="!open">
      <p>Es ist kein Rechnungsbetrag mehr offen. Es wird keine weitere Gebühr erhoben.</p>
      <button class="secondary-button" type="button" :disabled="busy" @click="submit('settled')">Rückbuchung abschließen</button>
    </template>
    <template v-else>
      <fieldset v-if="fee" :disabled="busy">
        <legend>Wer trägt die Bankgebühr von {{ euros(fee) }}?</legend>
        <div class="options">
          <label v-for="option in [false, true]" :key="String(option)" :class="{ selected: passFee === option }">
            <input v-model="passFee" type="radio" :name="group" :value="option" @change="error = ''">
            {{ option ? 'Weiterberechnen' : 'Selbst übernehmen' }}
          </label>
        </div>
      </fieldset>
      <div>
        <h4>Wie geht es weiter?</h4>
        <div class="paths">
          <button type="button" :disabled="busy || !ready" @click="submit('preview')">
            <AppIcon name="mail" /><span>{{ busy && !dialog ? 'Vorschau wird geladen …' : 'Zahlungserinnerung' }}<small>Original mit Nachricht senden</small></span>
          </button>
          <button type="button" :disabled="busy || !ready || !review.can_replace" @click="revise">
            <AppIcon name="edit" /><span>Überarbeiten<small>Neue Rechnung vorbereiten</small></span>
          </button>
          <button type="button" :disabled="busy || !ready" @click="dialog = 'stop'; error = ''">
            <AppIcon name="archive" /><span>Vorgang einstellen<small>{{ passFee ? 'Auf Betrag und Gebühr verzichten' : 'Ohne Versand abschließen' }}</small></span>
          </button>
        </div>
      </div>
      <p v-if="!review.can_replace">Für die Neuausstellung werden die Rechnungsdaten und ein Beleg ohne verbleibende Zahlungen oder Korrekturen benötigt.</p>
      <p v-if="!ready" role="status">Bitte zuerst die Gebühr zuordnen. Mahnungen pausieren bis zur Entscheidung.</p>
    </template>
    <p v-if="error && !dialog" class="error-box" role="alert">{{ error }}</p>
  </section>

  <RechnungenInvoiceWorkflowDialog
    v-if="dialog" :invoice-number="invoiceNumber" :busy="busy"
    :title="dialog === 'stop' ? 'Vorgang einstellen?' : 'Erinnerung prüfen'" @close="close">
    <form class="return-form" @submit.prevent="submit(dialog === 'stop' ? 'stop' : 'remind')">
      <template v-if="dialog === 'stop'">
        <p>Die offene Forderung von <strong>{{ euros(open) }}</strong> wird intern geschlossen.
          <template v-if="Number(balance.paid)">Bereits erhaltene {{ euros(cents(balance.paid)) }} bleiben verbucht.</template>
          <template v-if="fee">Die Bankgebühr von {{ euros(fee) }} bleibt bei uns.</template>
          Es wird keine Stornorechnung oder Nachricht versendet. Der bisherige Verlauf bleibt erhalten.</p>
        <label class="form-field">Begründung (optional)<textarea v-model="note" rows="2" maxlength="500" /></label>
      </template>
      <template v-else-if="draft">
        <div class="mail-summary"><span>{{ manual ? 'Anderweitiger Versand' : 'An ' + draft.recipient }}</span><strong>{{ euros(total) }}</strong></div>
        <p v-if="draft.local_mailpit && !manual" class="subtle">Lokaler Testversand über Mailpit</p>
        <label class="form-field">Betreff<input v-model="draft.subject" required maxlength="200"></label>
        <label class="form-field">Nachricht<textarea v-model="draft.body" required rows="12" maxlength="10000" /></label>
        <div class="files">
          <span>{{ draft.attachment_options.primary.join(' · ') }}</span>
          <label v-if="draft.attachment_options.additional.length"><input v-model="extra" type="checkbox"> Zusätzlich {{ draft.attachment_options.additional.join(' · ') }}</label>
        </div>
        <p v-if="passFee" class="subtle">Die Gebühr von {{ euros(fee) }} kommt zum offenen Betrag hinzu. Die Originaldateien bleiben unverändert.</p>
        <p v-if="draft.unavailable" role="status">{{ draft.unavailable }}</p>
        <label v-else class="manual"><input v-model="manual" type="checkbox"> Bereits anderweitig versendet</label>
        <label v-if="manual" class="form-field">Versandnachweis
          <input v-model="evidence" required minlength="10" maxlength="500" placeholder="Versandweg und Datum">
          <small>Nur bereits erfolgten Versand bestätigen. Die App verschickt keine E-Mail.</small>
        </label>
      </template>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      <footer>
        <button type="button" class="secondary-button" :disabled="busy" @click="close">Zurück</button>
        <button v-if="dialog === 'stop'" type="submit" class="primary-button stop" :disabled="busy">Endgültig einstellen</button>
        <button v-else type="submit" class="primary-button" :disabled="busy || (manual ? evidence.trim().length < 10 : !!draft?.unavailable) || !draft?.body.trim() || !draft.subject.trim()">{{ manual ? 'Versand dokumentieren' : 'Erinnerung senden' }}</button>
      </footer>
    </form>
  </RechnungenInvoiceWorkflowDialog>
</template>

<style scoped>
.return-choice,.return-form{display:grid;min-width:0;gap:16px;font-size:13px;line-height:1.55}
.return-choice{padding:18px 22px;border-bottom:1px solid var(--line);background:var(--surface-subtle)}
.summary,.options,.mail-summary,footer,.files label,.options label,.paths button{display:flex;align-items:center;gap:10px}
.summary h3,h4,legend{font:inherit;font-weight:650;color:var(--heading);margin:0;padding:0}
.summary h3{font-size:15px}.summary .total p{font-variant-numeric:tabular-nums}.summary{flex-wrap:wrap}.mark{display:grid;place-items:center;width:34px;height:34px;border-radius:10px;background:var(--warning-bg);color:var(--warning-text)}
svg{width:18px;height:18px;flex:none}.summary .total{margin-left:auto;text-align:right}.total strong{font-size:17px;font-variant-numeric:tabular-nums}
.return-choice p:not(.error-box),.paths small{display:block;color:var(--muted);font-size:12px;margin:0;font-weight:400}
fieldset{border:0;min-width:0;padding:0;margin:0}.options,.paths{margin-top:7px;gap:8px}.options{flex-wrap:wrap}
.options label,.paths button{padding:10px 12px;border:1px solid var(--line);border-radius:9px;background:var(--surface);color:var(--text);cursor:pointer;font:inherit}
.options label{min-height:40px;padding-block:6px;gap:7px}.manual input,.options input,.files input{width:16px;height:16px;margin:0;accent-color:var(--accent);flex:none}
.paths{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))}.paths button{text-align:left;font-weight:600;line-height:1.5;min-height:64px}
.paths svg{color:var(--accent-text)}.paths button:last-child svg{color:var(--muted)}
.paths button:disabled{opacity:.6;cursor:default}.paths button:enabled:hover,.options label:hover,.options label:focus-within,.options .selected{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 6%,var(--surface))}
.manual{display:flex;align-items:center;gap:7px}.files{display:grid;gap:8px;font-size:12px;overflow-wrap:anywhere}.mail-summary,footer{justify-content:space-between;flex-wrap:wrap}.mail-summary strong{font-size:16px}
.stop{background:var(--danger-text);color:var(--surface);border-color:var(--danger-text)}
footer{position:sticky;bottom:-24px;z-index:1;margin:0 -24px -24px;padding:14px 24px;border-top:1px solid var(--line);background:var(--surface)}
@media(max-width:600px){footer{bottom:-16px;margin:0 -16px -16px;padding:12px 16px}}
.return-form textarea{resize:vertical;line-height:1.5}.return-form :is(input,textarea){scroll-margin-bottom:90px}.return-form p{margin:0}
@container invoice-workflow (max-width: 685px){.paths{grid-template-columns:1fr}.paths button{min-height:54px}.return-choice{padding:16px}}
@container invoice-workflow (max-width: 395px){.options label{flex:1 0 100%}.mark{display:none}.summary .total{text-align:left;margin:0}}
</style>

<template>
  <section class="surface-card mail-settings">
    <h2 class="section-title">{{ admin ? 'Versandregeln' : 'Meine E-Mail-Benachrichtigungen' }}</h2>
    <p v-if="admin">Legen Sie für jede interne Mail-Art das Intervall fest. Persönliche Abweichungen sind nur bei freigegebenen Informationen möglich. Wichtige Informationen können Nutzer zeitlich anpassen, aber nicht abschalten.</p>
    <p v-else>Für freigegebene Informationen können Sie das Intervall selbst wählen. Ohne eigene Auswahl gilt die Vorgabe der Administration. Wichtige Informationen können Sie nicht abschalten.</p>
    <p class="subtle">Die Kasse erhält offene Aufgaben, Erinnerungen, Versandinformationen und angekündigte Lastschriften gesammelt um 17:00 Uhr deutscher Zeit. Die Übersicht enthält direkte Links zu den Vorgängen. Rechnungen und Zahlungserinnerungen an Kunden werden weiterhin direkt versandt.</p>
    <p class="subtle">Für die übrigen täglichen und wöchentlichen Mails gilt 16:00 Uhr Serverzeit. Wöchentliche Mails kommen samstags. Posteingangserinnerungen gehen bei diesen Intervallen um 10:00 Uhr an das Sekretariat und um 16:00 Uhr an {{ boardName }}. Wer beide Funktionen hat, erhält diese Übersicht einmal um 10:00 Uhr.</p>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="!state && busy" role="status">Einstellungen werden geladen …</p>
    <form v-if="state" @submit.prevent="save">
      <div class="mail-table-wrap">
        <table class="mail-table">
          <caption class="sr-only">Intervalle der internen E-Mails</caption>
          <thead><tr><th scope="col">Mail-Art</th><th scope="col">{{ admin ? 'Standardintervall' : 'Mein Intervall' }}</th><th v-if="admin" scope="col">Persönliche Auswahl</th></tr></thead>
          <tbody><tr v-for="item in state.types" :key="item.kind">
            <th scope="row"><strong>{{ item.label }}</strong><span v-if="item.important" class="important">Wichtig</span><small>{{ item.description }}</small></th>
            <td v-if="admin"><span v-if="item.fixed_interval">{{ intervalsFor(item)[item.interval] }}</span><select v-else v-model="item.interval" :disabled="busy" :aria-label="`Intervall für ${item.label}`"><option v-for="(label, key) in intervalsFor(item)" :key="key" :value="key">{{ label }}</option></select></td>
            <td v-else>
              <select v-if="item.user_overridable && item.interval !== 'never'" v-model="item.override" :disabled="busy" :aria-label="`Mein Intervall für ${item.label}`">
                <option :value="null">Vorgabe: {{ intervalsFor(item)[item.interval] }}</option>
                <option v-for="(label, key) in personalIntervals(item)" :key="key" :value="key">{{ label }}</option>
              </select>
              <span v-else>{{ intervalsFor(item)[item.interval] }}<small>Von der Administration festgelegt</small></span>
            </td>
            <td v-if="admin"><label v-if="item.personal" class="allow-personal"><input v-model="item.user_overridable" type="checkbox" :disabled="busy"><span>Erlauben<small v-if="item.important">„Nie“ bleibt gesperrt</small></span></label><span v-else class="subtle">Aufgabe – zentrale Vorgabe</span></td>
          </tr></tbody>
        </table>
      </div>
      <div class="actions"><button class="primary-button" :disabled="busy">{{ busy ? 'Bitte warten …' : 'Einstellungen speichern' }}</button><button type="button" class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></div>
    </form>
    <button v-else-if="!busy" class="secondary-button" @click="perform(load)">Erneut laden</button>
  </section>
</template>
<script setup lang="ts">
const boardName = useBoardName();
const props = withDefaults(defineProps<{ admin?: boolean }>(), { admin: false });
interface MailType { kind: string; label: string; description: string; personal: boolean; important: boolean; fixed_interval: boolean; treasury_daily?: boolean; interval: string; user_overridable: boolean; override: string | null }
interface Settings { revision: number; policy_revision?: number; intervals: Record<string, string>; types: MailType[] }
const state = ref<Settings | null>(null); const busy = ref(false); const error = ref(''); const notice = ref('');
const base = computed(() => props.admin ? '/api/v1/admin/notifications' : '/api/v1/users/me/notifications');
function intervalsFor(item: MailType): Record<string, string> {
  const intervals = state.value!.intervals;
  return item.treasury_daily ? { daily: 'Täglich um 17:00 Uhr', never: intervals.never ?? 'Nie' } : intervals;
}
function personalIntervals(item: MailType) { return Object.fromEntries(Object.entries(intervalsFor(item)).filter(([key]) => key !== 'never' || !item.important)); }
function set(value: Settings) {
  value.types.forEach(item => { if (!item.user_overridable || item.interval === 'never' || (item.important && item.override === 'never')) item.override = null; });
  state.value = value;
}
async function load() { set(await $fetch<Settings>(base.value)); }
async function perform(work: () => Promise<void>) {
  busy.value = true; error.value = ''; notice.value = '';
  try { await work(); } catch (e) { const detail = (e as { data?: { detail?: unknown } }).data?.detail; error.value = typeof detail === 'string' ? detail : 'Die Einstellungen konnten nicht gespeichert oder geladen werden. Bitte erneut laden.'; } finally { busy.value = false; }
}
function save() { return perform(async () => {
  if (!state.value) return;
  const body = props.admin
    ? { revision: state.value.revision, policies: Object.fromEntries(state.value.types.map(item => [item.kind, { interval: item.interval, user_overridable: item.user_overridable }])) }
    : { revision: state.value.revision, policy_revision: state.value.policy_revision, intervals: Object.fromEntries(state.value.types.filter(item => item.override && item.user_overridable && item.interval !== 'never').map(item => [item.kind, item.override])) };
  set(await $fetch<Settings>(base.value, { method: 'PUT', body, retry: 0 })); notice.value = 'Benachrichtigungseinstellungen gespeichert.';
}); }
onMounted(() => perform(load));
</script>
<style scoped>
.mail-settings{padding:clamp(18px,4vw,32px);margin-bottom:22px}.mail-settings>p{line-height:1.65;margin:14px 0}.mail-table-wrap{overflow-x:auto;margin:24px 0}.mail-table{width:100%;border-collapse:collapse;text-align:left}.mail-table th,.mail-table td{padding:16px 12px;border-bottom:1px solid var(--line);vertical-align:top}.mail-table thead th{font-size:12px;color:var(--muted)}.mail-table tbody th{font-weight:400;min-width:230px;max-width:450px}.mail-table strong{font-size:14px}.mail-table small{display:block;font-size:12px;font-weight:400;line-height:1.6;color:var(--muted);margin-top:6px}.mail-table select{padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--text);min-width:180px;max-width:260px}.important{display:inline-block;font-size:10px;margin-left:8px;padding:3px 6px;border:1px solid var(--line);border-radius:4px}.allow-personal{display:flex;gap:10px;align-items:start;font-size:13px;min-width:140px}.allow-personal input{width:18px;height:18px;margin-top:2px}.actions{display:flex;flex-wrap:wrap;gap:12px}.notice{padding:14px;background:var(--surface-subtle);color:var(--success-text);border-radius:8px}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
@media(max-width:600px){.actions>*{width:100%}}
</style>

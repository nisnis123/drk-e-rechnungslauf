<template>
  <div class="workspace-page dashboard-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Ihr Arbeitsplatz</p><h1 class="page-title">Guten Tag{{ user?.firstName ? `, ${user.firstName}` : '' }}.</h1></div>
      <template #description><p class="page-description">Das steht als Nächstes an.</p></template>
      <template #actions>
        <div v-if="can('invoice.write')" class="dashboard-actions">
          <NuxtLink v-if="can('bank.import')" to="/budget/bankimport" class="primary-button"><AppIcon name="upload" /> Kontoauszug hochladen</NuxtLink>
          <NuxtLink to="/rechnungen/NeueRechnung" class="secondary-button"><AppIcon name="send" /> Rechnung schreiben</NuxtLink>
          <NuxtLink to="/rechnungen/EingangErfassen" class="secondary-button"><AppIcon name="plus" /> Eingang erfassen</NuxtLink>
        </div>
      </template>
    </WorkspacePageHeader>
    <LoadingState v-if="pending && !data" label="Ihr Arbeitsplatz wird geladen …" />
    <div v-if="error" class="error-box" role="alert">
      Die Übersicht konnte nicht geladen werden.
      <button class="secondary-button" @click="refresh()">Erneut versuchen</button>
      <button v-if="query.unit_id !== undefined" class="secondary-button" @click="setFilters({ unit_id: undefined, unit_page: 1 })">Ohne Leitungsauswahl anzeigen</button>
    </div>
    <div v-if="data && !error" class="dashboard-sections" :aria-busy="pending">
      <section v-if="data.process_ready === false || data.mailbox_configured === false" class="surface-card setup-notice" aria-label="Einrichtung">
        <AppIcon name="settings" /><div>
          <p v-if="data.process_ready === false"><NuxtLink to="/administration/prozesse">Rechnungsprozess prüfen und signieren <span aria-hidden="true">→</span></NuxtLink></p>
          <p v-if="data.mailbox_configured === false"><NuxtLink to="/administration/postfach">Rechnungspostfach einrichten <span aria-hidden="true">→</span></NuxtLink></p>
        </div>
      </section>
      <section v-if="data.tasks" class="surface-card dashboard-section tasks-section" aria-labelledby="tasks-title">
        <header class="section-heading">
          <AppIcon name="user" class="section-icon" /><div>
            <div class="title-line"><h2 id="tasks-title">Meine Vorgänge</h2><span class="count-badge">{{ data.tasks.counts.all || 0 }} Aufgaben</span></div>
            <p>Diese Rechnungen warten auf Ihren nächsten Schritt.</p>
          </div>
        </header>
        <div v-if="data.tasks.counts.all" class="queue-controls">
          <div class="queue-filters" aria-label="Eigene Aufgaben filtern">
            <button
v-for="filter in taskFilters" :key="filter.key" :aria-pressed="query.task_filter === filter.key"
              :disabled="pending" @click="setTaskFilter(filter.key)">{{ filter.label }} <span>{{ data.tasks.counts[filter.key] || 0 }}</span></button>
          </div>
          <span class="sort-hint"><AppIcon name="clock" /> Nach Fälligkeit</span>
        </div>
        <WorkspaceInvoiceList
          v-if="data.tasks.items.length" :invoices="data.tasks.items" mode="tasks"
          :filters="{ task_filter: query.task_filter, task_page: query.task_page }" />
        <div v-else class="empty-state compact-empty"><AppIcon name="check" /><strong>{{ query.task_filter === 'all' ? 'Aktuell ist nichts zu erledigen.' : 'Keine Aufgaben in diesem Bereich.' }}</strong><p>Neue Aufgaben erscheinen hier, sobald Sie an der Reihe sind.</p></div>
        <p v-if="data.tasks.counts.all" class="section-note"><AppIcon name="check" /> Nur unmittelbar zuständige Vorgänge. Die Bearbeitung erfolgt in der Rechnungsansicht.</p>
        <WorkspacePagination :page="data.tasks.page" :pages="data.tasks.pages" :disabled="pending" label="Eigene Aufgaben" @change="setFilters({ task_page: $event })" />
      </section>
      <section v-if="data.outgoing_info" class="surface-card dashboard-section information-section" aria-labelledby="payments-title">
        <header class="section-heading">
          <AppIcon name="wallet" class="section-icon" /><div>
            <div class="title-line"><h2 id="payments-title">Meine Zahlungseingänge</h2><span class="badge">Zur Information</span></div>
            <p>Versandte Ausgangsrechnungen aus Ihrem Zuständigkeitsbereich – unabhängig von der Fälligkeit.</p>
          </div>
        </header>
        <div v-if="data.outgoing_info.counts.all" class="queue-controls">
          <div class="queue-filters" aria-label="Zahlungseingänge filtern">
            <button
v-for="filter in infoFilters" :key="filter.key" :aria-pressed="query.info_filter === filter.key"
              :disabled="pending" @click="setInfoFilter(filter.key)">{{ filter.label }} <span>{{ data.outgoing_info.counts[filter.key] || 0 }}</span></button>
          </div>
        </div>
        <WorkspaceInvoiceList
          v-if="data.outgoing_info.items.length" :invoices="data.outgoing_info.items" mode="info"
          :filters="{ info_filter: query.info_filter, info_page: query.info_page }" />
        <div v-else class="empty-state compact-empty"><AppIcon name="wallet" /><strong>{{ query.info_filter === 'paid' ? 'Keine Zahlungseingänge in den letzten 7 Tagen.' : 'Aktuell keine passenden Zahlungseingänge.' }}</strong><p>Versandte Rechnungen bleiben bis zum Zahlungseingang sichtbar, bezahlte noch 7 Tage danach.</p></div>
        <p v-if="data.outgoing_info.counts.all" class="section-note"><AppIcon name="info" /> Bezahlte Rechnungen bleiben ab dem dokumentierten Zahlungseingang 7 Tage sichtbar. Hier ist keine Aktion erforderlich.</p>
        <WorkspacePagination :page="data.outgoing_info.page" :pages="data.outgoing_info.pages" :disabled="pending" label="Zahlungseingänge" @change="setFilters({ info_page: $event })" />
      </section>
      <BudgetMonitoringNotices v-if="data.budget_notices?.length" :items="data.budget_notices" />
      <section v-if="data.direct_debit_info?.total" class="surface-card dashboard-section" aria-labelledby="debits-title">
        <header class="section-heading"><AppIcon name="wallet" class="section-icon" /><div><div class="title-line"><h2 id="debits-title">Angekündigte Lastschriften</h2><span class="badge">Zur Kenntnis</span></div><p>Freigegebene Eingangsrechnungen: Der Lieferant zieht automatisch ein. Keine Überweisung tätigen.</p></div></header>
        <WorkspaceInvoiceList :invoices="data.direct_debit_info.items" mode="leadership" :filters="{ debit_page: query.debit_page }" />
        <WorkspacePagination :page="data.direct_debit_info.page" :pages="data.direct_debit_info.pages" :disabled="pending" label="Lastschriften" @change="setFilters({ debit_page: $event })" />
      </section>
      <section v-if="data.leadership" class="dashboard-section leadership-section" aria-labelledby="leadership-title">
        <header class="section-heading">
          <AppIcon name="organization" class="section-icon" /><div>
            <div class="title-line"><h2 id="leadership-title">Vereinsüberblick</h2><span class="badge leadership-badge">Leitungssicht</span></div>
            <p>Aktuelle Vorgänge in Ihrem Zuständigkeitsbereich – zusätzlich zu Ihren eigenen Aufgaben.</p>
          </div>
          <button class="text-button" :disabled="pending" :aria-expanded="query.unit_id === 0" aria-controls="unit-invoices" @click="selectUnit(0)">Alle Vorgänge ansehen <AppIcon name="arrow" /></button>
        </header>
        <dl class="leadership-stats">
          <div><dt>Offene Vorgänge</dt><dd>{{ data.leadership.open }}</dd></div>
          <div><dt>Zahlungen offen</dt><dd>{{ data.leadership.payment }}</dd></div>
          <div :class="{ 'deadline-alert': data.leadership.overdue }"><dt>Frist überschritten</dt><dd>{{ data.leadership.overdue }}</dd></div>
        </dl>
        <div v-if="data.leadership.units.length" class="unit-list">
          <div class="unit-labels" aria-hidden="true"><span>In Bearbeitung bei</span><span>Prüfung</span><span>Freigabe</span><span>Versand</span><span>Zahlung</span><span>Fristen</span><span /></div>
          <button
v-for="unit in data.leadership.units" :key="unit.id" class="unit-row" :class="{ selected: query.unit_id === unit.id }"
            :aria-label="`${unit.name}: ${unit.open} offene Vorgänge, ${unit.review} in Prüfung, ${unit.approval} zur Freigabe, ${unit.send} zum Versand, ${unit.payment} Zahlungen offen, ${unit.overdue} Fristen überschritten`"
            :disabled="pending" :aria-expanded="query.unit_id === unit.id" aria-controls="unit-invoices" @click="selectUnit(unit.id)">
            <strong>{{ unit.name }}<small>{{ unit.open }} offene Vorgänge</small></strong>
            <span class="unit-stage"><small>Prüfung</small>{{ unit.review }}</span>
            <span class="unit-stage"><small>Freigabe</small>{{ unit.approval }}</span>
            <span class="unit-stage"><small>Versand</small>{{ unit.send }}</span>
            <span class="unit-stage"><small>Zahlung</small>{{ unit.payment }}</span>
            <span class="unit-deadline" :class="{ overdue: unit.overdue }"><AppIcon :name="unit.overdue ? 'clock' : 'check'" />{{ unit.overdue ? `${unit.overdue} überfällig` : 'Keine Überschreitung' }}</span>
            <AppIcon class="unit-chevron" name="chevron" />
          </button>
        </div>
        <p v-else class="empty-state">Aktuell keine offenen Vorgänge in Ihrem Leitungsbereich.</p>
        <section v-if="query.unit_id !== undefined" id="unit-invoices" class="unit-details surface-card" aria-labelledby="unit-invoices-title">
          <div class="unit-details-heading"><h3 id="unit-invoices-title">{{ selectedUnitName }}</h3><button class="icon-button" aria-label="Vorgangsliste schließen" @click="setFilters({ unit_id: undefined, unit_page: 1 })"><AppIcon name="close" /></button></div>
          <WorkspaceInvoiceList
            v-if="data.leadership.invoices.items.length" :invoices="data.leadership.invoices.items" mode="leadership"
            :filters="{ unit_id: query.unit_id, unit_page: query.unit_page }" />
          <p v-else class="empty-state">Keine offenen Vorgänge.</p>
          <WorkspacePagination :page="data.leadership.invoices.page" :pages="data.leadership.invoices.pages" :disabled="pending" label="Vorgänge im Leitungsbereich" @change="setFilters({ unit_page: $event })" />
        </section>
        <p class="section-note"><AppIcon name="info" /> Die Bearbeitung liegt bei den jeweiligen Referaten bzw. der Kasse. Eigene Freigaben finden Sie oben unter „Meine Vorgänge“.</p>
      </section>
      <section v-if="!data.tasks" class="surface-card empty-state"><strong>Ihr Konto ist eingerichtet.</strong><p>Ihre verfügbaren Arbeitsbereiche finden Sie im Menü. Finanzdaten erscheinen hier erst mit einer entsprechenden Berechtigung.</p><NuxtLink to="/profil" class="secondary-button">Mein Profil</NuxtLink></section>
    </div>
  </div>
</template>
<script setup lang="ts">
import { $fetch as fetchOverview } from 'ofetch';
import { workspaceFilters, workspaceQuery, type WorkspaceFilters, type TaskCategory, type WorkspaceOverview } from '~/utils/workspace';
definePageMeta({ middleware: ['auth'] });
const { user } = useAuth();
const { can } = useAccess();
const menu = useNavigationUpdates();
const api = useApi();
const route = useRoute();
const router = useRouter();
const query = computed(() => workspaceFilters(route.query));
function setFilters(changes: Partial<WorkspaceFilters>) {
  return router.replace({ query: workspaceQuery({ ...query.value, ...changes }) });
}
const { data, pending, error, refresh } = await useAsyncData('workspace-overview', () => api.get<WorkspaceOverview>('/api/v1/workspace', { ...query.value }), { watch: [query] });
watch(data, result => {
  if (result) menu.update({ tasks: result.tasks?.counts.all ?? 0 });
}, { immediate: true });

// A returning tab may have exchanged one task for another with the same total.
// In between, the existing menu poll is enough when the list is up to date.
let retryOverview = false;
function denyOverview(statusCode: number) {
  data.value = undefined;
  error.value = createError({ statusCode });
}
watch([menu.taskPoll, query], async ([poll, filters], [previous], onCleanup) => {
  if (!poll || poll === previous || pending.value) return;
  if (poll.kind === 'denied') return denyOverview(poll.status);
  if (poll.kind === 'counts' && !retryOverview && poll.tasks === data.value?.tasks?.counts.all) return;
  const controller = new AbortController();
  onCleanup(() => controller.abort());
  try {
    const result = await fetchOverview<WorkspaceOverview>('/api/v1/workspace/refresh', {
      query: { ...filters }, cache: 'no-store', retry: 0,
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]),
    });
    if (controller.signal.aborted) return;
    data.value = result;
    error.value = undefined;
    retryOverview = false;
  } catch (cause) {
    if (controller.signal.aborted) return;
    // Keep the last successful view during transient failures only.
    retryOverview = true;
    const status = (cause as { status?: number }).status;
    if (status === 401 || status === 403) denyOverview(status);
  }
});
const taskFilters = computed(() => [
  { key: 'all' as const, label: 'Alle' }, { key: 'review' as const, label: 'Prüfen' },
  { key: 'approval' as const, label: 'Freigeben' }, { key: 'send' as const, label: 'Versenden' },
  { key: 'payment' as const, label: 'Zahlungen' },
].filter(f => ['all', query.value.task_filter].includes(f.key) || (data.value?.tasks?.counts[f.key] || 0) > 0));
const infoFilters = [{ key: 'all', label: 'Alle' }, { key: 'waiting', label: 'Zahlung offen' }, { key: 'paid', label: 'Bezahlt · letzte 7 Tage' }] as const;
const selectedUnitName = computed(() => query.value.unit_id === 0 ? 'Alle offenen Vorgänge' : `In Bearbeitung bei: ${data.value?.leadership?.units.find(u => u.id === query.value.unit_id)?.name || 'Referat'}`);
function setTaskFilter(filter: TaskCategory | 'all') { setFilters({ task_page: 1, task_filter: filter }); }
function setInfoFilter(filter: 'all' | 'waiting' | 'paid') { setFilters({ info_page: 1, info_filter: filter }); }
function selectUnit(id: number) { setFilters({ unit_page: 1, unit_id: query.value.unit_id === id ? undefined : id }); }
</script>
<style scoped>
.dashboard-sections{display:grid;gap:24px;align-items:start}.dashboard-sections>section{grid-column:1/-1}.dashboard-actions{display:flex;gap:10px;flex-wrap:wrap;justify-content:flex-end}.dashboard-section{padding:24px;min-width:0}.section-heading{display:flex;align-items:flex-start;gap:14px;margin-bottom:22px}.section-heading>div{min-width:0}.section-icon{width:26px;height:26px;flex-shrink:0;margin-top:3px;color:var(--muted)}.title-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.title-line h2{font-size:21px;margin:0;letter-spacing:-.025em}.section-heading p{font-size:12px;line-height:1.6;color:var(--muted);margin:8px 0 0}.count-badge{padding:4px 9px;border-radius:12px;background:var(--accent-soft);color:var(--accent-text);font-size:11px;font-weight:650}.queue-controls{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:14px}.queue-filters{display:flex;gap:7px;flex-wrap:wrap}.queue-filters button{border:1px solid var(--line);background:var(--surface);color:var(--muted);padding:8px 12px;border-radius:8px;font-size:11px;display:flex;gap:8px;align-items:center}.queue-filters button[aria-pressed=true]{background:var(--accent-soft);color:var(--accent-text);border-color:var(--accent-text)}.queue-filters button>span{background:var(--surface-subtle);padding:2px 6px;border-radius:9px;font-variant-numeric:tabular-nums}.sort-hint{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--muted)}.sort-hint svg{width:15px;height:15px}.section-note{display:flex;align-items:flex-start;gap:8px;color:var(--muted);font-size:11px;line-height:1.7;margin:16px 0 0}.section-note>svg{width:16px;height:16px;flex-shrink:0;margin-top:1px}.information-section .queue-filters button[aria-pressed=true]{background:var(--surface-subtle);border-color:var(--muted);color:var(--text)}.compact-empty{padding:22px 16px}.leadership-section{background:var(--surface-subtle);border:1px solid var(--line);border-radius:13px;margin-top:12px;position:relative}.leadership-section:before{content:'';position:absolute;top:-19px;left:0;right:0;border-top:1px solid var(--line)}.leadership-section .section-heading{display:grid;grid-template-columns:26px minmax(0,1fr) auto}.leadership-badge{border:1px solid var(--line);background:var(--surface)}.text-button{display:inline-flex;align-items:center;gap:7px;border:0;background:none;color:var(--accent-text);font-size:11px;font-weight:600;margin-left:auto;flex-shrink:0;min-height:44px}.text-button svg{width:16px;height:16px}.leadership-stats{display:grid;grid-template-columns:repeat(3,1fr);padding:18px 0;margin:0 0 18px;background:var(--surface);border:1px solid var(--line);border-radius:9px}.leadership-stats>div{display:flex;flex-direction:column-reverse;gap:6px;align-items:center;padding:0 12px;text-align:center}.leadership-stats>div+div{border-left:1px solid var(--line)}.leadership-stats dt{font-size:11px;color:var(--muted)}.leadership-stats dd{font-size:27px;font-weight:650;margin:0;line-height:1}.deadline-alert dd{color:var(--warning-text)}.unit-list{padding:8px;background:var(--surface);border:1px solid var(--line);border-radius:9px}.unit-labels,.unit-row{display:grid;grid-template-columns:minmax(140px,2fr) repeat(4,minmax(50px,.6fr)) minmax(125px,1.25fr) 18px;align-items:center;gap:12px}.unit-labels{padding:10px;background:var(--surface-subtle);color:var(--muted);font-size:10px;border-radius:5px}.unit-row{width:100%;border:0;background:transparent;text-align:left;color:var(--text);padding:13px 10px;font-size:11px;border-radius:5px}.unit-row+.unit-row{border-top:1px solid var(--line)}.unit-row:hover,.unit-row.selected{background:var(--surface-subtle)}.unit-row strong{font-size:12px;overflow-wrap:anywhere}.unit-row strong small{display:block;margin-top:5px;font-size:10px;color:var(--muted);font-weight:400}.unit-stage small{display:none}.unit-deadline{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:10px}.unit-deadline svg,.unit-chevron{width:16px;height:16px;flex-shrink:0}.unit-row.selected .unit-chevron{transform:rotate(180deg)}.overdue{color:var(--warning-text)}.unit-details{padding:18px;margin-top:18px}.unit-details-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:14px}.unit-details h3{font-size:15px;margin:0}.setup-notice{padding:16px 20px;display:flex;align-items:center;gap:14px}.setup-notice>svg{width:22px;height:22px;color:var(--muted);flex-shrink:0}.setup-notice p{margin:6px 0;font-size:12px}.setup-notice a{color:var(--accent-text)}.empty-state strong{display:block}.empty-state>svg{width:28px;height:28px;color:var(--muted);margin:0 auto 12px}.empty-state p{margin-bottom:0}.empty-state>a{margin-top:20px}.error-box button{margin-left:10px}button:disabled{opacity:.6}
@media(min-width:1440px){.dashboard-sections{grid-template-columns:minmax(0,1.1fr) minmax(0,1fr)}.dashboard-sections>.tasks-section{grid-column:1}.dashboard-sections>.information-section{grid-column:2}.tasks-section,.information-section{padding:22px}.tasks-section .section-heading,.information-section .section-heading{margin-bottom:16px}.tasks-section .section-heading p,.information-section .section-heading p{max-width:48ch}.dashboard-section .title-line h2{font-size:20px}.queue-controls{gap:8px}.queue-filters{gap:6px}.queue-filters button{padding:7px 9px}.section-note{margin-top:12px}}
@media(max-width:1250px){.leadership-section .section-heading{grid-template-columns:26px minmax(0,1fr)}.text-button{grid-column:2;margin-left:0;justify-self:start}.unit-labels{display:none}.unit-row{grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;padding:16px 10px}.unit-row>strong{grid-column:1/4}.unit-chevron{grid-row:1;grid-column:4;justify-self:end}.unit-stage{display:flex;flex-direction:column;gap:5px}.unit-stage small{display:block;font-size:10px;color:var(--muted)}.unit-deadline{grid-column:1/-1}}
@media(max-width:767px){.dashboard-section{padding:20px 16px}.dashboard-actions{justify-content:flex-start}.section-heading{gap:10px;margin-bottom:18px}.section-icon{width:22px;height:22px}.title-line h2{font-size:19px}.title-line{gap:7px}.section-heading p{font-size:11px}.queue-filters button{padding:8px 10px}.sort-hint{font-size:10px}.leadership-stats{padding:16px 0}.leadership-stats>div{padding:0 8px}.leadership-stats dt{font-size:10px;line-height:1.5}.leadership-stats dd{font-size:24px}.leadership-section .section-heading{grid-template-columns:22px minmax(0,1fr)}.unit-details{padding:12px}.section-note{font-size:10px}.setup-notice{padding:12px 16px}.error-box button{margin:10px 0 0}}
</style>

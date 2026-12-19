<script setup lang="ts">
import { changes, clone, extra, prepare, type State, type ProcessPlan, type Version } from '~/utils/processEditor';
import '~/assets/css/process-editor.css';

definePageMeta({ middleware:['auth'] });
const route=useRoute();
const base='/api/v1/admin/processes';
const state=ref<State>();
const viewed=ref<Version|null>(null);
const plan=ref<ProcessPlan|null>(null);
const busy=ref(false);
const error=ref('');
const notice=ref('');
const confirmed=ref(false);
const path=ref('INCOMING_LOW');
const selected=ref('');
const tab=ref('flow');
const tabs=[['flow','workflow','Ablaufeditor'],['matrix','grid','Regelmatrix'],['test','scan','Fallassistent']] as const;
const draft=computed(()=>!!viewed.value && viewed.value.state==='draft' && viewed.value.id===state.value?.draft?.id);
const modern=computed(()=>(plan.value?.policy_version||1)>=3);
const editable=computed(()=>draft.value && modern.value && !!state.value?.can_edit_process);
const limits=computed(()=>editable.value || (draft.value && modern.value && !!state.value?.can_edit_thresholds));
const dirty=computed(()=>draft.value && JSON.stringify(plan.value)!==JSON.stringify(viewed.value?.document));
const comparison=computed(()=>{
  if (!plan.value || !state.value) return [];
  let doc=plan.value;
  try { doc=prepare(doc); } catch { /* Invalid drafts can still be compared and corrected. */ }
  return changes(state.value.active?.document || null,doc,state.value);
});
const late=computed(()=>plan.value?.branches.filter(b=>b.steps.some((step,i)=>extra(step)&&b.steps.slice(0,i).some(s=>s.id==='REMINDER_1_SENT'))) || []);
const replacing=computed(()=>plan.value?.branches.flatMap(b=>b.steps.filter(extra).map(s=>s.description)) || []);
const historyView=computed(()=>viewed.value?.state==='signed' && state.value?.active?.id!==viewed.value.id);
const merge=ref<{server:Version; merged:ProcessPlan; conflicts:{field:string;mine:string;theirs:string;choice:string}[]}>();
watch(plan,()=>{confirmed.value=false;},{deep:true});
function choose(v:Version|null) {
  viewed.value=v;
  plan.value=v?clone(v.document):null;
  if (v && !v.document.branches.some(b=>b.key===path.value)) path.value=v.document.branches[0]!.key;
  merge.value=undefined;
  confirmed.value=false;
}
function date(value?:string) {
  return value?new Date(/[Z+]|-\d\d:\d\d$/.test(value)?value:value+'Z').toLocaleString('de-DE',{dateStyle:'medium',timeStyle:'short'}):'–';
}
function canLeave() { return !dirty.value || window.confirm('Ungespeicherte Änderungen verwerfen?'); }
function unload(e:BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue=''; } }
function open(key:string,step='') { path.value=key; selected.value=step; tab.value='flow'; }
function view(v:Version) { if(canLeave()) { choose(v); tab.value=draft.value && !editable.value?'matrix':'flow'; } }
async function load() {
  state.value=await $fetch<State>(base);
  choose(state.value.draft || state.value.active);
  if (!editable.value && draft.value && limits.value) tab.value='matrix';
  if (state.value.reauthenticated) tab.value='compare';
  if (!state.value.draft && tab.value==='compare') tab.value='flow';
}
async function run(work:()=>Promise<void>) {
  if (busy.value) return;
  busy.value=true; error.value=''; notice.value='';
  try { await work(); }
  catch(e) {
    const detail=(e as {data?:{detail?:string|{msg:string;loc?:string[]}[]}}).data?.detail;
    error.value=typeof detail==='string'?detail:Array.isArray(detail)?
      [...new Set(detail.map(x=>x.msg.replace('Value error, ','')))].slice(0,4).join(' · '):
      e instanceof Error && !('data' in e)?e.message:'Die Aktion konnte nicht abgeschlossen werden. Bitte neu laden.';
  } finally { busy.value=false; }
}
function create(source?:string) {
  if (!modern.value && replacing.value.length && !window.confirm('Der neue Standard enthält diese Prüfungen noch nicht. Bitte anschließend übernehmen.\n'+replacing.value.join('\n'))) return;
  return run(async()=>{
    await $fetch(base+'/draft',{method:'POST',body:{revision:state.value!.revision,
      fresh_standard:!modern.value,source_version_id:source}});
    tab.value='flow'; await load();
  });
}
function discard() {
  if (!window.confirm('Gemeinsamen Entwurf '+viewed.value!.number+' einschließlich aller Änderungen löschen? Die aktive Fassung bleibt bestehen.')) return;
  return run(async()=>{
    await $fetch(base+'/draft/'+viewed.value!.id,{method:'DELETE',query:{revision:viewed.value!.revision,confirm:true}});
    tab.value='flow'; await load(); notice.value='Entwurf gelöscht.';
  });
}
function resetStandard() {
  if (!window.confirm('Entwurf durch den neuen Standard ersetzen? Folgende Zusatzprüfungen müssen Sie erneut einfügen.\n'+(replacing.value.join('\n')||'Keine'))) return;
  return run(async()=>{
    await $fetch(base+'/draft/'+viewed.value!.id+'/standard',{method:'POST',body:{revision:viewed.value!.revision,confirm:true}});
    tab.value='flow'; await load();
  });
}
function history(id:string) {
  if(canLeave()) return run(async()=>{choose(await $fetch<Version>(base+'/versions/'+id));tab.value='flow';});
}
async function resolveConflict(local:ProcessPlan) {
  const fresh=await $fetch<State>(base);
  const server=fresh.draft;
  if (!server || server.id!==viewed.value?.id) throw Error('Dieser Entwurf wurde inzwischen gelöscht oder signiert. Bitte den Stand neu laden.');
  const original=viewed.value.document;
  const merged=clone(server.document);
  const conflicts:{field:string;mine:string;theirs:string;choice:string}[]=[];
  // Merge independent settings and paths, never interleave ordered approvals automatically.
  function combine(field:string,a:unknown,b:unknown,c:unknown,adopt:()=>void) {
    if (JSON.stringify(a)===JSON.stringify(b) || JSON.stringify(b)===JSON.stringify(c)) return;
    if (JSON.stringify(a)===JSON.stringify(c)) adopt();
    else {
      function explain(value:unknown) {
        const version=clone(original);
        const i=version.branches.findIndex(branch=>branch.key===field);
        if (i>=0) Reflect.set(version.branches,i,value);
        else Reflect.set(version,field,value);
        return changes(original,version,fresh).join(' · ');
      }
      conflicts.push({field,mine:explain(b),theirs:explain(c),choice:''});
    }
  }
  for(const key of new Set([...Object.keys(original),...Object.keys(local)] as (keyof ProcessPlan)[])) {
    if (key!=='branches') combine(key,original[key],local[key],merged[key],()=>Reflect.set(merged,key,local[key]));
  }
  local.branches.forEach((b,i)=>combine(b.key,original.branches[i],b,merged.branches[i],()=>{merged.branches[i]=b;}));
  state.value=fresh;
  merge.value={server,merged,conflicts};
  tab.value='compare';
}
function acceptMerge() {
  const {server,merged,conflicts}=merge.value!;
  for (const c of conflicts.filter(c=>c.choice==='mine')) {
    const i=merged.branches.findIndex(b=>b.key===c.field);
    if(i>=0) merged.branches[i]=plan.value!.branches[i]!;
    else Reflect.set(merged,c.field,Reflect.get(plan.value!,c.field));
  }
  choose(server); plan.value=merged;
  notice.value='Zusammengeführt. Bitte Änderungen prüfen und erneut speichern.';
}
function save() {
  return run(async()=>{
    const document=prepare(plan.value!);
    try {
      const v=await $fetch<Version>(base+'/draft/'+viewed.value!.id,{method:'PUT',body:{revision:viewed.value!.revision,document}});
      state.value!.draft=v; state.value!.reauthenticated=false; state.value!.can_delete_draft=true;
      choose(v); notice.value='Entwurf gespeichert. Die aktive Version bleibt unverändert.';
    } catch(e) {
      if ((e as {status?:number}).status===409) return resolveConflict(document);
      throw e;
    }
  });
}
function authenticate() {
  return run(async()=>{
    const result=await $fetch<{url:string}>(base+'/draft/'+viewed.value!.id+'/reauthenticate',{method:'POST',body:{revision:viewed.value!.revision}});
    window.location.assign(result.url);
  });
}
function sign() {
  return run(async()=>{
    await $fetch(base+'/draft/'+viewed.value!.id+'/sign',{method:'POST',body:{revision:viewed.value!.revision,confirm:confirmed.value}});
    tab.value='flow'; await load(); notice.value='Prozess signiert und aktiviert.';
  });
}
function adopt() {
  if (!window.confirm('Die aufgeführten kompatiblen Bestandsprozesse in die aktive Fassung übernehmen?')) return;
  return run(async()=>{
    const result=await $fetch<{adopted:number}>(base+'/adopt-legacy',{method:'POST',body:{
      version_id:state.value!.active!.id,invoice_ids:state.value!.legacy.compatible_ids,confirm:true}});
    await load(); notice.value=result.adopted+' Bestandsprozesse übernommen.';
  });
}
onBeforeRouteLeave(canLeave);
onMounted(async()=>{
  window.addEventListener('beforeunload',unload);
  await run(load);
  if (route.query.error) error.value=route.query.error==='microsoft_auth_time'
    ?'Microsoft hat den Anmeldezeitpunkt nicht übermittelt. In der Entra-App-Registrierung unter Tokenkonfiguration den optionalen ID-Anspruch auth_time hinzufügen und erneut anmelden.'
    :'Die erneute Anmeldung konnte nicht bestätigt werden. Bitte das letzte Sicherheitsereignis prüfen und dasselbe Konto verwenden.';
});
onBeforeUnmount(()=>window.removeEventListener('beforeunload',unload));
</script>

<template>
  <div class="workspace-page process-editor">
    <WorkspacePageHeader>
      <div class="pe-heading">
        <div>
          <div class="pe-row"><h1 class="page-title">Rechnungsprozesse</h1>
            <span v-if="viewed" class="pe-badge" :class="{active:!draft && !historyView && viewed.integrity_valid}">
              {{ draft?'Entwurf':historyView?'Historie':viewed.integrity_valid?'Aktiv':'Ungültig' }} · V{{ viewed.number }}
            </span>
            <span v-if="dirty" class="pe-caption">Ungespeichert</span>
          </div>
          <p v-if="viewed" class="pe-muted">{{ plan?.title }} · {{ draft?'Bearbeitet':'Signiert' }} von {{ viewed.editor_name }} · {{ date(viewed.attestation?.signed_at || viewed.modified_at) }}</p>
        </div>
        <div v-if="state" class="pe-row">
          <button class="pe-link" :disabled="!!merge || !plan" :aria-pressed="tab==='settings'" @click="tab='settings'"><AppIcon name="settings"/>Einstellungen</button>
          <button class="pe-link" :disabled="!!merge" :aria-pressed="tab==='history'" @click="tab='history'"><AppIcon name="history"/>Versionen</button>
          <button v-if="draft && limits" class="secondary-button" :disabled="busy || !!merge" @click="save">Entwurf speichern</button>
          <button v-if="draft" class="primary-button" @click="tab='compare'">Änderungen prüfen</button>
          <button v-else-if="state.draft" class="primary-button" @click="view(state.draft)">Entwurf fortsetzen</button>
          <button v-else-if="state.can_edit_process || state.can_edit_thresholds" class="primary-button" :disabled="busy || (historyView && (!state.can_edit_process || !modern))" @click="create(historyView?viewed?.id:undefined)">
            {{ historyView?'Als Entwurf übernehmen':!modern?'Standard vorbereiten':state.can_edit_process?'Änderung vorbereiten':'Wertgrenzen bearbeiten' }}
          </button>
        </div>
      </div>
    </WorkspacePageHeader>
    <div v-if="error" class="error-box" role="alert">{{ error }}
      <NuxtLink v-if="route.query.error && state?.can_edit_process" to="/administration/ereignisse">Sicherheitsereignisse</NuxtLink>
      <button class="pe-link" @click="canLeave() && run(load)">Neu laden</button>
    </div>
    <p v-if="notice" role="status" class="notice">{{ notice }}</p>
    <template v-if="state">
      <p v-if="state.active && !state.active.integrity_valid" class="error-box">Signaturprüfung fehlgeschlagen. Die Verarbeitung ist gesperrt.</p>
      <p v-if="!plan" class="notice">Für neue Rechnungen wird eine signierte Prozessversion benötigt.</p>
      <template v-if="plan && viewed">
        <nav class="pe-tabs" aria-label="Ansicht des Prozesses">
          <button v-for="[key,icon,label] in tabs" :key="key" :aria-pressed="tab===key" :disabled="(!modern && key!=='flow') || !!merge" @click="tab=key"><AppIcon :name="icon"/>{{ label }}</button>
        </nav>
        <div v-if="!modern" class="notice">Historischer Regelstand. Für Änderungen den neuen Standard vorbereiten.
          <button v-if="draft && state.can_edit_process" class="secondary-button" @click="resetStandard">Neuen Standard übernehmen</button>
        </div>
        <p v-if="draft && !limits && !state.can_edit_process" class="notice">Dieser Entwurf enthält weitere Änderungen. Nur die Administration kann ihn bearbeiten. Die Kasse kann reine Wertgrenzenentwürfe bearbeiten.</p>
        <p v-if="late.length" class="pe-warning">Prüfung nach optionaler Erinnerung in {{ late.map(b=>b.name).join(', ') }}. Im Entwurf die Prüfung vor die erste Erinnerung verschieben. Bestehende Belege bieten sie vor den Erinnerungen an.</p>
        <div :inert="busy">
          <AdminProcessFlow v-if="tab==='flow'" v-model:path="path" v-model:selected="selected" :plan="plan" :state="state" :editable="editable" @matrix="tab='matrix'" @test="tab='test'"/>
          <AdminProcessMatrix v-if="tab==='matrix' && modern" v-model:plan="plan" :state="state" :editable="editable" :limits="limits" @open="open"/>
          <AdminProcessSimulator v-if="tab==='test' && modern" :state="state" :plan="plan" :path="path" :draft="draft" @open="open"/>
          <AdminProcessSettings v-if="tab==='settings'" v-model:plan="plan" :state="state" :editable="editable"/>
          <div v-if="tab==='compare'" class="pe-panel pe-split">
            <section class="pe-block">
              <h2>{{ state.active?'Änderungen an Version '+state.active.number:'Erste Freigabe' }}</h2>
              <template v-if="merge">
                <p class="pe-warning">Eine andere Person hat gespeichert. Unabhängige Änderungen können zusammengeführt werden.</p>
                <div v-for="c in merge.conflicts" :key="c.field" class="pe-sub">
                  <strong>Welche Änderung übernehmen?</strong>
                  <label class="pe-check"><input v-model="c.choice" type="radio" value="mine">Meine Eingabe · {{ c.mine }}</label>
                  <label class="pe-check"><input v-model="c.choice" type="radio" value="server">Gespeichert · {{ c.theirs }}</label>
                </div>
                <button class="secondary-button" :disabled="merge.conflicts.some(c=>!c.choice)" @click="acceptMerge">Auswahl übernehmen</button>
              </template>
              <ul class="pe-changes"><li v-for="(row,i) in comparison" :key="i">{{ row }}</li></ul>
              <p v-if="plan.treasury_limit || plan.elected_limit" class="pe-muted">Direktversand eingeschränkt. Prüfen Sie im Fallassistenten, ob für die betroffenen Budgets eine unabhängige übergeordnete Leitung vorhanden ist.</p>
              <p v-if="plan.manual_separation ?? (plan.bank_statement_closure===false)" class="pe-muted">Nach eigener Budgetfreigabe benötigt die manuelle Zahlung eine zweite Person aus der Kasse. Das gilt auch bei zusätzlicher Leitungsfreigabe.</p>
              <button v-if="modern && !merge" class="pe-link" @click="tab='test'">Fall vor Freigabe testen</button>
              <button v-if="state.can_delete_draft" class="pe-link pe-danger" @click="discard"><AppIcon name="trash"/>Entwurf löschen</button>
            </section>
            <section class="pe-block pe-inspect">
              <h2>Freigabe vorbereiten</h2>
              <label>Prozessname<input v-model="plan.title" maxlength="100" :disabled="!editable || !!merge"></label>
              <label>Änderungsnotiz<textarea v-model="plan.note" rows="4" maxlength="2000" :disabled="!editable || !!merge"/></label>
              <p>Neue Rechnungen verwenden die Fassung ab Signatur. Laufende Rechnungen behalten ihre Version. Die Zuordnungspflicht betrifft alle Bankimporte.</p>
              <template v-if="limits && !merge">
                <button v-if="dirty || viewed.editor_id!==state.current_user_id" class="primary-button" @click="save">Geprüften Stand speichern</button>
                <template v-else-if="!state.reauthenticated">
                  <p class="pe-muted">Nach erneuter Anmeldung haben Sie fünf Minuten für die Unterschrift. Jede neue Speicherung entwertet die Bestätigung.</p>
                  <button class="primary-button" :disabled="!!late.length" @click="authenticate">Erneut anmelden</button>
                </template>
                <template v-else>
                  <label class="pe-check"><input v-model="confirmed" type="checkbox">Ich habe die Änderungen geprüft und gebe diese Version verbindlich frei.</label>
                  <button class="primary-button" :disabled="!confirmed || !!late.length" @click="sign">Signieren und aktivieren</button>
                </template>
              </template>
            </section>
          </div>
        </div>
      </template>
      <div v-if="tab==='history'" class="pe-panel pe-block">
        <div class="pe-row"><h2>Versionen</h2><NuxtLink class="pe-link pe-end" to="/help">Hilfe</NuxtLink></div>
        <div v-if="state.draft" class="pe-bar">
          <strong>Entwurf {{ state.draft.number }} · {{ state.draft.editor_name }}</strong>
          <button class="pe-link" @click="view(state.draft)">Öffnen</button>
          <button v-if="draft && state.can_delete_draft" class="pe-link pe-danger pe-end" @click="discard">Entwurf löschen</button>
        </div>
        <div v-for="v in state.history" :key="v.id" class="pe-bar">
          <strong>V{{ v.number }} · {{ v.title }}</strong><span class="pe-muted">{{ date(v.signed_at) }}</span>
          <span v-if="state.active?.id===v.id" class="pe-badge active">Aktiv</span>
          <button class="pe-link pe-end" @click="history(v.id)">Ansehen</button>
        </div>
        <details v-if="viewed?.attestation"><summary>Signaturnachweis · V{{ viewed.number }}</summary>
          <p>{{ viewed.integrity_valid?'Gültig':'Ungültig' }} · {{ viewed.editor_name }} · {{ date(viewed.attestation.signed_at) }}</p>
          <p>Schlüssel {{ viewed.attestation.key_id }} · SHA-256 {{ viewed.attestation.document_sha256 }}</p>
        </details>
        <p v-if="state.late_reviews?.length">Vorgezogene Zusatzprüfungen bei {{ state.late_reviews.join(', ') }}</p>
        <details v-if="state.legacy.total"><summary>Bestandsprozesse ({{ state.legacy.total }})</summary>
          <p>Kompatibel · {{ state.legacy.compatible_ids.join(', ') || 'Keine' }}</p>
          <p>Manuell zu prüfen · {{ state.legacy.incompatible_ids.join(', ') || 'Keine' }}</p>
          <p v-if="state.legacy.more">Die ersten 100 offenen Vorgänge werden angezeigt.</p>
          <button v-if="state.can_edit_process && state.active?.integrity_valid && state.legacy.compatible_ids.length" class="secondary-button" :disabled="dirty || busy" @click="adopt">Kompatible Vorgänge übernehmen</button>
        </details>
      </div>
    </template>
    <p v-else-if="busy">Rechnungsprozesse werden geladen …</p>
  </div>
</template>

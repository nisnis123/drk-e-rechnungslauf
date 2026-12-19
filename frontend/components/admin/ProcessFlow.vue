<script setup lang="ts">
import { assignment, clone, describe, reorder, reachable, extra, lastSlot, newId, optional, outgoing, stage, summary, type Step, type State, type ProcessPlan } from '~/utils/processEditor';

const props = defineProps<{ plan:ProcessPlan; state:State; editable:boolean }>();
const emit = defineEmits<{ matrix:[]; test:[] }>();
const path = defineModel<string>('path',{required:true});
const selected = defineModel<string>('selected',{required:true});
const branch = computed(()=>props.plan.branches.find(b=>b.key===path.value) || props.plan.branches[0]!);
const steps = computed(()=>branch.value.steps);
const step = computed(()=>steps.value.find(s=>s.id===selected.value) || steps.value[0]!);
const other = computed(()=>steps.value.filter(s=>s!==step.value));
const out = computed(()=>outgoing(branch.value.key));
const copies = ref<string[]>([]);
const feedback = ref('');
const details = ref<HTMLElement>();
const count=(rows:Step[])=>rows.filter(s=>!optional.includes(s.id)).length;
const icon:Record<string,string> = { BUDGET_APPROVAL:'wallet',LEAD_APPROVAL:'shield',MARK_AS_PAID:'checked',
  SENT2CUSTOMER:'send',PROCESS_CLOSED:'balance',DUNNING:'journal',REMINDER_1_SENT:'bell',REMINDER_2_SENT:'bell' };
const explanation = computed<Record<string,string>>(()=>({
  BUDGET_APPROVAL:'Bei einer Verteilung wird jeder Budgetanteil freigegeben. Die Kasse bestätigt die Zahlung getrennt davon.',
  LEAD_APPROVAL:'Eine unabhängige Leitungsperson muss zustimmen. Bei eigenen Eingangsrechnungen des höchsten gewählten Gremiums kann dieser Schritt entfallen.',
  FOREIGN_REVIEW:'Die erste Prüfung und den Versand übernehmen zwei verschiedene Personen.',
  SENT2CUSTOMER:'Der Versand bleibt eine bewusste Entscheidung. Die E-Mail oder der externe Versand wird am Beleg bestätigt.',
  MARK_AS_PAID:'Die Kasse prüft die Zahlung. Bei einem gesperrten oder vorläufigen Budget ist zuvor eine zusätzliche Freigabe erforderlich. Zuständig ist die oberste Einheit „'+(props.state.board?.name || 'Oberstes Gremium')+'“.',
  PROCESS_CLOSED:'Ein Zahlungseingang kann ohne Erinnerung erfasst werden. Offene Zusatzprüfungen müssen zuerst abgeschlossen sein.',
}));
const formerPermissions = computed(()=>props.state.roles.filter(r=>
  ['org_reader','org_editor'].includes(r.code) && step.value.role_ids.includes(r.id)));
const mode = computed(()=>step.value.review?.mode || 'any');
const condition = computed(()=>step.value.review?.units?.length?'units':step.value.review?.budgets?.length?'budgets':'');
function choose(key:string,id='') { path.value=key; selected.value=id; }
function inspect(s:Step) {
  selected.value=s.id;
  if (window.matchMedia('(max-width: 850px)').matches || (details.value?.getBoundingClientRect().top ?? 0)<0) nextTick(()=>details.value?.scrollIntoView({block:'start'}));
}
watch([step,branch],()=>{ copies.value=[]; feedback.value=''; });
function insert() {
  const item:Step={id:newId(),description:'Zusätzliche sachliche Prüfung',action:'Prüfung bestätigen',role_ids:[],relations:['budget_owner']};
  const index = Math.min(steps.value.indexOf(step.value),lastSlot(steps.value));
  steps.value.splice(index,0,item);
  inspect(item);
}
function remove() {
  steps.value.splice(steps.value.indexOf(step.value),1);
  selected.value='';
}
function move(id:string) {
  branch.value.steps=reorder(steps.value,step.value.id,steps.value.findIndex(s=>s.id===id));
}
const dragging=ref('');
const dropAt=ref(-1);
function start(event:DragEvent,id:string) {
  if (!event.dataTransfer) return;
  event.dataTransfer.effectAllowed='move';
  event.dataTransfer.setData('text/plain',id);
  dragging.value=id;
}
function over(event:DragEvent,i:number) {
  if (!dragging.value) return;
  event.preventDefault();
  const box=(event.currentTarget as HTMLElement).getBoundingClientRect();
  dropAt.value=Math.min(lastSlot(steps.value),i+Number(event.clientY>box.top+box.height/2));
}
function stop() { dragging.value=''; dropAt.value=-1; }
function drop() {
  if (props.editable && dragging.value && dropAt.value>=0) {
    branch.value.steps=reorder(steps.value,dragging.value,dropAt.value);
    selected.value=dragging.value;
  }
  stop();
}
function copy() {
  const after = steps.value.slice(steps.value.indexOf(step.value)+1).find(s=>!extra(s))!;
  for (const b of props.plan.branches.filter(b=>copies.value.includes(b.key))) {
    const pos=b.steps.findIndex(s=>s.id===after.id);
    b.steps.splice(pos<0?0:Math.min(pos,lastSlot(b.steps)),0,{ ...clone(step.value),id:newId() });
  }
  feedback.value='In '+copies.value.length+' Fälle kopiert. Die Kopien sind unabhängig bearbeitbar.';
  copies.value=[];
}
function set(key:string,value:unknown) {
  const rules:Record<string,unknown>={...step.value.review};
  if (value==null || value==='' || value===false || value==='any' || (Array.isArray(value) && !value.length)) Reflect.deleteProperty(rules,key);
  else rules[key]=value;
  if (!Object.keys(rules).length) delete step.value.review;
  else step.value.review=rules;
}
const scope=ref<'units'|'budgets'|''>('');
watch(step,()=>{ scope.value=condition.value; },{immediate:true});
function setInform(inform:boolean) {
  const item=step.value;
  if (inform) {
    if ((item.role_ids.length || item.relations.some(r=>r!=='budget_owner') || mode.value!=='any' ||
        Object.keys(toggles).some(k=>item.review?.[k as keyof typeof toggles]) ||
        item.review?.checklist || item.review?.reminder_days || item.review?.escalation_days) &&
        !confirm('Die Freigaberollen, Prüfliste und Fristen dieses Schritts entfernen? Bedingungen und Einheiten bleiben erhalten.')) return;
    item.role_ids=[];
    item.relations=[];
    for (const key of [...Object.keys(toggles),'mode','checklist','reminder_days','escalation_days']) set(key,null);
  }
  if (item.description==='Zusätzliche sachliche Prüfung' || item.description==='Information per E-Mail')
    item.description=inform?'Information per E-Mail':'Zusätzliche sachliche Prüfung';
  item.action=inform?'Informieren':'Prüfung bestätigen';
  set('inform',inform);
}
function selectScope(next:'units'|'budgets'|'') {
  if (next===scope.value) return;
  set('units',null);
  set('budgets',null);
  scope.value=next;
}
const value=(e:Event)=>(e.target as HTMLInputElement).value;
const checked=(e:Event)=>(e.target as HTMLInputElement).checked;
const toggles = { per_budget:'Einzeln je betroffenem Budget prüfen', exclude_creator:'Erstellende Person ausschließen',
  exclude_previous:'Bisherige Prüfer ausschließen', comment_required:'Begründung verlangen', clarification:'Rückfragen an Ersteller erlauben' };
</script>

<template>
  <div class="pe-panel">
    <div class="pe-bar">
      <div class="pe-switch">
        <button
          v-for="direction in [false,true]" :key="String(direction)" :aria-pressed="direction===out"
          @click="choose(plan.branches.find(b=>outgoing(b.key)===direction)!.key)">{{ direction?'Ausgang':'Eingang' }}</button>
      </div>
      <select aria-label="Rechnungsfall" :value="branch.key" class="pe-case" @change="choose(value($event))">
        <option v-for="b in plan.branches.filter(b=>outgoing(b.key)===out && (reachable(plan,b.key) || b===branch))" :key="b.key" :value="b.key">{{ describe(plan,b)[0] }}</option>
      </select>
      <button class="pe-link" @click="emit('matrix')">Wertgrenzen</button>
      <button class="pe-link pe-end" @click="emit('test')"><AppIcon name="scan"/>Fall testen</button>
    </div>
    <div class="pe-split">
      <section class="pe-block pe-flow-path">
        <div class="pe-row"><h2>Ablauf</h2><span class="pe-caption">{{ count(steps) }} Schritte</span></div>
        <p v-if="branch.key==='INCOMING_MEDIUM' || out" class="pe-muted">{{ describe(plan,branch)[2] }}{{ branch.key==='INCOMING_MEDIUM'?' an die Leitung bei Budgetfreigabe.':'' }}</p>
        <ol class="pe-track">
          <li
            v-for="(s,i) in steps" :key="s.id" :class="{chosen:s===step,optional:optional.includes(s.id),'pe-drop':i===dropAt}"
              @dragover="over($event,i)" @drop.prevent="drop">
            <span class="pe-index">{{ optional.includes(s.id)?'·':count(steps.slice(0,i+1)) }}</span>
            <button
              class="pe-step" :draggable="editable && extra(s)" :title="editable && extra(s)?'Ziehen, um den Schritt zu verschieben':undefined"
              :aria-pressed="s===step" @dragstart="start($event,s.id)" @dragend="stop" @click="inspect(s)">
              <AppIcon :name="icon[s.id] || 'clipboardList'"/>
              <span><strong>{{ stage(s) }}</strong><small>{{ optional.includes(s.id)?'Optional · ':'' }}{{ assignment(s,state) }}</small>
              <small v-if="s.review">{{ summary(s,state) }}</small></span>
              <span v-if="editable && extra(s)" class="pe-grip" aria-hidden="true">⠿</span>
              <AppIcon v-else :name="extra(s)?'edit':'lock'"/>
            </button>
          </li>
        </ol>
        <p v-if="editable && steps.some(extra)" class="pe-muted">Zusatzschritte ziehen oder die Position unter „Aufgabe“ wählen. Die Reihenfolge der festen Schritte bleibt erhalten.</p>
        <p v-for="r in plan.amount_rules?.filter(r=>r.outgoing===out && !branch.key.endsWith('_FOREIGN'))" :key="r.id" class="pe-muted">
          {{ r.inclusive?'Ab':'Über' }} {{ r.amount }} € · {{ state.units.find(u=>u.id===r.unit)?.name }} · {{ r.inform?'E-Mail':'Freigabe' }} vor {{ out?'Versand':'Zahlung' }}
        </p>
        <button v-if="editable" class="pe-add" :disabled="steps.length>=20" @click="insert"><AppIcon name="plus"/> Prüfung einfügen</button>
        <p v-if="out" class="pe-muted">Erinnerungen und Mahnverfahren sind optional. Eine Zahlung kann direkt nach allen erforderlichen Prüfungen eingehen.</p>
      </section>
      <section ref="details" class="pe-block pe-inspect">
        <div class="pe-row"><span class="pe-caption">{{ extra(step)?'Zusatzprüfung':'Fester Schritt' }}</span>
          <HelpHint hover icon="info" label="Schritt erklären" :text="extra(step)?'Zusatzprüfungen müssen vor Zahlung oder Abschluss bestätigt werden. Die Auswahl von Rollen allein gibt keinen Rechnungszugriff.':'Funktion und Zuständigkeit sind geschützt. Im Entwurf können Sie die Texte ändern oder eine eigene Prüfung davor einfügen.'"/>
        </div>
        <h2>{{ extra(step)?'Prüfung konfigurieren':stage(step) }}</h2>
        <template v-if="!extra(step)">
          <p>{{ step.description }}</p>
          <dl class="pe-facts"><dt>Zuständigkeit</dt><dd>{{ assignment(step,state) }}</dd><dt>Aktion</dt><dd>{{ step.action }}</dd></dl>
          <p class="pe-muted">{{ explanation[step.id] || 'Dieser Schritt wird manuell am Beleg ausgelöst.' }}</p>
        </template>
        <template v-else-if="!editable">
          <p>{{ step.description }}</p>
          <dl class="pe-facts"><dt>Zuständigkeit</dt><dd>{{ assignment(step,state) }}</dd><dt>Aktion</dt><dd>{{ step.action }}</dd><dt>Optionen</dt><dd>{{ summary(step,state) || 'Eine berechtigte Person genügt.' }}</dd></dl>
        </template>
        <template v-if="editable">
          <details :key="step.id" :open="extra(step)">
            <summary>{{ extra(step)?'Aufgabe':'Texte anpassen' }}</summary>
            <label>Beschreibung<textarea v-model="step.description" rows="2" minlength="5" maxlength="300"/></label>
            <label v-if="!step.review?.inform">Aktion am Beleg<input v-model="step.action" maxlength="50"></label>
            <label v-if="extra(step)">Position vor
              <select :value="steps[steps.indexOf(step)+1]?.id" @change="move(value($event))">
                <option v-for="s in other.slice(0,lastSlot(other)+1)" :key="s.id" :value="s.id">{{ stage(s) }}</option>
              </select>
            </label>
          </details>
          <template v-if="extra(step)">
            <details open>
              <summary>Zuständigkeit</summary>
              <div class="pe-switch">
                <button :aria-pressed="!step.review?.inform" @click="step.review?.inform && setInform(false)">Freigabe</button>
                <button :aria-pressed="!!step.review?.inform" @click="!step.review?.inform && setInform(true)">Nur per E-Mail informieren</button>
              </div>
              <div class="pe-checks">
                <label v-if="state.board || step.review?.board"><input type="checkbox" :checked="step.review?.board" @change="set('board',checked($event))">{{ state.board?.name || 'Oberstes Gremium' }} · oberste Einheit</label>
                <template v-if="!step.review?.inform">
                <label v-for="(label,id) in state.relations" :key="id"><input v-model="step.relations" type="checkbox" :value="id">{{ label }}</label>
                <label v-for="role in state.roles.filter(r=>!['org_reader','org_editor'].includes(r.code))" :key="role.id"><input v-model="step.role_ids" type="checkbox" :value="role.id">{{ role.name }}</label>
                </template>
              </div>
              <p v-for="permission in formerPermissions" :key="permission.id" class="pe-warning">
                Die alte Berechtigung „{{ permission.name }}“ bitte durch eine Zuständigkeit ersetzen.
                <button class="pe-link" @click="step.role_ids=step.role_ids.filter(id=>id!==permission.id)">Berechtigung entfernen</button>
              </p>
              <AdminProcessChoice
                :key="step.id" :state="state" kind="units" :ids="step.review?.approvers" :omit="state.board?.id"
                :label="step.review?.inform?'Empfängereinheit hinzufügen':'Zuständige Einheit hinzufügen'" @change="set('approvers',$event)"/>
              <p v-if="!step.role_ids.length && !step.relations.length && !step.review?.approvers?.length && !step.review?.board" class="pe-warning">Mindestens eine Stelle auswählen.</p>
              <p v-else-if="step.role_ids.length" class="pe-muted">Rechnungszugriff ist zusätzlich erforderlich. Eine Organisationsrolle allein genügt nicht.</p>
              <p v-if="step.review?.inform" class="pe-muted">Sobald dieser Schritt erreicht ist, erhalten die Verantwortlichen aller gewählten Einheiten eine E-Mail. Der Ablauf geht ohne Bestätigung weiter.</p>
              <template v-else>
              <p v-if="step.review?.approvers?.length" class="pe-muted">Die Verantwortlichen der Einheit dürfen diesen Beleg während ihrer offenen Prüfung einsehen. Für eine alleinige Freigabe durch die Einheit alle anderen Stellen abwählen.</p>
              <label>Erforderliche Zustimmungen
                <select :value="mode" @change="set('mode',value($event))">
                  <option value="any">Eine der ausgewählten Stellen</option>
                  <option value="two">Zwei verschiedene Personen</option>
                  <option value="all">Alle ausgewählten Stellen</option>
                </select>
              </label>
              <p v-if="mode==='all'" class="pe-muted">Kasse und Sekretariat müssen je einmal bestätigen. Wer beide Rollen hat, darf beide Schritte übernehmen. Für verschiedene Personen „Bisherige Prüfer ausschließen“ aktivieren.</p>
              <p v-else-if="mode==='two'" class="pe-muted">Zwei verschiedene Personen müssen bestätigen. Bei Kasse und Sekretariat dürfen auch beide aus der Kasse kommen.</p>
              <p v-else class="pe-muted">Sind Kasse und Sekretariat ausgewählt, genügt eine Bestätigung aus einer der beiden Stellen.</p>
              <label v-for="(label,key) in toggles" :key="key" class="pe-check">
                <input type="checkbox" :checked="step.review?.[key]" @change="set(key,checked($event))">{{ label }}
              </label>
              <p v-if="step.review?.per_budget" class="pe-muted">Hierfür ausschließlich „Budgetverantwortung“ auswählen.</p>
              </template>
            </details>
            <details>
              <summary>Bedingungen</summary>
              <p class="pe-muted">Der Schritt läuft nur, wenn alle Bedingungen zutreffen. Ein passendes Budget oder eine passende Einheit aus der Liste genügt. Die Grenzen zählen mit. Bei 100 bis 500 € gilt der Schritt für 500 €, bei 500,01 € wird er übersprungen. Es zählt der gesamte Bruttobetrag.</p>
              <div class="pe-cols">
                <label>Mindestens<input inputmode="decimal" :value="step.review?.minimum" placeholder="Offen" @input="set('minimum',value($event))"></label>
                <label>Höchstens<input inputmode="decimal" :value="step.review?.maximum" placeholder="Offen" @input="set('maximum',value($event))"></label>
              </div>
              <label v-if="branch.key.endsWith('_FOREIGN') || step.review?.currency">Währung bei Betragsgrenzen<input maxlength="3" placeholder="z. B. USD" :value="step.review?.currency" @input="set('currency',value($event).toUpperCase())"></label>
              <fieldset class="pe-scope">
                <legend>Geltungsbereich</legend>
                <div class="pe-switch">
                  <button :aria-pressed="!scope" @click="selectScope('')">Alle</button>
                  <button :aria-pressed="scope==='units'" @click="selectScope('units')">Einheiten</button>
                  <button :aria-pressed="scope==='budgets'" @click="selectScope('budgets')">Budgets</button>
                </div>
                <template v-if="scope">
                  <AdminProcessChoice
                    :key="scope" :state="state" :kind="scope" :ids="step.review?.[scope]"
                    :label="scope==='units'?'Einheit hinzufügen':'Budget hinzufügen'" @change="set(scope,$event)"/>
                  <p v-if="scope==='budgets'" class="pe-muted">Übernommene Budgets behalten diese Regel, auch über mehrere Jahre. Ohne Übernahme gilt sie im Folgejahr nur für ausdrücklich ausgewählte Budgets.</p>
                  <p v-if="!condition" class="pe-muted">Ohne Auswahl gilt die Prüfung für alle.</p>
                </template>
              </fieldset>
              <p class="pe-muted">{{ summary(step,state) || 'Gilt für den gesamten Rechnungsfall.' }}</p>
            </details>
            <details v-if="!step.review?.inform">
              <summary>Prüfliste und Fristen</summary>
              <label>Bis zu acht Prüfpunkte, einer pro Zeile
                <textarea rows="4" :value="step.review?.checklist?.join('\n')" @input="set('checklist',value($event) ? value($event).split('\n') : [])"/>
              </label>
              <div class="pe-cols">
                <label>Erinnerung nach<input type="number" min="1" max="90" placeholder="Standard" :value="step.review?.reminder_days" @input="set('reminder_days',value($event)===''?null:Number(value($event)))"></label>
                <label>Eskalation nach weiteren<input type="number" min="1" max="90" placeholder="Standard" :value="step.review?.escalation_days" @input="set('escalation_days',value($event)===''?null:Number(value($event)))"></label>
              </div>
              <p class="pe-muted">Angaben in Arbeitstagen (Mo–Fr). Ohne Eingabe gelten vier bzw. drei Kalendertage. Nur interne Hinweise, keine automatische Freigabe.</p>
            </details>
            <details>
              <summary>Auf weitere Fälle anwenden</summary>
              <p class="pe-muted">Unabhängige Kopie vor demselben Finanzschritt, sonst am Anfang. Bedingungen werden mitkopiert.</p>
              <label v-for="b in plan.branches.filter(b=>b!==branch)" :key="b.key" class="pe-check">
                <input v-model="copies" type="checkbox" :value="b.key" :disabled="b.steps.length>=20">{{ outgoing(b.key)?'Ausgang':'Eingang' }} · {{ describe(plan,b)[0] }}
              </label>
              <button class="secondary-button" :disabled="!copies.length" @click="copy">In {{ copies.length }} Fälle kopieren</button>
              <p role="status">{{ feedback }}</p>
            </details>
            <button class="pe-link pe-danger" @click="remove"><AppIcon name="trash"/>Prüfung entfernen</button>
          </template>
        </template>
      </section>
    </div>
  </div>
</template>

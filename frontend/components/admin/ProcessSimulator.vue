<script setup lang="ts">
import { describe, enabled, limit, outgoing, prepare, type State, type ProcessPlan } from '~/utils/processEditor';
import { parseThreshold } from '~/utils/processThresholds';
const props = defineProps<{ state:State; plan:ProcessPlan; path:string; draft:boolean }>();
defineEmits<{open:[path:string,step?:string]}>();
interface Result {
  branch:string; reasons:string[]; staffing:string[]; warnings:string[]; skipped:string[];
  steps:{id:string;description:string;responsible:string;special?:boolean;inform?:boolean;detail?:string;optional:boolean;source?:string}[];
}
const active=ref(false);
const source = computed(()=>active.value ? props.state.active!.document : props.plan);
const out=outgoing(props.path);
const t=limit(props.plan,out);
const upper=Number(t.leadership_approval_eur_above.replace(',','.'));
const form=reactive({ amount:props.path.endsWith('_LOW')?'100':props.path.endsWith('_MEDIUM')?t.leadership_information_eur_from:
  props.path.endsWith('_DIRECT')?t.leadership_approval_eur_above:String(upper+250),
  currency:props.path.endsWith('_FOREIGN')?'USD':'EUR',outgoing:out,treasury:props.path==='OUTGOING_TREASURY',
  voted:props.path==='OUTGOING_ELECTED',top:false,sole:false,blocked:false,distributed:false,budgets:[] as number[] });
const examples=computed(()=>{
  const limits=limit(source.value,form.outgoing);
  const targets:[string,boolean][]=[];
  if (enabled(source.value,form.outgoing,'info')) targets.push([limits.leadership_information_eur_from,true]);
  if (enabled(source.value,form.outgoing,'approval')) targets.push([limits.leadership_approval_eur_above,false]);
  for (const r of source.value.amount_rules || []) if (r.outgoing===form.outgoing) targets.push([r.amount,r.inclusive]);
  return [...new Set(targets.flatMap(([s,inclusive])=>{
    const amount=Number(s.replace(',','.'));
    return (inclusive?[amount-.01,amount]:[amount,amount+.01]).filter(n=>Number.isFinite(n) && n>=0).map(n=>n.toFixed(2));
  }))];
});
const result=ref<Result>();
const title=computed(()=>{
  const b=source.value.branches.find(b=>b.key===result.value?.branch);
  return b ? describe(source.value,b)[0] : '';
});
const error=ref('');
watch(()=>form.distributed,v=>{ if (!v) form.budgets=form.budgets.slice(0,1); });
watch([source,form],(_,__,clean)=>{
  let live=true;
  error.value=''; result.value=undefined;
  const timer=setTimeout(async()=>{
    try {
      const amount=parseThreshold(form.amount,true);
      if (!amount || !/^[A-Z]{3}$/.test(form.currency)) throw Error('Betrag und Währung prüfen.');
      const data=await $fetch<Result>('/api/v1/admin/processes/preview',{method:'POST',
        body:{...form,amount,document:prepare(source.value)}});
      if (live) result.value=data;
    } catch (e) {
      const detail=(e as {data?:{detail?:string|{msg:string}[]}}).data?.detail;
      if (live) error.value=Array.isArray(detail)?detail.map(x=>x.msg).join(' · '):detail || (e as Error).message;
    }
  },260);
  clean(()=>{live=false;clearTimeout(timer);});
},{immediate:true,deep:true});
</script>

<template>
  <div class="pe-panel pe-split">
    <section class="pe-block">
      <div class="pe-row"><h2>Beispielrechnung</h2><HelpHint hover icon="info" label="Was wird getestet?" text="Der Server ermittelt den Ablauf für diesen Fall. Es entstehen keine Rechnungen, Buchungen oder Nachrichten. Nutzerrechte und Zustellung werden bei der echten Ausführung geprüft."/></div>
      <div class="pe-switch">
        <button :aria-pressed="!form.outgoing" @click="form.outgoing=false">Eingang</button>
        <button :aria-pressed="form.outgoing" @click="form.outgoing=true">Ausgang</button>
      </div>
      <div class="pe-cols">
        <label>Bruttobetrag<input v-model="form.amount" inputmode="decimal"></label>
        <label>Währung<input maxlength="3" :value="form.currency" @input="form.currency=($event.target as HTMLInputElement).value.toUpperCase()"></label>
      </div>
      <div v-if="form.currency==='EUR'" class="pe-row"><button v-for="n in examples" :key="n" class="pe-chip" @click="form.amount=n">{{ n.replace('.',',') }} €</button></div>
      <AdminProcessChoice :state="state" kind="budgets" :ids="form.budgets" :single="!form.distributed" :label="form.distributed?'Betroffene Budgets':'Budget'" @change="form.budgets=$event"/>
      <p v-if="!form.budgets.length" class="pe-muted">Ohne konkretes Budget testen</p>
      <label class="pe-check"><input v-model="form.distributed" type="checkbox">Verteilung auf Budgetanteile</label>
      <template v-if="form.outgoing">
        <label class="pe-check"><input v-model="form.treasury" type="checkbox">Durch die Kasse erstellt</label>
        <label class="pe-check"><input v-model="form.voted" type="checkbox">Wahlamtsbudget simulieren</label>
      </template>
      <template v-else>
        <label class="pe-check"><input v-model="form.sole" type="checkbox">Einzige Kassenperson gibt das Budget frei</label>
        <label class="pe-check"><input v-model="form.blocked" type="checkbox">Sperre zusätzlich simulieren</label>
      </template>
      <label v-if="!form.distributed && form.currency==='EUR'" class="pe-check"><input v-model="form.top" type="checkbox">Höchstes gewähltes Gremium simulieren</label>
    </section>
    <section class="pe-block pe-inspect" aria-live="polite">
      <div v-if="draft && state.active?.integrity_valid && (state.active.document.policy_version||1)>=3" class="pe-switch">
        <button :aria-pressed="!active" @click="active=false">Entwurf</button><button :aria-pressed="active" @click="active=true">Aktiv</button>
      </div>
      <p v-if="error" class="pe-warning">{{ error }}</p>
      <template v-else-if="result">
        <h2>{{ form.outgoing?'Ausgang':'Eingang' }} · {{ title }}</h2>
        <p v-for="line in result.reasons" :key="line">{{ line }}</p>
        <p v-if="result.steps.some(s=>s.special)" class="pe-lock-note">
          <AppIcon name="lock"/> Vor der Zahlung ist eine zusätzliche Freigabe durch {{ [...new Set(result.steps.filter(s=>s.special).map(s=>s.responsible))].join(', ') }} erforderlich.
        </p>
        <ol class="pe-track">
          <li v-for="(s,i) in result.steps" :key="s.id" :class="{optional:s.optional,'pe-special':s.special}">
            <span class="pe-index">{{ i+1 }}</span>
            <button class="pe-step" :disabled="active || !s.source" @click="$emit('open',result.branch,s.source)">
              <span><small v-if="s.special" class="pe-caption">Zusatzschritt · Budgetampel</small><small v-if="s.inform">E-Mail · keine Freigabe</small><strong>{{ s.description }}</strong><small>{{ s.optional?'Optional · ':'' }}{{ s.responsible }}</small><small v-if="s.detail">{{ s.detail }}</small></span>
            </button>
          </li>
        </ol>
        <p v-for="line in result.skipped" :key="line" class="pe-muted">Bedingung nicht erfüllt · {{ line }}</p>
        <details v-if="result.staffing.length" open><summary>Aktuelle Zuständigkeiten</summary>
          <p v-for="line in result.staffing" :key="line">{{ line }}</p>
          <p class="pe-muted">Direkte Aufgaben nach aktueller Besetzung. Übergeordnete Berechtigte können je nach Rolle ebenfalls handeln.</p>
        </details>
        <p v-for="warning in result.warnings" :key="warning" :class="warning.startsWith('Ohne Budget')?'pe-muted':'pe-warning'">{{ warning }}</p>
        <button v-if="!active" class="secondary-button" @click="$emit('open',result.branch)">Im Ablaufeditor öffnen</button>
      </template>
      <p v-else>Ablauf wird geprüft …</p>
    </section>
  </div>
</template>

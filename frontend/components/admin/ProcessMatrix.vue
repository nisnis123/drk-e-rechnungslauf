<script setup lang="ts">
import { describe, enabled, extra, limit, newId, outgoing, setLimitEnabled, stage, type ProcessPlan, type State } from '~/utils/processEditor';
import { validThresholds, type ProcessThresholds } from '~/utils/processThresholds';
const plan = defineModel<ProcessPlan>('plan',{ required:true });
defineProps<{ editable:boolean; limits:boolean; state:State }>();
defineEmits<{ open:[path:string,step?:string] }>();
function change(out:boolean,k:keyof ProcessThresholds,event:Event) {
  plan.value[out?'outgoing_thresholds':'thresholds']={...limit(plan.value,out), [k]:(event.target as HTMLInputElement).value};
}
function separate() {
  if (plan.value.outgoing_thresholds) delete plan.value.outgoing_thresholds;
  else plan.value.outgoing_thresholds={...limit(plan.value)};
  for (const kind of ['info','approval'] as const) setLimitEnabled(plan.value,true,kind,enabled(plan.value,false,kind));
}
function addRule() {
  (plan.value.amount_rules ??= []).push({id:newId(),outgoing:false,amount:'',unit:0,inclusive:false,inform:false});
}
function removeRule(index:number) {
  plan.value.amount_rules!.splice(index,1);
  if (!plan.value.amount_rules!.length) delete plan.value.amount_rules;
}
</script>
<template>
  <div class="pe-panel">
    <section class="pe-block">
      <div class="pe-row"><h2>Wertgrenzen in EUR</h2>
        <HelpHint hover icon="info" label="Grenzen verstehen" text="Die Information beginnt genau am eingegebenen Betrag. Die Freigabe greift erst einen Cent über der zweiten Grenze. Maßgeblich ist der Bruttobetrag der Rechnung."/>
      </div>
      <div v-for="out in plan.outgoing_thresholds?[false,true]:[false]" :key="String(out)" class="pe-limits">
        <strong>{{ out?'Ausgang':plan.outgoing_thresholds?'Eingang':'Ein- und Ausgang' }}</strong>
        <div><label v-if="enabled(plan,out,'info')">Information ab (€)<input inputmode="decimal" :disabled="!limits" :value="limit(plan,out).leadership_information_eur_from" @input="change(out,'leadership_information_eur_from',$event)"></label>
          <button v-if="editable" class="pe-link" @click="setLimitEnabled(plan,out,'info',!enabled(plan,out,'info'))">
            <AppIcon :name="enabled(plan,out,'info')?'trash':'plus'"/>Information {{ enabled(plan,out,'info')?'entfernen':'hinzufügen' }}</button>
          <span v-else-if="!enabled(plan,out,'info')">Keine Informationsgrenze</span>
        </div>
        <div><label v-if="enabled(plan,out,'approval')">Freigabe über (€)<input inputmode="decimal" :disabled="!limits" :value="limit(plan,out).leadership_approval_eur_above" @input="change(out,'leadership_approval_eur_above',$event)"></label>
          <button v-if="editable" class="pe-link" @click="setLimitEnabled(plan,out,'approval',!enabled(plan,out,'approval'))">
            <AppIcon :name="enabled(plan,out,'approval')?'trash':'plus'"/>Freigabe {{ enabled(plan,out,'approval')?'entfernen':'hinzufügen' }}</button>
          <span v-else-if="!enabled(plan,out,'approval')">Keine Freigabegrenze</span>
        </div>
        <span v-if="!validThresholds(limit(plan,out),enabled(plan,out,'info') && enabled(plan,out,'approval'))" class="pe-warning">Positive Beträge in aufsteigender Reihenfolge eintragen.</span>
      </div>
      <label v-if="editable" class="pe-check"><input type="checkbox" :checked="!!plan.outgoing_thresholds" @change="separate">Für Ausgänge eigene Wertgrenzen verwenden</label>
      <p v-if="plan.disabled_limits?.length" class="pe-muted">Entfernte Grenzen deaktivieren die zugehörigen Fälle. Deren Schritte bleiben für eine spätere Aktivierung erhalten. Zusätzliche Wertgrenzen und die Budgetampel gelten unabhängig davon.</p>
      <div v-if="editable || plan.amount_rules?.length" class="pe-sub pe-rules">
        <h3>Zusätzliche Wertgrenzen</h3>
        <p class="pe-muted">Jede passende Regel greift vor Zahlung oder Versand, auch bei Direktversand. So kann zum Beispiel Controlling Ausgaben über 1.000 € zusätzlich freigeben. Bei „ab“ zählt der Grenzbetrag mit.</p>
        <div v-for="(rule,i) in plan.amount_rules" :key="rule.id" class="pe-rule">
          <label class="form-field">Richtung<select v-model="rule.outgoing" :disabled="!editable"><option :value="false">Eingang</option><option :value="true">Ausgang</option></select></label>
          <label class="form-field">Grenze<select v-model="rule.inclusive" :disabled="!editable"><option :value="true">Ab</option><option :value="false">Über</option></select></label>
          <label>Brutto (€)<input v-model="rule.amount" inputmode="decimal" :disabled="!editable"></label>
          <label class="form-field">Aktion<select v-model="rule.inform" :disabled="!editable"><option :value="false">Freigabe</option><option :value="true">E-Mail</option></select></label>
          <div class="pe-rule-unit">
            <AdminProcessChoice :state="state" kind="units" :ids="rule.unit?[rule.unit]:[]" single label="Einheit" :disabled="!editable" @change="rule.unit=$event[0] || 0"/>
            <button v-if="editable" type="button" class="pe-link pe-danger" :aria-label="'Wertgrenze '+(i+1)+' entfernen'" @click="removeRule(i)"><AppIcon name="trash"/></button>
          </div>
        </div>
        <button v-if="editable" class="secondary-button" :disabled="(plan.amount_rules?.length || 0)>=30" @click="addRule">+ Wertgrenze hinzufügen</button>
      </div>
    </section>
    <div v-for="out in [false,true]" :key="String(out)" class="pe-matrix">
      <div class="pe-mrow pe-mhead"><strong>{{ out?'Ausgang':'Eingang' }}</strong><span>Prüfung und Abschluss</span><span>Leitung / Besonderheit</span><span>Zusatzprüfungen</span></div>
      <button v-for="b in plan.branches.filter(b=>outgoing(b.key)===out)" :key="b.key" class="pe-mrow" @click="$emit('open',b.key)">
        <strong>{{ describe(plan,b)[0] }}</strong><span>{{ describe(plan,b)[1] }}</span><span>{{ describe(plan,b)[2] }}</span>
        <span>{{ b.steps.filter(extra).map(stage).join(' · ') || '–' }}</span><AppIcon name="chevron"/>
      </button>
    </div>
    <section v-if="enabled(plan,true,'approval')" class="pe-block">
      <div class="pe-row"><h3>Direktversand einschränken</h3><HelpHint hover icon="info" label="Ausnahmen erklären" text="Ohne Einschränkung versendet die Kasse eigene EUR-Rechnungen direkt. Die Kassenrolle hat Vorrang vor Wahlamt. Bei einer Verteilung gelten immer die normalen Grenzen."/></div>
      <label class="pe-check"><input v-model="plan.treasury_limit" type="checkbox" :disabled="!editable">Auch bei Erstellung durch die Kasse oberhalb der Grenze eine unabhängige Leitung verlangen</label>
      <label class="pe-check"><input v-model="plan.elected_limit" type="checkbox" :disabled="!editable">Auch bei Wahlamtsbudgets oberhalb der Grenze eine unabhängige Leitung verlangen</label>
      <p class="pe-muted">Bei Verteilung zählt die Gesamtsumme und die regulären Betragsgrenzen gelten. Abweichende Fälle lassen sich im Fallassistenten testen.</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { defaultWaiverLimit } from '~/utils/processThresholds';
import type { State, ProcessPlan } from '~/utils/processEditor';
const plan = defineModel<ProcessPlan>('plan',{ required:true });
defineProps<{ state:State; editable:boolean }>();
const value=(e:Event)=>(e.target as HTMLInputElement).value;
function switchRule(key:'bank_statement_closure'|'manual_separation',event:Event) {
  const v=value(event);
  // A change to statement handling must not change who may pay manually.
  if (key==='bank_statement_closure' && plan.value.manual_separation == null)
    plan.value.manual_separation=plan.value.bank_statement_closure === false;
  if (!v) Reflect.deleteProperty(plan.value,key);
  else plan.value[key]=v==='true';
}
function days(key:'first_reminder_days'|'second_reminder_days',event:Event) {
  if (value(event)==='') Reflect.deleteProperty(plan.value,key);
  else plan.value[key]=Number(value(event));
}
function toggle(field:string) {
  const fields=new Set(plan.value.incoming_required_fields);
  if (!fields.delete(field)) fields.add(field);
  plan.value.incoming_required_fields=[...fields];
}
function add() {
  (plan.value.conditional_fields ??= []).push({kind:'invoice',payment_method:'transfer',fields:['iban']});
}
</script>
<template>
  <div class="pe-panel">
    <div class="pe-split">
      <section class="pe-block">
        <div class="pe-row"><h2>Pflichtfelder im Eingang</h2><HelpHint hover icon="info" label="Wann gelten die Felder?" text="Die signierte Fassung bestimmt die Pflichtfelder auch für spätere Korrekturen. Alle zum Beleg passenden Bedingungen gelten gemeinsam."/></div>
        <p class="pe-muted">Immer erforderlich sind {{ Object.values(state.fixed_incoming_fields).join(', ') }}.</p>
        <fieldset :disabled="!editable">
          <div class="pe-checks"><label v-for="(label,id) in state.incoming_fields" :key="id">
            <input type="checkbox" :checked="plan.incoming_required_fields?.includes(id)" @change="toggle(id)">{{ label }}
          </label></div>
          <div v-for="(rule,i) in plan.conditional_fields" :key="i" class="pe-sub">
            <div class="pe-cols">
              <label>Belegart<select v-model="rule.kind"><option value="any">Alle</option><option value="invoice">Rechnung</option><option value="credit">Lieferantengutschrift</option><option value="self_billed">Eigene Gutschrift</option></select></label>
              <label>Zahlungsart<select v-model="rule.payment_method"><option value="any">Alle</option><option value="transfer">Überweisung</option><option value="direct_debit">Lastschrift</option></select></label>
            </div>
            <div class="pe-checks"><label v-for="(label,id) in state.incoming_fields" :key="id">
              <input v-model="rule.fields" type="checkbox" :value="id">{{ label }}
            </label></div>
            <button v-if="editable" class="pe-link pe-danger" @click="plan.conditional_fields!.splice(i,1)">Bedingung entfernen</button>
          </div>
          <button v-if="editable" class="pe-link" :disabled="(plan.conditional_fields?.length||0)>=12" @click="add"><AppIcon name="plus"/>Bedingung hinzufügen</button>
        </fieldset>
        <h3>Zahlungserinnerungen im Ausgang</h3>
        <p class="pe-muted">Frühester manueller Versand in Kalendertagen. Leer lassen für die bisherige Regel ohne zusätzliche Sperre. Mahnpausen bleiben erhalten.</p>
        <fieldset class="pe-cols" :disabled="!editable">
          <label>Tage zur Fälligkeit<input type="number" min="-90" max="90" placeholder="z. B. −3" :value="plan.first_reminder_days" @input="days('first_reminder_days',$event)"></label>
          <label>Abstand zur ersten Erinnerung<input type="number" min="0" max="90" placeholder="z. B. 14" :value="plan.second_reminder_days" @input="days('second_reminder_days',$event)"></label>
        </fieldset>
      </section>
      <section class="pe-block pe-inspect">
        <div class="pe-row"><h2>Kasse und Kontonachweis</h2><HelpHint hover icon="info" label="Unabhängigkeit erklären" text="Der Kontonachweis ersetzt keine fehlende Freigabe. Die bisherige Regel kann für bereits erfasste Umsätze einen Abschluss durch dieselbe Person zulassen. Eine ausdrückliche Umstellung gilt für neue Belege."/></div>
        <fieldset :disabled="!editable">
          <label>Abschluss durch bisherige Prüfer mit Kontoauszug
            <select :value="String(plan.bank_statement_closure ?? '')" @change="switchRule('bank_statement_closure',$event)">
              <option value="">Bestandsregel für vorab gebuchte Umsätze</option><option value="false">Weitere Kassenperson erforderlich</option><option value="true">Mit Kontonachweis zulässig</option>
            </select>
          </label>
          <label>Manuelle Zahlungsbestätigung
            <select :value="String(plan.manual_separation ?? '')" @change="switchRule('manual_separation',$event)">
              <option value="">Regel für Kontonachweise übernehmen</option><option value="true">Keine Bestätigung durch frühere Finanzprüfer</option><option value="false">Ausnahme nach unabhängiger Leitung zulassen</option>
            </select>
          </label>
          <p class="pe-muted">Manuell bedeutet, dass die Kasse die Zahlung direkt am Beleg bestätigt, etwa nach einer Überweisung im Onlinebanking.</p>
          <details>
            <summary>Drei Varianten am Beispiel einer Rechnung über 300 €</summary>
            <p>Anna ist die einzige Kassenperson und hat das Budget freigegeben. Ben übernimmt die unabhängige Leitungsfreigabe.</p>
            <p><strong>Regel für Kontonachweise übernehmen.</strong> Verlangt die obere Einstellung eine weitere Kassenperson, gilt das auch manuell. Sonst greift für Anna die Ausnahme nach Bens Zustimmung.</p>
            <p><strong>Keine Bestätigung durch frühere Finanzprüfer.</strong> Anna und Ben dürfen die Zahlung nicht bestätigen. Eine weitere Kassenperson muss übernehmen.</p>
            <p><strong>Ausnahme nach unabhängiger Leitung.</strong> Anna darf nach Bens Zustimmung selbst bestätigen. Ohne diese Freigabe bleibt die Zahlung gesperrt. Bei mehreren Kassenpersonen übernimmt eine andere Person.</p>
          </details>
          <p class="pe-muted"><strong>Aktuelle Wirkung</strong> · {{ plan.manual_separation ?? (plan.bank_statement_closure === false) ? 'Bei eigener Budgetfreigabe wird auch nach Leitungsfreigabe eine zweite Kassenperson benötigt.' : 'Eine alleinige Kassenperson darf nach eigener Budgetfreigabe erst nach einer unabhängigen Leitungsfreigabe bestätigen.' }}</p>
          <label>Verzicht durch die Kasse bis einschließlich (€)<input inputmode="decimal" :value="plan.waiver_limit_eur ?? defaultWaiverLimit" @input="plan.waiver_limit_eur=value($event)"></label>
          <p class="pe-muted">Bei 0 € benötigt jeder positive Verzicht die Leitung.</p>
          <h3>Alle Bankimporte</h3>
          <label class="pe-check"><input v-model="plan.bank_require_allocation" type="checkbox">Zuordnung jedes Umsatzes verlangen</label>
          <p class="pe-muted">Diese Vorgabe gilt nach der Signatur für alle Importe, auch bei älteren Rechnungen.</p>
        </fieldset>
      </section>
    </div>
  </div>
</template>

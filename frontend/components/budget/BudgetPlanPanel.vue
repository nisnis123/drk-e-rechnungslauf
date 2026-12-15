<script setup lang="ts">
import { computed } from 'vue';
import { budgetTargetProgress, budgetPaymentProgress, chartMoney } from '~/utils/budgetCharts';

const props = defineProps<{ kind: 'income' | 'expense'; planned: number | null; paid: number; open: number }>();
const income = computed(() => props.kind === 'income');
const bars = computed(() => budgetPaymentProgress(props.planned, props.paid, props.open));
const progress = computed(() => budgetTargetProgress(props.planned, props.paid));
const percent = computed(() => progress.value.percent === null ? null : new Intl.NumberFormat('de-DE', {
  maximumFractionDigits: 1,
}).format(progress.value.percent));
const label = computed(() => `${income.value ? 'Einnahmen' : 'Ausgaben'}: ${props.planned === null ? 'kein Plan hinterlegt' : `${chartMoney(props.planned)} geplant`}, ${chartMoney(props.paid)} tatsächlich bezahlt, ${chartMoney(props.open)} offen (schraffiert)${percent.value === null ? '' : `, ${percent.value} Prozent des Plans`}`);
</script>

<template>
  <section class="plan-panel" :class="kind" :aria-label="income ? 'Einnahmen: Plan und Ist' : 'Ausgaben: Plan und Ist'">
    <h3><span class="kind-dot" aria-hidden="true" />{{ income ? 'Einnahmen' : 'Ausgaben' }}</h3>
    <dl class="plan-metrics">
      <div><dt>Geplant</dt><dd :class="{ unset: planned === null }">{{ planned === null ? 'Nicht festgelegt' : chartMoney(planned) }}</dd></div>
      <div><dt>{{ income ? 'Tatsächlich eingegangen' : 'Tatsächlich bezahlt' }}</dt><dd class="actual">{{ chartMoney(paid) }}</dd></div>
    </dl>
    <div class="plan-progress">
      <div class="progress-label"><strong>{{ percent === null ? (planned === null ? 'Kein Planziel hinterlegt' : 'Plan: 0,00 €') : `${percent} % des Plans` }}</strong><span v-if="planned !== null">{{ income ? 'Einnahmenziel' : 'Ausgabenlimit' }}</span></div>
      <div class="target-track" role="img" :aria-label="label">
        <!-- Clip the segments without clipping the protruding plan marker. -->
        <span class="target-segments">
          <span v-if="bars.paidPercent > 0" class="target-fill" :style="{ width: `${bars.paidPercent}%` }" />
          <span v-if="bars.openPercent > 0" class="target-open" :style="{ width: `${bars.openPercent}%` }" />
        </span>
        <span v-if="bars.markerPercent !== null" class="target-marker" :style="{ left: `${bars.markerPercent}%` }" aria-hidden="true" />
      </div>
      <p v-if="progress.excess > 0" class="plan-result" :class="income ? 'surplus' : 'overspend'" role="status">
        <strong>{{ income ? 'Mehreinnahmen' : 'Warnung: Mehrausgaben' }}</strong>
        {{ chartMoney(progress.excess) }} {{ income ? 'über dem Einnahmenziel' : 'über dem Ausgabenbudget' }}.
      </p>
    </div>
    <div class="open-amount"><span>{{ income ? 'Offene Ausgangsrechnungen' : 'Offene Eingangsrechnungen' }}<small>Noch nicht im tatsächlichen Betrag enthalten</small></span><strong>{{ chartMoney(open) }}</strong></div>
  </section>
</template>

<style scoped>
.plan-panel{--bar-color:var(--success-text);min-width:0;display:flex;flex-direction:column;gap:22px;border:1px solid var(--line);border-radius:12px;padding:22px}.expense{--bar-color:var(--danger-text)}h3{display:flex;align-items:center;gap:9px;font-size:19px;font-weight:650;color:var(--heading)}.kind-dot{height:10px;width:10px;border-radius:50%;background:var(--bar-color);flex-shrink:0}.plan-metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.plan-metrics dt{font-size:13px;color:var(--muted);min-height:2.7em;line-height:1.35}.plan-metrics dd{font-size:clamp(20px,2.2vw,28px);font-weight:650;letter-spacing:-.03em;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;margin:0}.plan-metrics .unset{font-size:19px;font-weight:500;letter-spacing:0;color:var(--muted)}.income .actual{color:var(--success-text)}.plan-progress{display:grid;gap:12px}.progress-label{display:flex;justify-content:space-between;flex-wrap:wrap;gap:5px 12px;font-size:12px}.progress-label span{color:var(--muted)}.target-track{display:flex;position:relative;height:22px;border-radius:5px;background:var(--surface-subtle);box-shadow:inset 0 0 0 1px var(--line)}.target-fill,.target-open{display:block;height:100%;flex-shrink:0}.target-fill{background:var(--bar-color);border-radius:0}.target-open{background:repeating-linear-gradient(135deg,var(--bar-color) 0px,var(--bar-color) 2px,transparent 2px,transparent 6px);border-radius:0}.target-marker{position:absolute;top:-5px;bottom:-5px;width:2px;background:var(--heading);box-shadow:0 0 0 1px var(--surface);transform:translateX(-1px)}.plan-result{font-size:13px;line-height:1.5;padding:10px 12px;border:1px solid;border-radius:8px;margin-top:3px}.plan-result strong{display:block}.surplus{color:var(--success-text);background:var(--success-bg);border-color:var(--success-line)}.overspend{color:var(--danger-text);background:var(--danger-bg);border-color:var(--danger-line)}.open-amount{margin-top:auto;padding-top:17px;border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:12px;font-size:12px;align-items:start}.open-amount small{display:block;color:var(--muted);font-size:11px;margin-top:4px;line-height:1.5}.open-amount strong{text-align:right;font-variant-numeric:tabular-nums;flex-shrink:0}
@media(max-width:480px){.plan-panel{padding:16px;gap:18px}.plan-metrics{grid-template-columns:1fr;gap:16px}.plan-metrics dt{min-height:0;margin-bottom:5px}.plan-metrics dd{font-size:24px}.open-amount{flex-wrap:wrap}}
.target-segments{position:absolute;inset:0;display:flex;overflow:hidden;border-radius:inherit}.target-segments>:first-child{border-top-left-radius:5px;border-bottom-left-radius:5px}.target-segments>:last-child{border-top-right-radius:5px;border-bottom-right-radius:5px}
</style>

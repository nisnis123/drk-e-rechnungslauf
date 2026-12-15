<template>
  <section class="kind" aria-label="Belegart">
    <div class="kind-header">
      <strong>Belegart</strong>
      <div v-if="!locked" role="group" aria-label="Belegart wählen" class="switch">
        <button type="button" :aria-pressed="modelValue === 'invoice'" :disabled="fixed" @click="choose('invoice')">
          <AppIcon name="document" />Rechnung
        </button>
        <button type="button" :aria-pressed="modelValue !== 'invoice'" :disabled="fixed" @click="choose(allowStandalone ? 'credit' : 'correction')">
          <AppIcon name="creditIn" />Gutschrift
        </button>
      </div>
      <span v-else>{{ modelValue === 'credit' ? 'Lieferantengutschrift' : 'Eingangsrechnung' }}</span>
    </div>
    <label v-if="!locked && modelValue !== 'invoice' && allowReference" class="reference">
      <input
        type="checkbox" :checked="modelValue === 'correction'" :disabled="!allowStandalone"
        @change="choose(($event.target as HTMLInputElement).checked ? 'correction' : 'credit')">
      Bezieht sich auf eine erfasste Rechnung
    </label>
    <div v-if="modelValue === 'credit'" class="credit" role="status">
      <AppIcon name="creditIn" /><span><b>Lieferantengutschrift ohne Rechnungsbezug</b>
      Als Einnahme vorgesehen. Nur die Kasse kann beim Ausgleich eine Ausgabenminderung wählen.</span>
    </div>
    <p v-else-if="modelValue === 'correction'" class="subtle">Storno oder Gutschrift der ursprünglichen Rechnung zuordnen.</p>
  </section>
</template>
<script setup lang="ts">
import type { IncomingKind } from '~/types/incomingCancellation';
const props = defineProps<{ modelValue: IncomingKind; fixed: boolean; allowStandalone: boolean; allowReference: boolean; locked?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [kind: IncomingKind] }>();
function choose(kind: IncomingKind) {
  if (props.locked || kind === props.modelValue || (props.fixed && (kind === 'invoice' || !props.allowStandalone))) return;
  if ((kind === 'credit' && !props.allowStandalone) || (kind === 'correction' && !props.allowReference)) return;
  emit('update:modelValue', kind);
}
</script>
<style scoped>
.kind { display:grid; gap:12px; }
.kind-header,.reference,.credit,.switch button { display:flex;align-items:center;gap:9px; }
.kind-header { justify-content:space-between;flex-wrap:wrap; }
.switch { display:flex;flex-wrap:wrap;gap:3px;background:var(--surface-subtle);border:1px solid var(--line);border-radius:10px;padding:3px; }
.switch button { border:1px solid transparent;border-radius:7px;min-height:36px;padding:6px 12px;font-size:13px;font-weight:600;color:var(--muted); }
.switch button[aria-pressed=true] { background:var(--surface);color:var(--text);border-color:var(--line);box-shadow:0 1px 3px #0001; }
.kind svg { width:17px;height:17px;flex-shrink:0; }
.reference { font-weight:550;font-size:14px;cursor:pointer; }
.reference input { width:18px;height:18px;accent-color:var(--accent-text); }
.credit { padding:12px;border-radius:9px;background:var(--success-bg);color:var(--success-text);font-size:13px;line-height:1.55;align-items:start; }
.credit svg { margin-top:2px; }
.credit b { display:block; }
</style>

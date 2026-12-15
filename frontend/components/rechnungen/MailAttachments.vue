<script setup lang="ts">
import type { AttachmentOptions } from '~/utils/invoiceDispatch';

const props = defineProps<{ options: AttachmentOptions; disabled?: boolean }>();
const extra = defineModel<boolean>({ required: true });
const names = computed(() => extra.value
  ? [...props.options.primary, ...props.options.additional]
  : props.options.primary);
const isHybrid = computed(() => props.options.primary[0]?.toLowerCase().endsWith('.pdf'));
const multiple = computed(() => props.options.primary.length > 1);
</script>

<template>
  <section class="mail-attachments" aria-label="E-Mail-Anhänge">
    <div aria-live="polite" aria-atomic="true">
      <strong>{{ names.length === 1 ? '1 Anhang' : names.length + ' Anhänge' }}</strong>
      <ul>
        <li v-for="(name, index) in names" :key="index">
          <span>{{ name.toLowerCase().endsWith('.xml') ? 'XML' : 'PDF' }}</span>{{ name }}
        </li>
      </ul>
      <p v-if="multiple">Die zugehörigen Teilgutschriften werden ebenfalls mitgeschickt.</p>
      <p v-else-if="isHybrid">Das ZUGFeRD-PDF enthält bereits die XML-Datei.</p>
      <p v-else>Die XML-Datei ist die vollständige XRechnung.</p>
    </div>
    <details>
      <summary>Weitere Versandoptionen</summary>
      <label>
        <input v-model="extra" type="checkbox" :disabled="disabled">
        <span>{{ isHybrid ? 'XML-Datei zusätzlich anhängen' : 'PDF-Leseansicht zusätzlich anhängen' }}{{ multiple ? ' (je Beleg)' : '' }}</span>
      </label>
      <p>Wählen Sie diese Option nur, wenn der Empfänger beide Dateien akzeptiert. Die Auswahl gilt für diese E-Mail.</p>
    </details>
  </section>
</template>

<style scoped>
.mail-attachments {min-width:0;margin:14px 0 4px;font-size:13px;line-height:1.45;text-align:left;color:var(--text);overflow-wrap:anywhere}
ul {list-style:none;padding:0;margin:6px 0;display:grid;gap:5px}
li {display:flex;align-items:baseline;gap:7px;min-width:0;font-variant-numeric:tabular-nums}
li span {flex:none;font-size:10px;font-weight:700;letter-spacing:.03em;color:var(--accent-text);background:var(--surface-subtle);border:1px solid var(--line);border-radius:4px;padding:1px 5px}
p {color:var(--muted);margin:4px 0}
summary {cursor:pointer;color:var(--accent-text);font-weight:600;padding:6px 0}
label {display:flex;align-items:flex-start;gap:8px;cursor:pointer;font-weight:600;margin:4px 0}
input[type="checkbox"] {flex:none;width:16px;height:16px;margin:2px 0 0;accent-color:var(--accent)}
</style>

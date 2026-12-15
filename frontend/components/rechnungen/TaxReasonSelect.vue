<script setup lang="ts">
import { taxReasonEndpoint, taxReasonOptionsKey, type TaxReasonCatalog } from '~/utils/taxReasons';

const props = withDefaults(defineProps<{ category: string; label?: string }>(), {
  label: 'Begründung der Steuerbehandlung',
});
const reasonId = useId();
const reason = defineModel<string | null>({ required: true });
const { data: catalog, error } = useFetch<TaxReasonCatalog>(taxReasonEndpoint, {
  key: taxReasonOptionsKey,
  lazy: true,
  dedupe: 'defer',
});
const options = computed(() => catalog.value?.items.filter(option => option.category === props.category) ?? []);
const custom = ref(false);
const selected = computed(() => custom.value ? undefined : options.value.find(option => option.basis === reason.value));
const choice = computed(() => selected.value ? 'basis:' + selected.value.basis : custom.value || reason.value ? 'other' : '');
watch(() => props.category, () => { custom.value = false; });

function select(event: Event) {
  const value = (event.target as HTMLSelectElement).value;
  custom.value = value === 'other';
  reason.value = custom.value ? '' : value.slice('basis:'.length) || null;
}
</script>

<template>
  <div class="tax-reason-fields">
    <div class="form-field">
      <label :for="reasonId">{{ label }}</label>
      <div class="tax-reason-control">
        <select :id="reasonId" :value="choice" name="steuerbefreiungsgrund" required @change="select">
          <option disabled value="">Rechtsgrundlage auswählen</option>
          <option v-for="option in options" :key="option.basis" :value="'basis:' + option.basis">{{ option.label }}</option>
          <option value="other">Sonstiges</option>
        </select>
        <HelpHint v-if="selected?.help" :label="label" :text="selected.help" hover />
      </div>
    </div>
    <small v-if="error" class="subtle" role="status">Der Katalog konnte nicht geladen werden. Die Rechtsgrundlage kann unter „Sonstiges“ eingegeben werden.</small>
    <label v-if="choice === 'other'" class="form-field">Rechtsgrundlage für die Rechnung
      <input v-model="reason" required pattern=".*\S.*" maxlength="250" placeholder="z. B. § 4 Nr. 20 Buchst. a UStG">
    </label>
  </div>
</template>

<style scoped>
.tax-reason-fields { display: grid; gap: 8px; min-width: 0; }
.tax-reason-control { display: flex; align-items: center; gap: 8px; }
.tax-reason-control select { flex: 1; }
</style>

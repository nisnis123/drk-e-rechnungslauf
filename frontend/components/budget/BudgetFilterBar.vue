<template>
  <div class="flex flex-wrap items-center gap-3 mb-6 sm:flex-nowrap">
    <div class="relative min-w-[110px] shrink-0">
      <select
        v-model="yearFilter"
        aria-label="Haushaltsjahr"
        class="select-field"
      >
        <option value="">Alle Jahre</option>
        <option v-for="year in jahrOptionen" :key="year" :value="year">
          {{ year }}
        </option>
      </select>
      <DropdownIcon />
    </div>

    <div class="flex min-w-0 items-center gap-3">
      <div class="relative min-w-0 sm:min-w-[220px]">
        <select
          v-model="unitFilter"
          aria-label="Organisationseinheit"
          class="select-field"
        >
          <option value="">Gesamtverein</option>
          <option v-for="unit in units" :key="unit.id" :value="String(unit.id)">
            {{ unit.name }}
          </option>
        </select>
        <DropdownIcon />
      </div>

      <button
        v-if="isFilterActive"
        type="button"
        class="shrink-0 px-4 py-2 bg-gray-200 text-gray-700 rounded hover:bg-gray-300 text-sm"
        @click="resetFilter"
      >
        Zurücksetzen
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">

const emit = defineEmits<{
  (e: "change", value: { year: string; unit: string }): void;
}>();

const props = defineProps<{
  budgets: {
    datum?: string;
    end_date?: string;
    organisationseinheit: string;
  }[];
  units?: { id: number; name: string }[];
  selectedYear: string;
  selectedUnit: string;
}>();

const currentYear = String(new Date().getFullYear());
const yearFilter = computed({
  get: () => props.selectedYear,
  set: (year: string) => emit("change", { year, unit: props.selectedUnit }),
});
const unitFilter = computed({
  get: () => props.selectedUnit,
  set: (unit: string) => emit("change", { year: props.selectedYear, unit }),
});

// Dynamische Jahr-Optionen aus budgets (Datum analysieren!)
const jahrOptionen = computed(() => {
  const jahre = new Set([currentYear]);
  if (props.selectedYear) jahre.add(props.selectedYear);

  props.budgets.forEach((b) => {
    if (b.datum && typeof b.datum === 'string' && b.datum.split('.').length === 3) {
      const year = b.datum.split('.')[2];
      if (year) {
        const end = Number(b.end_date?.slice(0, 4) || year);
        for (let value = Number(year); value <= end; value++) jahre.add(String(value));
      }
    }
  });
  return Array.from(jahre).sort((a, b) => b.localeCompare(a));
});

const isFilterActive = computed(() => props.selectedYear !== currentYear || !!props.selectedUnit);

function resetFilter() {
  emit("change", { year: currentYear, unit: "" });
}
</script>

<script lang="ts">

export default {
  components: {
    DropdownIcon: {
      render() {
        return h(
          "div",
          {
            class:
              "pointer-events-none absolute inset-y-0 right-2 flex items-center",
          },
          [
            h(
              "svg",
              {
                class: "w-4 h-4 text-mittelgrau",
                fill: "none",
                stroke: "currentColor",
                "stroke-width": "2",
                viewBox: "0 0 24 24",
              },
              [
                h("path", {
                  "stroke-linecap": "round",
                  "stroke-linejoin": "round",
                  d: "M19 9l-7 7-7-7",
                }),
              ]
            ),
          ]
        );
      },
    },
  },
};
</script>

<style scoped>
.select-field {
  @apply w-full py-2 pl-2 pr-8 text-sm bg-white rounded-md shadow border text-dunkelgrau focus:outline-none focus:ring-2 focus:ring-drk_rot appearance-none;
}
</style>

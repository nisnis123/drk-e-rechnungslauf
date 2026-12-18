<!-- components/rechnungen/RechnungsausgangFilterBar.vue -->
<template>
  <div
    v-if="showFilterModal"
    class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
  >
    <div class="bg-white rounded-lg shadow-xl w-full max-w-md">
      <div
        class="flex justify-between items-center p-4 border-b border-mittelgrau"
      >
        <h2 class="text-lg font-medium text-dunkelgrau">
          Ausgangsrechnungen filtern
        </h2>
        <button
          class="text-mittelgrau hover:text-dunkelrot"
          @click="showFilterModal = false"
        >
          <svg
            xmlns="http://www.w3.org/2000/svg"
            class="h-6 w-6"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
          >
            <path
              stroke-linecap="round"
              stroke-linejoin="round"
              stroke-width="2"
              d="M6 18L18 6M6 6l12 12"
            />
          </svg>
        </button>
      </div>

      <div class="p-4 space-y-4">
        <div>
          <label class="block text-sm font-medium text-dunkelgrau mb-1"
            >Rechnungsnummer</label
          >
          <SearchInput
            v-model="filterValues.rechnungsnummer"
            type="text"
            class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
            placeholder="z.B. AR-1220" endpoint="/api/v1/invoices/" :fields="['invoice_number']" :query="{ is_outgoing: true }" />
        </div>

        <div>
          <label class="block text-sm font-medium text-dunkelgrau mb-1"
            >Betreff/Beschreibung</label
          >
          <SearchInput
            v-model="filterValues.betreff"
            type="text"
            class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
            placeholder="z.B. Lieferung Mai 2025" endpoint="/api/v1/invoices/" :fields="['description']" :query="{ is_outgoing: true }" />
        </div>

        <div>
          <label class="block text-sm font-medium text-dunkelgrau mb-1"
            >Budget</label
          >
          <SearchInput
            v-model="filterValues.organisationseinheit"
            type="text"
            class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
            placeholder="z.B. Sanitätswesen" endpoint="/api/v1/budgets/" />
        </div>

        <div>
          <label class="block text-sm font-medium text-dunkelgrau mb-1"
            >Workflow-Status</label
          >
          <select
            v-model="filterValues.status"
            class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
          >
            <option value="">Alle</option>
            <option v-for="status in statusOptions" :key="status" :value="status">
              {{ status }}
            </option>
          </select>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1"
              >Datum von</label
            >
            <input
              v-model="filterValues.dateFrom"
              type="date"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
            >
          </div>
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1"
              >Datum bis</label
            >
            <input
              v-model="filterValues.dateTo"
              type="date"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
            >
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1"
              >Betrag von</label
            >
            <input
              v-model="filterValues.betragFrom"
              type="number"
              min="0"
              step="0.01"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="0,00 €"
            >
          </div>
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1"
              >Betrag bis</label
            >
            <input
              v-model="filterValues.betragTo"
              type="number"
              min="0"
              step="0.01"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="10000,00 €"
            >
          </div>
        </div>
      </div>

      <div class="flex justify-end gap-2 p-4 border-t border-mittelgrau">
        <button
          class="px-4 py-2 bg-hellgrau text-dunkelgrau rounded-md hover:bg-mittelgrau"
          @click="resetFilters"
        >
          Zurücksetzen
        </button>
        <button
          class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot"
          @click="applyFilters"
        >
          Filter anwenden
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";


// Props & Emits
const props = defineProps({
  showFilter: {
    type: Boolean,
    default: false,
  },
});

const emit = defineEmits([
  "update:showFilter",
  "apply-filters",
  "reset-filters",
]);

// Filter-Zustand
const showFilterModal = computed({
  get: () => props.showFilter,
  set: (value) => emit("update:showFilter", value),
});

// Filter-Werte
const filterValues = ref({
  rechnungsnummer: "",
  betreff: "",
  organisationseinheit: "",
  status: "",
  dateFrom: "",
  dateTo: "",
  betragFrom: "",
  betragTo: "",
});

// Workflow-Status-Optionen für Ausgangsrechnungen
const statusOptions = [
  "Bestätigen",
  "An Kunde senden",
  "Zahlungseingang bestätigen",
  "Erste Erinnerung versenden",
  "Zweite Zahlungserinnerung versenden",
  "Mahnverfahren einleiten",
  "Abgeschlossen",
];

// Filter anwenden
const applyFilters = () => {
  // Filter-Struktur für TanStack
  const filters = [];

  if (filterValues.value.rechnungsnummer) {
    filters.push({
      id: "rechnungsnummer",
      value: filterValues.value.rechnungsnummer,
    });
  }

  if (filterValues.value.betreff) {
    filters.push({
      id: "posten", // Filter-ID auf 'posten' setzen, damit es auf die Spalte 'Beschreibung' mapped
      value: filterValues.value.betreff,
    });
  }

  if (filterValues.value.organisationseinheit) {
    filters.push({
      id: "budget_name", // Filter jetzt auf Budget-Spalte
      value: filterValues.value.organisationseinheit,
    });
  }
  if (filterValues.value.status) {
    filters.push({
      id: "workflow", // Filter auf workflow-Spalte statt status-Spalte
      value: filterValues.value.status,
    });
  }

  if (filterValues.value.dateFrom || filterValues.value.dateTo) {
    filters.push({
      id: "datum",
      value: {
        from: filterValues.value.dateFrom,
        to: filterValues.value.dateTo,
      },
    });
  }

  if (filterValues.value.betragFrom || filterValues.value.betragTo) {
    filters.push({
      id: "betrag",
      value: {
        from: filterValues.value.betragFrom
          ? parseFloat(filterValues.value.betragFrom)
          : undefined,
        to: filterValues.value.betragTo
          ? parseFloat(filterValues.value.betragTo)
          : undefined,
      },
    });
  }

  emit("apply-filters", filters);
  showFilterModal.value = false;
};

// Filter zurücksetzen
const resetFilters = () => {
  Object.keys(filterValues.value).forEach((key) => {
    filterValues.value[key as keyof typeof filterValues.value] = "";
  });

  emit("reset-filters");
};
</script>

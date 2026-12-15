<!-- components/rechnungen/RechnungseingangFilterBar.vue -->
<template>
    <div
      v-if="showFilterModal"
      class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div class="bg-white rounded-lg shadow-xl w-full max-w-md max-h-full overflow-y-auto">
        <div class="flex justify-between items-center p-4 border-b border-mittelgrau">
          <h2 class="text-lg font-medium text-dunkelgrau">Rechnungen filtern</h2>
          <button
            class="text-mittelgrau hover:text-dunkelrot"
            aria-label="Filter schließen"
            @click="cancelFilters"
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
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Rechnungsnummer</label>
            <SearchInput
              v-model="filterValues.rechnungsnummer"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. RE-1220" endpoint="/api/v1/invoices/" :fields="['invoice_number']" :query="invoiceQuery" />
          </div>
  
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Posten</label>
            <SearchInput
              v-model="filterValues.posten"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. Max Mustermann" endpoint="/api/v1/invoices/" :fields="['description']" :query="invoiceQuery" />
          </div>
  
          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Organisationseinheit</label>
            <SearchInput
              v-model="filterValues.organisationseinheit"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. Sanitätswesen" endpoint="/api/v1/org-units/" />
          </div>
  
          <div class="grid grid-cols-2 gap-3">
            <label class="text-sm font-medium text-dunkelgrau">Status
              <select v-model="filterValues.status" class="block mt-1 w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot">
                <option value="">Alle</option>
                <option v-for="status in statusOptions" :key="status.value" :value="status.value">
                  {{ status.label }}
                </option>
              </select>
            </label>
            <label class="text-sm font-medium text-dunkelgrau">Belegart
              <select v-model="filterValues.belegart" class="block mt-1 w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot">
                <option value="">Alle Belege</option>
                <option value="invoice">Rechnungen</option>
                <option value="credit">Gutschriften</option>
              </select>
            </label>
          </div>
  
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Datum von</label>
              <input
                v-model="filterValues.dateFrom"
                type="date"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              >
            </div>
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Datum bis</label>
              <input
                v-model="filterValues.dateTo"
                type="date"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              >
            </div>
          </div>
  
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Betrag von</label>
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
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Betrag bis</label>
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
  import { ref, computed } from 'vue';
  import { RechnungsFilterTab, DEFAULT_TAB_FILTERS } from './typesRechnungseingang';
  
  // Props & Emits
  const props = defineProps({
    showFilter: {
      type: Boolean,
      default: false
    }
  });
  
  const emit = defineEmits(['update:showFilter', 'apply-filters', 'reset-filters']);
  
  // Filter-Zustand
  const showFilterModal = computed({
    get: () => props.showFilter,
    set: (value) => emit('update:showFilter', value)
  });
  
  // Filter-Werte
  const defaults = {
    rechnungsnummer: '',
    posten: '',
    organisationseinheit: '',
    status: '',
    belegart: '',
    dateFrom: '',
    dateTo: '',
    betragFrom: '',
    betragTo: ''
  };
  let applied = defaults;
  const filterValues = ref({ ...defaults });
  const invoiceQuery = computed(() => ({
    is_outgoing: false,
    ...(filterValues.value.belegart ? { is_supplier_credit: filterValues.value.belegart === 'credit' } : {})
  }));
  const cancelFilters = () => {
    filterValues.value = { ...applied };
    showFilterModal.value = false;
  };
  
  // Status-Optionen für Dropdown (alle außer "Alle")
  const statusOptions = DEFAULT_TAB_FILTERS.filter(
    filter => filter.value !== RechnungsFilterTab.ALL
  );
  
  // Filter anwenden
  const applyFilters = () => {
    // Filter-Struktur für TanStack
    const filters = [];
    
    if (filterValues.value.rechnungsnummer) {
      filters.push({
        id: 'rechnungsnummer',
        value: filterValues.value.rechnungsnummer
      });
    }
    
    if (filterValues.value.posten) {
      filters.push({
        id: 'posten',
        value: filterValues.value.posten
      });
    }
    
    if (filterValues.value.organisationseinheit) {
      filters.push({
        id: 'organisationseinheit',
        value: filterValues.value.organisationseinheit
      });
    }
    
    if (filterValues.value.status) {
      filters.push({
        id: 'status',
        value: filterValues.value.status
      });
    }

    if (filterValues.value.belegart) {
      filters.push({ id: 'belegart', value: filterValues.value.belegart });
    }
    
    if (filterValues.value.dateFrom || filterValues.value.dateTo) {
      filters.push({
        id: 'datum',
        value: {
          from: filterValues.value.dateFrom,
          to: filterValues.value.dateTo
        }
      });
    }
    
    if (filterValues.value.betragFrom || filterValues.value.betragTo) {
      filters.push({
        id: 'betrag',
        value: {
          from: filterValues.value.betragFrom ? parseFloat(filterValues.value.betragFrom) : undefined,
          to: filterValues.value.betragTo ? parseFloat(filterValues.value.betragTo) : undefined
        }
      });
    }
    
    applied = { ...filterValues.value };
    emit('apply-filters', filters);
    showFilterModal.value = false;
  };
  
  // Filter zurücksetzen
  const resetFilters = () => {
    applied = defaults;
    filterValues.value = { ...defaults };
    
    emit('reset-filters');
  };
  </script>

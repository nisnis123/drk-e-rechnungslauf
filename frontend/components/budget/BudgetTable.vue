<template>
  <div class="bg-hellgrau p-4">
    <!-- Archivieren-Bestätigungsdialog -->
    <div
      v-if="archiveDialog.show"
      class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div class="bg-white rounded-lg shadow-lg w-full max-w-md p-6">
        <h3 class="text-lg font-medium text-dunkelgrau mb-4">Bestätigung</h3>
        <p class="text-dunkelgrau mb-6">{{ archiveDialog.text }}</p>
        
        <div class="flex justify-end gap-3">
          <button
            class="px-4 py-2 bg-hellgrau text-dunkelgrau rounded-md hover:bg-mittelgrau"
            @click="archiveDialog.close()"
          >
            Abbrechen
          </button>
          <button
            class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot"
            @click="archiveDialog.confirm()"
          >
            Ja, archivieren
          </button>
        </div>
      </div>
    </div>
    
    <!-- Filter Modal -->
    <div
      v-if="showFilterModal"
      class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div class="bg-white rounded-lg shadow-xl w-full max-w-md">
        <div class="flex justify-between items-center p-4 border-b border-mittelgrau">
          <h2 class="text-lg font-medium text-dunkelgrau">Budgets filtern</h2>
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
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Budget ID</label>
            <input
              v-model="filterValues.budgetId"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. 48323923"
            >
          </div>

          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Organisationseinheit</label>
            <input
              v-model="filterValues.organisationseinheit"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. IT"
            >
          </div>

          <div>
            <label class="block text-sm font-medium text-dunkelgrau mb-1">Beschreibung</label>
            <input
              v-model="filterValues.beschreibung"
              type="text"
              class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
              placeholder="z.B. Wartungen"
            >
          </div>

          <!-- GEÄNDERT: Geschäftsjahr-Filter statt Datum -->
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Geschäftsjahr von</label>
              <input
                v-model="filterValues.yearFrom"
                type="number"
                min="2000"
                max="2100"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
                placeholder="z.B. 2024"
              >
            </div>
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Geschäftsjahr bis</label>
              <input
                v-model="filterValues.yearTo"
                type="number"
                min="2000"
                max="2100"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
                placeholder="z.B. 2025"
              >
            </div>
          </div>

          <!-- GEÄNDERT: Tilgungsbetrag statt Betrag -->
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Tilgungsbetrag von</label>
              <input
                v-model="filterValues.tilgungsbetragFrom"
                type="number"
                min="0"
                step="0.01"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
                placeholder="0,00 €"
              >
            </div>
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Tilgungsbetrag bis</label>
              <input
                v-model="filterValues.tilgungsbetragTo"
                type="number"
                min="0"
                step="0.01"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
                placeholder="10000,00 €"
              >
            </div>
          </div>

          <!-- NEU: Zielbetrag Filter -->
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Zielbetrag von</label>
              <input
                v-model="filterValues.zielbetragAusgangFrom"
                type="number"
                min="0"
                step="0.01"
                class="w-full p-2 border border-mittelgrau rounded-md focus:ring-drk_rot focus:border-drk_rot"
                placeholder="0,00 €"
              >
            </div>
            <div>
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Zielbetrag bis</label>
              <input
                v-model="filterValues.zielbetragAusgangTo"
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

    <!-- Header and Tabs -->
    <div class="flex flex-col sm:flex-row items-start sm:items-center justify-between mb-4">
      <div class="flex border-b border-mittelgrau overflow-x-auto w-full sm:w-auto">
        <button
          v-for="tab in DEFAULT_TAB_FILTERS"
          :key="tab.value"
          class="py-2 px-4 font-medium text-sm whitespace-nowrap"
          :class="
            activeTabFilter === tab.value
              ? 'border-b-2 border-drk_rot text-drk_rot'
              : 'text-dunkelgrau hover:text-drk_rot'
          "
          @click="handleTabFilter(tab.value)"
        >
          {{ tab.label }}
        </button>
      </div>

      <div class="flex gap-2 mt-2 sm:mt-0">
        <button
          class="flex items-center gap-1 bg-hellgrau hover:bg-mittelgrau px-3 py-1.5 rounded text-sm relative border border-mittelgrau"
          :class="{ 'ring-2 ring-drk_rot': activeFiltersCount > 0 }"
          @click="showFilterModal = true"
        >
          <svg
            xmlns="http://www.w3.org/2000/svg"
            class="h-4 w-4 text-softrot"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
          >
            <path
              stroke-linecap="round"
              stroke-linejoin="round"
              stroke-width="2"
              d="M3 4a1 1 0 011-1h16a1 1 0 011 1v2.586a1 1 0 01-.293.707l-6.414 6.414a1 1 0 00-.293.707V17l-4 4v-6.586a1 1 0 00-.293-.707L3.293 7.293A1 1 0 013 6.586V4z"
            />
          </svg>
          <span class="text-dunkelgrau">Filter</span>
          <span
            v-if="activeFiltersCount > 0"
            class="absolute -top-2 -right-2 bg-drk_rot text-white text-xs rounded-full h-5 w-5 flex items-center justify-center"
          >
            {{ activeFiltersCount }}
          </span>
        </button>
        <button
          class="flex items-center gap-1 bg-hellgrau hover:bg-mittelgrau px-3 py-1.5 rounded text-sm border border-mittelgrau"
          @click="exportToCSV"
        >
          <svg
            xmlns="http://www.w3.org/2000/svg"
            class="h-4 w-4 text-softrot"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
          >
            <path
              stroke-linecap="round"
              stroke-linejoin="round"
              stroke-width="2"
              d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12"
            />
          </svg>
          <span class="text-dunkelgrau">Exportieren</span>
        </button>
      </div>
    </div>

    <!-- Content States -->
    <div v-if="loading" class="flex justify-center py-10">
      <div
        class="w-8 h-8 border-4 border-hellgrau border-t-drk_rot rounded-full animate-spin"
      />
    </div>

    <div v-else-if="error" class="bg-red-100 text-drk_rot p-4 rounded-md">
      <p>{{ error }}</p>
      <button
        class="mt-2 px-4 py-2 bg-drk_rot text-white rounded hover:bg-dunkelrot"
        @click="$emit('reload')"
      >
        Erneut versuchen
      </button>
    </div>

    <!-- Desktop Table -->
    <div v-else-if="!isMobile" class="bg-white rounded shadow overflow-x-auto">
      <table class="w-full">
        <thead class="bg-hellgrau">
          <tr>
            <th
              v-for="header in table.getHeaderGroups()[0]?.headers || []"
              :key="header.id"
              :class="[
                'px-4 py-3 text-left font-medium text-dunkelgrau border-b border-mittelgrau',
                {
                  'cursor-pointer hover:bg-mittelgrau': header.column.getCanSort(),
                  'w-10': header.id === 'select',
                  'text-right': header.id === 'tilgungsbetrag' || header.id === 'zielbetragAusgang'
                },
              ]"
              @click="header.column.getToggleSortingHandler()?.($event)"
            >
              <div v-if="header.id === 'select'" class="flex justify-center">
                <FlexRender
                  :render="header.column.columnDef.header"
                  :props="header.getContext()"
                />
              </div>
              <template v-else>
                <div :class="{ 'flex justify-end': header.id === 'tilgungsbetrag' || header.id === 'zielbetragAusgang' }">
                  {{ header.column.columnDef.header }}
                  <span v-if="header.column.getIsSorted()" class="ml-1">
                    {{ header.column.getIsSorted() === "asc" ? "▲" : "▼" }}
                  </span>
                </div>
              </template>
            </th>
            <th class="px-4 py-3 font-medium text-dunkelgrau border-b border-mittelgrau w-28 text-right">
              Aktionen
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in table.getRowModel().rows"
            :key="row.id"
            class="border-b border-mittelgrau hover:bg-hellgrau"
          >
            <td
              v-for="cell in row.getVisibleCells()"
              :key="cell.id"
              :class="[
                'px-4 py-3',
                { 
                  'w-10': cell.column.id === 'select',
                  'text-right': cell.column.id === 'tilgungsbetrag' || cell.column.id === 'zielbetragAusgang'
                }
              ]"
            >
              <template v-if="cell.column.id === 'select'">
                <div class="flex justify-center">
                  <FlexRender
                    :render="cell.column.columnDef.cell"
                    :props="cell.getContext()"
                  />
                </div>
              </template>
              <template v-else>
                <FlexRender
                  :render="cell.column.columnDef.cell"
                  :props="cell.getContext()"
                />
              </template>
            </td>
            <td class="px-4 py-3 text-right">
              <component :is="renderActions(row.original)" />
            </td>
          </tr>
          <tr v-if="table.getRowModel().rows.length === 0">
            <td :colspan="columns.length + 1" class="px-4 py-6 text-center text-mittelgrau">
              Keine Budgets gefunden
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile Cards View -->
    <div v-else class="space-y-3">
      <div
        v-for="row in table.getRowModel().rows"
        :key="row.id"
        class="bg-white rounded-md shadow p-3"
      >
        <div class="flex justify-between items-start mb-2">
          <label class="flex items-center">
            <input
              type="checkbox"
              :checked="isSelected(row.original)"
              class="w-4 h-4 text-drk_rot bg-white rounded border-mittelgrau focus:ring-drk_rot mr-2"
              @change="(e) => toggleSelect(row.original, e)"
            >
            <span class="font-medium text-dunkelgrau">{{ row.original.budgetId }}</span>
            <span 
              :class="[
                'ml-2 text-xs font-medium px-2 py-0.5 rounded',
                getStatusClass(row.original.archived)
              ]"
            >
              {{ statusDisplayMap[row.original.archived ? BudgetFilterTab.ARCHIVED : BudgetFilterTab.ACTIVE] }}
            </span>
          </label>
          <div v-if="!readOnly" class="flex gap-2">
            <button
              v-if="!row.original.archived"
              class="text-black hover:text-drk_rot"
              title="Archivieren"
              @click="confirmArchiveSingle(row.original, $event)"
            >
              <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 8h14M5 8a2 2 0 110-4h14a2 2 0 110 4M5 8v10a2 2 0 002 2h10a2 2 0 002-2V8m-9 4h4" />
              </svg>
            </button>
            <button
              class="text-black hover:text-drk_rot"
              title="Bearbeiten"
              @click="handleEditBudget(row.original)"
            >
              <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 3.732z" />
              </svg>
            </button>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-y-2 text-sm mb-3">
          <div class="text-mittelgrau">Geschäftsjahr:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.geschaeftsjahr }}</div>

          <div class="text-mittelgrau">Einheit:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.organisationseinheit }}</div>

          <div class="text-mittelgrau">Beschreibung:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.beschreibung }}<span v-if="row.original.is_donation_default" class="text-xs block font-semibold text-[var(--accent-text)]">Standard für Spenden</span><BudgetMonitoringBadge v-if="row.original.monitoring" :value="row.original.monitoring" /></div>

          <div class="text-mittelgrau font-medium">Tilgungsbetrag:</div>
          <div class="text-right font-medium text-dunkelgrau">{{ row.original.tilgungsbetrag }}</div>

          <div class="text-mittelgrau">Zielbetrag Ausgang:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.zielbetragAusgang || '-' }}</div>
        </div>
      </div>

      <div
        v-if="table.getRowModel().rows.length === 0"
        class="bg-white rounded-md shadow p-4 text-center text-mittelgrau"
      >
        Keine Budgets gefunden
      </div>
    </div>

    <!-- Pagination -->
    <div v-if="table.getPageCount() > 1" class="flex items-center justify-between mt-4 bg-white p-2 rounded shadow">
      <div class="flex items-center gap-2">
        <button
          :disabled="!table.getCanPreviousPage()"
          class="p-1 rounded hover:bg-hellgrau disabled:opacity-50 disabled:cursor-not-allowed"
          title="Erste Seite"
          @click="table.setPageIndex(0)"
        >
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 19l-7-7 7-7m8 14l-7-7 7-7" />
          </svg>
        </button>
        <button
          :disabled="!table.getCanPreviousPage()"
          class="p-2 rounded hover:bg-hellgrau disabled:opacity-50 disabled:cursor-not-allowed"
          title="Vorherige Seite"
          @click="table.previousPage()"
        >
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
          </svg>
        </button>
      </div>

      <div class="flex items-center gap-2">
        <span class="text-sm text-dunkelgrau">
          Seite <strong>{{ table.getState().pagination.pageIndex + 1 }}</strong> von <strong>{{ table.getPageCount() }}</strong>
        </span>
        <span class="text-sm text-mittelgrau hidden sm:inline">
          | {{ table.getFilteredRowModel().rows.length }} Einträge
        </span>
      </div>

      <div class="flex items-center gap-2">
        <button
          :disabled="!table.getCanNextPage()"
          class="p-2 rounded hover:bg-hellgrau disabled:opacity-50 disabled:cursor-not-allowed"
          title="Nächste Seite"
          @click="table.nextPage()"
        >
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7" />
          </svg>
        </button>
        <button
          :disabled="!table.getCanNextPage()"
          class="p-2 rounded hover:bg-hellgrau disabled:opacity-50 disabled:cursor-not-allowed"
          title="Letzte Seite"
          @click="table.setPageIndex(table.getPageCount() - 1)"
        >
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 5l7 7-7 7M5 5l7 7-7 7" />
          </svg>
        </button>
      </div>
    </div>

    <!-- Einträge pro Seite Auswahl -->
    <div class="flex items-center justify-end mt-2 gap-2">
      <label class="text-sm text-dunkelgrau">Einträge pro Seite:</label>
      <select
        :value="table.getState().pagination.pageSize"
        class="px-3 py-1 text-sm border border-mittelgrau rounded focus:ring-drk_rot focus:border-drk_rot"
        @change="e => table.setPageSize(Number((e.target as HTMLSelectElement).value))"
      >
        <option v-for="pageSize in [10, 20, 30, 50]" :key="pageSize" :value="pageSize">
          {{ pageSize }}
        </option>
      </select>
    </div>
  </div>
</template>

<script setup lang="ts">
import { csvCell } from "~/utils/csv";
import {
  createColumnHelper,
  FlexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useVueTable,
  type ColumnFiltersState,
  type SortingState,
} from "@tanstack/vue-table";
import { ref, onMounted, computed, watch, h } from "vue";
import { parseCurrency } from './utils';
import MonitoringBadge from './MonitoringBadge.vue';
import { budgetMeasure } from '../../types/budgetMonitoring';
import type { Budget } from './types';
import { 
  BudgetFilterTab, 
  DEFAULT_TAB_FILTERS, 
  getStatusClass,
  statusDisplayMap
} from './types';

// Props & Emits
const props = defineProps({
  readOnly: Boolean,
  budgets: {
    type: Array as () => Budget[],
    required: true
  },
  loading: {
    type: Boolean,
    default: false
  },
  error: {
    type: String,
    default: null
  },
  modelValue: {
    type: Array as () => Budget[],
    default: () => []
  }
});

const emit = defineEmits(['update:modelValue', 'edit', 'reload', 'filter', 'archive']);

// ----- STATE -----
const selected = ref<Budget[]>(props.modelValue);
const sorting = ref<SortingState>([
  {
    id: 'budgetId',
    desc: true // Neueste Budgets (höchste IDs) zuerst
  }
]);
const columnFilters = ref<ColumnFiltersState>([]);
const globalFilter = ref("");
const activeTabFilter = ref(BudgetFilterTab.ALL);
const showFilterModal = ref(false);
const isMobile = ref(false);

// Vereinfachte Dialog-Steuerung
const archiveDialog = ref({
  show: false,
  item: null as Budget | null,
  type: 'single' as 'single' | 'multiple',
  
  // Berechneter Bestätigungstext
  get text() {
    if (this.type === 'single' && this.item) {
      return `Sind Sie sicher, dass Sie das Budget mit der ID "${this.item.budgetId}" archivieren möchten?`;
    } else {
      return `Sind Sie sicher, dass Sie ${selected.value.length} ausgewählte Budget(s) archivieren möchten?`;
    }
  },
  
  // Methoden für die Dialog-Steuerung
  open(budget?: Budget) {
    if (budget) {
      this.item = budget;
      this.type = 'single';
    } else {
      this.item = null;
      this.type = 'multiple';
    }
    this.show = true;
  },
  
  close() {
    this.show = false;
    this.item = null;
  },
  
  confirm() {
    if (this.type === 'single' && this.item) {
      emit('archive', [this.item]);
    } else if (this.type === 'multiple') {
      emit('archive', selected.value);
    }
    this.close();
  }
});

// Filter values - GEÄNDERT
const filterValues = ref({
  budgetId: '',
  yearFrom: '', // GEÄNDERT: von dateFrom
  yearTo: '', // GEÄNDERT: von dateTo
  tilgungsbetragFrom: '', // GEÄNDERT: von betragFrom
  tilgungsbetragTo: '', // GEÄNDERT: von betragTo
  zielbetragAusgangFrom: '', // NEU
  zielbetragAusgangTo: '', // NEU
  organisationseinheit: '',
  beschreibung: '',
});

// ----- RESPONSIVE HANDLING -----
const checkIfMobile = () => {
  if (typeof window !== "undefined") {
    isMobile.value = window.innerWidth < 768;
  }
};

// ----- SELECTION HANDLING -----
const isSelected = (budget: Budget): boolean => {
  return selected.value.some(item => item.id === budget.id);
};

const toggleSelect = (budget: Budget, event: Event) => {
  event.stopPropagation();
  const index = selected.value.findIndex(item => item.id === budget.id);
  
  if (index === -1) {
    selected.value.push(budget);
  } else {
    selected.value.splice(index, 1);
  }
  
  emit('update:modelValue', selected.value);
};

const _toggleSelectAll = () => {
  if (allSelected.value) {
    selected.value = [];
  } else {
    // Nur die aktuell sichtbaren Einträge auf der Seite auswählen
    selected.value = [...table.getRowModel().rows.map(row => row.original)];
  }
  
  emit('update:modelValue', selected.value);
};

const confirmArchiveSingle = (budget: Budget, event: Event) => {
  event.stopPropagation();
  if (!budget.archived) {
    archiveDialog.value.open(budget);
  }
};

// ----- EXPORT FUNCTIONALITY ----- GEÄNDERT
const exportToCSV = () => {
  const csvHeaders = [
    'Budget ID', 
    'Geschäftsjahr', 
    'Organisationseinheit', 
    'Beschreibung', 
    'Tilgungsbetrag für Eingangsrechnungen',
    'Zielbetrag für Ausgangsrechnungen',
    'Status', 'Budgetampel'
  ];
  
  // Get filtered data
  const filteredData = table.getFilteredRowModel().rows.map(row => {
    const budget = row.original;
    return [
      budget.budgetId,
      budget.geschaeftsjahr,
      budget.organisationseinheit,
      budget.beschreibung,
      parseCurrency(budget.tilgungsbetrag ?? '').toFixed(2).replace('.', ','),
      budget.zielbetragAusgang 
        ? parseCurrency(budget.zielbetragAusgang).toFixed(2).replace('.', ',')
        : '-',
      budget.archived ? 'Archiviert' : 'Aktiv',
      budget.monitoring ? budget.monitoring.label + ' · ' + budgetMeasure(budget.monitoring) : ''
    ];
  });
  
  // Create CSV content
  const csvContent = [
    csvHeaders.map(csvCell).join(';'),
    ...filteredData.map(row => row.map(csvCell).join(';'))
  ].join('\n');
  
  // Create blob and download
  const blob = new Blob(['\ufeff' + csvContent], { type: 'text/csv;charset=utf-8;' });
  const link = document.createElement('a');
  const url = URL.createObjectURL(blob);
  
  link.setAttribute('href', url);
  link.setAttribute('download', `budgets_export_${new Date().toISOString().slice(0, 10)}.csv`);
  link.style.visibility = 'hidden';
  
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

// ----- EVENT HANDLERS -----
const handleTabFilter = (tab: string) => {
  activeTabFilter.value = tab as BudgetFilterTab;
  
  // Entferne existierende Archive-Filter
  columnFilters.value = columnFilters.value.filter(filter => filter.id !== "archived");
  
  // Füge Archive-Filter hinzu, wenn nicht "all"
  if (tab !== BudgetFilterTab.ALL) {
    columnFilters.value.push({
      id: "archived",
      value: tab === BudgetFilterTab.ARCHIVED,
    });
  }
};

const handleEditBudget = (budget: Budget) => {
  emit('edit', budget);
};

// ----- FILTER MODAL FUNCTIONS ----- GEÄNDERT
const applyFilters = () => {
  // Bestehende Archive-Filter beibehalten
  const archivedFilter = columnFilters.value.find(filter => filter.id === "archived");
  columnFilters.value = archivedFilter ? [archivedFilter] : [];
  
  // Filter-Struktur definieren und nur vorhandene Werte anwenden
  const filterDefinitions = [
    { id: 'budgetId', value: filterValues.value.budgetId },
    { id: 'organisationseinheit', value: filterValues.value.organisationseinheit },
    { id: 'beschreibung', value: filterValues.value.beschreibung },
    // GEÄNDERT: Geschäftsjahr-Filter
    { 
      id: 'geschaeftsjahr', 
      value: (filterValues.value.yearFrom || filterValues.value.yearTo) ? {
        from: filterValues.value.yearFrom,
        to: filterValues.value.yearTo
      } : null
    },
    // GEÄNDERT: Tilgungsbetrag-Filter
    { 
      id: 'tilgungsbetrag', 
      value: (filterValues.value.tilgungsbetragFrom || filterValues.value.tilgungsbetragTo) ? {
        from: filterValues.value.tilgungsbetragFrom ? parseFloat(filterValues.value.tilgungsbetragFrom) : undefined,
        to: filterValues.value.tilgungsbetragTo ? parseFloat(filterValues.value.tilgungsbetragTo) : undefined
      } : null
    },
    // NEU: Zielbetrag-Filter
    { 
      id: 'zielbetragAusgang', 
      value: (filterValues.value.zielbetragAusgangFrom || filterValues.value.zielbetragAusgangTo) ? {
        from: filterValues.value.zielbetragAusgangFrom ? parseFloat(filterValues.value.zielbetragAusgangFrom) : undefined,
        to: filterValues.value.zielbetragAusgangTo ? parseFloat(filterValues.value.zielbetragAusgangTo) : undefined
      } : null
    }
  ];
  
  // Nur Filter mit vorhandenen Werten hinzufügen
  filterDefinitions.forEach(filter => {
    if (filter.value) {
      columnFilters.value.push({ id: filter.id, value: filter.value });
    }
  });
  
  showFilterModal.value = false;
  emit('filter', columnFilters.value);
};

const resetFilters = () => {
  // Alle Filter zurücksetzen
  Object.keys(filterValues.value).forEach(key => {
    filterValues.value[key as keyof typeof filterValues.value] = '';
  });
  
  // Nur Archiv-Filter behalten
  const archivedFilter = columnFilters.value.find(filter => filter.id === "archived");
  columnFilters.value = archivedFilter ? [archivedFilter] : [];
};

// ----- TABLE CONFIGURATION -----
const columnHelper = createColumnHelper<Budget>();

const columns = [
  columnHelper.accessor("budgetId", {
    header: "Budget ID",
    cell: (info) => info.getValue(),
    sortingFn: (rowA, rowB, columnId) => {
      const a = parseInt(rowA.getValue(columnId) as string);
      const b = parseInt(rowB.getValue(columnId) as string);
      return a - b;
    },
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  // GEÄNDERT: Geschäftsjahr statt Datum
  columnHelper.accessor("geschaeftsjahr", {
    header: "Geschäftsjahr",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      const year = parseInt(row.getValue(columnId));
      const from = filterValue.from ? parseInt(filterValue.from) : null;
      const to = filterValue.to ? parseInt(filterValue.to) : null;

      if (from && to) {
        return year >= from && year <= to;
      } else if (from) {
        return year >= from;
      } else if (to) {
        return year <= to;
      }
      return true;
    },
  }),
  columnHelper.accessor("organisationseinheit", {
    header: "Organisationseinheit",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  columnHelper.accessor("beschreibung", {
    header: "Beschreibung",
    cell: (info) => h('div', { style: 'display:grid;gap:8px' }, [
      h('span', info.getValue()),
      info.row.original.is_donation_default ? h('span', { class: 'text-xs font-semibold text-[var(--accent-text)]' }, 'Standard für Spenden') : null,
      info.row.original.monitoring ? h(MonitoringBadge, { value: info.row.original.monitoring }) : null,
    ]),
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  // GEÄNDERT: Tilgungsbetrag statt Betrag
  columnHelper.accessor("tilgungsbetrag", {
    header: "Tilgungsbetrag für Eingangsrechnungen",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      const value = row.getValue(columnId) as string;
      const amount = parseFloat(value.replace(/[^\d,-]/g, '').replace(',', '.')) || 0;
      const from = filterValue.from !== undefined ? Number(filterValue.from) : -Infinity;
      const to = filterValue.to !== undefined ? Number(filterValue.to) : Infinity;
      
      return amount >= from && amount <= to;
    },
  }),
  // NEU: Zielbetrag für Ausgangsrechnungen
  columnHelper.accessor("zielbetragAusgang", {
    header: "Zielbetrag für Ausgangsrechnungen",
    cell: (info) => info.getValue() || '-',
    filterFn: (row, columnId, filterValue) => {
      const value = row.getValue(columnId) as string;
      if (!value) return true;
      
      const amount = parseFloat(value.replace(/[^\d,-]/g, '').replace(',', '.')) || 0;
      const from = filterValue.from !== undefined ? Number(filterValue.from) : -Infinity;
      const to = filterValue.to !== undefined ? Number(filterValue.to) : Infinity;
      
      return amount >= from && amount <= to;
    },
  }),
  columnHelper.accessor("archived", {
    header: "Status",
    cell: (info) => h('span', {
      class: [
        'rounded-full px-3 py-1 text-xs font-medium',
        getStatusClass(info.getValue())
      ]
    }, statusDisplayMap[info.getValue() ? BudgetFilterTab.ARCHIVED : BudgetFilterTab.ACTIVE]),
    enableColumnFilter: true,
    filterFn: (row, columnId, filterValue) => {
      return row.getValue(columnId) === filterValue;
    },
  })
];

// Aktionen-Spalte
const renderActions = (budget: Budget) => {
  if (props.readOnly) return null;
  return h('div', { class: 'flex justify-end gap-2' }, [
    // Bearbeiten-Button
    h('button', {
      class: 'text-black hover:text-drk_rot',
      onClick: () => handleEditBudget(budget),
      title: 'Bearbeiten'
    }, [
      h('svg', {
        xmlns: "http://www.w3.org/2000/svg",
        class: "h-5 w-5",
        fill: "none", 
        viewBox: "0 0 24 24",
        stroke: "currentColor"
      }, [
        h('path', {
          'stroke-linecap': "round",
          'stroke-linejoin': "round",
          'stroke-width': "2",
          d: "M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 3.732z"
        })
      ])
    ]),
    
    // Archivieren-Button - nur wenn nicht bereits archiviert
    !budget.archived ? h('button', {
      class: 'text-black hover:text-drk_rot',
      onClick: (e: Event) => confirmArchiveSingle(budget, e),
      title: 'Archivieren'
    }, [
      h('svg', {
        xmlns: "http://www.w3.org/2000/svg",
        class: "h-5 w-5",
        fill: "none",
        viewBox: "0 0 24 24",
        stroke: "currentColor"
      }, [
        h('path', {
          'stroke-linecap': "round",
          'stroke-linejoin': "round",
          'stroke-width': "2",
          d: "M5 8h14M5 8a2 2 0 110-4h14a2 2 0 110 4M5 8v10a2 2 0 002 2h10a2 2 0 002-2V8m-9 4h4"
        })
      ])
    ]) : null
  ]);
};

// ----- TABLE INSTANCE -----
const table = useVueTable({
  get data() {
    return props.budgets;
  },
  columns,
  state: {
    get sorting() {
      return sorting.value;
    },
    get columnFilters() {
      return columnFilters.value;
    },
    get globalFilter() {
      return globalFilter.value;
    },
  },
  initialState: {
    pagination: {
      pageSize: 10, // Standardmäßig 10 Einträge pro Seite
    },
  },
  onSortingChange: (updaterOrValue) => {
    sorting.value = typeof updaterOrValue === "function"
      ? updaterOrValue(sorting.value)
      : updaterOrValue;
  },
  onColumnFiltersChange: (updaterOrValue) => {
    columnFilters.value = typeof updaterOrValue === "function"
      ? updaterOrValue(columnFilters.value)
      : updaterOrValue;
  },
  onGlobalFilterChange: (updaterOrValue) => {
    globalFilter.value = typeof updaterOrValue === "function"
      ? updaterOrValue(globalFilter.value)
      : updaterOrValue;
  },
  getCoreRowModel: getCoreRowModel(),
  getFilteredRowModel: getFilteredRowModel(),
  getSortedRowModel: getSortedRowModel(),
  getPaginationRowModel: getPaginationRowModel(),
});

// ----- COMPUTED PROPERTIES -----
const allSelected = computed(() => {
  const pageRows = table.getRowModel().rows;
  return pageRows.length > 0 && pageRows.every(row => 
    selected.value.some(item => item.id === row.original.id)
  );
});

const activeFiltersCount = computed(() => {
  return columnFilters.value.filter(filter => filter.id !== "archived").length;
});

// ----- WATCHERS -----
watch(() => props.modelValue, (newVal) => {
  selected.value = newVal;
}, { deep: true });

// ----- LIFECYCLE HOOKS -----
onMounted(() => {
  checkIfMobile();
  if (typeof window !== "undefined") {
    window.addEventListener("resize", checkIfMobile);
  }
});
</script>
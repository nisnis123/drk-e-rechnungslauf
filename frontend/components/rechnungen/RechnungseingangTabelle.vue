<!-- components/rechnungen/RechnungseingangTabelle.vue -->
<script setup lang="ts">
import {
  createColumnHelper,
  FlexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getSortedRowModel,
  useVueTable,
  type ColumnFiltersState,
  type SortingState,
} from "@tanstack/vue-table";
import { ref, onMounted, computed, watch, h, onBeforeUnmount } from "vue";
import type { EingangsRechnung } from "./typesRechnungseingang";
import AppIcon from '../AppIcon.vue';
import InvoiceStatusIndicator from './InvoiceStatusIndicator.vue';
import InvoiceDiscountDeadlines from './InvoiceDiscountDeadlines.vue';
import { berlinDay } from '~/utils/paymentDates';

import { useWorkflowService, type WorkflowStep } from "../../services/workflowService";

// Props & Emits
const props = defineProps({
  rechnungen: {
    type: Array as () => EingangsRechnung[],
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
  externalFilters: {
    type: Array as () => { id: string; value: unknown }[],
    default: () => []
  }
});

const emit = defineEmits(['row-click', 'download', 'reload', 'archive']);

// ----- STATE -----
const sorting = ref<SortingState>([]);
const columnFilters = ref<ColumnFiltersState>([]);
const globalFilter = ref("");
const isMobile = ref(false);
const today = ref(berlinDay());
const refreshDay = () => { today.value = berlinDay(); };
let dayTimer: number | undefined;

// Workflow states for each invoice
interface WorkflowState {
  actionRequired: boolean;
  currentAction?: string;
  isCompleted?: boolean;
}

const workflowStates = ref<Record<string, WorkflowState>>({});

// Service hook
const { checkActionRequired, getCurrentAction, getWorkflowsForInvoice } = useWorkflowService();

// Archiv-Dialog
const archiveDialog = ref({
  show: false,
  item: null as EingangsRechnung | null,
  loading: false,
  
  // Berechneter Bestätigungstext
  get text() {
    if (this.item) {
      return `Sind Sie sicher, dass Sie die Rechnung "${this.item.rechnungsnummer}" archivieren möchten?`;
    } else {
      return `Fehler: Keine Rechnung ausgewählt`;
    }
  },
  
  // Methoden für die Dialog-Steuerung
  open(rechnung: EingangsRechnung) {
    this.item = rechnung;
    this.show = true;
  },
  
  close() {
    this.show = false;
    this.item = null;
    this.loading = false;
  },
  
  async confirm() {
    if (this.item) {
      this.loading = true;
      emit('archive', [this.item]);
      this.close();
    }
  }
});

// ----- RESPONSIVE HANDLING -----
const checkIfMobile = () => {
  if (typeof window !== "undefined") {
    isMobile.value = window.innerWidth < 768;
  }
};

// ----- EVENT HANDLERS -----

const handleRowClick = (rechnung: EingangsRechnung) => {
  emit('row-click', rechnung);
};

const handleDownload = (rechnung: EingangsRechnung, event: Event) => {
  event.stopPropagation();
  emit('download', rechnung);
};

const canArchiveInvoice = (invoice: EingangsRechnung) => !invoice.archived &&
  ['PAID', 'rejected', 'OUT_PROCESS_CLOSED'].includes(invoice.backendStatus || '');

const confirmArchiveSingle = (rechnung: EingangsRechnung, event: Event) => {
  event.stopPropagation();
  if (canArchiveInvoice(rechnung)) {
    archiveDialog.value.open(rechnung);
  }
};

// Function to render workflow status
const renderWorkflowStatus = (rechnung: EingangsRechnung) => {
  const workflowState = workflowStates.value[rechnung.id];
  
  if (!workflowState) {
    return h("span", { class: "text-gray-400 text-xs" }, "Lade...");
  }
  
  if (workflowState.actionRequired) {
    return h(
      "span",
      {
        class: "inline-flex items-center px-2 py-1 rounded-full text-xs font-medium bg-yellow-100 text-yellow-800",
      },
      [
        h(
          "svg",
          {
            class: "w-3 h-3 mr-1",
            fill: "currentColor",
            viewBox: "0 0 20 20",
          },
          [
            h("path", {
              "fill-rule": "evenodd",
              d: "M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z",
              "clip-rule": "evenodd",
            }),
          ]
        ),
        workflowState.currentAction || "Aktion erforderlich"
      ]
    );
  }
  
  if (workflowState.currentAction && !workflowState.isCompleted) {
    return h(
      "span",
      {
        class: "inline-flex items-center px-2 py-1 rounded-full text-xs font-medium bg-blue-100 text-blue-800",
      },
      [
        h(
          "svg",
          {
            class: "w-3 h-3 mr-1",
            fill: "currentColor",
            viewBox: "0 0 20 20",
          },
          [
            h("path", {
              "fill-rule": "evenodd",
              d: "M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z",
              "clip-rule": "evenodd",
            }),
          ]
        ),
        workflowState.currentAction
      ]
    );
  }
  
  if (workflowState.isCompleted) {
    return h(
      "span",
      {
        class: "inline-flex items-center px-2 py-1 rounded-full text-xs font-medium bg-green-100 text-green-800",
      },
      [
        h(
          "svg",
          {
            class: "w-3 h-3 mr-1",
            fill: "currentColor",
            viewBox: "0 0 20 20",
          },
          [
            h("path", {
              "fill-rule": "evenodd",
              d: "M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z",
              "clip-rule": "evenodd",
            }),
          ]
        ),
        "Abgeschlossen"
      ]
    );
  }
  
  return h("span", { class: "text-gray-500 text-xs" }, "Kein Workflow");
};

// Load workflow states for invoices
async function loadWorkflowStates(invoices: EingangsRechnung[]) {
  for (const invoice of invoices) {
    try {
      const [actionRequired, currentAction, workflowSteps] = await Promise.all([
        checkActionRequired(invoice.id).catch(() => false), // Default to false if error
        getCurrentAction(invoice.id).catch(() => undefined), // Default to undefined if error
        getWorkflowsForInvoice(invoice.id).catch(() => [] as WorkflowStep[]), // Get workflow steps
      ]);
      
      // Determine if workflow is completed by checking if all steps are completed
      // This matches the logic used in WorkflowStatus component
      const allStepsCompleted = workflowSteps.length > 0 && workflowSteps.every(step => step.completed);
      
      // Override actionRequired if all steps are completed (same logic as WorkflowStatus)
      const finalActionRequired = allStepsCompleted ? false : (typeof actionRequired === "object" && actionRequired.action === true && !actionRequired.informational);
      
      workflowStates.value[invoice.id] = {
        actionRequired: finalActionRequired,
        currentAction,
        isCompleted: allStepsCompleted,
      };
    } catch {
      workflowStates.value[invoice.id] = {
        actionRequired: false,
        currentAction: undefined,
        isCompleted: false,
      };
    }
  }
}

// ----- TABLE CONFIGURATION -----
const columnHelper = createColumnHelper<EingangsRechnung>();

const columns = [
  columnHelper.accessor("status", {
    header: "Status",
    cell: (info) => h(InvoiceStatusIndicator, { status: info.row.original.backendStatus || info.getValue(), archived: info.row.original.archived }),
    filterFn: (row, columnId, filterValue) => {
      return row.getValue(columnId) === filterValue;
    },
  }),
  
  columnHelper.accessor("datum", {
    header: "Datum",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      // Datum-Filter-Funktion
      const dateStr = row.getValue(columnId) as string;
      const from = filterValue.from ? new Date(filterValue.from) : null;
      const to = filterValue.to ? new Date(filterValue.to) : null;

      // Konvertiere DD.MM.YYYY zu Date
      const parts = dateStr.split('.');
      if (parts.length !== 3) return true;
      
      const date = new Date(Number(parts[2]), Number(parts[1]) - 1, Number(parts[0]));
      if (isNaN(date.getTime())) return true;

      if (from && to) {
        return date >= from && date <= to;
      } else if (from) {
        return date >= from;
      } else if (to) {
        return date <= to;
      }
      return true;
    },
  }),
  
  columnHelper.accessor("faelligkeit", {
    header: "Fälligkeit",
    cell: (info) => {
      const deadlines = info.row.original.skontofristen;
      return deadlines?.length
        ? h('div', [info.getValue() || '–', h(InvoiceDiscountDeadlines, { deadlines, today: today.value })])
        : info.getValue();
    },
  }),
  
  columnHelper.accessor("posten", {
    header: "Posten",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  
  columnHelper.accessor("rechnungsnummer", {
    header: "Rechnungsnummer",
    cell: (info) => info.row.original.supplierCredit
      ? h('div', [h('span', info.getValue()), h('small', { class: 'credit-badge' }, [h(AppIcon, { name: 'creditIn' }), 'Gutschrift'])])
      : info.row.original.selfBilled
      ? h('div', [h('span', info.getValue()), h('small', { class: 'block subtle' }, 'Gutschrift nach § 14 UStG')])
      : info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  
  columnHelper.accessor("betrag", {
    header: "Betrag",
    cell: (info) => {
      const { supplierCredit, openAmount } = info.row.original;
      const total = supplierCredit ? h('span', { class: 'credit-amount' }, '+' + info.getValue()) : info.getValue();
      return openAmount ? h('div', [total, h('small', { class: 'block subtle' }, 'Noch offen ' + openAmount)]) : total;
    },
    filterFn: (row, columnId, filterValue) => {
      // Währungsformatierte Werte für Vergleiche extrahieren
      const value = row.getValue(columnId) as string;
      const amount = parseFloat(value.replace(/[^\d,-]/g, '').replace(',', '.')) || 0;
      const from = filterValue.from !== undefined ? Number(filterValue.from) : -Infinity;
      const to = filterValue.to !== undefined ? Number(filterValue.to) : Infinity;
      
      return amount >= from && amount <= to;
    },
  }),
  
  columnHelper.accessor("budgetname", {
    header: "Budgetname",
    cell: (info) => info.getValue() || "n/a",
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  
  columnHelper.accessor("organisationseinheit", {
    header: "Organisationseinheit",
    cell: (info) => info.getValue() || "n/a",
    filterFn: (row, columnId, filterValue) => {
      return String(row.getValue(columnId))
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  
  // Workflow Status Column
  columnHelper.display({
    id: "workflow",
    header: "Workflow",
    cell: (info) => {
      const rechnung = info.row.original;
      return renderWorkflowStatus(rechnung);
    },
  }),
];

// Aktionen-Spalte für die Tabelle
const renderActions = (rechnung: EingangsRechnung) => {
  const elements = [
    // Download-Button
    h('button', {
      class: 'flex items-center justify-center w-8 h-8 rounded text-black hover:text-drk_rot',
      onClick: (e: Event) => handleDownload(rechnung, e),
      title: 'Herunterladen'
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
          d: "M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"
        })
      ])
    ])
  ];
  
  // Archivieren-Button (nur anzeigen, wenn nicht archiviert)
  if (canArchiveInvoice(rechnung)) {
    elements.push(
      h('button', {
        class: 'flex items-center justify-center w-8 h-8 rounded text-black hover:text-drk_rot',
        onClick: (e: Event) => confirmArchiveSingle(rechnung, e),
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
      ])
    );
  }
  
  return h('div', { class: 'flex gap-2' }, elements);
};

// ----- COMPUTED PROPERTIES -----
// Statusgruppen werden vor der serverseitigen Paginierung gefiltert.
const filteredRechnungen = computed(() => props.rechnungen);

// Beobachte externe Filter
watch(() => props.externalFilters, (newFilters) => {
  // Bestehende Filter zurücksetzen, außer Tab-Filter
  columnFilters.value = columnFilters.value.filter(filter => 
    filter.id === 'tab' || filter.id === 'archived'
  );
  
  // Externe Filter anwenden
  newFilters.forEach(filter => {
    columnFilters.value.push(filter);
  });
}, { deep: true });

// Watch for changes in filtered invoice data to load workflow states
watch(() => filteredRechnungen.value, (newRechnungen) => {
  if (newRechnungen && newRechnungen.length > 0) {
    loadWorkflowStates(newRechnungen);
  }
}, { immediate: true });

// ----- TABLE INSTANCE -----
const table = useVueTable({
  get data() {
    return filteredRechnungen.value;  // Use filtered data instead of props.rechnungen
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
  // The invoice page already requests a single page from the API.
  manualPagination: true,
});

// ----- LIFECYCLE HOOKS -----
onMounted(() => {
  checkIfMobile();
  window.addEventListener("resize", checkIfMobile);
  dayTimer = window.setInterval(refreshDay, 60_000);
  document.addEventListener('visibilitychange', refreshDay);
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", checkIfMobile);
  window.clearInterval(dayTimer);
  document.removeEventListener('visibilitychange', refreshDay);
});
</script>

<template>
  <div class="surface-card p-3 sm:p-4">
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
            :disabled="archiveDialog.loading"
            @click="archiveDialog.confirm()"
          >
            <span v-if="archiveDialog.loading" class="inline-block w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin mr-2" />
            Ja, archivieren
          </button>
        </div>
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

    <!-- Desktop Table View -->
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
                  'text-right': header.id === 'betrag',
                  'invoice-status-column': header.column.id === 'status',
                },
              ]"
              @click="header.column.getToggleSortingHandler()?.($event)"
            >
              {{ header.column.columnDef.header }}
              <span v-if="header.column.getIsSorted()" class="ml-1">
                {{ header.column.getIsSorted() === "asc" ? "▲" : "▼" }}
              </span>
            </th>
            <th class="px-4 py-3 font-medium text-dunkelgrau border-b border-mittelgrau w-24 text-right">
              Aktionen
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in table.getRowModel().rows"
            :key="row.id"
            class="border-b border-mittelgrau hover:bg-hellgrau cursor-pointer"
            tabindex="0"
            @click="handleRowClick(row.original)"
            @keydown.enter.self="handleRowClick(row.original)"
            @keydown.space.self.prevent="handleRowClick(row.original)"
          >
            <td
              v-for="cell in row.getVisibleCells()"
              :key="cell.id"
              :class="[
                'px-4 py-3',
                { 'text-right': cell.column.id === 'betrag', 'invoice-status-column': cell.column.id === 'status',
                  'invoice-description': cell.column.id === 'posten' }
              ]"
            >
              <FlexRender
                :render="cell.column.columnDef.cell"
                :props="cell.getContext()"
              />
            </td>
            <td class="px-4 py-3 text-right">
              <component :is="renderActions(row.original)" />
            </td>
          </tr>
          <tr v-if="table.getRowModel().rows.length === 0">
            <td :colspan="columns.length + 1" class="px-4 py-6 text-center text-mittelgrau">
              Keine Rechnungen gefunden
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile Card View -->
    <div v-else class="space-y-3">
      <div
        v-for="row in table.getRowModel().rows"
        :key="row.id"
        class="bg-white rounded-md shadow p-3"
        tabindex="0"
            @click="handleRowClick(row.original)"
            @keydown.enter.self="handleRowClick(row.original)"
            @keydown.space.self.prevent="handleRowClick(row.original)"
      >
        <div class="flex justify-between items-start mb-2">
          <div class="flex items-center">
            <InvoiceStatusIndicator :status="row.original.backendStatus || row.original.status" :archived="row.original.archived" />
            <div class="ml-2"><span class="font-medium text-dunkelgrau">{{ row.original.rechnungsnummer }}</span><small v-if="row.original.supplierCredit" class="credit-badge"><AppIcon name="creditIn" />Gutschrift</small><small v-else-if="row.original.selfBilled" class="block subtle">Gutschrift nach § 14 UStG</small></div>
          </div>
          <div class="flex gap-2">
            <button
              class="text-mittelgrau hover:text-drk_rot"
              title="Herunterladen"
              @click="(e) => handleDownload(row.original, e)"
            >
              <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-softrot" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
              </svg>
            </button>
            <button
              v-if="canArchiveInvoice(row.original)"
              class="text-mittelgrau hover:text-drk_rot"
              title="Archivieren"
              @click="(e) => confirmArchiveSingle(row.original, e)"
            >
              <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-softrot" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 8h14M5 8a2 2 0 110-4h14a2 2 0 110 4M5 8v10a2 2 0 002 2h10a2 2 0 002-2V8m-9 4h4" />
              </svg>
            </button>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-y-2 text-sm mb-3">
          <div class="text-mittelgrau">Datum:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.datum }}</div>

          <div class="text-mittelgrau">Fälligkeit:</div>
          <div class="text-right text-dunkelgrau">
            {{ row.original.faelligkeit || '–' }}
            <InvoiceDiscountDeadlines v-if="row.original.skontofristen?.length" :deadlines="row.original.skontofristen" :today="today" />
          </div>

          <div class="text-mittelgrau">Posten:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.posten }}</div>

          <div class="text-mittelgrau font-medium">Betrag:</div>
          <div class="text-right font-medium text-dunkelgrau">
            <span :class="{ 'credit-amount': row.original.supplierCredit }">{{ row.original.supplierCredit ? '+' : '' }}{{ row.original.betrag }}</span>
            <small v-if="row.original.openAmount" class="block subtle">Noch offen {{ row.original.openAmount }}</small>
          </div>
          
          <div class="text-mittelgrau">Budget:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.budgetname || 'n/a' }}</div>
          
          <div class="text-mittelgrau">Einheit:</div>
          <div class="text-right text-dunkelgrau">{{ row.original.organisationseinheit || 'n/a' }}</div>
        </div>
        
        <!-- Workflow Status for Mobile -->
        <div class="mt-3 pt-3 border-t border-mittelgrau">
          <div class="text-mittelgrau text-sm mb-1">Workflow:</div>
          <component :is="renderWorkflowStatus(row.original)" />
        </div>
      </div>

      <div
        v-if="table.getRowModel().rows.length === 0"
        class="bg-white rounded-md shadow p-4 text-center text-mittelgrau"
      >
        Keine Rechnungen gefunden
      </div>
    </div>
  </div>
</template>

<style scoped>
.invoice-description { min-width: 11rem; overflow-wrap: anywhere; }
@media (min-width:768px) and (max-width:1700px) {
  th, td { padding-inline: 8px; font-size: 14px; }
}
:deep(.credit-badge) { display:flex;align-items:center;gap:4px;padding:3px 7px;border-radius:6px;background:var(--success-bg);color:var(--success-text);font-weight:600;width:fit-content;margin-top:3px; }
:deep(.credit-badge svg) { width:15px;height:15px; }
:deep(.credit-amount) { font-weight:650;color:var(--success-text); }
.invoice-status-column{width:84px;min-width:84px;white-space:nowrap}
</style>

<!-- eslint-disable @typescript-eslint/no-explicit-any -->
<script setup lang="ts">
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
import { ref, onMounted, onBeforeUnmount, computed, watch, h } from "vue";
import type { Invoice } from "./types";
import InvoiceStatusIndicator from './InvoiceStatusIndicator.vue';
import { formatDate } from "./utils";
import { invoiceMoney } from '~/utils/invoiceDisplay';
import { berlinDay, firstReminderInView, observeBerlinDay } from '~/utils/paymentDates';
import { useInvoiceService } from "../../services/invoiceService";
import {
  useWorkflowService,
  type WorkflowStep,
} from "../../services/workflowService";
import { useBudgetService } from "../../services/budgetService";

// ----- PROPS -----
interface Props {
  data?: Invoice[];
  isLoading?: boolean;
  error?: string | null;
  invoiceType?: "incoming" | "outgoing";
  externalFilters?: ColumnFiltersState;
}

const props = withDefaults(defineProps<Props>(), {
  data: undefined,
  isLoading: false,
  error: null,
  invoiceType: "outgoing",
  externalFilters: () => [],
});

// Emits
defineEmits(["row-click"]);

// ----- STATE -----
const localData = ref<Invoice[]>([]);
const localIsLoading = ref(false);
const localError = ref<string | null>(null);
const sorting = ref<SortingState>([]);
const columnFilters = ref<ColumnFiltersState>([...props.externalFilters]);
const globalFilter = ref("");

// Workflow states for each invoice
interface WorkflowState {
  actionRequired: boolean;
  currentAction?: string;
  isCompleted?: boolean;
  waitingForReminder?: boolean;
}

const workflowStates = ref<Record<string, WorkflowState>>({});
const todayBerlin = ref(berlinDay());

// Caches for budget names
const budgetNames = ref<Record<number, string>>({});

const notification = ref({ show: false, message: "" });
const currentPage = ref(1);
const pageSize = ref(10);
const totalItems = ref(0);
const totalPages = ref(1);

// Service hooks
const { getInvoices, getInvoiceFile, getInvoiceXML } = useInvoiceService();
const { getBudget } = useBudgetService();
const { checkActionRequired, getCurrentAction, getWorkflowsForInvoice } =
  useWorkflowService();

// Filter Modal
const filterValues = ref({
  invoice_type: "outgoing", // Set to outgoing for this component
  invoice_number: "",
  description: "",
  dateFrom: "",
  dateTo: "",
  amountFrom: "",
  amountTo: "",
  status: "",
});

// ----- RESPONSIVE HANDLING -----
const isMobile = ref(false);
const checkIfMobile = () => {
  if (typeof window !== "undefined") {
    isMobile.value = window.innerWidth < 768;
  }
};

// ----- NOTIFICATIONS -----
const showNotification = (message: string) => {
  notification.value = { show: true, message };
  setTimeout(() => {
    notification.value.show = false;
  }, 3000);
};

// ----- HELPER FUNCTIONS -----
async function fetchBudgetName(budgetId: number): Promise<string> {
  if (budgetNames.value[budgetId]) {
    return budgetNames.value[budgetId];
  }

  try {
    const budget = await getBudget(budgetId);
    budgetNames.value[budgetId] = budget.name;
    return budget.name;
  } catch {
    return "Unbekannt";
  }
}

async function enrichInvoicesWithNames(
  invoices: Invoice[]
): Promise<Invoice[]> {
  const enrichedInvoices = [...invoices];

  for (const invoice of enrichedInvoices) {
    if (invoice.budget_id && !invoice.budget_name) {
      invoice.budget_name = await fetchBudgetName(invoice.budget_id);
    }
  }

  return enrichedInvoices;
}

// Load workflow states for invoices
async function loadWorkflowStates(invoices: Invoice[]) {
  for (const invoice of invoices) {
    if (invoice.is_paid) {
      workflowStates.value[invoice.id] = { actionRequired: false, isCompleted: true };
      continue;
    }
    try {
      const [actionRequired, currentAction, workflowSteps] = await Promise.all([
        checkActionRequired(invoice.id),
        getCurrentAction(invoice.id).catch(() => null), // Handle potential 404 for current action
        getWorkflowsForInvoice(invoice.id).catch(() => [] as WorkflowStep[]), // Get workflow steps
      ]);

      // Determine if workflow is completed by checking if all steps are completed
      // This matches the logic used in WorkflowStatus component
      const allStepsCompleted =
        workflowSteps.length > 0 &&
        workflowSteps.every((step) => step.completed); // Override actionRequired if all steps are completed (same logic as WorkflowStatus)
      const finalActionRequired = allStepsCompleted
        ? false
        : actionRequired.action;

      const next = workflowSteps.find(step => !step.completed)?.step_id;
      const deliveryIssue = actionRequired.delivery_failures?.some(failure => !failure.resolution);
      const waitingForPayment = next === 'REMINDER_1_SENT' && !deliveryIssue;
      const secondReminder = next === 'REMINDER_2_SENT' && !deliveryIssue;
      const waitingForReminder = secondReminder && !finalActionRequired && !!actionRequired.reminder_wait;
      workflowStates.value[invoice.id] = {
        actionRequired: finalActionRequired,
        waitingForReminder,
        get currentAction() {
          if (waitingForReminder || (secondReminder && !finalActionRequired && actionRequired.paid)) return 'Zahlungseingang bestätigen';
          if (!finalActionRequired) return undefined;
          if (secondReminder) return 'Zweite Zahlungserinnerung versenden';
          if (!waitingForPayment) return currentAction || undefined;
          return firstReminderInView(invoice.due_date, todayBerlin.value)
            ? 'Erste Erinnerung versenden' : 'Zahlungseingang bestätigen';
        },
        isCompleted: allStepsCompleted,
      };
    } catch {
      workflowStates.value[invoice.id] = {
        actionRequired: false,
        isCompleted: false,
      };
    }
  }
}

// ----- EVENT HANDLERS -----
const handleNewInvoice = () => {
  showNotification("Neue Rechnung erstellen");
  navigateTo("/rechnungen/neuerechnung");
};

const handleRowClick = (invoiceId: string | undefined) => {
  if (invoiceId === undefined) {
    showNotification("Fehler: Keine Rechnungs-ID vorhanden");
    return;
  }

  navigateTo(`/rechnungen/RechnungsDetails?id=${invoiceId}`);
};

const handleDownload = async (invoice: Invoice, event: Event) => {
  event.stopPropagation();

  try {
    // Bestimme den Rechnungstyp basierend auf extraction_source
    const isXRechnung =
      invoice.extraction_source?.includes("XRechnung") ||
      invoice.extraction_source?.includes("UBL");
    const isZUGFeRD =
      invoice.extraction_source?.includes("ZUGFeRD") ||
      invoice.extraction_source?.includes("Factur-X") ||
      invoice.extraction_source?.includes("CII");

    if (isXRechnung) {
      // Lade XRechnung XML herunter
      showNotification("Lade XRechnung XML herunter...");
      const xmlBlob = await getInvoiceXML(invoice.id);

      // Erstelle Download-Link
      const url = URL.createObjectURL(xmlBlob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `XRechnung_${invoice.invoice_number}.xml`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      showNotification(
        `XRechnung XML für ${invoice.invoice_number} heruntergeladen`
      );
    } else if (isZUGFeRD) {
      // Lade ZUGFeRD PDF herunter
      showNotification("Lade ZUGFeRD PDF herunter...");
      const pdfBlob = await getInvoiceFile(invoice.id);

      // Erstelle Download-Link
      const url = URL.createObjectURL(pdfBlob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `ZUGFeRD_${invoice.invoice_number}.pdf`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      showNotification(
        `ZUGFeRD PDF für ${invoice.invoice_number} heruntergeladen`
      );
    } else {
      // Fallback: Versuche PDF-Download
      showNotification("Lade Rechnung herunter...");
      const pdfBlob = await getInvoiceFile(invoice.id);

      // Erstelle Download-Link
      const url = URL.createObjectURL(pdfBlob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `Rechnung_${invoice.invoice_number}.pdf`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      showNotification(`Rechnung ${invoice.invoice_number} heruntergeladen`);
    }
  } catch (error) {
    showNotification(`Fehler beim Download: ${(error as Error).message}`);
  }
};


// Pagination handlers
const handlePageChange = async (page: number) => {
  if (props.data !== undefined) {
    currentPage.value = page;
    // Keine API laden, nur Seite wechseln
    return;
  }
  currentPage.value = page;
  await loadInvoiceData();
};

// Render workflow status (similar to RechnungseingangTabelle)
const renderWorkflowStatus = (invoice: Invoice) => {
  const workflowState = workflowStates.value[invoice.id];

  if (!workflowState) {
    return h("span", { class: "text-mittelgrau text-xs" }, "Lade...");
  }

  if (workflowState.actionRequired) {
    return h(
      "span",
      {
        class:
          "inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-yellow-100 text-yellow-800",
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
        workflowState.currentAction || "Aktion erforderlich",
      ]
    );
  }

  if (workflowState.isCompleted) {
    return h(
      "span",
      {
        class:
          "inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-green-100 text-green-800",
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
        "Abgeschlossen",
      ]
    );
  }

  return h("span", { class: "text-mittelgrau text-xs" }, workflowState.currentAction || "Kein Workflow");
};

// Render actions (similar to RechnungseingangTabelle)
const renderActions = (invoice: Invoice) => {
  const elements = [
    // Download-Button
    h(
      "button",
      {
        class:
          "flex items-center justify-center w-8 h-8 rounded text-black hover:text-drk_rot",
        onClick: (e: Event) => handleDownload(invoice, e),
        title: "Herunterladen",
      },
      [
        h(
          "svg",
          {
            xmlns: "http://www.w3.org/2000/svg",
            class: "h-5 w-5",
            fill: "none",
            viewBox: "0 0 24 24",
            stroke: "currentColor",
          },
          [
            h("path", {
              "stroke-linecap": "round",
              "stroke-linejoin": "round",
              "stroke-width": "2",
              d: "M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4",
            }),
          ]
        ),
      ]
    ),
  ];

  return h("div", { class: "flex gap-2" }, elements);
};

// ----- TABLE CONFIGURATION -----
const columnHelper = createColumnHelper<Invoice>();

function outgoingDescription(invoice: Invoice): string {
  const customer = invoice.customer_name?.trim();
  const description = invoice.description?.trim() || "";
  if (!customer || description === customer || description.startsWith(`${customer}:`)) {
    return description;
  }
  return description ? `${customer}: ${description}` : customer;
}

const columns = [
  columnHelper.accessor("status", {
    header: "Status",
    cell: (info) => h(InvoiceStatusIndicator, { status: info.getValue(), archived: info.row.original.is_archived }),
  }),
  columnHelper.accessor("created_at", {
    id: "datum",
    header: "Datum",
    cell: (info) => formatDate(info.getValue()),
    filterFn: (row, columnId, filterValue) => {
      if (!filterValue || typeof filterValue !== "object") return true;

      const dateStr = row.getValue(columnId) as string;
      const rowDate = new Date(dateStr);
      const fromDate = filterValue.from ? new Date(filterValue.from) : null;
      const toDate = filterValue.to ? new Date(filterValue.to) : null;

      if (fromDate && toDate) {
        return rowDate >= fromDate && rowDate <= toDate;
      } else if (fromDate) {
        return rowDate >= fromDate;
      } else if (toDate) {
        return rowDate <= toDate;
      }
      return true;
    },
  }),
  columnHelper.accessor("due_date", {
    header: "Fälligkeit",
    cell: (info) => formatDate(info.getValue() || ""),
  }),
  columnHelper.accessor(outgoingDescription, {
    id: "posten",
    header: "Beschreibung",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      const description = String(row.getValue(columnId) || "");
      return description
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  columnHelper.accessor("invoice_number", {
    id: "rechnungsnummer",
    header: "Rechnungsnummer",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      const invoiceNumber = String(row.getValue(columnId) || "");
      return invoiceNumber
        .toLowerCase()
        .includes(String(filterValue).toLowerCase());
    },
  }),
  columnHelper.accessor(invoice => invoice.current_amounts?.gross ?? invoice.amount, {
    id: "betrag",
    header: "Brutto",
    cell: (info) => {
      const { currency, current_amounts: amounts } = info.row.original;
      const balance = amounts?.refundable || amounts?.outstanding;
      const label = amounts?.refundable ? 'Rückzahlung offen' : 'Noch zu zahlen';
      return h('div', [invoiceMoney(info.getValue(), currency || 'EUR'), balance ?
        h('small', { class: 'block subtle' }, `${label} ${invoiceMoney(balance, currency || 'EUR')}`) : null]);
    },
    filterFn: (row, columnId, filterValue) => {
      if (!filterValue || typeof filterValue !== "object") return true;

      const amount = row.getValue(columnId) as number;
      const fromAmount = filterValue.from;
      const toAmount = filterValue.to;

      if (fromAmount !== undefined && toAmount !== undefined) {
        return amount >= fromAmount && amount <= toAmount;
      } else if (fromAmount !== undefined) {
        return amount >= fromAmount;
      } else if (toAmount !== undefined) {
        return amount <= toAmount;
      }
      return true;
    },
  }),
  columnHelper.accessor("budget_name", {
    id: "budget_name",
    header: "Budget",
    cell: (info) => info.getValue(),
    filterFn: (row, columnId, filterValue) => {
      const orgUnit = String(row.getValue(columnId) || "");
      return orgUnit.toLowerCase().includes(String(filterValue).toLowerCase());
    },
  }),
  // Workflow Status Column
  columnHelper.display({
    id: "workflow",
    header: "Workflow",
    cell: (info) => {
      const invoice = info.row.original;
      return renderWorkflowStatus(invoice);
    },
    filterFn: (row, columnId, filterValue) => {
      const invoice = row.original;
      const workflowState = workflowStates.value[invoice.id];

      // Wenn kein Workflow-Status verfügbar ist, nicht filtern
      if (!workflowState) {
        return false;
      }

      // Filter für "Abgeschlossen"
      if (filterValue === "Abgeschlossen") {
        return workflowState.isCompleted === true;
      }

      // Filter gegen currentAction (sichtbarer Button-Text)
      if (workflowState.currentAction) {
        return workflowState.currentAction
          .toLowerCase()
          .includes(String(filterValue).toLowerCase());
      }

      return false;
    },
  }),
];

// ----- DATA LOADING -----
async function loadInvoiceData() {
  if (props.data !== undefined) {
    // Use props data
    const enrichedInvoices = await enrichInvoicesWithNames(props.data);
    localData.value = enrichedInvoices;
    await loadWorkflowStates(enrichedInvoices);
  } else {
    // Load data from API
    localIsLoading.value = true;
    localError.value = null;

    try {
      // Extract filter parameters
      const status = filterValues.value.status || undefined;
      const min_amount = filterValues.value.amountFrom
        ? parseFloat(filterValues.value.amountFrom)
        : undefined;
      const max_amount = filterValues.value.amountTo
        ? parseFloat(filterValues.value.amountTo)
        : undefined;
      const from_date = filterValues.value.dateFrom || undefined;
      const to_date = filterValues.value.dateTo || undefined;
      const searchQuery =
        globalFilter.value ||
        filterValues.value.invoice_number ||
        filterValues.value.description ||
        undefined;
      const response = await getInvoices(
        currentPage.value,
        pageSize.value,
        status,
        undefined, // is_archived - include all invoices (archived and non-archived)
        min_amount,
        max_amount,
        undefined, // budget_id
        searchQuery,
        true, // is_outgoing - always true for outgoing invoices
        undefined, // org_unit_id
        from_date,
        to_date
      );

      const enrichedInvoices = await enrichInvoicesWithNames(response.items);
      localData.value = enrichedInvoices;
      totalItems.value = response.total;
      totalPages.value = response.pages;

      // Load workflow states
      await loadWorkflowStates(enrichedInvoices);
    } catch (err) {
      localError.value =
        (err as Error)?.message || "Fehler beim Laden der Rechnungen";
    } finally {
      localIsLoading.value = false;
    }
  }
}

// ----- COMPUTED PROPERTIES -----
// Use props data if provided, otherwise use local data
const paginatedData = computed(() => {
  // Wenn Daten per Props übergeben werden, lokal paginieren
  if (props.data !== undefined) {
    const start = (currentPage.value - 1) * pageSize.value;
    const end = start + pageSize.value;
    return props.data.slice(start, end);
  }
  // Sonst: API liefert schon paginiert
  return localData.value;
});

const currentData = paginatedData;
const currentIsLoading = computed(
  () => props.isLoading ?? localIsLoading.value
);
const currentError = computed(() => props.error ?? localError.value);

// ----- TABLE INSTANCE -----
const table = useVueTable({
  get data() {
    return currentData.value;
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
    sorting.value =
      typeof updaterOrValue === "function"
        ? updaterOrValue(sorting.value)
        : updaterOrValue;
  },
  onColumnFiltersChange: (updaterOrValue) => {
    columnFilters.value =
      typeof updaterOrValue === "function"
        ? updaterOrValue(columnFilters.value)
        : updaterOrValue;
  },
  onGlobalFilterChange: (updaterOrValue) => {
    globalFilter.value =
      typeof updaterOrValue === "function"
        ? updaterOrValue(globalFilter.value)
        : updaterOrValue;
  },
  getCoreRowModel: getCoreRowModel(),
  getFilteredRowModel: getFilteredRowModel(),
  getSortedRowModel: getSortedRowModel(),
  getPaginationRowModel: getPaginationRowModel(),
});

// ----- LIFECYCLE HOOKS -----
let stopDayObserver: (() => void) | undefined;
onMounted(() => {
  stopDayObserver = observeBerlinDay(day => {
    todayBerlin.value = day;
    if (!document.hidden) {
      void loadWorkflowStates(currentData.value.filter(invoice => workflowStates.value[invoice.id]?.waitingForReminder));
    }
  });
  checkIfMobile();
  window.addEventListener("resize", checkIfMobile);

  if (props.data !== undefined) {
    totalItems.value = props.data.length;
    totalPages.value = Math.max(1, Math.ceil(props.data.length / pageSize.value));
  }
  void loadInvoiceData();
});

onBeforeUnmount(() => {
  stopDayObserver?.();
  window.removeEventListener("resize", checkIfMobile);
});

watch(
  () => props.data,
  (newData) => {
    if (newData) {
      void loadInvoiceData();
      totalItems.value = newData.length;
      totalPages.value = Math.max(1, Math.ceil(newData.length / pageSize.value));
      currentPage.value = 1;
      table.setPageIndex(0);
    }
  }
);

watch(() => props.externalFilters, filters => {
  columnFilters.value = [...filters];
  currentPage.value = 1;
  table.setPageIndex(0);
}, { deep: true });
</script>

<template>
  <div class="surface-card p-3 sm:p-4">
    <!-- Loading State -->
    <div v-if="currentIsLoading" class="flex justify-center py-12">
      <div
        class="w-8 h-8 border-4 border-mittelgrau border-t-drk_rot rounded-full animate-spin"
      />
    </div>

    <!-- Error State -->
    <div v-else-if="currentError" class="px-6 py-12">
      <div class="bg-softrot border border-drk_rot rounded-md p-4">
        <div class="flex">
          <div class="flex-shrink-0">
            <svg
              class="h-5 w-5 text-drk_rot"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                stroke-linecap="round"
                stroke-linejoin="round"
                stroke-width="2"
                d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
              />
            </svg>
          </div>
          <div class="ml-3">
            <h3 class="text-sm font-medium text-drk_rot">
              Fehler beim Laden der Rechnungen
            </h3>
            <p class="text-sm text-dunkelgrau mt-1">{{ currentError }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- Desktop Table View -->
    <div
      v-else-if="currentData.length > 0 && !isMobile"
      class="bg-white rounded-md shadow overflow-hidden"
    >
      <table class="min-w-full divide-y divide-mittelgrau">
        <thead class="bg-hellgrau">
          <tr>
            <th
              v-for="header in table.getHeaderGroups()[0]?.headers || []"
              :key="header.id"
              class="px-4 py-3 text-left text-xs font-medium text-dunkelgrau uppercase tracking-wider cursor-pointer hover:bg-mittelgrau"
              :class="{ 'invoice-status-column': header.column.id === 'status' }"
              @click="header.column.getToggleSortingHandler()?.($event)"
            >
              <div class="flex items-center space-x-1">
                <span>
                  <FlexRender
                    :render="header.column.columnDef.header"
                    :props="header.getContext()"
                  />
                </span>
                <span v-if="header.column.getCanSort()">
                  <svg
                    v-if="header.column.getIsSorted() === 'asc'"
                    class="w-4 h-4 text-drk_rot"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                  >
                    <path
                      d="M3 3a1 1 0 000 2h11a1 1 0 100-2H3zM3 7a1 1 0 000 2h5a1 1 0 000-2H3zM3 11a1 1 0 100 2h4a1 1 0 100-2H3zM13 16a1 1 0 102 0v-5.586l1.293 1.293a1 1 0 001.414-1.414l-3-3a1 1 0 00-1.414 0l-3 3a1 1 0 101.414 1.414L13 10.414V16z"
                    />
                  </svg>
                  <svg
                    v-else-if="header.column.getIsSorted() === 'desc'"
                    class="w-4 h-4 text-drk_rot"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                  >
                    <path
                      d="M3 3a1 1 0 000 2h11a1 1 0 100-2H3zM3 7a1 1 0 000 2h7a1 1 0 100-2H3zM3 11a1 1 0 100 2h4a1 1 0 100-2H3zM15 8a1 1 0 10-2 0v5.586l-1.293-1.293a1 1 0 00-1.414 1.414l3 3a1 1 0 001.414 0l3-3a1 1 0 00-1.414-1.414L15 13.586V8z"
                    />
                  </svg>
                  <svg
                    v-else
                    class="w-4 h-4 text-mittelgrau"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                  >
                    <path
                      stroke-linecap="round"
                      stroke-linejoin="round"
                      stroke-width="2"
                      d="M7 16V4m0 0L3 8m4-4l4 4m6 0v12m0 0l4-4m-4 4l-4-4"
                    />
                  </svg>
                </span>
              </div>
            </th>
            <th
              class="px-4 py-3 text-center text-xs font-medium text-dunkelgrau uppercase tracking-wider"
            >
              Aktionen
            </th>
          </tr>
        </thead>
        <tbody class="bg-white divide-y divide-mittelgrau">
          <tr
            v-for="row in table.getRowModel().rows"
            :key="row.id"
            class="hover:bg-hellgrau cursor-pointer transition-colors duration-150"
            @click="handleRowClick(row.original.id)"
          >
            <td
              v-for="cell in row.getVisibleCells()"
              :key="cell.id"
              :class="[
                'px-4 py-3',
                { 'text-right': cell.column.id === 'betrag', 'invoice-status-column': cell.column.id === 'status',
                  'invoice-description': cell.column.id === 'posten' },
              ]"
            >
              <FlexRender
                :render="cell.column.columnDef.cell"
                :props="cell.getContext()"
              />
            </td>
            <td class="px-4 py-3 flex justify-center items-center">
              <component :is="renderActions(row.original)" />
            </td>
          </tr>
          <tr v-if="table.getRowModel().rows.length === 0">
            <td
              :colspan="columns.length + 1"
              class="px-4 py-6 text-center text-mittelgrau"
            >
              Keine Rechnungen gefunden
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile Card View -->
    <div v-else-if="currentData.length > 0" class="space-y-3">
      <div
        v-for="row in table.getRowModel().rows"
        :key="row.id"
        class="bg-white rounded-md shadow p-3"
        @click="handleRowClick(row.original.id)"
      >
        <div class="flex justify-between items-start mb-2">
          <div class="flex items-center">
            <InvoiceStatusIndicator :status="row.original.status" :archived="row.original.is_archived" />
            <span class="ml-2 font-medium text-dunkelgrau">{{
              row.original.invoice_number
            }}</span>
          </div>
          <div class="flex gap-2">
            <component :is="renderActions(row.original)" />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-y-2 text-sm mb-3">
          <div class="text-mittelgrau">Datum:</div>
          <div class="text-right text-dunkelgrau">
            {{ formatDate(row.original.created_at) }}
          </div>

          <div class="text-mittelgrau">Fälligkeit:</div>
          <div class="text-right text-dunkelgrau">
            {{ formatDate(row.original.due_date || "") }}
          </div>

          <div class="text-mittelgrau">Beschreibung:</div>
          <div class="text-right text-dunkelgrau invoice-description">
            {{ row.getValue('posten') }}
          </div>

          <div class="text-mittelgrau font-medium">Brutto</div>
          <div class="text-right font-medium text-dunkelgrau">
            {{ invoiceMoney(row.original.current_amounts?.gross ?? row.original.amount, row.original.currency || 'EUR') }}
          </div>
          <template v-if="row.original.current_amounts && (row.original.current_amounts.refundable || row.original.current_amounts.outstanding)">
            <div class="text-mittelgrau">{{ row.original.current_amounts.refundable ? 'Rückzahlung offen' : 'Noch zu zahlen' }}</div>
            <div class="text-right text-dunkelgrau">{{ invoiceMoney(row.original.current_amounts.refundable || row.original.current_amounts.outstanding, row.original.currency || 'EUR') }}</div>
          </template>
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

    <!-- Empty State -->
    <div v-else class="text-center py-12">
      <svg
        class="mx-auto h-12 w-12 text-mittelgrau"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
      >
        <path
          stroke-linecap="round"
          stroke-linejoin="round"
          stroke-width="2"
          d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2h-2a2 2 0 01-2-2z"
        />
      </svg>
      <h3 class="mt-2 text-sm font-medium text-dunkelgrau">
        Keine Ausgangsrechnungen
      </h3>
      <p class="mt-1 text-sm text-mittelgrau">
        Erstellen Sie Ihre erste Ausgangsrechnung
      </p>
      <div class="mt-6">
        <button
          class="inline-flex items-center px-4 py-2 border border-transparent shadow-sm text-sm font-medium rounded-md text-white bg-drk_rot hover:bg-dunkelrot"
          @click="handleNewInvoice"
        >
          <svg
            class="-ml-1 mr-2 h-5 w-5"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              stroke-linecap="round"
              stroke-linejoin="round"
              stroke-width="2"
              d="M12 6v6m0 0v6m0-6h6m-6 0H6"
            />
          </svg>
          Neue Rechnung
        </button>
      </div>
    </div>

    <!-- Pagination -->
    <div
      v-if="currentData.length > 0"
      class="px-6 py-4 border-t border-mittelgrau bg-white rounded-b-md"
    >
      <div class="flex items-center justify-between">
        <div class="text-sm text-dunkelgrau">
          Zeige {{ (currentPage - 1) * pageSize + 1 }} bis
          {{ Math.min(currentPage * pageSize, totalItems) }} von
          {{ totalItems }} Einträgen
        </div>
        <div class="flex space-x-2">
          <button
            :disabled="currentPage <= 1"
            class="px-3 py-1 border border-mittelgrau rounded-md disabled:opacity-50 disabled:cursor-not-allowed hover:bg-hellgrau"
            @click="handlePageChange(currentPage - 1)"
          >
            Zurück
          </button>
          <span class="px-3 py-1 text-sm text-dunkelgrau">
            Seite {{ currentPage }} von {{ totalPages }}
          </span>
          <button
            :disabled="currentPage >= totalPages"
            class="px-3 py-1 border border-mittelgrau rounded-md disabled:opacity-50 disabled:cursor-not-allowed hover:bg-hellgrau"
            @click="handlePageChange(currentPage + 1)"
          >
            Weiter
          </button>
        </div>
      </div>
    </div>

    <!-- Notification -->
    <div
      v-if="notification.show"
      class="fixed top-4 right-4 bg-green-500 text-white py-2 px-4 rounded-md shadow-lg z-50 transition-opacity duration-300"
    >
      {{ notification.message }}
    </div>

  </div>
</template>

<style scoped>
.invoice-description { overflow-wrap: anywhere; }
.invoice-status-column{width:84px;min-width:84px;white-space:nowrap}
</style>

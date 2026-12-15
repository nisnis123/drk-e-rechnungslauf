<!-- pages/rechnungen/rechnungseingang.vue -->
<template>
  <div class="workspace-page">
    <!-- Benachrichtigungen -->
    <div
      v-if="notification.show"
      class="fixed top-4 right-4 py-2 px-4 rounded-md shadow-lg z-50 transition-opacity duration-300"
      :class="{
        'bg-green-600 text-white': notification.type === 'success',
        'bg-red-600 text-white': notification.type === 'error',
        'bg-dunkelgrau text-white': notification.type === 'info'
      }"
    >
      {{ notification.message }}
    </div>
    
    <!-- Header -->
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Rechnungen</p>
        <h1 class="page-title">
          Rechnungseingang
        </h1>
      </div>
      <template #actions>
        <NuxtLink class="secondary-button" to="/rechnungen/stornos">Korrekturen und Rückzahlungen</NuxtLink>
        <NuxtLink v-if="can('inbox.rules.manage')" class="secondary-button" to="/rechnungen/zuordnungsregeln">
          <AppIcon name="workflow" /> Zuordnungsregeln
        </NuxtLink>
        <NuxtLink
          class="primary-button"
          to="/rechnungen/EingangErfassen"
        >
          <span class="mr-1 text-lg">+</span> Eingang erfassen
        </NuxtLink>
      </template>
    </WorkspacePageHeader>

    <RechnungenInvoiceOverview :outgoing="false" />
    <!-- Info about invoices without budget -->
    <div v-if="hasInvoicesWithoutBudget" class="mb-4 bg-yellow-50 border border-yellow-200 rounded-lg p-4">
      <div class="flex items-start">
        <svg class="h-5 w-5 text-yellow-400 mr-2 flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
          <path fill-rule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clip-rule="evenodd" />
        </svg>
        <div class="flex-1">
          <p class="text-sm font-medium text-yellow-900">Hinweis: Einige Rechnungen ohne Budgetzuweisung</p>
          <p class="text-sm text-yellow-700 mt-1">
            Es gibt Rechnungen ohne Budgetzuweisung, die möglicherweise nicht in dieser Liste angezeigt werden. 
            Überprüfen Sie die Einzelansicht direkt nach dem Upload, um das Budget zuzuweisen.
          </p>
        </div>
      </div>
    </div>

    <!-- Filter-Komponente -->
    <RechnungseingangFilterBar
      v-model:show-filter="showFilterModal"
      @apply-filters="handleFilterApply"
      @reset-filters="handleFilterReset"
    />

    <!-- Tabellen-Komponente -->
    <RechnungenInvoiceListTabs
      :model-value="activeTabFilter" :search="search" :outgoing="false"
      :document-kind="documentKind"
      :filter-count="appliedFilters.length" :charts-disabled="isLoading || !chartInvoices.length"
      @update:model-value="handleTableFilters" @update:search="handleSearch"
      @filter="showFilterModal = true" @charts="showCharts = true" />
    <RechnungseingangTabelle
      :rechnungen="rechnungen"
      :loading="isLoading"
      :error="error"
      :external-filters="columnFilters"
      @row-click="handleRowClick"
      @download="handleDownload"
      @archive="handleArchive"
      @reload="loadRechnungen"
    />

    <!-- Pagination -->
    <div v-if="totalPages > 1" class="mt-4 flex justify-center">
      <div class="flex items-center gap-2">
        <button 
          class="px-3 py-1 rounded border disabled:opacity-50"
          :disabled="currentPage <= 1 || isLoading"
          @click="handlePageChange(currentPage - 1)"
        >
          Zurück
        </button>
        <span>Seite {{ currentPage }} von {{ totalPages }}</span>
        <button 
          class="px-3 py-1 rounded border disabled:opacity-50"
          :disabled="currentPage >= totalPages || isLoading"
          @click="handlePageChange(currentPage + 1)"
        >
          Weiter
        </button>
      </div>
    </div>

    <RechnungenInvoiceStatusLegend direction="incoming" />
    <RechnungenInvoiceChartsDialog v-if="showCharts" :invoices="chartInvoices" :outgoing="false" @close="showCharts = false" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue';
import { useRouter } from 'vue-router';
import RechnungseingangTabelle from '~/components/rechnungen/RechnungseingangTabelle.vue';
import RechnungseingangFilterBar from '~/components/rechnungen/RechnungseingangFilterBar.vue';
import { useInvoiceService, type Invoice } from '~/services/invoiceService';
import { 
  mapApiToFrontend, 
  createApiFilterParams 
} from '~/components/rechnungen/utilsRechnungseingang';
import { RechnungsFilterTab, type EingangsRechnung } from '~/components/rechnungen/typesRechnungseingang';
import { useBudgetService } from '~/services/budgetService';
import type { Budget } from '~/services/budgetService';

const router = useRouter();
const { can } = useAccess();
const invoiceService = useInvoiceService();
const budgetService = useBudgetService();
const budgetCache = ref<Map<number, Budget>>(new Map());

// ----- STATE -----
const rechnungen = ref<EingangsRechnung[]>([]);
const chartInvoices = ref<Invoice[]>([]);
const showCharts = ref(false);
const search = ref('');
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;
const isLoading = ref(false);
const error = ref<string | undefined>(undefined);
const showFilterModal = ref(false);
const activeTabFilter = ref<RechnungsFilterTab>(RechnungsFilterTab.OFFEN);
const appliedFilters = ref<{ id: string; value: unknown }[]>([]);
const currentPage = ref(1);
// Die Belegart filtert der Server vor der Paginierung. Sie hat keine eigene Tabellenspalte.
const columnFilters = computed(() => appliedFilters.value.filter(filter => filter.id !== 'belegart'));
const documentKind = computed(() => {
  const kind = appliedFilters.value.find(filter => filter.id === 'belegart')?.value;
  return kind === 'invoice' || kind === 'credit' ? kind : 'all';
});
const pageSize = ref(20);
const totalPages = ref(1);
const totalItems = ref(0);
const hasInvoicesWithoutBudget = ref(false);
const notification = ref({
  show: false,
  message: '',
  type: 'info' // 'info', 'success', 'error'
});

const handleSearch = (value: string) => {
  search.value = value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { currentPage.value = 1; void loadRechnungen(); }, 250);
};

// ----- METHODS -----
function showNotification(message: string, type = 'info') {
  notification.value = { show: true, message, type };
  setTimeout(() => {
    notification.value.show = false;
  }, 3000);
}

// Rechnungen laden
const loadRechnungen = async () => {
  const ticket = ++generation;
  isLoading.value = true;
  error.value = undefined;
  
  try {
    const params = createApiFilterParams(
      activeTabFilter.value,
      appliedFilters.value,
      currentPage.value,
      pageSize.value
    );
    
    // API-Aufruf - WICHTIG: is_outgoing: false um nur Eingangsrechnungen zu laden
    const response = await invoiceService.getInvoices(
      params.page, 
      params.page_size,
      params.status,
      params.is_archived,
      params.min_amount,
      params.max_amount,
      params.budget_id,
      search.value.trim() || params.search,
      false, // is_outgoing: false - nur Eingangsrechnungen laden
      params.org_unit_id,
      params.from_date,
      params.to_date,
      params.view,
      documentKind.value === 'all' ? undefined : documentKind.value === 'credit'
    );
    if (ticket !== generation) return;
    
    // Check if there are invoices without budget
    hasInvoicesWithoutBudget.value = response.items.some(invoice => !invoice.budget_id);
    
    // Sammle alle einzigartigen Budget-IDs
    const uniqueBudgetIds = new Set<number>();
    response.items.forEach(invoice => {
      if (invoice.budget_id) {
        uniqueBudgetIds.add(invoice.budget_id);
      }
    });
    
    // Lade fehlende Budget-Informationen
    const budgetIdsToLoad = Array.from(uniqueBudgetIds).filter(id => !budgetCache.value.has(id));
    
    if (budgetIdsToLoad.length > 0) {
      try {
        const budgetsResponse = await budgetService.getBudgets(1, 100, undefined, undefined, true);
        budgetsResponse.items.forEach(budget => {
          budgetCache.value.set(budget.id, budget);
        });
      } catch {
        console.warn('Budgetnamen konnten nicht geladen werden.');
      }
    }
    
    if (ticket !== generation) return;
    chartInvoices.value = response.items.map(invoice => ({ ...invoice,
      budget_name: invoice.budget_id ? budgetCache.value.get(invoice.budget_id)?.name : undefined,
      org_unit_name: invoice.budget_id ? budgetCache.value.get(invoice.budget_id)?.org_unit_name : undefined }));
    // Daten verarbeiten
    const processedInvoices = response.items.map(invoice => {
      const mapped = mapApiToFrontend(invoice);
      
      // Überschreibe budgetname und organisationseinheit mit echten Namen
      if (invoice.budget_id && budgetCache.value.has(invoice.budget_id)) {
        const budget = budgetCache.value.get(invoice.budget_id)!;
        mapped.budgetname = budget.name;
        mapped.organisationseinheit = budget.org_unit_name || '';
      } else if (invoice.budget_id) {
        mapped.budgetname = `Budget ${invoice.budget_id}`;
        mapped.organisationseinheit = '';
      } else {
        mapped.budgetname = '';
        mapped.organisationseinheit = '';
      }
      
      return mapped;
    });
    
    totalPages.value = response.pages;
    totalItems.value = response.total;

    rechnungen.value = processedInvoices;
    
  } catch (err: unknown) {
    if (ticket !== generation) return;
    error.value = err instanceof Error ? err.message : 'Fehler beim Laden der Daten';
  } finally {
    if (ticket === generation) isLoading.value = false;
  }
};

const handleRowClick = (rechnung: EingangsRechnung) => {
  router.push(`/rechnungen/RechnungseingangEinzelansicht?id=${rechnung.id}`);
};

const handleDownload = async (rechnung: EingangsRechnung) => {
  try {
    isLoading.value = true;
    
    // Bestimme den Rechnungstyp basierend auf extraktionsquelle
    const isXRechnung = rechnung.extraktionsquelle?.includes("XRechnung") || rechnung.extraktionsquelle?.includes("UBL");
    const isZUGFeRD = rechnung.extraktionsquelle?.includes("ZUGFeRD") || rechnung.extraktionsquelle?.includes("Factur-X") || rechnung.extraktionsquelle?.includes("CII");
    
    if (isXRechnung) {
      // Lade XRechnung XML herunter
      showNotification("Lade XRechnung XML herunter...", 'info');
      const xmlBlob = await invoiceService.getInvoiceXML(rechnung.id);
      
      const url = window.URL.createObjectURL(xmlBlob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `XRechnung_${rechnung.rechnungsnummer}.xml`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      
      showNotification(`XRechnung XML für ${rechnung.rechnungsnummer} heruntergeladen`, 'success');
    } else if (isZUGFeRD) {
      // Lade ZUGFeRD PDF herunter
      showNotification("Lade ZUGFeRD PDF herunter...", 'info');
      const pdfBlob = await invoiceService.getInvoiceFile(rechnung.id);
      
      const url = window.URL.createObjectURL(pdfBlob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ZUGFeRD_${rechnung.rechnungsnummer}.pdf`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      
      showNotification(`ZUGFeRD PDF für ${rechnung.rechnungsnummer} heruntergeladen`, 'success');
    } else {
      // Fallback: Versuche PDF-Download
      showNotification("Lade Rechnung herunter...", 'info');
      const blob = await invoiceService.getInvoiceFile(rechnung.id);
      
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Rechnung_${rechnung.rechnungsnummer}.pdf`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      
      showNotification(`Rechnung ${rechnung.rechnungsnummer} heruntergeladen`, 'success');
    }
  } catch (error) {
    showNotification(`Fehler beim Download: ${(error as Error).message}`, 'error');
  } finally {
    isLoading.value = false;
  }
};

const handleTableFilters = (tab: RechnungsFilterTab) => {
  activeTabFilter.value = tab;
  currentPage.value = 1; // Zurück zur ersten Seite
  loadRechnungen();
};

const handleFilterApply = (filters: { id: string; value: unknown }[]) => {
  appliedFilters.value = filters;
  currentPage.value = 1;
  loadRechnungen();
};

const handleFilterReset = () => {
  appliedFilters.value = [];
  currentPage.value = 1;
  loadRechnungen();
};

const handleArchive = async (rechnungenToArchive: EingangsRechnung[]) => {
  try {
    isLoading.value = true;
    
    for (const rechnung of rechnungenToArchive) {
      await invoiceService.archiveInvoice(rechnung.id);
      
      // Lokalen Zustand aktualisieren
      const index = rechnungen.value.findIndex(r => r.id === rechnung.id);
      const archived = rechnungen.value[index];
      if (archived) {
        archived.archived = true;
      }
    }
    
    showNotification('Rechnung(en) erfolgreich archiviert', 'success');
    
    // Neu laden um archivierte Rechnungen aus der Ansicht zu entfernen
    await loadRechnungen();
  } catch {
    showNotification('Fehler beim Archivieren', 'error');
  } finally {
    isLoading.value = false;
  }
};

const handlePageChange = (page: number) => {
  if (page >= 1 && page <= totalPages.value) {
    currentPage.value = page;
    loadRechnungen();
  }
};

// ----- LIFECYCLE HOOKS -----
onMounted(() => {
  // Prüfe auf Query-Parameter 'ocr'
  if (router.currentRoute.value.query.ocr === '1') {
    router.replace('/rechnungen/EingangErfassen');
    return;
  }
  loadRechnungen();
});
onBeforeUnmount(() => { clearTimeout(searchTimer); generation++; });
</script>

<template>
  <div class="workspace-page">
    <!-- Benachrichtigungen -->
    <div
      v-if="notification.show"
      class="fixed top-4 right-4 py-2 px-4 rounded-md shadow-lg z-50 transition-opacity duration-300"
      :class="{
        'bg-green-600 text-white': notification.type === 'success',
        'bg-red-600 text-white': notification.type === 'error',
        'bg-dunkelgrau text-white': notification.type === 'info',
      }"
    >
      {{ notification.message }}
    </div>

    <!-- Header -->
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Rechnungen</p>
        <h1 class="page-title">
          Rechnungsausgang
        </h1>
      </div>
      <template #actions><div class="flex gap-3 mt-2 sm:mt-0">
        <NuxtLink v-if="access.access.value?.roles.includes('treasurer')" class="secondary-button" to="/rechnungen/stornos?view=cash">Offene Ausgleiche</NuxtLink>
        <button
          class="primary-button"
          @click="handleNewInvoice"
        >
          <span class="mr-1 text-lg">+</span> Neue Rechnung
        </button>
      </div></template>
    </WorkspacePageHeader>

    <RechnungenInvoiceOverview :outgoing="true" />
    <!-- Tabellen-Komponente -->
    <RechnungenInvoiceListTabs
      :model-value="activeTabFilter" :search="search" :outgoing="true"
      :filter-count="appliedFilters.length" :charts-disabled="isLoading || !invoices.length"
      @update:model-value="handleTabFilter" @update:search="handleSearch"
      @filter="showFilterModal = true" @charts="showCharts = true" />
    <RechnungenRechnungsausgangTabelle
      :data="invoices"
      :is-loading="isLoading"
      :error="error"
      :external-filters="appliedFilters"
      @row-click="handleRowClick"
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
    <RechnungenInvoiceStatusLegend direction="outgoing" />
    <RechnungenRechnungsausgangFilterBar v-model:show-filter="showFilterModal" @apply-filters="handleFilterApply" @reset-filters="handleFilterReset" />
    <RechnungenInvoiceChartsDialog v-if="showCharts" :invoices="invoices" :outgoing="true" @close="showCharts = false" />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from "vue";
import { useRouter } from "vue-router";
import { useInvoiceService, type Invoice } from "~/services/invoiceService";
import { createApiFilterParams } from '~/components/rechnungen/utilsRechnungseingang';
import { RechnungsFilterTab } from '~/components/rechnungen/typesRechnungseingang';

const router = useRouter();
const invoices = ref<Invoice[]>([]);
const access = useAccess();
const isLoading = ref(false);
const error = ref<string | null>(null);
const currentPage = ref(1);
const totalPages = ref(1);
const activeTabFilter = ref(RechnungsFilterTab.OFFEN);
const invoiceService = useInvoiceService();
const search = ref('');
const appliedFilters = ref<{ id: string; value: unknown }[]>([]);
const showFilterModal = ref(false);
const showCharts = ref(false);
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;

// Notification state
const notification = ref({
  show: false,
  message: "",
  type: "info" as "success" | "error" | "info",
});

// Event handlers
const handleRowClick = (invoiceId: string) => {
  router.push(`/rechnungen/RechnungsDetails?id=${invoiceId}`);
};

const handleNewInvoice = () => {
  router.push("/rechnungen/neuerechnung");
};

const handlePageChange = (newPage: number) => {
  currentPage.value = newPage;
  loadInvoices();
};
const handleTabFilter = (tab: RechnungsFilterTab) => {
  activeTabFilter.value = tab;
  currentPage.value = 1;
  void loadInvoices();
};
const handleSearch = (value: string) => {
  search.value = value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { currentPage.value = 1; void loadInvoices(); }, 250);
};
const handleFilterApply = (filters: { id: string; value: unknown }[]) => {
  appliedFilters.value = filters; currentPage.value = 1; void loadInvoices();
};
const handleFilterReset = () => { appliedFilters.value = []; currentPage.value = 1; void loadInvoices(); };

const showNotification = (
  message: string,
  type: "success" | "error" | "info" = "info"
) => {
  notification.value = { show: true, message, type };
  setTimeout(() => {
    notification.value.show = false;
  }, 3000);
};

const loadInvoices = async () => {
  const ticket = ++generation;
  isLoading.value = true;
  error.value = null;
  try {
    const params = createApiFilterParams(activeTabFilter.value, appliedFilters.value, currentPage.value, 100);
    const response = await invoiceService.getInvoices(
      currentPage.value, // page
      100, // page_size
      params.status,
      params.is_archived,
      params.min_amount,
      params.max_amount,
      params.budget_id,
      search.value.trim() || params.search,
      true, // is_outgoing - filter for outgoing invoices only
      params.org_unit_id,
      params.from_date,
      params.to_date,
      activeTabFilter.value
    );
    if (ticket !== generation) return;
    invoices.value = response.items;
    totalPages.value = response.pages;
  } catch (err) {
    if (ticket !== generation) return;
    error.value = (err as Error)?.message || "Fehler beim Laden der Rechnungen";
    showNotification(error.value, "error");
  } finally {
    if (ticket === generation) isLoading.value = false;
  }
};

onMounted(() => {
  loadInvoices();
});
onBeforeUnmount(() => { clearTimeout(searchTimer); generation++; });
</script>

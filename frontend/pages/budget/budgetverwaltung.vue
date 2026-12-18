<template>
  <div class="workspace-page">
    <!-- Berechtigungsprüfung -->
    <div v-if="!hasAccess && !checkingAccess" class="bg-red-50 border border-red-200 rounded-lg p-6 mt-8">
      <div class="flex items-center">
        <svg xmlns="http://www.w3.org/2000/svg" class="h-6 w-6 text-red-600 mr-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
        <div>
          <h3 class="text-lg font-medium text-red-800">Zugriff verweigert</h3>
          <p class="mt-1 text-sm text-red-700">
            Nur der Administrator, Kassierer (Treasurer) oder das Sekretariat (Secretary) haben Zugriff auf die Budgetverwaltung.
            Bitte wenden Sie sich an Ihren Administrator, wenn Sie Zugriff benötigen.
          </p>
        </div>
      </div>
    </div>

    <!-- Loading während Berechtigungsprüfung -->
    <div v-else-if="checkingAccess" class="flex justify-center py-10">
      <div class="w-8 h-8 border-4 border-hellgrau border-t-drk_rot rounded-full animate-spin" />
    </div>

    <!-- Normale Budgetverwaltung (nur wenn Zugriff erlaubt) -->
    <template v-else>
      <!-- Read-Only Info für Secretary -->
      <div v-if="isReadOnly" class="bg-blue-50 border border-blue-200 rounded-lg p-4 mb-4">
        <div class="flex items-center">
          <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-blue-600 mr-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <p class="text-sm text-blue-800">
            Sie haben nur Lesezugriff auf die Budgetverwaltung. Änderungen sind nicht möglich.
          </p>
        </div>
      </div>

      <WorkspaceTopicTabs v-if="sectionTopic" :topic="sectionTopic" class="budget-tabs" />
      <header class="budget-header">
        <div class="title-row">
          <h1 class="page-title">{{ editingPlan ? 'Budgetplanung' : 'Budgetverwaltung' }}</h1>
          <BudgetYearPicker :model-value="year" :years="years" :disabled="saving" @update:model-value="changeYear" />
          <span v-if="past" class="subtle">Schreibgeschützt</span>
        </div>
        <div v-if="!editingPlan" class="flex flex-wrap gap-2">
          <button class="secondary-button" :disabled="isReadOnly" @click="openCopyModal"><AppIcon name="swap" /> Budgets übertragen</button>
          <button class="secondary-button" :disabled="isReadOnly" @click="editingPlan = true"><AppIcon name="grid" /> Sammelbearbeitung</button>
          <button class="primary-button" :disabled="isReadOnly || past" @click="openCreateModal"><AppIcon name="plus" /> Budget anlegen</button>
        </div>
        <button v-else class="secondary-button" :disabled="saving" @click="closePlan"><AppIcon name="arrow" class="rotate-180" /> Budgetverwaltung</button>
      </header>
      <BudgetBatchEditor v-if="editingPlan" :key="year" :year="year" @busy="saving = $event" />
      <p v-else class="mb-4 subtle">Gesamtbudget {{ gesamtBudgetFormatted }}</p>
      <BudgetTable
        v-if="!editingPlan" :key="year"
        v-model="selectedBudgets"
        :budgets="budgets"
        :loading="isLoading"
        :error="error"
        :read-only="isReadOnly || past"
        @edit="editBudget"
        @reload="fetchBudgets"
        @archive="archiveBudgets"
      />

      <!-- Modals nur für nicht-read-only -->
      <template v-if="!isReadOnly">
        <BudgetModal
          v-if="showModal"
          :budget="currentBudget"
          :edit-mode="editMode"
          :current-year="currentYear"
          :donation-budget="donationBudget"
          :busy="isLoading"
          :save-error="saveError"
          @plan="closeModal(); editingPlan = true"
          @save="saveBudget"
          @cancel="closeModal"
        />

        <BudgetCopyModal
          v-if="showCopyModal"
          :existing-budgets="budgets" :years="years" :current-year="currentYear" :selected-year="year"
          @submit="copyBudgets"
          @cancel="closeCopyModal"
        />

        <BudgetCopyResultModal
          v-if="showCopyResultModal"
          :result="copyResult"
          @close="closeCopyResultModal"
        />
      </template>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue';
import { useAuth } from '~/composables/useAuth';
import BudgetBatchEditor from '~/components/budget/BudgetBatchEditor.vue';
import BudgetTable from '~/components/budget/BudgetTable.vue';
import BudgetModal from '~/components/budget/BudgetModal.vue';
import BudgetCopyModal from '~/components/budget/BudgetCopyModal.vue';
import BudgetCopyResultModal from '~/components/budget/BudgetCopyResultModal.vue';
import { 
  createEmptyFinancialReportBudget, 
  transformFinancialReportBudgetFromBackend, 
  transformFinancialReportBudgetToBackend,
} from '~/components/budget/types';
import { formatDate, parseCurrency } from '~/components/budget/utils';
import { useBudgetService } from '~/services/budgetService';

const { sectionTopic } = useNavigation();

// Auth
const { getUserRoles } = useAuth();
const { can } = useAccess();
const hasAccess = ref(false);
const checkingAccess = ref(true);
const isReadOnly = ref(false);
const userRoles = ref([]);

// Services
const budgetService = useBudgetService();
const api = useApi();
const currentYear = ref(new Date().getFullYear());
const year = ref(currentYear.value);
const years = ref([year.value]);
const past = computed(() => year.value < currentYear.value);
const editingPlan = ref(false);
const saving = ref(false);

// State
const budgets = ref([]);
const donationBudget = computed(() => budgets.value.find(b => b.is_donation_default));
const saveError = ref('');
const selectedBudgets = ref([]);
const currentBudget = ref({});
const isLoading = ref(false);
const showModal = ref(false);
const editMode = ref(false);
const error = ref(null);

// Copy Feature State
const showCopyModal = ref(false);
const showCopyResultModal = ref(false);
const copyResult = ref({});

/**
 * Berechnet das Gesamtbudget aller aktiven Budgetposten
 * Summiert die Tilgungsbeträge für Eingangsrechnungen
 */
const gesamtBudget = computed(() => {
  return budgets.value
    .filter(b => !b.archived)
    .reduce((sum, budget) => {
      const amount = parseCurrency(budget.tilgungsbetrag || '0');
      return sum + amount;
    }, 0);
});

/**
 * Formatiert das Gesamtbudget als Währung im deutschen Format
 */
const gesamtBudgetFormatted = computed(() => {
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  }).format(gesamtBudget.value);
});

/**
 * Lädt Budgetdaten vom Backend
 */
let loadId = 0;
const fetchBudgets = async () => {
  const request = ++loadId;
  isLoading.value = true;
  error.value = null;
  try {
    const items = [];
    let page = 1;
    while (true) {
      const response = await budgetService.getBudgets(page, 100, undefined, undefined, undefined, undefined, year.value);
      if (request !== loadId) return;
      items.push(...response.items);
      if (page++ >= response.pages) break;
    }
    budgets.value = items.map(transformFinancialReportBudgetFromBackend);
  } catch {
    if (request === loadId) error.value = 'Die Budgets konnten nicht geladen werden. Bitte versuchen Sie es später erneut.';
  } finally {
    if (request === loadId) isLoading.value = false;
  }
};

function changeYear(selected = year.value) {
  year.value = selected;
  selectedBudgets.value = [];
  budgets.value = [];
  if (!editingPlan.value) fetchBudgets();
}

function closePlan() {
  editingPlan.value = false;
  changeYear();
}

/**
 * Öffnet das Modal zum Erstellen eines neuen Budgets
 */
const openCreateModal = () => {
  if (isReadOnly.value) return;
  if (past.value) return;
  saveError.value = '';
  currentBudget.value = createEmptyFinancialReportBudget(String(year.value));
  currentBudget.value.datum = formatDate(new Date());
  editMode.value = false;
  showModal.value = true;
};

/**
 * Öffnet das Modal zum Bearbeiten eines Budgets
 */
const editBudget = (budget) => {
  if (isReadOnly.value) return;
  if (past.value) return;
  saveError.value = '';
  if (budget.plan_status === 'carried') {
    editingPlan.value = true;
    return;
  }
  currentBudget.value = { ...budget };
  editMode.value = true;
  showModal.value = true;
};

/**
 * Schließt das Modal
 */
const closeModal = () => {
  showModal.value = false;
};

/**
 * Speichert ein neues oder aktualisiert ein bestehendes Budget
 */
const saveBudget = async (budgetData) => {
  if (isReadOnly.value || isLoading.value) return;
  isLoading.value = true;
  saveError.value = '';
  try {
    const provisional = budgetData.plan_status === 'provisional';
    const settingChanged = !!budgetData.is_donation_default !== !!currentBudget.value.is_donation_default;
    let backendData = provisional ? {} : transformFinancialReportBudgetToBackend(budgetData);
    if (settingChanged) {
      if (editMode.value && !provisional) {
        const previous = transformFinancialReportBudgetToBackend(currentBudget.value);
        if (Object.entries(backendData).every(([key, value]) => (value ?? '') === (previous[key] ?? ''))) backendData = {};
      }
      backendData.is_donation_default = budgetData.is_donation_default;
      backendData.expected_donation_budget_id = donationBudget.value?.id ?? null;
    }
    
    if (editMode.value) {
      await budgetService.updateBudget(budgetData.id, backendData);
    } else {
      await budgetService.createBudget(backendData);
      year.value = Number(budgetData.geschaeftsjahr);
    }
    
    await fetchBudgets();
    showModal.value = false;
  } catch (err) {
    saveError.value = err.message || 'Das Budget konnte nicht gespeichert werden.';
    if (err.statusCode === 409) await fetchBudgets();
  } finally {
    isLoading.value = false;
  }
};

/**
 * Archiviert die ausgewählten Budgets
 */
const archiveBudgets = async (budgetsToArchive) => {
  if (isReadOnly.value) return;
  isLoading.value = true;
  
  try {
    if (budgetsToArchive.some(b => b.is_donation_default)) {
      error.value = 'Bitte zuerst das Standardbudget für Spenden ändern oder die Zuordnung entfernen.';
      return;
    }
    // Nutze den korrekten archiveBudget Endpoint für jedes Budget
    for (const budget of budgetsToArchive) {
      await budgetService.archiveBudget(budget.id);
    }
    
    await fetchBudgets();
    selectedBudgets.value = [];
  } catch (err) {
    error.value = err.message || 'Die Budgets konnten nicht archiviert werden.';
  } finally {
    isLoading.value = false;
  }
};

/**
 * Öffnet das Modal zum Kopieren von Budgets
 */
const openCopyModal = () => {
  if (isReadOnly.value) return;
  showCopyModal.value = true;
};

/**
 * Schließt das Copy Modal
 */
const closeCopyModal = () => {
  showCopyModal.value = false;
};

/**
 * Schließt das Copy Result Modal
 */
const closeCopyResultModal = () => {
  showCopyResultModal.value = false;
  copyResult.value = {};
};

/**
 * Kopiert Budgets von einem Jahr ins andere
 */
const copyBudgets = async (copyData) => {
  if (isReadOnly.value) return;
  try {
    const result = await budgetService.copyBudgetsToNewYear(copyData);
    copyResult.value = result;
    year.value = Number(copyData.target_year);
    if (!years.value.includes(year.value)) years.value.push(year.value);
    selectedBudgets.value = [];
    
    showCopyModal.value = false;
    showCopyResultModal.value = true;
    
    await fetchBudgets();
  } catch (err) {
    copyResult.value = {
      source_year: copyData.source_year,
      target_year: copyData.target_year,
      budgets_found: 0,
      budgets_copied: 0,
      budgets_skipped: 0,
      copied_budgets: [],
      errors: [err.message || 'Ein unerwarteter Fehler ist aufgetreten.']
    };
    
    showCopyModal.value = false;
    showCopyResultModal.value = true;
  }
};

/**
 * Prüft ob der User Zugriff hat und welche Rolle
 */
const checkAccess = async () => {
  checkingAccess.value = true;
  try {
    // Prüfe ob User eine der erlaubten Rollen hat (Admin, Treasurer, Secretary)
    hasAccess.value = can('budget.manage');
    
    if (hasAccess.value) {
      // Hole die Rollen des Users
      userRoles.value = await getUserRoles();
      
      // Secretary hat nur Read-Only Zugriff, Admin und Treasurer haben vollen Zugriff
      isReadOnly.value = !can('budget.manage');
      
      try {
        const options = await api.get('/api/v1/budget-plans/years');
        currentYear.value = year.value = options.current_year;
        years.value = options.years;
      } catch {
        years.value = [-2, -1, 0, 1, 2, 3].map(offset => year.value + offset);
      }
      await fetchBudgets();
    }
  } catch {
    hasAccess.value = false;
  } finally {
    checkingAccess.value = false;
  }
};

// Lifecycle Hooks
onMounted(() => {
  checkAccess();
});
</script>

<style scoped>
.budget-tabs{margin-top:0}
.budget-header,.title-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.budget-header{justify-content:space-between;margin-bottom:16px}
.workspace-page:has(.budget-planning){padding:20px clamp(12px,2vw,32px)}
</style>
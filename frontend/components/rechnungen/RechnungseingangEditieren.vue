<template>
    <div class="workspace-page">
      <WorkspacePageHeader>
      <p class="page-eyebrow">Eingangsrechnungen</p>
        <h1 class="page-title">
          Eingangsrechnung bearbeiten
        </h1>
      <template #actions><div class="flex flex-wrap gap-3">
          <button
            class="px-4 py-2 border border-mittelgrau rounded hover:bg-hellgrau transition-colors text-dunkelgrau"
            :disabled="isSubmitting"
            @click="handleCancel"
          >
            Abbrechen
          </button>
          <button
            class="px-4 py-2 bg-drk_rot text-white rounded hover:bg-dunkelrot transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            :disabled="isSubmitting || !isValid"
            @click="handleSubmit"
          >
            {{ isSubmitting ? "Speichern..." : "Speichern" }}
          </button>
        </div></template>
    </WorkspacePageHeader>

      <p v-if="capturePolicy" class="notice">Pflichtangaben nach signierter Prozessversion {{ capturePolicy.version_number }}: {{ captureFieldLabels }}.</p>
      <div v-if="Object.keys(captureErrors).length" class="error-box" role="alert"><strong>Bitte folgende Angaben korrigieren:</strong><ul><li v-for="(message, field) in captureErrors" :key="field">{{ message }}</li></ul></div>
      <!-- Notification -->
      <div
        v-if="notification.show"
        class="fixed top-4 right-4 py-2 px-4 rounded-md shadow-lg z-50 transition-opacity duration-300"
        :class="{
          'bg-green-600 text-white': notification.type === 'success',
          'bg-red-600 text-white': notification.type === 'error',
          'bg-blue-600 text-white': notification.type === 'info'
        }"
      >
        {{ notification.message }}
      </div>
  
      <div class="bg-white rounded shadow-md w-full">
        <!-- Loading State -->
        <div v-if="isLoading" class="flex justify-center py-10">
          <div class="w-8 h-8 border-4 border-hellgrau border-t-drk_rot rounded-full animate-spin" />
        </div>
  
        <!-- Form -->
        <form v-else class="p-5 space-y-6" @submit.prevent="handleSubmit">
          <!-- E-Rechnung Info Banner wenn Daten extrahiert wurden -->
          <div
v-if="invoiceData.extraction_source && invoiceData.extraction_source !== 'manual'"
               class="bg-green-50 border border-green-200 rounded-lg p-4">
            <div class="flex items-start">
              <svg class="h-5 w-5 text-green-400 mr-2 flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                <path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd" />
              </svg>
              <div class="flex-1">
                <p class="text-sm font-medium text-green-900">E-Rechnung erfolgreich ausgelesen</p>
                <p class="text-sm text-green-700 mt-1">
                  Die folgenden Daten wurden automatisch aus der {{ invoiceData.extraction_source }} extrahiert:
                </p>
                <ul class="mt-2 text-sm text-green-700 list-disc list-inside">
                  <li v-if="invoiceData.supplier_name"><strong>Rechnungssteller:</strong> {{ invoiceData.supplier_name }}</li>
                  <li v-if="invoiceData.invoice_number"><strong>Rechnungsnummer:</strong> {{ invoiceData.invoice_number }}</li>
                  <li v-if="invoiceData.amount > 0"><strong>Bruttobetrag:</strong> {{ formatCurrency(invoiceData.amount) }}</li>
                  <li v-if="invoiceData.total_net_amount > 0"><strong>Nettobetrag:</strong> {{ formatCurrency(invoiceData.total_net_amount) }}</li>
                  <li v-if="invoiceData.iban"><strong>IBAN:</strong> {{ invoiceData.iban }}</li>
                  <li v-if="invoiceData.invoice_date"><strong>Rechnungsdatum:</strong> {{ formatDate(invoiceData.invoice_date) }}</li>
                  <li v-if="invoiceData.due_date"><strong>Fälligkeit:</strong> {{ formatDate(invoiceData.due_date) }}</li>
                </ul>
                <p class="text-sm text-green-700 mt-2">
                  <strong>Wichtig:</strong> Bitte überprüfen Sie alle Daten und wählen Sie das passende Budget aus, bevor Sie speichern.
                </p>
              </div>
            </div>
          </div>
  
          <!-- Wichtiger Hinweis für Budgetzuweisung -->
          <div v-if="!invoiceData.budget_id" class="bg-yellow-50 border border-yellow-200 rounded-lg p-4">
            <div class="flex items-start">
              <svg class="h-5 w-5 text-yellow-400 mr-2 flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                <path fill-rule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clip-rule="evenodd" />
              </svg>
              <div class="flex-1">
                <p class="text-sm font-medium text-yellow-900">Budgetzuweisung erforderlich</p>
                <p class="text-sm text-yellow-700 mt-1">
                  Ohne Budgetzuweisung erscheint die Rechnung nicht in der Übersichtsliste.
                </p>
              </div>
            </div>
          </div>
  
          <!-- Rechnungsgrundlagen -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">Rechnungsgrundlagen</h2>
            <div class="grid grid-cols-2 gap-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Rechnungsnummer <span class="text-red-500">*</span>
                </label>
                <input
                  v-model="invoiceData.invoice_number"
                  type="text"
                  class="w-full p-2 border rounded"
                  :class="{'border-red-500': errors.invoice_number, 'border-mittelgrau': !errors.invoice_number}"
                  required
                >
                <p v-if="errors.invoice_number" class="text-red-500 text-sm mt-1">{{ errors.invoice_number }}</p>
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Budget <span class="text-red-500">*</span>
                </label>
                <select
                  v-model="invoiceData.budget_id"
                  class="w-full p-2 border rounded"
                  :class="{'border-red-500': errors.budget_id, 'border-mittelgrau': !errors.budget_id}"
                  required
                >
                  <option :value="null">Bitte Budget auswählen...</option>
                  <option v-for="budget in availableBudgets" :key="budget.id" :value="budget.id">
                    {{ budget.name }} (Verfügbar: {{ formatCurrency(budget.remaining_amount) }})
                  </option>
                </select>
                <p v-if="errors.budget_id" class="text-red-500 text-sm mt-1">{{ errors.budget_id }}</p>
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Rechnungsdatum</label>
                <input
                  v-model="invoiceData.invoice_date"
                  type="date"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Fälligkeitsdatum</label>
                <input
                  v-model="invoiceData.due_date"
                  type="date"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
  
              <div class="col-span-2">
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Beschreibung <span class="text-red-500">*</span>
                </label>
                <input
                  v-model="invoiceData.description"
                  type="text"
                  class="w-full p-2 border rounded"
                  :class="{'border-red-500': errors.description, 'border-mittelgrau': !errors.description}"
                  placeholder="z.B. Büromaterial, IT-Dienstleistungen, etc."
                  required
                >
                <p v-if="errors.description" class="text-red-500 text-sm mt-1">{{ errors.description }}</p>
              </div>
            </div>
          </section>
  
          <!-- Lieferant -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">
              Lieferant
              <span
v-if="invoiceData.extraction_source && invoiceData.supplier_name"
                    class="ml-2 text-sm font-normal text-green-600">
                (aus E-Rechnung extrahiert)
              </span>
            </h2>
            <div class="grid grid-cols-2 gap-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Name
                  <span
v-if="invoiceData.extraction_source && invoiceData.supplier_name"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.supplier_name"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_name}"
                >
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  E-Mail
                  <span
v-if="invoiceData.extraction_source && invoiceData.supplier_email"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.supplier_email"
                  type="email"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_email}"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Straße
                  <span
v-if="invoiceData.extraction_source && invoiceData.supplier_address"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.supplier_address"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_address}"
                >
              </div>
  
              <div class="grid grid-cols-3 gap-2">
                <div>
                  <label class="block text-sm font-medium text-dunkelgrau mb-1">PLZ</label>
                  <input
                    v-model="invoiceData.supplier_zip_code"
                    type="text"
                    class="w-full p-2 border border-mittelgrau rounded"
                    :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_zip_code}"
                  >
                </div>
                <div>
                  <label class="block text-sm font-medium text-dunkelgrau mb-1">Ort</label>
                  <input
                    v-model="invoiceData.supplier_city"
                    type="text"
                    class="w-full p-2 border border-mittelgrau rounded"
                    :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_city}"
                  >
                </div>
                <div>
                  <label class="block text-sm font-medium text-dunkelgrau mb-1">Land</label>
                  <input
                    v-model="invoiceData.supplier_country"
                    type="text"
                    class="w-full p-2 border border-mittelgrau rounded"
                    :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.supplier_country}"
                  >
                </div>
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  USt-IdNr.
                  <span
v-if="invoiceData.extraction_source && invoiceData.vat_id"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.vat_id"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.vat_id}"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Steuernummer
                  <span
v-if="invoiceData.extraction_source && invoiceData.tax_number"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.tax_number"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.tax_number}"
                >
              </div>
            </div>
          </section>
  
          <!-- Beträge -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">
              Beträge
              <span
v-if="invoiceData.extraction_source && (invoiceData.total_net_amount > 0 || invoiceData.amount > 0)"
                    class="ml-2 text-sm font-normal text-green-600">
                (aus E-Rechnung extrahiert)
              </span>
            </h2>
            <div class="grid grid-cols-3 gap-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Nettobetrag
                  <span
v-if="invoiceData.extraction_source && invoiceData.total_net_amount > 0"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model.number="invoiceData.total_net_amount"
                  type="number"
                  step="0.01"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.total_net_amount > 0}"
                  @input="calculateGrossAmount"
                >
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Steuerbetrag
                  <span
v-if="invoiceData.extraction_source && invoiceData.total_tax_amount > 0"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model.number="invoiceData.total_tax_amount"
                  type="number"
                  step="0.01"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.total_tax_amount > 0}"
                  @input="calculateGrossAmount"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Bruttobetrag <span class="text-red-500">*</span>
                  <span
v-if="invoiceData.extraction_source && invoiceData.amount > 0"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model.number="invoiceData.amount"
                  type="number"
                  step="0.01"
                  min="0"
                  class="w-full p-2 border rounded font-medium"
                  :class="{
                    'border-red-500': errors.amount, 
                    'border-mittelgrau': !errors.amount && (!invoiceData.extraction_source || invoiceData.amount === 0),
                    'bg-green-50': invoiceData.extraction_source && invoiceData.amount > 0
                  }"
                  required
                >
                <p v-if="errors.amount" class="text-red-500 text-sm mt-1">{{ errors.amount }}</p>
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Währung</label>
                <select
                  v-model="invoiceData.currency"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
                  <option value="EUR">EUR</option>
                </select>
              </div>
            </div>
          </section>
  
          <!-- Zahlungsinformationen -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">
              Zahlungsinformationen
              <span
v-if="invoiceData.extraction_source && invoiceData.iban"
                    class="ml-2 text-sm font-normal text-green-600">
                (IBAN aus E-Rechnung extrahiert)
              </span>
            </h2>
            <div class="grid grid-cols-2 gap-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  IBAN
                  <span
v-if="invoiceData.extraction_source && invoiceData.iban"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.iban"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.iban}"
                  placeholder="DE89 3704 0044 0532 0130 00"
                >
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  BIC
                  <span
v-if="invoiceData.extraction_source && invoiceData.bic"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.bic"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.bic}"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Bank
                  <span
v-if="invoiceData.extraction_source && invoiceData.bank_name"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.bank_name"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.bank_name}"
                >
              </div>
  
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">
                  Kontoinhaber
                  <span
v-if="invoiceData.extraction_source && invoiceData.account_name"
                        class="ml-1 text-green-600" title="Automatisch aus E-Rechnung extrahiert">
                    ✓
                  </span>
                </label>
                <input
                  v-model="invoiceData.account_name"
                  type="text"
                  class="w-full p-2 border border-mittelgrau rounded"
                  :class="{'bg-green-50': invoiceData.extraction_source && invoiceData.account_name}"
                >
              </div>
            </div>
  
            <div class="mt-4">
              <label class="block text-sm font-medium text-dunkelgrau mb-1">Zahlungsbedingungen</label>
              <textarea
                v-model="invoiceData.payment_terms"
                rows="2"
                class="w-full p-2 border border-mittelgrau rounded"
                placeholder="z.B. Zahlbar innerhalb von 14 Tagen"
              />
            </div>
  
            <div class="grid grid-cols-2 gap-4 mt-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Skonto %</label>
                <input
                  v-model.number="invoiceData.discount_percentage"
                  type="number"
                  step="0.1"
                  min="0"
                  max="100"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Skontofrist (Tage)</label>
                <input
                  v-model.number="invoiceData.discount_days"
                  type="number"
                  min="0"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
            </div>
          </section>
  
          <!-- Leistungszeitraum -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">Leistungszeitraum</h2>
            <div class="grid grid-cols-2 gap-4">
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Von</label>
                <input
                  v-model="invoiceData.service_period_start"
                  type="date"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
              
              <div>
                <label class="block text-sm font-medium text-dunkelgrau mb-1">Bis</label>
                <input
                  v-model="invoiceData.service_period_end"
                  type="date"
                  class="w-full p-2 border border-mittelgrau rounded"
                >
              </div>
            </div>
          </section>
  
          <!-- Notizen -->
          <section>
            <h2 class="text-lg font-medium mb-4 text-dunkelgrau">Interne Notizen</h2>
            <textarea
              v-model="invoiceData.notes"
              rows="3"
              class="w-full p-2 border border-mittelgrau rounded"
              placeholder="Interne Notizen"
            />
          </section>
  
          <!-- Buttons (mobile) -->
          <div class="flex justify-end space-x-3 mt-6 lg:hidden">
            <button
              type="button"
              class="px-4 py-2 border border-mittelgrau rounded hover:bg-hellgrau transition-colors text-dunkelgrau"
              :disabled="isSubmitting"
              @click="handleCancel"
            >
              Abbrechen
            </button>
            <button
              type="submit"
              class="px-4 py-2 bg-drk_rot text-white rounded hover:bg-dunkelrot transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              :disabled="isSubmitting || !isValid"
            >
              {{ isSubmitting ? "Speichern..." : "Speichern" }}
            </button>
          </div>
        </form>
      </div>
    </div>
  </template>

<script setup lang="ts">
import { intakeLabels, validateIncoming } from '~/utils/incomingValidation';
import { ref, computed, onMounted, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useInvoiceService } from '~/services/invoiceService';
import { useBudgetService } from '~/services/budgetService';
import type { Budget } from '~/services/budgetService';
import type { InvoiceUpdate } from '~/services/invoiceService';

const { requirements: capturePolicy, fieldErrors: captureErrors, loadRequirements, apiError: captureApiError } = useIncomingRequirements();
const captureFieldLabels = computed(() => capturePolicy.value?.required_fields.map(f => intakeLabels[f] || f).join(', ') || '');
const props = defineProps<{ invoiceId: string }>();
const router = useRouter();
const invoiceService = useInvoiceService();
const budgetService = useBudgetService();

// State
const isLoading = ref(false);
const isSubmitting = ref(false);
const availableBudgets = ref<Budget[]>([]);
const errors = ref({
  invoice_number: '',
  budget_id: '',
  description: '',
  amount: ''
});
const notification = ref({
  show: false,
  message: '',
  type: 'info' as 'info' | 'success' | 'error'
});

// Invoice data - all fields from schema
const invoiceData = ref({
  // Required fields
  invoice_number: '',
  description: '',
  amount: 0,
  budget_id: null as number | null,
  
  // Optional fields from the backend schema
  invoice_date: '',
  due_date: '',
  supplier_name: '',
  customer_name: '',
  currency: 'EUR',
  total_net_amount: 0,
  total_tax_amount: 0,
  iban: '',
  bic: '',
  bank_name: '',
  account_name: '',
  extraction_source: '',
  supplier_address: '',
  supplier_zip_code: '',
  supplier_city: '',
  supplier_country: '',
  supplier_email: '',
  customer_address: '',
  customer_zip_code: '',
  customer_city: '',
  customer_country: '',
  customer_email: '',
  vat_id: '',
  tax_number: '',
  service_period_start: '',
  service_period_end: '',
  discount_percentage: 0,
  discount_days: 0,
  payment_terms: '',
  payment_amount: 0,
  notes: ''
});

const isValid = computed(() => {
  return !!(
    invoiceData.value.invoice_number &&
    invoiceData.value.description &&
    invoiceData.value.amount > 0 &&
    invoiceData.value.budget_id
  );
});

// Methods
function showNotification(message: string, type: 'info' | 'success' | 'error' = 'info') {
  notification.value = { show: true, message, type };
  setTimeout(() => {
    notification.value.show = false;
  }, 3000);
}

function formatCurrency(amount: number): string {
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR'
  }).format(amount);
}

function formatDate(dateString: string): string {
  if (!dateString) return '';
  try {
    const date = new Date(dateString);
    return date.toLocaleDateString('de-DE', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric'
    });
  } catch {
    return dateString;
  }
}

function calculateGrossAmount() {
  const net = invoiceData.value.total_net_amount || 0;
  const tax = invoiceData.value.total_tax_amount || 0;
  invoiceData.value.amount = Math.round((net + tax) * 100) / 100;
}

function validateForm(): boolean {
  let isValid = true;
  errors.value = {
    invoice_number: '',
    budget_id: '',
    description: '',
    amount: ''
  };

  if (!invoiceData.value.invoice_number) {
    errors.value.invoice_number = 'Rechnungsnummer ist erforderlich';
    isValid = false;
  }

  if (!invoiceData.value.budget_id) {
    errors.value.budget_id = 'Budget ist erforderlich';
    isValid = false;
  }

  if (!invoiceData.value.description) {
    errors.value.description = 'Beschreibung ist erforderlich';
    isValid = false;
  }

  if (!invoiceData.value.amount || invoiceData.value.amount <= 0) {
    errors.value.amount = 'Betrag muss größer als 0 sein';
    isValid = false;
  }

  return isValid;
}

async function loadBudgets() {
  try {
    const response = await budgetService.getBudgets(1, 100, undefined, undefined, true);
    availableBudgets.value = response.items;
  } catch {
    showNotification('Fehler beim Laden der Budgets', 'error');
  }
}

async function loadInvoice() {
  
  isLoading.value = true;
  try {
    const invoice = await invoiceService.getInvoice(props.invoiceId);
    
    // Map all fields from the invoice
    invoiceData.value = {
      invoice_number: invoice.invoice_number || '',
      description: invoice.description || '',
      amount: invoice.amount || 0,
      budget_id: invoice.budget_id || null,
      invoice_date: invoice.invoice_date ? new Date(invoice.invoice_date).toISOString().slice(0, 10) : '',
      due_date: invoice.due_date ? new Date(invoice.due_date).toISOString().slice(0, 10) : '',
      supplier_name: invoice.supplier_name || '',
      customer_name: invoice.customer_name || '',
      currency: invoice.currency || 'EUR',
      total_net_amount: invoice.total_net_amount || 0,
      total_tax_amount: invoice.total_tax_amount || 0,
      iban: invoice.iban || '',
      bic: invoice.bic || '',
      bank_name: invoice.bank_name || '',
      account_name: invoice.account_name || '',
      extraction_source: invoice.extraction_source || '',
      supplier_address: invoice.supplier_address || '',
      supplier_zip_code: invoice.supplier_zip_code || '',
      supplier_city: invoice.supplier_city || '',
      supplier_country: invoice.supplier_country || '',
      supplier_email: invoice.supplier_email || '',
      customer_address: invoice.customer_address || '',
      customer_zip_code: invoice.customer_zip_code || '',
      customer_city: invoice.customer_city || '',
      customer_country: invoice.customer_country || '',
      customer_email: invoice.customer_email || '',
      vat_id: invoice.vat_id || '',
      tax_number: invoice.tax_number || '',
      service_period_start: invoice.service_period_start ? new Date(invoice.service_period_start).toISOString().slice(0, 10) : '',
      service_period_end: invoice.service_period_end ? new Date(invoice.service_period_end).toISOString().slice(0, 10) : '',
      discount_percentage: invoice.discount_percentage || 0,
      discount_days: invoice.discount_days || 0,
      payment_terms: invoice.payment_terms || '',
      payment_amount: invoice.payment_amount || 0,
      notes: invoice.notes || ''
    };
  } catch {
    showNotification('Fehler beim Laden der Rechnung', 'error');
    router.push('/rechnungen/rechnungseingang');
  } finally {
    isLoading.value = false;
  }
}

async function handleSubmit() {
  captureErrors.value = validateIncoming(invoiceData.value as unknown as Record<string, unknown>, capturePolicy.value?.required_fields || []);
  if (!capturePolicy.value || Object.keys(captureErrors.value).length) { showNotification('Bitte die angegebenen Pflichtfelder und die IBAN prüfen.', 'error'); return; }

  if (!validateForm()) {
    showNotification('Bitte füllen Sie alle Pflichtfelder aus', 'error');
    return;
  }

  isSubmitting.value = true;
  try {
    const updateData: InvoiceUpdate = {
      invoice_number: invoiceData.value.invoice_number,
      description: invoiceData.value.description,
      amount: invoiceData.value.amount,
      budget_id: invoiceData.value.budget_id!,
      due_date: invoiceData.value.due_date || undefined,
      notes: invoiceData.value.notes || undefined,
      // Add all new optional fields
      invoice_date: invoiceData.value.invoice_date || undefined,
      supplier_name: invoiceData.value.supplier_name || undefined,
      customer_name: invoiceData.value.customer_name || undefined,
      currency: invoiceData.value.currency || undefined,
      total_net_amount: invoiceData.value.total_net_amount || undefined,
      total_tax_amount: invoiceData.value.total_tax_amount || undefined,
      bic: invoiceData.value.bic || undefined,
      bank_name: invoiceData.value.bank_name || undefined,
      account_name: invoiceData.value.account_name || undefined,
      extraction_source: invoiceData.value.extraction_source || undefined,
      supplier_address: invoiceData.value.supplier_address || undefined,
      supplier_zip_code: invoiceData.value.supplier_zip_code || undefined,
      supplier_city: invoiceData.value.supplier_city || undefined,
      supplier_country: invoiceData.value.supplier_country || undefined,
      supplier_email: invoiceData.value.supplier_email || undefined,
      customer_address: invoiceData.value.customer_address || undefined,
      customer_zip_code: invoiceData.value.customer_zip_code || undefined,
      customer_city: invoiceData.value.customer_city || undefined,
      customer_country: invoiceData.value.customer_country || undefined,
      customer_email: invoiceData.value.customer_email || undefined,
      vat_id: invoiceData.value.vat_id || undefined,
      tax_number: invoiceData.value.tax_number || undefined,
      service_period_start: invoiceData.value.service_period_start || undefined,
      service_period_end: invoiceData.value.service_period_end || undefined,
      discount_percentage: invoiceData.value.discount_percentage || undefined,
      discount_days: invoiceData.value.discount_days || undefined,
      payment_terms: invoiceData.value.payment_terms || undefined,
      payment_amount: invoiceData.value.payment_amount || undefined
    };

    await invoiceService.updateInvoice(props.invoiceId, updateData);
    showNotification('Rechnung erfolgreich aktualisiert', 'success');

    // Navigate to detail view after updating with refresh parameter
    setTimeout(() => {
      router.push(`/rechnungen/RechnungseingangEinzelansicht?id=${props.invoiceId}&refresh=true`);
    }, 500);
  } catch (error) {
    showNotification(captureApiError(error), 'error');
  } finally {
    isSubmitting.value = false;
  }
}

function handleCancel() {
  // Immer zur Übersicht navigieren beim Abbrechen
  router.push('/rechnungen/rechnungseingang');
}

onMounted(async () => {
  try { await loadRequirements(props.invoiceId); } catch (e) { showNotification(captureApiError(e), 'error'); }
  await loadBudgets();
  await loadInvoice();
});

// Watch for validation errors
watch(() => invoiceData.value.invoice_number, () => {
  if (errors.value.invoice_number) errors.value.invoice_number = '';
});

watch(() => invoiceData.value.budget_id, () => {
  if (errors.value.budget_id) errors.value.budget_id = '';
});

watch(() => invoiceData.value.description, () => {
  if (errors.value.description) errors.value.description = '';
});

watch(() => invoiceData.value.amount, () => {
  if (errors.value.amount) errors.value.amount = '';
});
</script>

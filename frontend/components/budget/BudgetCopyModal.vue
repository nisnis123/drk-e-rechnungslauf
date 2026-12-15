<template>
    <div
      class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div class="bg-white rounded-lg shadow-xl w-full max-w-md">
        <div
          class="flex justify-between items-center p-4 border-b border-mittelgrau"
        >
          <h2 class="text-lg font-medium text-dunkelgrau">
            Budgets ins nächste Jahr übertragen
          </h2>
          <button
            class="text-mittelgrau hover:text-dunkelrot"
            @click="$emit('cancel')"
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
          <!-- Quelljahr -->
          <div>
            <label
              for="sourceYear"
              class="block text-sm font-medium text-dunkelgrau mb-1"
            >
              Von Geschäftsjahr
            </label>
            <select
              id="sourceYear"
              v-model="form.sourceYear"
              class="w-full p-2 border rounded-md focus:ring-drk_rot focus:border-drk_rot"
            >
              <option value="">Bitte wählen</option>
              <option v-for="year in availableSourceYears" :key="year" :value="year">
                {{ year }}
              </option>
            </select>
            <p v-if="errors.sourceYear" class="mt-1 text-sm text-drk_rot">
              {{ errors.sourceYear }}
            </p>
          </div>
  
          <!-- Zieljahr -->
          <div>
            <label
              for="targetYear"
              class="block text-sm font-medium text-dunkelgrau mb-1"
            >
              Nach Geschäftsjahr
            </label>
            <select
              id="targetYear"
              v-model="form.targetYear"
              class="w-full p-2 border rounded-md focus:ring-drk_rot focus:border-drk_rot"
              :disabled="!form.sourceYear"
            >
              <option value="">Bitte wählen</option>
              <option v-for="year in availableTargetYears" :key="year" :value="year">
                {{ year }}
              </option>
            </select>
            <p class="mt-1 text-xs text-mittelgrau">
              Als Ziel sind das laufende Geschäftsjahr und Folgejahre möglich.
            </p>
            <p v-if="errors.targetYear" class="mt-1 text-sm text-drk_rot">
              {{ errors.targetYear }}
            </p>
          </div>
  
          <!-- Optionen -->
          <div class="space-y-2">
            <label class="flex items-center space-x-2">
              <input
                v-model="form.copyActiveOnly"
                type="checkbox"
                class="w-4 h-4 text-drk_rot bg-white rounded border-mittelgrau focus:ring-drk_rot"
              >
              <span class="text-sm text-dunkelgrau">Nur aktive Budgets kopieren</span>
            </label>
            
            <label class="flex items-center space-x-2">
              <input
                v-model="form.copyArchived"
                type="checkbox"
                class="w-4 h-4 text-drk_rot bg-white rounded border-mittelgrau focus:ring-drk_rot"
              >
              <span class="text-sm text-dunkelgrau">Archivierte Budgets einschließen</span>
            </label>
          </div>
  
          <!-- Info-Box -->
          <div class="bg-hellgrau p-3 rounded-md">
            <p class="text-sm text-dunkelgrau">
              <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4 inline mr-1" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              Budgets werden mit denselben Grundeinstellungen kopiert und in das ausgewählte Geschäftsjahr überführt.
            </p>
          </div>
        </div>
  
        <div class="flex justify-end gap-2 p-4 border-t border-mittelgrau">
          <button
            class="px-4 py-2 bg-hellgrau text-dunkelgrau rounded-md hover:bg-mittelgrau"
            @click="$emit('cancel')"
          >
            Abbrechen
          </button>
          <button
            :disabled="isLoading"
            class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot disabled:opacity-50 disabled:cursor-not-allowed"
            @click="handleSubmit"
          >
            <span v-if="!isLoading">Budgets übertragen</span>
            <span v-else class="flex items-center">
              <svg class="animate-spin -ml-1 mr-2 h-4 w-4 text-white" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"/>
                <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"/>
              </svg>
              Übertrage...
            </span>
          </button>
        </div>
      </div>
    </div>
  </template>
  
  <script setup>
  import { ref, reactive, computed, watch } from "vue";
  
  // Props und Emits
  const props = defineProps({
    years: { type:Array, default:() => [] },
    currentYear: { type:Number, default:() => new Date().getFullYear() },
    selectedYear: { type:Number, default:0 },
    existingBudgets: {
      type: Array,
      default: () => []
    }
  });
  
  const emit = defineEmits(["submit", "cancel"]);
  
  // State
  const isLoading = ref(false);
  
  // Formulardaten
  const form = reactive({
    sourceYear: props.selectedYear && props.selectedYear < props.currentYear + 3 ? props.selectedYear : "",
    targetYear: "",
    copyActiveOnly: true,
    copyArchived: false,
  });
  
  // Validierungsfehler
  const errors = reactive({
    sourceYear: "",
    targetYear: "",
  });
  
  // Berechne verfügbare Quelljahre (Jahre mit existierenden Budgets)
  const availableSourceYears = computed(() => {
    const years = new Set(props.years.filter(y => y < props.currentYear + 3));
    const currentYear = props.currentYear;
    
    // Sammle alle Jahre aus existierenden Budgets
    props.existingBudgets.forEach(budget => {
      if (budget.geschaeftsjahr) {
        const year = parseInt(budget.geschaeftsjahr);
        if (!isNaN(year) && year < currentYear + 3) {
          years.add(year);
        }
      }
    });
    
    // Füge vergangene Jahre hinzu (falls noch keine Budgets existieren)
    for (let year = currentYear - 2; year <= currentYear; year++) {
      years.add(year);
    }
    
    return Array.from(years).sort((a, b) => b - a);
  });
  
  // Berechne verfügbare Zieljahre (nur zukünftige Jahre)
  const availableTargetYears = computed(() => {
    if (!form.sourceYear) return [];
    
    const sourceYear = parseInt(form.sourceYear);
    const currentYear = props.currentYear;
    const years = [];
    
    // Zeige das nächste Jahr nach dem Quelljahr und bis zu 3 Jahre in die Zukunft
    const startYear = Math.max(sourceYear + 1, currentYear);
    for (let year = startYear; year <= currentYear + 3; year++) {
      years.push(year);
    }
    
    return years;
  });
  
  // Reset target year wenn source year sich ändert
  watch(() => form.sourceYear, () => {
    form.targetYear = "";
    errors.targetYear = "";
  });
  
  /**
   * Setzt alle Fehler zurück
   */
  const clearErrors = () => {
    Object.keys(errors).forEach((key) => {
      errors[key] = "";
    });
  };
  
  /**
   * Validiert das Formular vor dem Absenden
   */
  const validateForm = () => {
    clearErrors();
    let isValid = true;
  
    // Quelljahr validieren
    if (!form.sourceYear) {
      errors.sourceYear = "Bitte wählen Sie ein Quelljahr";
      isValid = false;
    }
  
    // Zieljahr validieren
    if (!form.targetYear) {
      errors.targetYear = "Bitte wählen Sie ein Zieljahr";
      isValid = false;
    } else if (parseInt(form.targetYear) <= parseInt(form.sourceYear)) {
      errors.targetYear = "Das Zieljahr muss nach dem Quelljahr liegen";
      isValid = false;
    }
  
    return isValid;
  };
  


  // Verarbeitet das Absenden des Formulars
  const handleSubmit = async () => {
    if (validateForm()) {
      isLoading.value = true;
      
      const copyData = {
        source_year: parseInt(form.sourceYear),
        target_year: parseInt(form.targetYear),
        copy_active_only: form.copyActiveOnly,
        copy_archived: form.copyArchived,
      };
  
      emit("submit", copyData);
    }
  };
  </script>
<template>
    <div
      class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div class="bg-white rounded-lg shadow-xl w-full max-w-md">
        <div
          class="flex justify-between items-center p-4 border-b border-mittelgrau"
        >
          <h2 class="text-lg font-medium text-dunkelgrau">
            Übertragungsergebnis
          </h2>
          <button
            class="text-mittelgrau hover:text-dunkelrot"
            @click="$emit('close')"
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
          <!-- Erfolgs-/Fehleranzeige -->
          <div 
            v-if="result.budgets_copied > 0"
            class="bg-green-50 p-3 rounded-md flex items-start"
          >
            <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-green-600 mr-2 flex-shrink-0 mt-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            <div class="text-sm text-green-800">
              <p class="font-medium">Erfolgreich übertragen!</p>
              <p>{{ result.budgets_copied }} Budget(s) wurden von {{ result.source_year }} nach {{ result.target_year }} kopiert.</p>
            </div>
          </div>
  
          <div 
            v-else
            class="bg-yellow-50 p-3 rounded-md flex items-start"
          >
            <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-yellow-600 mr-2 flex-shrink-0 mt-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
            </svg>
            <div class="text-sm text-yellow-800">
              <p class="font-medium">Keine Budgets übertragen</p>
              <p>Es wurden keine Budgets kopiert. Überprüfen Sie die Fehler unten.</p>
            </div>
          </div>
  
          <!-- Statistiken -->
          <div class="bg-hellgrau p-3 rounded-md space-y-2">
            <h3 class="font-medium text-sm text-dunkelgrau mb-2">Übertragungsdetails</h3>
            <div class="grid grid-cols-2 gap-2 text-sm">
              <div>
                <span class="text-mittelgrau">Gefundene Budgets:</span>
                <span class="ml-2 font-medium text-dunkelgrau">{{ result.budgets_found }}</span>
              </div>
              <div>
                <span class="text-mittelgrau">Kopiert:</span>
                <span class="ml-2 font-medium text-green-600">{{ result.budgets_copied }}</span>
              </div>
              <div>
                <span class="text-mittelgrau">Übersprungen:</span>
                <span class="ml-2 font-medium text-yellow-600">{{ result.budgets_skipped }}</span>
              </div>
            </div>
          </div>
  
          <!-- Kopierte Budgets Liste (wenn vorhanden) -->
          <div v-if="result.copied_budgets && result.copied_budgets.length > 0" class="space-y-2">
            <h3 class="font-medium text-sm text-dunkelgrau">Kopierte Budgets:</h3>
            <div class="max-h-40 overflow-y-auto space-y-1">
              <div 
                v-for="budget in result.copied_budgets" 
                :key="budget.new_id"
                class="text-sm bg-hellgrau p-2 rounded flex justify-between"
              >
                <span class="text-dunkelgrau">{{ budget.name }}</span>
                <span class="text-mittelgrau">{{ formatCurrency(budget.total_amount) }}</span>
              </div>
            </div>
          </div>
  
          <!-- Fehler (wenn vorhanden) -->
          <div v-if="result.errors && result.errors.length > 0" class="space-y-2">
            <h3 class="font-medium text-sm text-dunkelgrau">Fehler:</h3>
            <div class="bg-red-50 p-3 rounded-md">
              <ul class="text-sm text-red-700 space-y-1">
                <li v-for="(error, index) in result.errors" :key="index" class="flex items-start">
                  <span class="text-red-500 mr-2">•</span>
                  <span>{{ error }}</span>
                </li>
              </ul>
            </div>
          </div>
        </div>
  
        <div class="flex justify-end gap-2 p-4 border-t border-mittelgrau">
          <button
            class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot"
            @click="$emit('close')"
          >
            Schließen
          </button>
        </div>
      </div>
    </div>
  </template>
  
  <script setup>

  
  // Emits
  defineEmits(['close']);
  
  /**
   * Formatiert einen Betrag als Währung
   */
  const formatCurrency = (amount) => {
    return new Intl.NumberFormat('de-DE', {
      style: 'currency',
      currency: 'EUR',
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    }).format(amount);
  };
  </script>
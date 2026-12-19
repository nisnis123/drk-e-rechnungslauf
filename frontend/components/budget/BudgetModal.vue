<template>
  <div
    class="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
  >
    <div class="budget-dialog bg-white rounded-lg shadow-xl w-full max-w-md max-h-[90dvh] overflow-y-auto">
      <div
        class="flex justify-between items-center px-4 py-3 border-b border-mittelgrau"
      >
        <h2 class="text-lg font-medium text-dunkelgrau">
          {{ editMode ? "Budget bearbeiten" : "Budget anlegen" }}
        </h2>
        <button
          aria-label="Budgetdialog schließen"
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

      <div v-if="provisional" class="p-4 space-y-2">
        <strong>{{ budget.beschreibung }} · B{{ budget.id }}</strong>
        <p class="subtle text-sm">Vorläufige Haushaltsführung für {{ currentYear }}. Die Beträge und die Freigabe bearbeitest du in der Budgetplanung.</p>
        <button type="button" class="text-button" :disabled="busy" @click="emit('plan')">Zur Sammelbearbeitung</button>
      </div>
      <div v-else class="p-4 space-y-3">
        <div v-if="editMode">
          <label
            for="budgetId"
            class="block text-sm font-medium text-dunkelgrau mb-1"
          >
            Budget ID
          </label>
          <input
            id="budgetId"
            v-model="form.budgetId"
            type="text"
            class="w-full p-2 border rounded-md bg-hellgrau text-dunkelgrau"
            readonly
          >
        </div>

        <div class="form-field budget-choice">
          <label for="geschaeftsjahr">Geschäftsjahr</label>
          <select
            id="geschaeftsjahr"
            v-model="form.geschaeftsjahr"
            :disabled="editMode || busy"
          >
            <option value="">Bitte wählen</option>
            <option v-for="year in availableYears" :key="year" :value="year">
              {{ year }}
            </option>
          </select>
          <p class="subtle">
            Das Budget gilt für das gesamte Geschäftsjahr (01.01. bis 31.12.)
          </p>
          <p v-if="errors.geschaeftsjahr" class="mt-1 text-sm text-drk_rot">
            {{ errors.geschaeftsjahr }}
          </p>
        </div>

        <div class="budget-choice">
          <AutocompleteChoice
            :model-value="selectedUnit?.id ?? null"
            :options="orgUnits"
            :disabled="busy || loadingUnits || !!unitLoadError || !orgUnits.length"
            kind="unit" label="Organisationseinheit" first-on-enter required
            :placeholder="unitPlaceholder"
            @update:model-value="selectUnit"
          />
          <p v-if="unitLoadError" class="field-error" role="alert">
            {{ unitLoadError }}
            <button type="button" class="text-button" @click="loadOrgUnits">Erneut laden</button>
          </p>
          <p v-else-if="!loadingUnits && !orgUnits.length" class="field-error" role="alert">
            Keine aktive Organisationseinheit verfügbar.
          </p>
          <p v-else-if="!loadingUnits && form.organisationseinheitId && !selectedUnit" class="subtle">
            Die bisherige Einheit „{{ budget.organisationseinheit }}“ ist nicht mehr auswählbar.
          </p>
          <p v-if="errors.organisationseinheit" class="field-error" role="alert">{{ errors.organisationseinheit }}</p>
        </div>

        <div>
          <label
            for="beschreibung"
            class="block text-sm font-medium text-dunkelgrau mb-1"
          >
            Beschreibung
          </label>
          <input
            id="beschreibung"
            v-model="form.beschreibung"
            type="text"
            class="w-full p-2 border rounded-md focus:ring-drk_rot focus:border-drk_rot"
            placeholder="Beschreibung eingeben"
          >
          <p v-if="errors.beschreibung" class="mt-1 text-sm text-drk_rot">
            {{ errors.beschreibung }}
          </p>
        </div>

        <!-- GEÄNDERT: Tilgungsbetrag statt Betrag -->
        <div>
          <label
            for="tilgungsbetrag"
            class="block text-sm font-medium text-dunkelgrau mb-1"
          >
            Tilgungsbetrag für Eingangsrechnungen
          </label>
          <div class="relative">
            <input
              id="tilgungsbetrag"
              v-model="form.tilgungsbetrag"
              type="text"
              class="w-full p-2 border rounded-md focus:ring-drk_rot focus:border-drk_rot pr-8"
              placeholder="0,00"
              @input="handleBetragInput('tilgungsbetrag')"
              @blur="formatBetragOnBlur('tilgungsbetrag')"
            >
            <div
              class="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none"
            >
              <span class="text-mittelgrau">€</span>
            </div>
          </div>
          <p v-if="errors.tilgungsbetrag" class="mt-1 text-sm text-drk_rot">
            {{ errors.tilgungsbetrag }}
          </p>
        </div>

        <fieldset class="space-y-3 border-t border-mittelgrau pt-2">
          <legend class="font-medium text-sm">Budgetüberwachung</legend>
          <label class="flex gap-3 items-start text-sm"><input v-model="form.monitoring_enabled" type="checkbox" class="mt-1 shrink-0"><span>Ampel und zusätzliche Freigabe durch {{ boardName }} aktiv</span></label>
          <template v-if="!form.monitoring_enabled">
            <p class="text-xs text-mittelgrau">Überschreitungen werden lila angezeigt. Die üblichen Rechnungsfreigaben gelten weiterhin.</p>
            <label class="block text-sm">Begründung der Ausnahme<textarea v-model="form.monitoring_reason" required maxlength="1000" rows="3" class="w-full p-2 border rounded-md" /></label>
            <label class="block text-sm">Beschluss / Freigabereferenz<input v-model="form.monitoring_reference" required maxlength="250" class="w-full p-2 border rounded-md"></label>
            <p v-if="errors.monitoring" class="text-sm text-drk_rot" role="alert">{{ errors.monitoring }}</p>
          </template>
        </fieldset>
        <!-- NEU: Zielbetrag für Ausgangsrechnungen -->
        <div>
          <label
            for="zielbetragAusgang"
            class="block text-sm font-medium text-dunkelgrau mb-1"
          >
            Zielbetrag für Ausgangsrechnungen
          </label>
          <div class="relative">
            <input
              id="zielbetragAusgang"
              v-model="form.zielbetragAusgang"
              type="text"
              class="w-full p-2 border rounded-md focus:ring-drk_rot focus:border-drk_rot pr-8"
              placeholder="0,00"
              @input="handleBetragInput('zielbetragAusgang')"
              @blur="formatBetragOnBlur('zielbetragAusgang')"
            >
            <div
              class="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none"
            >
              <span class="text-mittelgrau">€</span>
            </div>
          </div>
          <p v-if="errors.zielbetragAusgang" class="mt-1 text-sm text-drk_rot">
            {{ errors.zielbetragAusgang }}
          </p>
        </div>
      </div>

      <section v-if="!budget.archived" class="donation-setting">
        <label>
          <input v-model="standard" type="checkbox" :disabled="!current || busy" aria-describedby="donation-hint">
          <span>Standardbudget für Spenden</span>
        </label>
        <p v-if="current" id="donation-hint">Der Bankimport ordnet eindeutige Spenden ohne Rechnung diesem Budget zu. Zum Jahreswechsel wird es automatisch vorläufig übernommen.</p>
        <p v-else id="donation-hint">Du kannst den Standard im laufenden Geschäftsjahr festlegen. Das Budget folgt beim Jahreswechsel automatisch.</p>
        <p v-if="current && standard && donationBudget && donationBudget.id !== budget.id" class="switch-notice" role="status">
          Beim Speichern ersetzt dieses Budget „{{ donationBudget.beschreibung }}“ (B{{ donationBudget.id }}) als Standard für Spenden. Bestehende Buchungen bleiben unverändert.
        </p>
        <p v-else-if="current && !standard && budget.is_donation_default" class="switch-notice" role="status">
          Nach dem Speichern gibt es kein Standardbudget für Spenden mehr.
        </p>
      </section>
      <p v-if="saveError" class="error-box mx-4 mb-3" role="alert">{{ saveError }}</p>
      <div class="flex justify-end gap-2 px-4 py-3 border-t border-mittelgrau">
        <button
          class="px-4 py-2 bg-hellgrau text-dunkelgrau rounded-md hover:bg-mittelgrau"
          @click="$emit('cancel')"
        >
          Abbrechen
        </button>
        <button
          class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot"
          :disabled="busy || loadingUnits || !!unitLoadError || (provisional && standard === !!budget.is_donation_default)"
          @click="handleSubmit"
        >
          Speichern
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, watch, onMounted, computed } from "vue";
import { useOrgUnitService } from "~/services/orgUnitService";
import { orgUnitChoices } from "~/utils/organizationTree";
import { getAvailableBusinessYears, parseBudgetAmount } from "~/components/budget/types";
const boardName = useBoardName();

// Props und Emits
const props = defineProps({
  currentYear: { type: Number, default: () => new Date().getFullYear() },
  donationBudget: { type: Object, default: null },
  busy: Boolean,
  saveError: { type: String, default: "" },
  budget: {
    type: Object,
    required: true,
  },
  editMode: {
    type: Boolean,
    default: false,
  },
});

const emit = defineEmits(["save", "cancel", "plan"]);
const standard = ref(false);
const provisional = computed(() => props.budget.plan_status === "provisional");
const current = computed(() => Number(form.geschaeftsjahr) === props.currentYear);

// Services
const orgUnitService = useOrgUnitService();

// State
const orgUnits = ref([]);
const loadingUnits = ref(false);
const unitLoadError = ref("");
const tilgungsbetragNumericValue = ref(0);
const zielbetragAusgangNumericValue = ref(0);

// Verfügbare Geschäftsjahre
const availableYears = computed(() => getAvailableBusinessYears());

// Formulardaten
const form = reactive({
  monitoring_enabled: true, monitoring_reason: "", monitoring_reference: "",
  budgetId: "",
  geschaeftsjahr: "", // GEÄNDERT: von datum zu geschaeftsjahr
  organisationseinheitId: null,
  beschreibung: "",
  tilgungsbetrag: "", // GEÄNDERT: von betrag zu tilgungsbetrag
  zielbetragAusgang: "", // NEU
});

// Validierungsfehler
const errors = reactive({
  monitoring: "",
  geschaeftsjahr: "", // GEÄNDERT: von datum zu geschaeftsjahr
  organisationseinheit: "",
  beschreibung: "",
  tilgungsbetrag: "", // GEÄNDERT: von betrag zu tilgungsbetrag
  zielbetragAusgang: "", // NEU
});

const selectedUnit = computed(() => orgUnits.value.find(unit => unit.id === form.organisationseinheitId));
const unitPlaceholder = computed(() => {
  if (loadingUnits.value) return "Organisationseinheiten werden geladen …";
  if (form.organisationseinheitId && !selectedUnit.value) return props.budget.organisationseinheit || "Einheit wählen";
  return "Einheit oder übergeordnete OE suchen …";
});

const loadOrgUnits = async () => {
  loadingUnits.value = true;
  unitLoadError.value = "";
  try {
    orgUnits.value = orgUnitChoices(await orgUnitService.getOrgUnitsTree(true));
  } catch {
    unitLoadError.value = "Organisationseinheiten konnten nicht geladen werden.";
  } finally {
    loadingUnits.value = false;
  }
};

const selectUnit = (id) => {
  form.organisationseinheitId = id;
  errors.organisationseinheit = "";
};

/**
 * Initialisiert das Formular mit Daten aus den Props
 */
const initForm = () => {
  standard.value = !!props.budget.is_donation_default;
  form.monitoring_enabled = props.budget.monitoring_enabled !== false;
  form.monitoring_reason = props.budget.monitoring_reason || "";
  form.monitoring_reference = props.budget.monitoring_reference || "";
  form.budgetId = props.budget.budgetId || "";
  
  // Geschäftsjahr setzen
  if (!props.editMode && !props.budget.geschaeftsjahr) {
    // Für neue Budgets: aktuelles Jahr als Standard
    form.geschaeftsjahr = new Date().getFullYear().toString();
  } else {
    form.geschaeftsjahr = props.budget.geschaeftsjahr || "";
  }
  
  form.organisationseinheitId = props.budget.organisationseinheitId || null;
  form.beschreibung = props.budget.beschreibung || "";

  // Tilgungsbetrag initialisieren
  if (props.budget.tilgungsbetrag) {
    tilgungsbetragNumericValue.value = convertToNumber(props.budget.tilgungsbetrag);
    form.tilgungsbetrag = formatNumberToLocale(tilgungsbetragNumericValue.value);
  } else {
    form.tilgungsbetrag = "";
    tilgungsbetragNumericValue.value = 0;
  }

  // Zielbetrag Ausgang initialisieren
  if (props.budget.zielbetragAusgang) {
    zielbetragAusgangNumericValue.value = convertToNumber(props.budget.zielbetragAusgang);
    form.zielbetragAusgang = formatNumberToLocale(zielbetragAusgangNumericValue.value);
  } else {
    form.zielbetragAusgang = "";
    zielbetragAusgangNumericValue.value = 0;
  }

  clearErrors();
};

/**
 * Setzt alle Fehler zurück
 */
const clearErrors = () => {
  Object.keys(errors).forEach((key) => {
    errors[key] = "";
  });
};

/**
 * Zählt die Anzahl der Tausendertrennzeichen vor einer bestimmten Position
 */
const countSeparatorsBeforePosition = (value, position) => {
  if (!value || position <= 0) return 0;
  const substring = value.substring(0, position);
  return (substring.match(/\./g) || []).length;
};

/**
 * Behandelt die Eingabe in Betragsfeldern mit Live-Formatierung
 */
const handleBetragInput = (fieldName) => (event) => {
  const input = event.target;
  const currentPosition = input.selectionStart;
  const oldValue = form[fieldName];

  let rawValue = form[fieldName].replace(/[^\d,]/g, "");

  if (rawValue.split(",").length > 2) {
    const parts = rawValue.split(",");
    rawValue = parts[0] + "," + parts.slice(1).join("");
  }

  let integerPart = rawValue;
  let decimalPart = "";

  if (rawValue.includes(",")) {
    [integerPart, decimalPart] = rawValue.split(",");
  }

  let formattedIntegerPart = "";
  if (integerPart) {
    formattedIntegerPart = parseInt(integerPart, 10).toLocaleString("de-DE");
  }

  let formattedValue = formattedIntegerPart;
  if (rawValue.includes(",")) {
    formattedValue += "," + decimalPart;
  }

  form[fieldName] = formattedValue;

  const oldSeparators = countSeparatorsBeforePosition(
    oldValue,
    currentPosition
  );
  const newSeparators = countSeparatorsBeforePosition(
    formattedValue,
    currentPosition
  );
  const separatorDiff = newSeparators - oldSeparators;

  setTimeout(() => {
    const newPosition = currentPosition + separatorDiff;
    input.setSelectionRange(newPosition, newPosition);
  }, 0);

  if (fieldName === 'tilgungsbetrag') {
    tilgungsbetragNumericValue.value = convertToNumber(formattedValue);
  } else if (fieldName === 'zielbetragAusgang') {
    zielbetragAusgangNumericValue.value = convertToNumber(formattedValue);
  }
};

/**
 * Formatiert den Betrag beim Verlassen des Eingabefelds
 */
const formatBetragOnBlur = (fieldName) => () => {
  if (!form[fieldName]) {
    if (fieldName === 'tilgungsbetrag') {
      tilgungsbetragNumericValue.value = 0;
    } else if (fieldName === 'zielbetragAusgang') {
      zielbetragAusgangNumericValue.value = 0;
    }
    return;
  }

  const numericValue = convertToNumber(form[fieldName]);
  if (fieldName === 'tilgungsbetrag') {
    tilgungsbetragNumericValue.value = numericValue;
  } else if (fieldName === 'zielbetragAusgang') {
    zielbetragAusgangNumericValue.value = numericValue;
  }
  if (Number.isFinite(numericValue)) {
    form[fieldName] = formatNumberToLocale(numericValue);
  }
};

/**
 * Konvertiert einen formatierten Betrag in eine Zahl
 */
const convertToNumber = parseBudgetAmount;

/**
 * Formatiert eine Zahl ins deutsche Format ohne Währungszeichen
 */
const formatNumberToLocale = (value) => {
  if (!value && value !== 0) return "";

  return value.toLocaleString("de-DE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
};

/**
 * Validiert das Formular vor dem Absenden
 */
const validateForm = () => {
  clearErrors();
  let isValid = true;

  // Geschäftsjahr validieren
  if (!form.geschaeftsjahr) {
    errors.geschaeftsjahr = "Bitte wählen Sie ein Geschäftsjahr";
    isValid = false;
  }

  // Organisationseinheit validieren
  if (!selectedUnit.value) {
    errors.organisationseinheit = "Bitte eine Organisationseinheit aus der Trefferliste auswählen.";
    isValid = false;
  }

  // Beschreibung validieren
  if (!form.beschreibung) {
    errors.beschreibung = "Bitte geben Sie eine Beschreibung ein";
    isValid = false;
  } else if (form.beschreibung.length < 3) {
    errors.beschreibung =
      "Die Beschreibung muss mindestens 3 Zeichen lang sein";
    isValid = false;
  }

  // Tilgungsbetrag validieren
  if (!form.tilgungsbetrag) {
    errors.tilgungsbetrag = "Bitte geben Sie einen Tilgungsbetrag ein";
    isValid = false;
  } else {
    if (!Number.isFinite(tilgungsbetragNumericValue.value) || tilgungsbetragNumericValue.value < 0) {
      errors.tilgungsbetrag = "Bitte geben Sie einen gültigen Tilgungsbetrag ab 0 ein";
      isValid = false;
    }
  }

  // Ein leerer Zielbetrag entspricht 0; negative und ungültige Beträge ablehnen.
  if (!Number.isFinite(zielbetragAusgangNumericValue.value) || zielbetragAusgangNumericValue.value < 0) {
    errors.zielbetragAusgang = "Bitte geben Sie einen gültigen Zielbetrag ab 0 ein";
    isValid = false;
  }

  if (!form.monitoring_enabled && (!form.monitoring_reason.trim() || !form.monitoring_reference.trim())) {
    errors.monitoring = "Bitte Begründung und Beschlussreferenz ergänzen";
    isValid = false;
  }
  return isValid;
};

/**
 * Verarbeitet das Absenden des Formulars
 */
const handleSubmit = () => {
  if (provisional.value) {
    emit("save", { ...props.budget, is_donation_default: standard.value });
    return;
  }
  formatBetragOnBlur('tilgungsbetrag')();
  formatBetragOnBlur('zielbetragAusgang')();

  if (validateForm()) {
    const formattedTilgungsbetrag =
      tilgungsbetragNumericValue.value.toLocaleString("de-DE", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }) + " €";

    const formattedZielbetragAusgang = zielbetragAusgangNumericValue.value.toLocaleString("de-DE", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }) + " €";

    const budgetData = {
      ...props.budget,
      is_donation_default: current.value && standard.value,
      monitoring_enabled: form.monitoring_enabled, monitoring_reason: form.monitoring_reason, monitoring_reference: form.monitoring_reference,
      budgetId: form.budgetId || "",
      geschaeftsjahr: form.geschaeftsjahr,
      organisationseinheit: selectedUnit.value.name,
      organisationseinheitId: form.organisationseinheitId,
      beschreibung: form.beschreibung,
      tilgungsbetrag: formattedTilgungsbetrag,
      zielbetragAusgang: formattedZielbetragAusgang,
    };

    emit("save", budgetData);
  }
};

// Watch für Änderungen an den Props
watch(
  () => props.budget,
  () => {
    initForm();
  },
  { deep: true }
);

// Bei Initialisierung
onMounted(() => {
  if (!provisional.value) loadOrgUnits();
  initForm();
});
</script>

<style scoped>
.budget-choice { min-width:0; overflow-wrap:anywhere; gap:6px; font-size:14px; font-weight:500; }
.budget-choice :deep(.choice-label) { font-size:14px; font-weight:500; }
.budget-dialog input[type=text],.budget-choice select,.budget-choice :deep(.choice-input input) {
  width:100%; min-width:0; height:44px; padding-block:0; font-size:14px; font-weight:400;
  border:1px solid var(--field-border); border-radius:8px; text-overflow:ellipsis;
}
.budget-dialog input[type=text] { padding-inline-start:12px; }
.budget-choice .subtle,.budget-choice :deep(.subtle),.budget-choice :deep(.suggestions small) {
  font-size:12px; font-weight:400; line-height:1.5; color:var(--muted);
}
.budget-choice :deep(.suggestions) { max-height:min(260px,36dvh); overscroll-behavior:contain; }
.budget-choice :deep(.suggestions li[aria-selected=true]) { background:var(--accent-soft); color:var(--accent-text); }
.budget-choice .field-error { font-size:13px; margin-top:4px; color:var(--danger-text); }
.donation-setting { margin: 0 16px 16px; padding: 14px; border: 1px solid var(--line); background: var(--surface-subtle); border-radius: 10px; }
.donation-setting label { display: flex; align-items: center; gap: 10px; font-size: 14px; font-weight: 600; color: var(--heading); cursor: pointer; }
.donation-setting input { width: 16px; height: 16px; accent-color: var(--accent); }
.donation-setting p { margin: 6px 0 0 26px; font-size: 12px; line-height: 1.55; color: var(--muted); }
.donation-setting .switch-notice { margin: 12px 0 0; padding: 10px 12px; color: var(--warning-text); background: var(--warning-bg); border-radius: 7px; }
</style>

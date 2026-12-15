<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, computed, watch } from "vue";
import type { Invoice } from "./types";
import { statusDisplayMap } from "./types";
import Chart from "chart.js/auto";
import { chartPalette } from "~/utils/chartColors";
const branding = useBranding();

const props = defineProps<{
  invoices: Invoice[];
  currency?: string;
}>();
const formatCurrency = (amount: number) => new Intl.NumberFormat('de-DE', {
  style: 'currency', currency: props.currency || 'EUR', minimumFractionDigits: 2,
}).format(amount);

// Canvas references
const statusChartRef = ref<HTMLCanvasElement | null>(null);
const timelineChartRef = ref<HTMLCanvasElement | null>(null);
const descriptionChartRef = ref<HTMLCanvasElement | null>(null);
const statusAmountChartRef = ref<HTMLCanvasElement | null>(null);
const averageAmountChartRef = ref<HTMLCanvasElement | null>(null);
const descriptionCountChartRef = ref<HTMLCanvasElement | null>(null);
const quarterlyChartRef = ref<HTMLCanvasElement | null>(null);
const monthlyComparisonChartRef = ref<HTMLCanvasElement | null>(null);
const budgetChartRef = ref<HTMLCanvasElement | null>(null);
const orgUnitChartRef = ref<HTMLCanvasElement | null>(null);

// Chart instances
let statusChart: Chart | null = null;
let timelineChart: Chart | null = null;
let descriptionChart: Chart | null = null;
let statusAmountChart: Chart | null = null;
let averageAmountChart: Chart | null = null;
let descriptionCountChart: Chart | null = null;
let quarterlyChart: Chart | null = null;
let monthlyComparisonChart: Chart | null = null;
let budgetChart: Chart | null = null;
let orgUnitChart: Chart | null = null;

// Chart colors
const chartColors = computed(() => chartPalette(branding.enabled.value, 10));

// Computed data for status chart
const statusData = computed(() => {
  const statusCounts: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const status = invoice.status;
    statusCounts[status] = (statusCounts[status] || 0) + 1;
  });

  return {
    labels: Object.keys(statusCounts).map(
      (status) => statusDisplayMap[status] || status
    ),
    counts: Object.values(statusCounts),
    colors: chartColors.value.slice(0, Object.keys(statusCounts).length),
  };
});

// Computed data for timeline chart
const timelineData = computed(() => {
  // Group invoices by month
  const monthlyData: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const dateSource = invoice.created_at || invoice.due_date;
    if (!dateSource) return;
    const date = new Date(dateSource);
    if (Number.isNaN(date.getTime())) return;
    const monthKey = `${date.getFullYear()}-${String(
      date.getMonth() + 1
    ).padStart(2, "0")}`;

    monthlyData[monthKey] = (monthlyData[monthKey] || 0) + invoice.amount;
  });

  // Sort by date
  const sortedKeys = Object.keys(monthlyData).sort();

  return {
    labels: sortedKeys.map((key) => {
      const [year, month] = key.split("-");
      const date = new Date(Number(year), Number(month) - 1, 1);
      return date.toLocaleDateString("de-DE", {
        month: "short",
        year: "numeric",
      });
    }),
    data: sortedKeys.map((key) => monthlyData[key] ?? 0),
  };
});

// Computed data for description chart (Top 5 Descriptions)
const descriptionData = computed(() => {
  const descriptionTotals: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const description = invoice.description || 'Keine Beschreibung';
    descriptionTotals[description] = (descriptionTotals[description] || 0) + invoice.amount;
  });

  // Sort by amount and get top 5
  const sortedDescriptions = Object.entries(descriptionTotals)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);

  return {
    labels: sortedDescriptions.map(([description]) => description.length > 20 ? description.substring(0, 20) + '...' : description),
    data: sortedDescriptions.map(([_, amount]) => amount),
    colors: chartColors.value.slice(0, sortedDescriptions.length),
  };
});

// Computed data for budget chart
const budgetData = computed(() => {
  const budgetTotals: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const budgetName = invoice.budget_name || 'Nicht zugewiesen';
    budgetTotals[budgetName] = (budgetTotals[budgetName] || 0) + invoice.amount;
  });

  // Sort by amount and get top 5
  const sortedBudgets = Object.entries(budgetTotals)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);

  return {
    labels: sortedBudgets.map(([budget]) => budget),
    data: sortedBudgets.map(([_, amount]) => amount),
    colors: chartColors.value.slice(0, sortedBudgets.length),
  };
});

// Computed data for org unit chart
const orgUnitData = computed(() => {
  const orgUnitTotals: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const orgUnitName = invoice.org_unit_name || 'Nicht zugewiesen';
    orgUnitTotals[orgUnitName] = (orgUnitTotals[orgUnitName] || 0) + invoice.amount;
  });

  // Sort by amount and get top 5
  const sortedOrgUnits = Object.entries(orgUnitTotals)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);

  return {
    labels: sortedOrgUnits.map(([orgUnit]) => orgUnit),
    data: sortedOrgUnits.map(([_, amount]) => amount),
    colors: chartColors.value.slice(0, sortedOrgUnits.length),
  };
});

// Computed data for status amount chart
const statusAmountData = computed(() => {
  const statusTotals: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const status = invoice.status;
    statusTotals[status] = (statusTotals[status] || 0) + invoice.amount;
  });

  return {
    labels: Object.keys(statusTotals).map(
      (status) => statusDisplayMap[status] || status
    ),
    data: Object.values(statusTotals),
    colors: chartColors.value.slice(0, Object.keys(statusTotals).length),
  };
});

// Computed data for average amount per status
const averageAmountData = computed(() => {
  const statusSums: Record<string, { total: number; count: number }> = {};

  props.invoices.forEach((invoice) => {
    const status = invoice.status;
    if (!statusSums[status]) {
      statusSums[status] = { total: 0, count: 0 };
    }
    statusSums[status].total += invoice.amount;
    statusSums[status].count += 1;
  });

  return {
    labels: Object.keys(statusSums).map(
      (status) => statusDisplayMap[status] || status
    ),
    data: Object.values(statusSums).map((entry) => entry.total / entry.count),
    colors: chartColors.value.slice(0, Object.keys(statusSums).length),
  };
});

// Computed data for invoices per description
const invoicesPerDescriptionData = computed(() => {
  const descriptionCounts: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const description = invoice.description || 'Keine Beschreibung';
    descriptionCounts[description] = (descriptionCounts[description] || 0) + 1;
  });

  // Sort by count and get top 5
  const sortedDescriptions = Object.entries(descriptionCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);

  return {
    labels: sortedDescriptions.map(([description]) => description.length > 20 ? description.substring(0, 20) + '...' : description),
    data: sortedDescriptions.map(([_, count]) => count),
    colors: chartColors.value.slice(0, sortedDescriptions.length),
  };
});

// Computed data for quarterly amounts
const quarterlyData = computed(() => {
  const quarterTotals: Record<string, number> = {};

  props.invoices.forEach((invoice) => {
    const dateSource = invoice.created_at || invoice.due_date;
    if (!dateSource) return;
    const date = new Date(dateSource);
    if (Number.isNaN(date.getTime())) return;
    const quarter = `Q${
      Math.floor(date.getMonth() / 3) + 1
    } ${date.getFullYear()}`;

    quarterTotals[quarter] = (quarterTotals[quarter] || 0) + invoice.amount;
  });

  const sortedKeys = Object.keys(quarterTotals).sort();

  return {
    labels: sortedKeys,
    data: sortedKeys.map((key) => quarterTotals[key] ?? 0),
    colors: chartColors.value.slice(0, sortedKeys.length),
  };
});

// Monthly Status Comparison Data
const monthlyStatusComparisonData = computed(() => {
  // Group by month and status
  const monthlyStatusData: Record<string, Record<string, number>> = {};
  const allStatuses = new Set<string>();

  props.invoices.forEach((invoice) => {
    const dateSource = invoice.created_at || invoice.due_date;
    if (!dateSource) return;
    const date = new Date(dateSource);
    if (Number.isNaN(date.getTime())) return;
    const monthKey = `${date.getFullYear()}-${String(
      date.getMonth() + 1
    ).padStart(2, "0")}`;
    const status = invoice.status;

    allStatuses.add(status);

    if (!monthlyStatusData[monthKey]) {
      monthlyStatusData[monthKey] = {};
    }

    monthlyStatusData[monthKey][status] =
      (monthlyStatusData[monthKey][status] || 0) + 1;
  });

  // Sort by date
  const sortedMonths = Object.keys(monthlyStatusData).sort();
  const statusesArray = Array.from(allStatuses);

  // Create dataset for each status
  const datasets = statusesArray.map((status, index) => {
    return {
      label: statusDisplayMap[status] || status,
      data: sortedMonths.map((month) => monthlyStatusData[month]?.[status] || 0),
      backgroundColor: chartColors.value[index % chartColors.value.length],
      borderColor: chartColors.value[index % chartColors.value.length],
      borderWidth: 1,
    };
  });

  return {
    labels: sortedMonths.map((key) => {
      const [year, month] = key.split("-");
      const date = new Date(Number(year), Number(month) - 1, 1);
      return date.toLocaleDateString("de-DE", {
        month: "short",
        year: "numeric",
      });
    }),
    datasets,
  };
});

// Create or update the charts when data changes
const initCharts = () => {
  // Status distribution chart
  if (statusChartRef.value) {
    if (statusChart) {
      statusChart.destroy();
    }

    statusChart = new Chart(statusChartRef.value, {
      type: "doughnut",
      data: {
        labels: statusData.value.labels,
        datasets: [
          {
            data: statusData.value.counts,
            backgroundColor: statusData.value.colors,
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Rechnungen nach Status",
            font: {
              size: 16,
            },
          },
          legend: {
            position: "bottom",
          },
        },
      },
    });
  }

  // Invoice amount over time
  if (timelineChartRef.value) {
    if (timelineChart) {
      timelineChart.destroy();
    }

    timelineChart = new Chart(timelineChartRef.value, {
      type: "line",
      data: {
        labels: timelineData.value.labels,
        datasets: [
          {
            label: "Rechnungsbetrag",
            data: timelineData.value.data,
            backgroundColor: chartColors.value[1] + "33",
            borderColor: chartColors.value[1],
            borderWidth: 2,
            tension: 0.3,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Rechnungsbeträge nach Monat",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.y == null ? "—" : formatCurrency(context.parsed.y);
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Top descriptions chart
  if (descriptionChartRef.value) {
    if (descriptionChart) {
      descriptionChart.destroy();
    }

    descriptionChart = new Chart(descriptionChartRef.value, {
      type: "bar",
      data: {
        labels: descriptionData.value.labels,
        datasets: [
          {
            label: "Betrag",
            data: descriptionData.value.data,
            backgroundColor: descriptionData.value.colors,
            borderWidth: 1,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Top 5 Posten nach Umsatz",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.x == null ? "—" : formatCurrency(context.parsed.x);
              },
            },
          },
        },
        scales: {
          x: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Budget chart
  if (budgetChartRef.value) {
    if (budgetChart) {
      budgetChart.destroy();
    }

    budgetChart = new Chart(budgetChartRef.value, {
      type: "pie",
      data: {
        labels: budgetData.value.labels,
        datasets: [
          {
            label: "Betrag",
            data: budgetData.value.data,
            backgroundColor: budgetData.value.colors,
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Top 5 Budgets nach Umsatz",
            font: {
              size: 16,
            },
          },
          legend: {
            position: "bottom",
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return formatCurrency(context.parsed);
              },
            },
          },
        },
      },
    });
  }

  // Org Unit chart
  if (orgUnitChartRef.value) {
    if (orgUnitChart) {
      orgUnitChart.destroy();
    }

    orgUnitChart = new Chart(orgUnitChartRef.value, {
      type: "bar",
      data: {
        labels: orgUnitData.value.labels,
        datasets: [
          {
            label: "Betrag",
            data: orgUnitData.value.data,
            backgroundColor: orgUnitData.value.colors,
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Top 5 Organisationseinheiten nach Umsatz",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.y == null ? "—" : formatCurrency(context.parsed.y);
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Status amount chart
  if (statusAmountChartRef.value) {
    if (statusAmountChart) {
      statusAmountChart.destroy();
    }

    statusAmountChart = new Chart(statusAmountChartRef.value, {
      type: "bar",
      data: {
        labels: statusAmountData.value.labels,
        datasets: [
          {
            label: "Betrag nach Status",
            data: statusAmountData.value.data,
            backgroundColor: statusAmountData.value.colors,
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Beträge nach Status",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.y == null ? "—" : formatCurrency(context.parsed.y);
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Average amount per status chart
  if (averageAmountChartRef.value) {
    if (averageAmountChart) {
      averageAmountChart.destroy();
    }

    averageAmountChart = new Chart(averageAmountChartRef.value, {
      type: "bar",
      data: {
        labels: averageAmountData.value.labels,
        datasets: [
          {
            label: "Durchschnittlicher Betrag",
            data: averageAmountData.value.data,
            backgroundColor: chartColors.value[2],
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Durchschnittlicher Betrag pro Status",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.y == null ? "—" : formatCurrency(context.parsed.y);
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Top Descriptions by Invoice Count
  if (descriptionCountChartRef.value) {
    if (descriptionCountChart) {
      descriptionCountChart.destroy();
    }

    descriptionCountChart = new Chart(descriptionCountChartRef.value, {
      type: "pie",
      data: {
        labels: invoicesPerDescriptionData.value.labels,
        datasets: [
          {
            label: "Anzahl Rechnungen",
            data: invoicesPerDescriptionData.value.data,
            backgroundColor: invoicesPerDescriptionData.value.colors,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Top 5 Posten nach Anzahl Rechnungen",
            font: {
              size: 16,
            },
          },
          legend: {
            position: "bottom",
          },
        },
      },
    });
  }

  // Quarterly amounts chart
  if (quarterlyChartRef.value) {
    if (quarterlyChart) {
      quarterlyChart.destroy();
    }

    quarterlyChart = new Chart(quarterlyChartRef.value, {
      type: "bar",
      data: {
        labels: quarterlyData.value.labels,
        datasets: [
          {
            label: "Beträge nach Quartal",
            data: quarterlyData.value.data,
            backgroundColor: chartColors.value[3],
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Beträge nach Quartal",
            font: {
              size: 16,
            },
          },
          legend: {
            display: false,
          },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.parsed.y == null ? "—" : formatCurrency(context.parsed.y);
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: {
              callback: function (value) {
                return formatCurrency(value as number);
              },
            },
          },
        },
      },
    });
  }

  // Monthly Status Comparison
  if (monthlyComparisonChartRef.value) {
    if (monthlyComparisonChart) {
      monthlyComparisonChart.destroy();
    }

    monthlyComparisonChart = new Chart(monthlyComparisonChartRef.value, {
      type: "line",
      data: {
        labels: monthlyStatusComparisonData.value.labels,
        datasets: monthlyStatusComparisonData.value.datasets,
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          title: {
            display: true,
            text: "Entwicklung der Status nach Monat",
            font: {
              size: 16,
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            title: {
              display: true,
              text: "Anzahl Rechnungen",
            },
          },
        },
      },
    });
  }
};

// Initialize charts when component is mounted
onBeforeUnmount(() => {
  for (const chart of [statusChart, timelineChart, descriptionChart, statusAmountChart, averageAmountChart,
    descriptionCountChart, quarterlyChart, monthlyComparisonChart, budgetChart, orgUnitChart]) chart?.destroy();
});
onMounted(() => {
  initCharts();
});

// Update charts when invoices data changes
watch(
  () => [props.invoices, branding.enabled.value],
  () => {
    initCharts();
  },
  { deep: true }
);
</script>

<template>
  <div class="py-6">
    <!-- Main Dashboard Charts -->
    <h2 class="text-xl font-bold text-gray-800 mb-6">
      Rechnungen Dashboard
    </h2>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <!-- Status Distribution -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="statusChartRef"/>
        </div>
      </div>

      <!-- Invoice Amount Timeline -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="timelineChartRef"/>
        </div>
      </div>

      <!-- Top Descriptions -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="descriptionChartRef"/>
        </div>
      </div>
    </div>

    <!-- Budget and Organization Charts -->
    <h2 class="text-xl font-bold text-gray-800 my-6">Budget & Organisationseinheiten</h2>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <!-- Budget Distribution -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="budgetChartRef"/>
        </div>
      </div>

      <!-- Organization Unit Distribution -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="orgUnitChartRef"/>
        </div>
      </div>
    </div>

    <!-- Status and Amount Analysis -->
    <h2 class="text-xl font-bold text-gray-800 my-6">Status & Betragsanalyse</h2>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <!-- Status Amount Chart -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="statusAmountChartRef"/>
        </div>
      </div>

      <!-- Average Amount per Status -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="averageAmountChartRef"/>
        </div>
      </div>

      <!-- Top Descriptions by Count -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="descriptionCountChartRef"/>
        </div>
      </div>
    </div>

    <!-- Temporal Analysis -->
    <h2 class="text-xl font-bold text-gray-800 my-6">Zeitverlauf</h2>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <!-- Quarterly Amounts Chart -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="quarterlyChartRef"/>
        </div>
      </div>

      <!-- Monthly Status Comparison -->
      <div class="bg-white rounded shadow p-4">
        <div class="h-64">
          <canvas ref="monthlyComparisonChartRef"/>
        </div>
      </div>
    </div>
  </div>
</template>

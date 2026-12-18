<template>
  <div class="invoice-list" :class="`invoice-list-${mode}`">
    <div class="list-labels" aria-hidden="true">
      <span>Rechnung / Budget</span><span>Betrag</span>
      <span>{{ mode === 'info' ? 'Zahlungseingang' : mode === 'tasks' ? 'Ihr nächster Schritt' : 'Bearbeitungsstand' }}</span>
      <span>{{ mode === 'info' ? 'Datum / Frist' : 'Frist' }}</span><span />
    </div>
    <ul>
      <li v-for="invoice in invoices" :key="invoice.id" class="invoice-row">
        <div class="invoice-identity">
          <span class="invoice-direction" :class="invoice.is_supplier_credit ? 'credit-in' : invoice.is_outgoing ? 'invoice-direction-outgoing' : 'invoice-direction-incoming'" role="img" :aria-label="invoice.is_supplier_credit ? 'Lieferantengutschrift' : invoice.is_outgoing ? 'Ausgangsrechnung' : 'Eingangsrechnung'" :title="invoice.is_supplier_credit ? 'Lieferantengutschrift' : invoice.is_outgoing ? 'Ausgangsrechnung' : 'Eingangsrechnung'"><AppIcon :name="invoice.is_supplier_credit ? 'creditIn' : invoice.is_outgoing ? 'send' : 'inbox'" /></span>
          <div class="invoice-caption">
          <strong>{{ invoice.counterparty || invoice.description || invoice.invoice_number }}</strong>
          <span>{{ invoice.invoice_number }} · {{ invoice.is_supplier_credit ? 'Gutschrift' : invoice.is_outgoing ? 'Ausgang' : 'Eingang' }}</span>
          <span>{{ invoice.budget_name }} · {{ invoice.unit_name }}</span>
          </div>
        </div>
        <div class="invoice-summary">
          <strong class="invoice-amount" :class="{ received: invoice.is_supplier_credit }">{{ invoice.is_supplier_credit ? '+' : '' }}{{ workspaceMoney(invoice.amount, invoice.currency) }}</strong>
          <div class="invoice-step">
            <template v-if="mode === 'info'">
              <span class="status-pill" :class="invoice.info_status === 'paid' ? 'status-paid' : 'status-waiting'">
                <AppIcon :name="invoice.info_status === 'paid' ? 'check' : 'clock'" />
                {{ invoice.info_status === 'paid' ? 'Bezahlt' : 'Zahlung offen' }}
              </span>
            </template>
            <template v-else>{{ invoice.next_action }}</template>
          </div>
        </div>
        <div class="invoice-date" :class="{ overdue: invoice.overdue }">
          <template v-if="invoice.info_status === 'paid'">
            <span class="date-caption">Bezahlt am</span>{{ workspacePaymentDate(invoice.paid_at) }}
          </template>
          <template v-else>
            <span v-if="invoice.overdue" class="date-caption"><AppIcon name="clock" /> Frist überschritten</span>
            <span v-else-if="invoice.due_date" class="date-caption">Fällig am</span>
            {{ workspaceDate(invoice.due_date) }}
          </template>
        </div>
        <NuxtLink
          :to="workspaceInvoiceLink(invoice, filters)" :class="mode === 'tasks' ? 'primary-button' : 'invoice-open'"
          :aria-label="`${mode === 'tasks' ? invoice.action_label : 'Ansehen'}: ${invoice.invoice_number}`">
          {{ mode === 'tasks' ? invoice.action_label : 'Ansehen' }}<AppIcon name="arrow" />
        </NuxtLink>
      </li>
    </ul>
  </div>
</template>
<script setup lang="ts">
import { workspaceDate, workspaceInvoiceLink, workspaceMoney, workspacePaymentDate, type WorkspaceFilters, type WorkspaceInvoice } from '~/utils/workspace';
defineProps<{ invoices: WorkspaceInvoice[]; filters?: Partial<WorkspaceFilters>; mode: 'tasks' | 'info' | 'leadership' }>();
</script>
<style scoped>
.invoice-direction.credit-in { background:var(--success-bg);color:var(--success-text); }
.invoice-amount.received { color:var(--success-text); }
.invoice-summary{display:contents}
.invoice-list{min-width:0;container-type:inline-size}
.list-labels,.invoice-row{
  display:grid;
  grid-template-columns:minmax(180px,2fr) minmax(90px,.8fr) minmax(140px,1.25fr) minmax(100px,.85fr) clamp(160px,18cqi,192px);
  gap:18px;
  align-items:center;
}
.list-labels{background:var(--surface-subtle);padding:12px 14px;border-radius:8px;font-size:11px;color:var(--muted)}ul{list-style:none;padding:0;margin:0}.invoice-row{padding:18px 14px;border-bottom:1px solid var(--line);font-size:12px}.invoice-row:last-child{border-bottom:0}.invoice-identity{display:grid;grid-template-columns:32px minmax(0,1fr);gap:12px;align-items:start;min-width:0;overflow-wrap:anywhere}.invoice-caption{min-width:0}.invoice-direction{display:flex;align-items:center;justify-content:center;width:32px;height:32px;border-radius:8px}.invoice-direction svg{width:19px;height:19px}.invoice-direction-incoming{background:var(--info-bg);color:var(--info-text)}.invoice-direction-outgoing{background:var(--warning-bg);color:var(--warning-text)}.list-labels>:first-child{padding-left:44px}.invoice-caption strong{display:block;font-size:13px;line-height:1.5}.invoice-caption>span{display:block;font-size:11px;color:var(--muted);margin-top:4px;line-height:1.5}.invoice-amount{font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.invoice-step{line-height:1.6;overflow-wrap:anywhere}.invoice-date{font-size:12px;line-height:1.6;font-variant-numeric:tabular-nums}.date-caption{display:flex;align-items:center;gap:5px;color:var(--muted);font-size:10px}.date-caption svg{width:14px;height:14px}.overdue,.overdue .date-caption{color:var(--warning-text)}.invoice-open{display:flex;align-items:center;justify-content:flex-end;gap:8px;min-height:44px;color:var(--accent-text);text-decoration:none;font-weight:600}.invoice-open:hover{text-decoration:underline}.invoice-open svg{width:16px;height:16px}.status-pill{display:inline-flex;align-items:center;gap:6px;border-radius:7px;padding:6px 8px;font-size:11px;font-weight:600}.status-pill svg{width:15px;height:15px}.status-paid{background:var(--success-bg);color:var(--success-text)}.status-waiting{background:var(--surface-subtle);color:var(--muted)}
@container(max-width:900px){.list-labels{display:none}.invoice-row{grid-template-columns:minmax(0,1fr) auto;gap:12px 18px}.invoice-identity{grid-column:1;grid-row:1}.invoice-amount{grid-column:2;grid-row:1;align-self:start;padding-top:3px}.invoice-step{grid-column:1;grid-row:2}.invoice-date{grid-column:1;grid-row:3}.invoice-row>a{grid-column:2;grid-row:2/4;align-self:end;justify-self:end}.invoice-row{padding:14px 2px;gap:6px 14px}.invoice-caption strong{font-size:13px}.invoice-caption>span{margin-top:2px}.invoice-date .date-caption{display:inline-flex;margin-right:6px}}
@container(max-width:900px){
  .invoice-date,.invoice-list-leadership .invoice-step{padding-left:44px}
}
@container(min-width:381px) and (max-width:900px){
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-identity{grid-row:1/3}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-step{grid-column:2;grid-row:1;align-self:start;justify-self:end;max-width:40cqi;text-align:right}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-amount{grid-row:2;align-self:center;justify-self:end;padding-top:0}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-row>a{grid-row:3}
}
@container(max-width:380px){.invoice-row{gap:10px}.invoice-identity{grid-column:1/-1}.invoice-amount{grid-column:1;grid-row:2}.invoice-step{grid-column:1/-1;grid-row:3}.invoice-date{grid-column:1;grid-row:4}.invoice-row>a{grid-column:2;grid-row:4;max-width:160px}.invoice-step{font-size:12px}}
@container(max-width:380px){
  .invoice-list-leadership .invoice-amount{padding-left:44px}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-summary{display:flex;flex-wrap:wrap;align-items:center;gap:10px 12px;grid-column:1/-1;grid-row:2;min-width:0;padding-left:44px}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-amount{align-self:center;padding-top:0}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-step{min-width:0;max-width:100%}
  :is(.invoice-list-tasks,.invoice-list-info) .invoice-date{grid-column:1/-1;grid-row:3}
}
</style>

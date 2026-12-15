import type { InboxMetadata } from './inboxPreview';

export const referenceKeys = ['order_reference', 'buyer_reference'] as const;
export const conditionKeys = [...referenceKeys, 'seller_id', 'sender'] as const;
export type ReferenceKey = typeof referenceKeys[number];
export type RuleKey = typeof conditionKeys[number];
export type Conditions = Record<RuleKey, string | null>;
export interface InboxRule extends Conditions {
  id: string; version: number; active: boolean; label: string;
  budget_id: number; budget_name: string; generated: boolean;
}
export const fields = {
  order_reference: { label: 'Bestellnummer', code: 'BT-13', hint: 'Nummer oder Bezeichnung' },
  buyer_reference: { label: 'Käuferreferenz', code: 'BT-10', hint: 'Eingeben oder ID erzeugen' },
  seller_id: { label: 'Lieferantenkennung', code: 'BT-29' },
  sender: { label: 'Mailabsender', code: '' },
};

export function usableReference(value?: string | null) {
  const text = value?.trim();
  return !!text && text.length <= 100 && !['-', 'NA', 'N/A', 'N.A.'].includes(text.toUpperCase()) && !/[\r\n\t]/.test(text);
}

export function invoiceConditions(metadata: InboxMetadata, sender?: string | null): Conditions {
  return {
    order_reference: usableReference(metadata.bestellnummer) ? metadata.bestellnummer!.trim() : null,
    buyer_reference: usableReference(metadata.kundennummer) ? metadata.kundennummer!.trim() : null,
    seller_id: metadata.lieferant_id && metadata.lieferant_id.length <= 100 ? metadata.lieferant_id.trim() : null,
    sender: sender || null,
  };
}

export function selectedConditions(values: Conditions, selected: RuleKey[]): Conditions {
  const result: Conditions = { order_reference: null, buyer_reference: null, seller_id: null, sender: null };
  for (const key of selected) result[key] = values[key]?.trim() || null;
  return result;
}

export function ruleSummary(conditions: Conditions) {
  return conditionKeys.filter(key => conditions[key])
    .map(key => (fields[key].code || fields[key].label) + ' = ' + conditions[key]).join(' und ');
}

export function ruleLabel(conditions: Conditions) {
  if (conditions.order_reference) return ('Bestellung ' + conditions.order_reference).slice(0, 100);
  if (conditions.buyer_reference) return ('Referenz ' + conditions.buyer_reference).slice(0, 100);
  return 'Automatisch benennen';
}

export function activationPayload(rule: InboxRule) {
  return { ...selectedConditions(rule, [...conditionKeys]), label: rule.label, budget_id: rule.budget_id,
    active: !rule.active, version: rule.version };
}

export function filterRules(rules: InboxRule[], search: string) {
  const words = search.toLocaleLowerCase('de').trim().split(/\s+/);
  return rules.filter(rule => {
    const text = [rule.label, 'B' + rule.budget_id, rule.budget_name, ruleSummary(rule)].join(' ').toLocaleLowerCase('de');
    return words.every(word => text.includes(word));
  });
}

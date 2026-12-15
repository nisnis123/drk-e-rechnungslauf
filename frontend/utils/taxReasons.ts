export const taxReasonCategories = {
  E: 'Steuerbefreit',
  AE: 'Reverse Charge',
  K: 'Innergemeinschaftlich',
  G: 'Ausfuhr',
  O: 'Nicht steuerbar',
} as const;

export interface TaxReason {
  category: keyof typeof taxReasonCategories;
  basis: string;
  label: string;
  help: string;
  enabled: boolean;
}

export interface TaxReasonCatalog {
  revision: number;
  items: TaxReason[];
}

export const taxReasonEndpoint = '/api/v1/outgoing/tax-reasons';
export const taxReasonOptionsKey = 'outgoing-tax-reason-options';

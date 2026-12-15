import type { TaxDefaults } from '~/services/outgoingDocument';

export type SelfBillingMode = 'disabled' | 'treasurer' | 'all';

export interface SelfBillingOptions {
  can_create: boolean;
  revision: number;
  buyer: { name: string; adresse: string; plz: string; ort: string; land: string } | null;
  due_date: string | null;
  tax_defaults: TaxDefaults | null;
}

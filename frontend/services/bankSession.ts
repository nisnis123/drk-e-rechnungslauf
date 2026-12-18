import type { BankRow, Draft, Filter, Statement } from './bankImport';

export interface BankSession {
  owner: string; created: number; statement: Statement; rows: BankRow[];
  account: string; filter: Filter; search: string; expanded?: number;
  dialog?: { position: number; draft: Draft };
}
export const bankSessionKey = 'bank-import:v1';
export const bankSessionLifetime = 2 * 60 * 60 * 1000;

export function loadBankSession(storage: Storage, owner: string, now: number): BankSession | undefined {
  const raw = storage.getItem(bankSessionKey);
  if (!raw) return;
  try {
    const data = JSON.parse(raw) as BankSession;
    if (owner && data.owner === owner && data.created <= now && now-data.created < bankSessionLifetime &&
        Array.isArray(data.rows) && data.rows.length && data.rows.length <= 500 && data.statement.budgets &&
        data.rows.every((row,index)=>row.position===index && row.draft &&
          [...row.suggested,...row.draft.parts.map(p=>p.id)].every(id=>data.statement.invoices[id]))) return data;
  } catch { /* Discard malformed or obsolete drafts. */ }
  storage.removeItem(bankSessionKey);
}

export function storeBankSession(storage: Storage, data: BankSession) {
  // Save the masked preview and decisions. Never persist an approved submission or a raw file.
  const { owner, created, statement, rows, account, filter, search, expanded, dialog } = data;
  if (!owner || !rows.length) return;
  storage.setItem(bankSessionKey, JSON.stringify({
    owner, created, rows, account, filter, search, expanded, dialog,
    statement: {format:statement.format, require_allocation:statement.require_allocation,
      budgets:statement.budgets, invoices:statement.invoices, rows:[]},
  }));
}

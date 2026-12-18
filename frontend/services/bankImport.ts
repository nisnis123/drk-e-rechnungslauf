export interface Discount { index: number; deadline: string; amount: string; deduction: string; percent: string }
export interface Bill {
  id: string; version: number; number: string; party: string; outgoing: boolean; supplier_credit: boolean;
  reduction: boolean | null; description: string; issued: string | null; outstanding: string; blocked: string;
  discounts: Discount[]; early?: boolean; approved?: string | null;
}
export interface BankBudget { [key: string]: unknown; id: number; name: string; start: string; end: string; remaining: string; locked: boolean; provisional?: boolean }
export interface Manual {
  budget_id: number; counterparty: string; description: string; reference: string;
  authorization_reference: string; payment_method: string;
}
export interface Part {
  id: string; amount: string; discount_index: number | null; overpayment: boolean; reduction: boolean | null;
}
export interface ReturnPayment {
  id: string; version: number; number: string; outgoing: boolean; party: string;
  payment_id: string; amount: string; original: string; outstanding: string; discount: string; day: string;
}
export interface ReturnDraft {
  payments: ReturnPayment[]; undoDiscount: boolean; fee: string; bookFee: boolean;
  budgetId: number | null; authorization: string; reopen: boolean;
}
export interface Draft { selected: boolean; reviewed: boolean; parts: Part[]; manual?: Manual; distinct: boolean; confirmedDuplicate?: boolean; reversal?: ReturnDraft }
export interface Result { error?: string; targets?: { booking_id?: number; budget_id?: number; invoices?: (Pick<Bill,'id'|'outgoing'> & { number?: string })[] } }
export interface Movement {
  token?: string; day: string; value_day?: string; account: string; account_key: string; amount: string; currency: string;
  party: string; other: string; purpose: string; reference: string; status: string; blocked: string;
  method: string; position: number; possible: boolean; suggested: string[]; exact: boolean; auto: boolean;
  plan?: { id: string; amount: string; discount_index: number | null; mode: keyof typeof modes }[];
  original_amount?: string; return_fee?: string; return_token?: string; return_options?: ReturnPayment[]; donation_budget_id?: number;
  reason: string; reversal: boolean; targets?: Result['targets'];
}
export interface BankRow extends Movement { draft: Draft; result?: Result }
export interface Statement {
  format: string; require_allocation?: boolean; headers?: string[]; columns?: Record<string,number>; rows: Movement[];
  invoices: Record<string,Bill>; budgets: BankBudget[];
}
export const filters = { all: 'Alle', review: 'Zu prüfen', duplicate: 'Dopplungen', returns:'Rückgaben', ready: 'Ausgewählt', open: 'Offen', locked: 'Ausgeschlossen' };
export type Filter = keyof typeof filters;
export const modes = { partial: 'Teilzahlung', payment: 'Zahlung', overpayment: 'Überzahlung', discount: 'Skonto' };
export const methods = { transfer: 'Überweisung', direct_debit: 'Lastschrift', other: 'Sonstige' };

export function cents(raw: string): number {
  const match = /^(-?)(\d{1,12})(?:[,.](\d{1,2}))?$/.exec(raw.trim());
  if (!match) return NaN;
  return (match[1] ? -1 : 1) * (Number(match[2]) * 100 + Number((match[3] || '').padEnd(2, '0')));
}

const formatter = new Intl.NumberFormat('de-DE',{ style:'currency', currency:'EUR' });
export function euros(value: number, sign=false) {
  return Number.isSafeInteger(value) ? (sign && value>0 ? '+' : '') + formatter.format(value / 100) : '–';
}
export const decimal = (n: number) => (n / 100).toFixed(2);
export function link(bill: Pick<Bill,'id'|'outgoing'>) {
  return '/rechnungen/' + (bill.outgoing ? 'RechnungsDetails' : 'RechnungseingangEinzelansicht') + '?id=' + bill.id;
}
export function part(bill: Bill, amount: number): Part {
  return { id: bill.id, amount: decimal(amount), discount_index: null, overpayment: false,
    reduction: bill.supplier_credit ? bill.reduction ?? false : null };
}
export function newRow(row: Movement, bills: Record<string, Bill>): BankRow {
  const matches = row.suggested.map(id => bills[id]!);
  const split = row.exact && matches.length > 1 && matches.every(b=>!b.blocked) &&
    matches.reduce((n, b) => n + cents(b.outstanding), 0) === Math.abs(cents(row.amount));
  const parts = row.plan ? row.plan.map(p=>({ ...part(bills[p.id]!,cents(p.amount)),discount_index:p.discount_index })) :
    split ? matches.map(b => part(b, cents(b.outstanding)))
    : matches.length === 1 && !matches[0]!.blocked ? [part(matches[0]!, Math.abs(cents(row.amount)))] : [];
  const result: BankRow = { ...row, draft: { selected: row.auto, parts, reviewed: false, distinct: false } };
  if (row.donation_budget_id && !row.blocked && !row.possible && !row.exact && !row.suggested.length && cents(row.amount)>0) {
    setBudget(result, row.donation_budget_id);
    if (validate(result, [result], bills)) result.draft.selected=false;
  }
  return result;
}
export function setBudget(row: BankRow, id: number, draft: Draft = row.draft) {
  draft.parts = [];
  draft.selected = !!id;
  draft.reviewed = !!id;
  if (!id) { delete draft.manual; return; }
  draft.manual = draft.manual ? { ...draft.manual, budget_id: id } : {
    budget_id: id, counterparty: row.party, description: row.purpose,
    reference: row.reference || 'Auszug ' + row.account + ' · ' + row.day + ' · Pos. ' + (row.position+1),
    payment_method: row.method, authorization_reference: '',
  };
}
export function allowedBudgets(row: Movement, budgets: BankBudget[]) {
  return budgets.filter(b => b.start <= row.day && row.day <= b.end &&
    (!b.provisional || b.id === row.donation_budget_id));
}
export function confirmedDuplicate(row: BankRow) {
  return !!(row.possible && row.draft.confirmedDuplicate && !row.draft.selected && !row.draft.distinct);
}

export function excluded(row: BankRow) {
  return !!row.blocked || confirmedDuplicate(row);
}

export function needsAllocation(row: BankRow, error?: string) {
  return !excluded(row) && (!row.draft.selected || !!error);
}

export function approvalIssue(row: BankRow, bills: Record<string,Bill>) {
  if (cents(row.amount) >= 0 || excluded(row) || row.draft.manual || row.return_token) return;
  if (!row.exact && !row.draft.reviewed && !row.draft.selected) return;
  const ids = row.draft.parts.map(p => p.id);
  if (!ids.length && row.exact) ids.push(...row.suggested);
  if (ids.some(id => bills[id]?.early)) return 'early';
  if (ids.some(id => (bills[id]?.approved || '') > row.day)) return 'late';
}

export function rowIndicator(row: BankRow, bills: Record<string,Bill>, error?: string) {
  if (excluded(row)) return 'excluded';
  if (approvalIssue(row, bills)) return 'unapproved';
  return needsAllocation(row, error) ? 'pending' : 'ready';
}

export function status(row: BankRow): Exclude<Filter,'all'|'returns'> {
  if (excluded(row)) return 'locked';
  if (row.possible && !row.draft.distinct) return 'duplicate';
  if (row.draft.selected) return 'ready';
  if (row.draft.reviewed || row.auto) return 'open';
  if (row.return_token) return 'review';
  return row.suggested.length ? 'review' : 'open';
}

export function matchesFilter(row: BankRow, filter: Filter) {
  // Keep the row visible while a suggested duplicate is being checked or corrected.
  if (filter === 'all') return true;
  if (filter === 'returns') return row.reversal;
  if (filter === 'duplicate') return !!row.possible && !row.blocked;
  if (filter === 'ready') return row.draft.selected && !excluded(row);
  return status(row) === filter;
}
export function remaining(bill: Bill, rows: BankRow[], current: BankRow) {
  let total = cents(bill.outstanding);
  for (const r of rows) {
    if (!r.draft.selected || r.position === current.position) continue;
    if (r.day > current.day || (r.day === current.day && r.position > current.position)) continue;
    for (const p of r.draft.parts) {
      if (p.id === bill.id) total = p.discount_index !== null ? 0 : total - cents(p.amount);
    }
  }
  return total;
}
export function mode(p: Part, left: number) {
  return p.discount_index !== null ? 'discount' : cents(p.amount) > left ? 'overpayment' :
    cents(p.amount) < left ? 'partial' : 'payment';
}
export function validate(row: BankRow, rows: BankRow[], bills: Record<string,Bill>, draft=row.draft): string {
  if (row.blocked) return row.blocked;
  if (row.possible && !draft.distinct) return 'Mögliche Doppelbuchung prüfen.';
  if (row.return_token) {
    const data = draft.reversal;
    if (!data) return 'Rückgabe im Direktvergleich prüfen.';
    for (const p of data.payments) {
      if (p.payment_id.startsWith('row:')) {
        const source = rows.find(r=>'row:'+r.position===p.payment_id);
        const part = source?.draft.parts.find(item=>item.id===p.id);
        if (!source?.draft.selected || !part || cents(part.amount)!==cents(p.amount) ||
            (part.discount_index !== null)!==(cents(p.discount)>0)) return 'Bitte die ursprüngliche Zahlung im Auszug mit auswählen und prüfen.';
      }
      if (rows.some(r=>r.position!==row.position && r.draft.selected &&
          r.draft.reversal?.payments.some(other=>samePayment(p,other)))) return 'Diese Zahlung wurde bereits zur Rückgabe ausgewählt.';
    }
    return returnError(data,row.day,row);
  }
  if (draft.manual) {
    const m = draft.manual;
    if (!m.budget_id) return 'Budget wählen.';
    if (m.counterparty.trim().length < 2 || m.counterparty.length > 200) return 'Gegenpartei ergänzen (2–200 Zeichen).';
    if (m.description.trim().length < 3 || m.description.length > 2000) return 'Verwendungszweck prüfen (3–2000 Zeichen).';
    if (m.reference.trim().length < 2 || m.reference.length > 200) return 'Referenz ergänzen (2–200 Zeichen).';
    if (cents(row.amount) < 0 && m.authorization_reference.trim().length < 5) return 'Buchungsgrundlage ergänzen.';
    return '';
  }
  if (!draft.parts.length) return 'Rechnung oder Budget wählen.';
  let total = 0;
  for (const p of draft.parts) {
    const bill = bills[p.id]!;
    if (bill.blocked) return bill.blocked;
    if (bill.issued && bill.issued > row.day) return 'Buchung vor Rechnungsdatum.';
    const value = cents(p.amount), left = remaining(bill,rows,row);
    if (!(value > 0)) return 'Bitte einen positiven Betrag mit höchstens zwei Nachkommastellen eingeben.';
    if (!(left > 0)) return 'Bereits vollständig zugeordnet.';
    if (!draft.reviewed && draft === row.draft && row.plan?.find(preset=>preset.id===p.id)?.mode &&
        row.plan.find(preset=>preset.id===p.id)?.mode !== mode(p,left)) return 'Restbetrag geändert. Zuordnung im Vergleich prüfen.';
    if (value > left && (!bill.outgoing || !p.overpayment)) return bill.outgoing ? 'Überzahlung bestätigen.' : 'Betrag höher als offen.';
    if (p.discount_index !== null && (left !== cents(bill.outstanding) ||
        !bill.discounts.some(d => d.index === p.discount_index && d.deadline >= row.day && cents(d.amount) === value))) return 'Skonto nicht anwendbar.';
    total += value;
  }
  return total === Math.abs(cents(row.amount)) ? '' : 'Aufteilung muss dem Bankbetrag entsprechen.';
}
export function choice(row: BankRow, rows: BankRow[], bills: Record<string,Bill>) {
  const d = row.draft;
  if (row.return_token && d.reversal) return {token:row.return_token, reviewed:d.reviewed, distinct:d.distinct,
    return_order:returnOrder(d.reversal)};
  return { token: row.token, reviewed: d.reviewed, distinct: d.distinct, manual: d.manual,
    parts: d.parts.map(p => {
      const bill = bills[p.id]!;
      return { id: p.id, version: bill.version, amount: decimal(cents(p.amount)), mode: mode(p,remaining(bill,rows,row)),
        discount_index: p.discount_index, reduction: p.reduction };
    }) };
}

export function samePayment(a:ReturnPayment,b:ReturnPayment) {
  return a.id === b.id && a.payment_id === b.payment_id;
}
export function newReturn(options:ReturnPayment[], row?:Movement): ReturnDraft {
  const signed = row ? cents(row.amount) : 0;
  const fee = row?.return_fee ? cents(row.return_fee) : row?.original_amount
    ? Math.max(0, Math.sign(signed)*cents(row.original_amount)-signed) : 0;
  const target = Math.abs(signed+fee);
  const matches = options.filter(p=>cents(p.amount)===target);
  const sum = options.reduce((total,p)=>total+cents(p.amount),0);
  const payments = !row ? options.length===1 ? [...options] : [] :
    sum===target ? [...options] : matches.length===1 ? matches : [];
  return {payments,undoDiscount:true,fee:decimal(fee),bookFee:fee>0,budgetId:null,authorization:'',reopen:true};
}
export function returnTotals(data:ReturnDraft, rows:BankRow[]=[], day='', position=0) {
  const invoices = [...new Map(data.payments.map(p=>[p.id,p])).values()];
  const amount = data.payments.reduce((total,p)=>total+cents(p.amount),0);
  // The server posts payments before returns on the same day, then follows file order.
  const prior = rows.filter(r=>r.draft.selected && (r.day<day || (r.day===day &&
    (!r.draft.reversal || r.position<position)))).sort((a,b)=>a.day.localeCompare(b.day) ||
      Number(!!a.draft.reversal)-Number(!!b.draft.reversal) || a.position-b.position);
  let discount = 0, outstanding = amount;
  for (const p of invoices) {
    let left = cents(p.outstanding);
    let activeDiscount = cents(p.discount);
    for (const r of prior) {
      const paid = r.draft.parts.find(part=>part.id===p.id);
      if (paid) left = paid.discount_index!==null ? 0 : left-cents(paid.amount);
      const back = r.draft.reversal;
      if (!back) continue;
      for (const returned of back.payments) {
        if (returned.id!==p.id) continue;
        left += cents(returned.amount);
        if (back.undoDiscount) {
          left += activeDiscount;
          activeDiscount = 0;
        }
      }
    }
    outstanding += Math.max(0,left);
    discount += activeDiscount;
  }
  if (data.undoDiscount) outstanding += discount;
  return {amount, discount, outstanding};
}
export function returnError(data:ReturnDraft, day:string, row?:Movement) {
  if (!data.payments.length) return 'Ursprüngliche Zahlung auswählen.';
  if (!day || data.payments.some(p=>day<p.day)) return 'Buchungstag der Rückgabe prüfen.';
  if (!data.reopen) return 'Zum Fortfahren die Wiedereröffnung bestätigen.';
  const {amount} = returnTotals(data);
  const fee = cents(data.fee);
  if (!(fee>=0)) return 'Bankgebühr prüfen.';
  if (row && ((row.original_amount && cents(row.original_amount)!==amount) ||
      (row.return_fee && cents(row.return_fee)!==fee) ||
      Math.sign(cents(row.amount))*amount-fee!==cents(row.amount))) return 'Zahlung und Gebühr müssen zum Bankbetrag passen.';
  if (fee && data.bookFee && !data.budgetId) return 'Budget für die Gebühr auswählen.';
  if (fee && data.bookFee && data.authorization.trim().length<5) return 'Buchungsgrundlage der Gebühr ergänzen.';
  return '';
}
export function returnOrder(data:ReturnDraft) {
  const book = cents(data.fee)>0 && data.bookFee;
  return {reopen:data.reopen, undo_discount:data.undoDiscount, fee:decimal(cents(data.fee)),
    fee_budget_id:book ? data.budgetId : null, authorization_reference:book ? data.authorization : '',
    parts:data.payments.map(({id,version,payment_id,amount})=>({id,version,payment_id,amount}))};
}

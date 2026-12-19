import { defaultThresholds, parseThreshold, thresholdLabel, validThresholds, type ProcessThresholds } from './processThresholds.ts';

export interface AmountRule {
  id:string; outgoing:boolean; amount:string; inclusive:boolean; inform:boolean; unit:number;
}
export interface Review {
  approvers?: number[]; board?: boolean; inform?: boolean;
  minimum?: string; maximum?: string; currency?: string; budgets?: number[]; units?: number[];
  per_budget?: boolean; mode?: 'any'|'two'|'all'; exclude_creator?: boolean; exclude_previous?: boolean;
  comment_required?: boolean; checklist?: string[]; reminder_days?: number; escalation_days?: number; clarification?: boolean;
}
export interface Step { id: string; description: string; action: string; role_ids: number[]; relations: string[]; review?: Review }
export interface Branch { key: string; name: string; steps: Step[] }
export interface ProcessPlan {
  disabled_limits?: string[]; amount_rules?: AmountRule[];
  policy_version?: number; title: string; note: string; branches: Branch[];
  incoming_required_fields?: string[]; thresholds?: ProcessThresholds; outgoing_thresholds?: ProcessThresholds;
  waiver_limit_eur?: string; bank_statement_closure?: boolean; bank_require_allocation?: boolean;
  treasury_limit?: boolean; elected_limit?: boolean; manual_separation?: boolean;
  conditional_fields?: { payment_method: string; kind: string; fields: string[] }[];
  first_reminder_days?: number; second_reminder_days?: number;
}
export interface Version {
  id: string; number: number; revision: number; state: string; document: ProcessPlan; editor_id: number; editor_name: string;
  modified_at: string; integrity_valid: boolean; attestation?: { signed_at: string; document_sha256: string; key_id: string };
}
export interface State {
  can_edit_process: boolean; can_edit_thresholds: boolean; can_delete_draft: boolean;
  incoming_fields: Record<string, string>; fixed_incoming_fields: Record<string, string>;
  revision: number; active: Version | null; draft: Version | null;
  history: { id: string; number: number; title: string; signed_at: string }[];
  roles: { id: number; code: string; name: string }[]; relations: Record<string, string>;
  board?: {id:number; name:string} | null;
  units: {id:number; name:string}[]; budgets: {id:number; name:string; year:number; voted:boolean}[];
  current_user_id: number; reauthenticated: boolean;
  legacy: { total: number; compatible_ids: string[]; incompatible_ids: string[]; more: boolean };
  late_reviews: string[];
}

export const optional = ['REMINDER_1_SENT','REMINDER_2_SENT','DUNNING'];
export const extra = (step:Step) => step.id.startsWith('REVIEW_');
export const outgoing = (key:string) => key.startsWith('OUTGOING_');
export const clone = <T>(value:T):T => JSON.parse(JSON.stringify(value));
export const newId = () => 'REVIEW_' + crypto.randomUUID().replaceAll('-', '').slice(0, 16);
export const limit = (plan:ProcessPlan, out=false) => (out && plan.outgoing_thresholds) || plan.thresholds || defaultThresholds;
export const enabled = (plan:ProcessPlan,out:boolean,kind:'info'|'approval') =>
  !plan.disabled_limits?.includes((out?'outgoing_':'incoming_')+kind);
export function setLimitEnabled(plan:ProcessPlan,out:boolean,kind:'info'|'approval',on:boolean) {
  const keys=new Set(plan.disabled_limits);
  for (const dir of !out && !plan.outgoing_thresholds?['incoming','outgoing']:[out?'outgoing':'incoming']) {
    const key=dir+'_'+kind;
    if (on) keys.delete(key);
    else keys.add(key);
  }
  if (keys.size) plan.disabled_limits=[...keys];
  else delete plan.disabled_limits;

  // Keep a valid value for reactivation. Clearing a field before removing it must not block saving.
  const values=out?plan.outgoing_thresholds:plan.thresholds;
  const field=kind==='info'?'leadership_information_eur_from':'leadership_approval_eur_above';
  if (!on && values && !parseThreshold(values[field])) values[field]=defaultThresholds[field];
}
export function reachable(plan:ProcessPlan,key:string) {
  if (key==='INCOMING_MEDIUM') return enabled(plan,false,'info');
  return !key.endsWith('_HIGH') || enabled(plan,outgoing(key),'approval');
}
export const lastSlot = (steps:Step[]) => {
  const pos = steps.findIndex(s => optional.includes(s.id));
  return pos < 0 ? steps.length - 1 : pos;
};
export function reorder(steps:Step[],id:string,index:number) {
  const pos=steps.findIndex(s=>s.id===id);
  if (pos<0 || !extra(steps[pos]!)) return steps;
  const list=steps.filter(s=>s.id!==id);
  const target=Math.min(lastSlot(list),Math.max(0,index-(pos<index?1:0)));
  list.splice(target,0,steps[pos]!);
  return list;
}
export function stage(step:Step) {
  return ({
    BUDGET_APPROVAL:'Budgetfreigabe', LEAD_APPROVAL:'Leitungsfreigabe', FOREIGN_REVIEW:'Erstprüfung',
    MARK_AS_PAID:'Zahlung bestätigen', SENT2CUSTOMER:'Prüfung und Versand', PROCESS_CLOSED:'Zahlungseingang',
    REMINDER_1_SENT:'Erste Erinnerung', REMINDER_2_SENT:'Zweite Erinnerung', DUNNING:'Mahnverfahren',
  } as Record<string,string>)[step.id] || step.description;
}
export function assignment(s:Step, state:State) {
  return [...s.role_ids.map(id => state.roles.find(r => r.id === id)?.name || 'Unbekannte Rolle'),
    ...s.relations.map(r => state.relations[r] || r),
    ...(s.review?.board?[state.board?.name || 'Oberstes Gremium']:[]),
    ...(s.review?.approvers || []).map(id=>state.units.find(u=>u.id===id)?.name || 'Einheit '+id)
  ].join(s.review?.mode === 'all' || s.review?.inform ? ' und ' : ' oder ') || 'Zuständigkeit fehlt';
}
export function describe(plan:ProcessPlan,b:Branch) {
  const t = limit(plan,outgoing(b.key));
  const l = thresholdLabel(t.leadership_information_eur_from) + ' €';
  const h = thresholdLabel(t.leadership_approval_eur_above) + ' €';
  const info=enabled(plan,outgoing(b.key),'info'), approval=enabled(plan,outgoing(b.key),'approval');
  const message=info?'Information ab '+l:'Keine Information';
  const base=approval?'Bis einschließlich '+h:'Alle EUR-Beträge';
  const cases: Record<string,[string,string,string]> = {
    INCOMING_LOW:[info?'Unter '+l:base,'Budget → Kasse','Keine'],
    INCOMING_MEDIUM:[approval?l+' bis '+h:'Ab '+l,'Budget → Kasse','Information'],
    INCOMING_HIGH:['Über '+h,'Budget → Leitung → Kasse','Freigabe'],
    INCOMING_FOREIGN:['Fremdwährung','Budget → Kasse','Keine EUR-Grenze'],
    OUTGOING_DIRECT:[base,'Versand → Zahlungseingang',message],
    OUTGOING_HIGH:['Über '+h,'Leitung → Versand → Zahlungseingang','Freigabe'],
    OUTGOING_TREASURY:['Durch Kasse erstellt · EUR','Kasse versendet → Zahlungseingang',approval && plan.treasury_limit?'Freigabe über '+h:'Direktversand'],
    OUTGOING_ELECTED:['Wahlamtsbudget · EUR','Versand → Zahlungseingang', (approval && plan.elected_limit?'Freigabe über '+h+' · ':'')+message],
    OUTGOING_FOREIGN:['Fremdwährung','Erstprüfung → Versand → Zahlungseingang','Zwei Personen'],
  };
  if (!reachable(plan,b.key)) return ['Inaktiv · '+b.name,'Wertgrenze entfernt','Schritte bleiben hinterlegt'] as [string,string,string];
  return cases[b.key] || [b.name, 'Historischer Ablauf', 'Siehe Schritte'] as [string,string,string];
}
export function summary(step:Step,state:State) {
  const r = step.review || {};
  const labels = [
    r.inform && 'Nur E-Mail', r.board && 'Oberstes Gremium',
    r.minimum && 'ab '+r.minimum, r.maximum && 'bis '+r.maximum, r.currency,
    ...((r.budgets || []).map(i=>state.budgets.find(b=>b.id===i)?.name || 'Budget '+i)),
    ...((r.units || []).map(i=>state.units.find(u=>u.id===i)?.name || 'Einheit '+i)),
    r.per_budget && 'je Budget',r.mode==='two' && 'zwei Personen',r.mode==='all' && 'alle Stellen',
    r.exclude_creator && 'ohne Ersteller',r.exclude_previous && 'ohne bisherige Prüfer',
    r.comment_required && 'Kommentar erforderlich',r.clarification && 'Rückfrage möglich',
    ...(r.checklist || []),r.reminder_days && 'Erinnerung nach '+r.reminder_days+' Arbeitstagen',
    r.escalation_days && 'Eskalation nach weiteren '+r.escalation_days+' Arbeitstagen',
  ];
  return labels.filter(Boolean).join(' · ');
}

// Preserve absent historical switches, including the third state of bank_statement_closure.
export function prepare(input:ProcessPlan):ProcessPlan {
  const doc = clone(input);
  for (const rule of doc.amount_rules || []) {
    const amount=parseThreshold(rule.amount,true);
    if (!amount || !rule.unit) throw Error('Bitte zu jeder zusätzlichen Wertgrenze einen Betrag und eine Einheit auswählen.');
    rule.amount=amount;
  }
  let extended = ['amount_rules','disabled_limits','outgoing_thresholds','treasury_limit','elected_limit','manual_separation',
    'conditional_fields','first_reminder_days','second_reminder_days'].some(key => key in doc);
  for (const key of ['thresholds','outgoing_thresholds'] as const) {
    const t = doc[key];
    if (!t) continue;
    const out=key==='outgoing_thresholds';
    const valid = validThresholds(t, enabled(doc,out,'info') && enabled(doc,out,'approval'));
    if (!valid) throw Error('Die Informationsgrenze muss positiv und kleiner als die Freigabegrenze sein. Maximal zwei Nachkommastellen.');
    if (Object.values(t).some(v => v.includes(','))) doc[key] = valid;
  }
  if (doc.waiver_limit_eur !== undefined) {
    const value = parseThreshold(doc.waiver_limit_eur,true);
    if (!value) throw Error('Verzichtsgrenze ab 0 € mit höchstens zwei Nachkommastellen eingeben.');
    if (doc.waiver_limit_eur.includes(',')) doc.waiver_limit_eur = value;
  }
  for (const b of doc.branches) for (const step of b.steps) {
    if (!step.role_ids.length && !step.relations.length && !step.review?.board && !step.review?.approvers?.length) throw Error(b.name+' · Bitte eine Zuständigkeit auswählen.');
    const r = step.review;
    if (!r) continue;
    extended = true;
    for (const key of ['minimum','maximum'] as const) {
      if (!r[key]) { Reflect.deleteProperty(r,key); continue; }
      const parsed = parseThreshold(r[key],true);
      if (!parsed) throw Error('Bitte die Betragsbedingung bei „'+step.description+'“ prüfen.');
      if (r[key].includes(',')) r[key] = parsed;
    }
  }
  if (extended) doc.policy_version = 4;
  return doc;
}

export function changes(old:ProcessPlan|null, plan:ProcessPlan, state:State) {
  if (!old) return ['Erste Freigabe mit '+plan.branches.length+' Rechnungsfällen.'];
  const rows:string[] = [];
  const labels:Record<string,string> = {
    disabled_limits:'Deaktivierte Grenzen',amount_rules:'Zusätzliche Wertgrenzen',
    title:'Name',note:'Änderungsnotiz',policy_version:'Regelstand',incoming_required_fields:'Pflichtfelder',
    thresholds:'Wertgrenzen',outgoing_thresholds:'Eigene Ausgangsgrenzen',waiver_limit_eur:'Verzicht bis EUR',
    bank_statement_closure:'Abschluss mit Kontonachweis',bank_require_allocation:'Zuordnung bei allen Importen',
    manual_separation:'Strikte Personentrennung',conditional_fields:'Bedingte Pflichtfelder',
    treasury_limit:'Kasse mit Freigabegrenze',elected_limit:'Wahlamt mit Freigabegrenze',
    first_reminder_days:'Erste Erinnerung ab Fälligkeit in Tagen',second_reminder_days:'Mindestabstand in Tagen',
  };
  function format(doc:ProcessPlan,k:keyof ProcessPlan):string {
    const v = doc[k];
    if (v == null) return 'Bisherige Standardregel';
    if (k==='disabled_limits') return doc.disabled_limits!.map(key=>
      (key.startsWith('out')?'Ausgang':'Eingang')+' · '+(key.endsWith('info')?'Information':'Freigabe')).join(', ') || 'keine';
    if (k==='amount_rules') return doc.amount_rules!.map(r=>[r.outgoing?'Ausgang':'Eingang',
      (r.inclusive?'ab ':'über ')+r.amount+' €',r.inform?'E-Mail':'Freigabe',state.units.find(u=>u.id===r.unit)?.name || r.unit].join(' · ')).join(' / ') || 'keine';
    if (k==='thresholds' || k==='outgoing_thresholds') {
      const t = doc[k]!;
      return 'ab '+t.leadership_information_eur_from+' € und über '+t.leadership_approval_eur_above+' €';
    }
    const names = (fields:string[]) => fields.map(f=>state.incoming_fields[f]).join(', ') || 'keine';
    if (k==='incoming_required_fields') return names(doc.incoming_required_fields!);
    if (k==='conditional_fields') return doc.conditional_fields!.map(c=>[
      ({any:'alle',invoice:'Rechnung',credit:'Lieferantengutschrift',self_billed:'Eigene Gutschrift'} as Record<string,string>)[c.kind],
      c.payment_method==='transfer'?'Überweisung':c.payment_method==='direct_debit'?'Lastschrift':'jede Zahlungsart', names(c.fields)].join(' · ')).join(' / ') || 'keine';
    return typeof v === 'boolean' ? (v?'Ja':'Nein') : String(v) || 'leer';
  }
  for (const k of Object.keys(labels) as (keyof ProcessPlan)[]) {
    if (JSON.stringify(old[k])!==JSON.stringify(plan[k])) rows.push(labels[k]+' · '+format(old,k)+' → '+format(plan,k));
  }
  for (const b of plan.branches) {
    const before = old.branches.find(v => v.key===b.key);
    const prefix = (outgoing(b.key)?'Ausgang':'Eingang')+' · '+describe(plan,b)[0]+' · ';
    if (!before) { rows.push(prefix+'Neuer Ablauf'); continue; }
    const text = (step:Step) => [step.description,step.action,assignment(step,state),summary(step,state)].filter(Boolean).join(' · ');
    for (const s of before.steps) if (!b.steps.some(step=>step.id===s.id)) rows.push(prefix+'Entfernt · '+text(s));
    b.steps.forEach((s,i)=>{
      const index = before.steps.findIndex(step=>step.id===s.id);
      if (index<0) rows.push(prefix+'Neu an Position '+(i+1)+' · '+text(s));
      else if (text(before.steps[index]!)!==text(s)) rows.push(prefix+text(before.steps[index]!)+' → '+text(s));
      else if (extra(s) && index!==i) rows.push(prefix+s.description+' · Position '+(index+1)+' → '+(i+1));
    });
    if (describe(old,b)[0]!==describe(plan,b)[0]) rows.push(prefix+'Bisher '+describe(old,b)[0]+
      (b.steps.some(extra)?' · Betroffene Zusatzprüfungen · '+b.steps.filter(extra).map(stage).join(', '):''));
  }
  return rows.length?rows:['Inhalt unverändert.'];
}

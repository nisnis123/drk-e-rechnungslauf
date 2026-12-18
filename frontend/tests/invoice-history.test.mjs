import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { renderToString } from '@vue/server-renderer';
import * as vue from 'vue';
import ts from 'typescript';

const require = createRequire(import.meta.url);
const flush = async () => { await new Promise(setImmediate); await vue.nextTick(); };
function build(fetcher, inline = true, ssr = false) {
  const cache = new Map();
  function load(file) {
    if (cache.has(file.href)) return cache.get(file.href);
    const text = readFileSync(file, 'utf8');
    const source = file.pathname.endsWith('.vue') ? compileScript(parse(text).descriptor, { id:file.pathname, inlineTemplate:inline }).content : text;
    const module = {};
    const code = ts.transpileModule(source, { compilerOptions:{ module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ESNext } }).outputText;
    function resolve(name) {
      if (name === 'vue') return ssr ? {...vue,onMounted:callback=>vue.onServerPrefetch(async()=>{callback();await flush();})} : vue;
      if (name.startsWith('~/') || name.startsWith('.')) {
        const path = name.startsWith('~/') ? new URL('../'+name.slice(2),import.meta.url) : new URL(name,file);
        if (!path.pathname.endsWith('.vue') && !path.pathname.endsWith('.ts')) path.pathname += '.ts';
        return load(path);
      }
      return require(name);
    }
    new Function('require','exports','$fetch',code)(resolve,module,fetcher);
    cache.set(file.href,module);
    return module;
  }
  return {history:load(new URL('../components/rechnungen/InvoiceHistory.vue',import.meta.url)).default,
    entries:load(new URL('../components/rechnungen/InvoiceHistoryEntries.vue',import.meta.url)).default,
    utils:load(new URL('../utils/invoiceHistory.ts',import.meta.url))};
}
function entry(id, extra = {}) {
  return {id,actor_id:1,actor_name:'Budgetverantwortung',actor_name_source:'snapshot',
    action:'workflow.BUDGET_APPROVAL',created_at:'2026-11-21T12:00:00Z',changes:[],
    data:{version:id,amount:'10.00',currency:'EUR',status:'PAID'},...extra};
}
test('payment changes show the system correction and both payment methods in German', () => {
  const { utils } = build();
  const event = entry(3, {action:'payment.method_migrated'});
  assert.match(utils.historyTitle(event), /Skonto automatisch korrigiert/);
  assert.equal(utils.historyTitle(entry(4, {action:'payment.method_changed'})), 'Zahlungsart geändert');
  assert.equal(utils.historyValue('payment_method', 'direct_debit', event), 'Lastschrift');
  assert.equal(utils.historyValue('payment_method', 'transfer', event), 'Überweisung');
});
async function render(events) {
  const calls=[];
  const {history}=build(async(url,options)=>{calls.push({url,...options.query});return {items:events,next_before:null};},true,true);
  const app=vue.createSSRApp(history,{invoiceId:7});
  app.component('AppIcon',{render:()=>vue.h('svg')});
  return {html:await renderToString(app),calls};
}
const renderer=vue.createRenderer({createComment:()=>({}),insert(){},remove(){},parentNode:()=>null,nextSibling:()=>null});
function mount(t,fetcher) {
  const {history}=build(fetcher,false);
  const invoiceId=vue.ref(7),child=vue.ref();
  const component={...history,render:()=>null};
  const app=renderer.createApp({setup:()=>()=>vue.h(component,{invoiceId:invoiceId.value,ref:child})});
  app.mount({});t.after(()=>app.unmount());
  return {state:child.value.$.setupState,invoiceId};
}

test('chronicle renders only the two latest events and leaves older history collapsed',async()=>{
  const {html,calls}=await render([entry(5),entry(4),entry(3,{actor_name:'Darf erst aufgeklappt erscheinen'})]);
  assert.equal((html.match(/class="history-event"/g)||[]).length,2);
  assert.match(html,/data-event-id="5"/);assert.match(html,/data-event-id="4"/);
  assert.doesNotMatch(html,/data-event-id="3"|Darf erst aufgeklappt erscheinen/);
  assert.match(html,/<details class="history-older">/);
  assert.match(html,/Ältere Änderungen anzeigen/);
  assert.deepEqual(calls,[{url:'/api/v1/invoices/7/history',limit:3}]);
});
test('zero, one or exactly two events do not offer an empty older-history section',async()=>{
  for(const count of [0,1,2]){
    const {html}=await render(Array.from({length:count},(_,i)=>entry(count-i)));
    assert.equal((html.match(/class="history-event"/g)||[]).length,count);
    assert.doesNotMatch(html,/history-older/);
    if(!count)assert.match(html,/Noch keine Einträge/);
  }
});
test('action comments stay escaped and attached to their person and version',async()=>{
  const {html}=await render([entry(2,{actor_name:'Budgetverantwortung <img>',actor_name_source:'current_profile',
    data:{version:2,action_comment:'Geprüft.\n<img src=x onerror=alert(1)>'}})]);
  assert.match(html,/Budgetverantwortung &lt;img&gt;/);assert.match(html,/heutiger Profilname/);
  assert.match(html,/Belegversion 2/);assert.match(html,/class="history-comment"/);
  assert.match(html,/Geprüft\.\n&lt;img src=x onerror=alert\(1\)&gt;/);assert.doesNotMatch(html,/<img/);
});
test('opening older history loads the next cursor once; collapsing and reopening preserve the two latest events',async t=>{
  const calls=[];
  const {state}=mount(t,async(url,options)=>{
    calls.push({url,...options.query});
    return calls.length===1?{items:[entry(5),entry(4),entry(3)],next_before:3}:{items:[entry(2),entry(1)],next_before:null};
  });
  await flush();assert.equal(calls.length,1);assert.deepEqual(state.recentEvents.map(e=>e.id),[5,4]);
  state.toggleOlder({target:{open:true}});await flush();
  assert.deepEqual(calls[1],{url:'/api/v1/invoices/7/history',limit:20,before:3});
  assert.deepEqual(state.olderEvents.map(e=>e.id),[3,2,1]);assert.equal(state.nextBefore,null);
  state.toggleOlder({target:{open:false}});assert.equal(state.olderOpen,false);
  state.toggleOlder({target:{open:true}});await flush();assert.equal(calls.length,2);
  assert.deepEqual(state.recentEvents.map(e=>e.id),[5,4]);
});
test('failed older-history loads keep recent entries and can be retried without duplicates',async t=>{
  let calls=0;
  const {state}=mount(t,async()=>{
    calls++;
    if(calls===1)return {items:[entry(5),entry(4),entry(3)],next_before:3};
    if(calls===2)throw Error('offline');
    return {items:[entry(3),entry(2),entry(1)],next_before:null};
  });
  await flush();state.toggleOlder({target:{open:true}});await flush();
  assert.match(state.error,/Ältere Einträge/);assert.deepEqual(state.recentEvents.map(e=>e.id),[5,4]);
  await state.load(true);assert.equal(state.error,'');
  assert.deepEqual(state.events.map(e=>e.id),[5,4,3,2,1]);
});
test('a late response from another invoice cannot enter the current chronicle',async t=>{
  const pending=[];
  const {state,invoiceId}=mount(t,(url)=>new Promise(resolve=>pending.push({url,resolve})));
  assert.equal(pending.length,1);invoiceId.value=8;await flush();assert.equal(pending.length,2);
  pending[1].resolve({items:[entry(80)],next_before:null});await flush();
  pending[0].resolve({items:[entry(70)],next_before:null});await flush();
  assert.deepEqual(state.events.map(e=>e.id),[80]);assert.equal(state.busy,false);assert.equal(state.olderOpen,false);
});
test('local calendar groups and times handle legacy UTC timestamps and midnight correctly',()=>{
  const {utils}=build(()=>{});
  const events=[entry(3,{created_at:'2026-11-20T23:30:00'}),entry(2,{created_at:'2026-11-20T23:00:00Z'}),entry(1,{created_at:'2026-11-20T22:50:00Z'})];
  const groups=utils.historyGroups(events,'Europe/Berlin');
  assert.deepEqual(groups.map(g=>g.events.map(e=>e.id)),[[3,2],[1]]);
  assert.equal(groups[0].label,'21. November 2026');
  assert.equal(utils.historyTime(events[0].created_at,'Europe/Berlin'),'00:30:00');
});
test('before/after values keep currency, calendar dates, booleans and custom review labels readable',()=>{
  const {utils}=build(()=>{}), event=entry(1,{data:{currency:'CHF'}});
  assert.equal(utils.historyValue('amount','1234.50',event),'1.234,50 CHF');
  assert.equal(utils.historyValue('due_date','2026-11-30T00:00:00Z',event),'30.11.2026');
  assert.equal(utils.historyValue('is_archived',false,event),'Nein');
  assert.equal(utils.historyTitle(entry(1,{action:'workflow.REVIEW_abc'})),'Zusätzliche Prüfung bestätigt');
  assert.equal(utils.historyValue('budget_id',null,event),'–');
  event.changes=[{field:'currency',before:'USD',after:'CHF'}];
  assert.equal(utils.historyValue('amount','1234.50',event,'before'),'1.234,50 USD');
  assert.equal(utils.historyValue('amount','1234.50',event,'after'),'1.234,50 CHF');
});
test('routing, original corrections, source review and saved invoice facts remain available in event details',async()=>{
  const event=entry(2,{action:'invoice.reassigned',changes:[{field:'amount',label:'Bruttobetrag',before:'10.00',after:'12.00'}],
    data:{version:2,amount:'12.00',currency:'EUR',invoice_number:'DEMO-42',budget_id:7,status:'PAID',
      routing:{reason:'Anderes Materialbudget.',from_budget_id:6,to_budget_id:7,previous_workflow:[{position:1,description:'Budgetprüfung',completed:true,completed_by_name:'Historische Prüferin',completed_at:'2026-11-20T12:00:00Z'}]},
      document_data:{source_change:{from_filename:'Scan.pdf',to_filename:'Original.pdf',reason:'Vollständiges Original.'},
        review_reason:'Mit dem Original abgeglichen.',corrections:{amount:{original:'10.00',value:'12.00'}}}}});
  const {html}=await render([event]);
  for(const text of ['Vorher','Nachher','12,00 EUR','Anderes Materialbudget.','Historische Prüferin','Diese Schritte zählen nicht als Freigabe',
    'Scan.pdf','Original.pdf','Mit dem Original abgeglichen.','Angaben gegenüber dem Original geändert','DEMO-42','Gespeicherter Rechnungsstand'])assert.ok(html.includes(text),text);
});

test('preview and return to draft never imply delivery or a change of budget', async () => {
  const {html} = await render([entry(3,{action:'invoice.returned_to_draft',data:{version:3,routing:{
    withdrawn_mail_id:'test-mail',previous_workflow:[{position:1,description:'Leitung',completed:true,completed_by_name:'Testleitung'}]}}}),
    entry(2,{action:'invoice.dispatch_prepared'})]);
  assert.match(html,/Versandvorschau erstellt/);
  assert.match(html,/Rechnung in den Entwurf zurückgesetzt/);
  assert.match(html,/wartende E-Mail wurde zurückgezogen/);
  assert.match(html,/Testleitung/);
  assert.doesNotMatch(html,/Bisheriges Budget|Endgültige Versanddokumente/);
});

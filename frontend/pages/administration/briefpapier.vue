<script setup lang="ts">
import { documentError } from '~/services/outgoingDocument';
import { fontFamilies, type FormattedText, type FontFamily } from '~/utils/letterheadText';
definePageMeta({ middleware: ['auth'] });
type Box = { x:number; y:number; width:number; height:number };
type TextField = Box & FormattedText & { font_size:number; font_family:FontFamily; align:'left'|'center'|'right'; line_spacing:number };
type PageLayout = { body:Box; fields:TextField[]; clear:Box[] };
type PageKey = 'first' | 'following';
type State = { revision:number; name:string; layout:Record<PageKey, PageLayout> & { body_font_family:FontFamily }; first_image:boolean; following_image:boolean; preview_revision:number|null; active:{revision:number;name:string}|null; placeholders:Record<string,string> };
const config = ref<State>();
const page = ref<PageKey>('first');
const selected = ref('body');
const busy = ref(false), dirty = ref(false), error = ref(''), notice = ref(''), previewUrl = ref('');
const confirmed = ref(false), showClears = ref(true);
const stage = ref<SVGSVGElement>();
const fileInput = ref<HTMLInputElement>();
const base = '/api/v1/admin/letterhead';
const sheet = computed(() => config.value?.layout[page.value]);
const areas = computed(() => sheet.value ? [
  ...sheet.value.clear.map((box,i) => ({id:`clear-${i}`,label:`Bereinigen ${i+1}`,kind:'clear',box})),
  {id:'body',label:'Rechnungsbereich',kind:'body',box:sheet.value.body},
  ...sheet.value.fields.map((box,i) => ({id:`field-${i}`,label:fieldLabel(box,i),kind:'field',box})),
] : []);
function fieldLabel(box:TextField,index:number) { const key=box.text.match(/\{\{\s*([a-z]+)\s*\}\}/)?.[1]; return (key && config.value?.placeholders[key]) || `Textfeld ${index+1}`; }
const current = computed(() => areas.value.find(a => a.id === selected.value));
const textField = computed(() => current.value?.kind === 'field' ? current.value.box as TextField : null);
const formattedText = computed(() => ({ text: textField.value?.text ?? '', runs: textField.value?.runs ?? null }));
function editText(value: FormattedText) { if (textField.value) { Object.assign(textField.value, value); change(); } }
const invalidText = computed(() => (['first', 'following'] as const).some(page => config.value?.layout[page].fields.some(field => !field.text || field.text.length > 1800 || (field.runs?.length ?? 0) > 256)));
const imageUrl = computed(() => config.value?.[`${page.value}_image`] ? `${base}/image/${page.value}?revision=${config.value.revision}` : null);
function change() { dirty.value=true; confirmed.value=false; }
function clearPreview() { if (previewUrl.value) URL.revokeObjectURL(previewUrl.value); previewUrl.value=''; confirmed.value=false; }
function replace(value:State) { config.value=value; dirty.value=false; selected.value='body'; clearPreview(); }
async function task(action:()=>Promise<void>) {
  busy.value=true; error.value=''; notice.value='';
  try { await action(); } catch(e) {
    const data=(e as {data?:unknown})?.data;
    if (data instanceof Blob) {
      try { error.value=documentError({data:JSON.parse(await data.text())}); } catch { error.value='Die PDF-Vorschau konnte nicht erstellt werden. Bitte die Bereiche prüfen und erneut versuchen.'; }
    } else error.value=documentError(e);
    error.value=error.value.replace(/layout → first/g,'Erste Seite').replace(/layout → following/g,'Folgeseiten').replace(/ → fields → (\d+)/g,(_,n)=>` → Textfeld ${Number(n)+1}`).replace(/ → body/g,' → Rechnungsbereich');
  }
  finally { busy.value=false; }
}
async function load() { await task(async()=>{replace(await $fetch<State>(base));}); }
async function saveDraft() {
  if (!config.value) return;
  const value=await $fetch<State>(base,{method:'PUT',body:{revision:config.value.revision,name:config.value.name,layout:config.value.layout}});
  replace(value); notice.value='Entwurf gespeichert. Die aktive Vorlage bleibt bis zur Aktivierung erhalten.';
}
async function upload(event:Event) {
  const file=(event.target as HTMLInputElement).files?.[0];
  if (!file || !config.value) return;
  if (file.size>10*1024*1024) { error.value='Das PDF darf höchstens 10 MiB groß sein.'; return; }
  await task(async()=>{
    if (dirty.value) await saveDraft();
    const form=new FormData(); form.append('file',file);
    replace(await $fetch<State>(`${base}/source?revision=${config.value!.revision}`,{method:'POST',body:form}));
    notice.value='Briefpapier importiert. Bitte Bereinigungsflächen, Textfelder und beide Seitentypen prüfen. Bei einer einseitigen Vorlage bleibt der Hintergrund der Folgeseiten leer.';
  });
  if (fileInput.value) fileInput.value.value='';
}
async function removeSource() {
  await task(async()=>{
    if (dirty.value) await saveDraft();
    replace(await $fetch<State>(`${base}/source?revision=${config.value!.revision}`,{method:'DELETE'}));
    notice.value='Der Entwurf verwendet jetzt leere Seiten. Die aktive Vorlage ist unverändert.';
  });
}
async function preview() {
  await task(async()=>{
    if (dirty.value || !config.value) await saveDraft();
    clearPreview();
    const pdf=await $fetch<Blob>(`${base}/preview`,{method:'POST',body:{revision:config.value!.revision},responseType:'blob'});
    previewUrl.value=URL.createObjectURL(pdf);
    config.value!.preview_revision=config.value!.revision;
    notice.value='Musterrechnung erzeugt. Bitte auch Folgeseiten, Seitenzahlen, Randspalte und lange Positionen kontrollieren.';
  });
}
async function publish(enabled:boolean) {
  await task(async()=>{
    replace(await $fetch<State>(`${base}/publish`,{method:'POST',body:{revision:config.value!.revision,enabled}}));
    notice.value=enabled ? 'Briefpapier aktiviert. Neue und neu erzeugte Rechnungen verwenden diese Vorlage.' : 'Briefpapier deaktiviert. Neue Rechnungen verwenden das neutrale Standardlayout.';
  });
}
function add(kind:'field'|'clear') {
  if (!sheet.value) return;
  const list=kind==='field'?sheet.value.fields:sheet.value.clear;
  if (list.length>=12) return;
  if (kind==='field') sheet.value.fields.push({x:23,y:10,width:100,height:12,text:'{{rechnungsnummer}}',font_size:8,font_family:'sans',align:'left',line_spacing:1.35});
  else sheet.value.clear.push({x:20,y:20,width:60,height:20});
  selected.value=`${kind}-${list.length-1}`; change();
}
function remove() {
  if (!current.value || current.value.kind==='body' || !sheet.value) return;
  const index=Number(selected.value.split('-')[1]);
  if(current.value.kind==='field') sheet.value.fields.splice(index,1); else sheet.value.clear.splice(index,1);
  selected.value='body'; change();
}
function areaStyle(box:Box) { return {left:`${box.x/210*100}%`,top:`${box.y/297*100}%`,width:`${box.width/210*100}%`,height:`${box.height/297*100}%`}; }
let drag: {id:string; x:number;y:number; box:Box; resize:boolean}|null=null;
function start(event:PointerEvent,id:string,resize=false) {
  if (busy.value || !event.isPrimary) return;
  selected.value=id;
  const area=areas.value.find(a=>a.id===id);
  if (!area || !stage.value) return;
  event.preventDefault();
  stage.value.setPointerCapture(event.pointerId);
  drag={id,x:event.clientX,y:event.clientY,box:{...area.box},resize};
}
function keyboard(event:KeyboardEvent,id:string) {
  if (busy.value || !['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)) return;
  event.preventDefault(); selected.value=id;
  const area=areas.value.find(a=>a.id===id); if (!area) return;
  const dx=event.key==='ArrowLeft'?-1:event.key==='ArrowRight'?1:0;
  const dy=event.key==='ArrowUp'?-1:event.key==='ArrowDown'?1:0;
  const box=area.box;
  if (event.shiftKey) {
    const min=area.kind==='body'?120:3;
    box.width=Math.min(210-box.x,Math.max(min,box.width+dx));
    box.height=Math.min(297-box.y,Math.max(min,box.height+dy));
  } else {
    box.x=Math.min(210-box.width,Math.max(0,box.x+dx));
    box.y=Math.min(297-box.height,Math.max(0,box.y+dy));
  }
  change();
}
function move(event:PointerEvent) {
  if (!drag || !stage.value) return;
  const rect=stage.value.getBoundingClientRect();
  const area=areas.value.find(a=>a.id===drag!.id); if (!area) return;
  const dx=(event.clientX-drag.x)/rect.width*210,dy=(event.clientY-drag.y)/rect.height*297;
  const round=(n:number)=>Math.round(n*10)/10;
  if (drag.resize) {
    const min=area.kind==='body'?120:3;
    area.box.width=round(Math.min(210-area.box.x,Math.max(min,drag.box.width+dx)));
    area.box.height=round(Math.min(297-area.box.y,Math.max(min,drag.box.height+dy)));
  } else {
    area.box.x=round(Math.max(0,Math.min(210-drag.box.width,drag.box.x+dx)));
    area.box.y=round(Math.max(0,Math.min(297-drag.box.height,drag.box.y+dy)));
  }
  change();
}
watch(page,()=>{selected.value='body';drag=null;});
onMounted(load); onBeforeUnmount(clearPreview);
</script>

<template>
  <div class="workspace-page letterhead-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Vereinsweite PDF-Gestaltung</p><h1 class="page-title">Briefpapier für Rechnungen</h1></div>
      <template #description><p class="page-description">PDF hochladen, Schreibbereiche festlegen und Platzhalter positionieren. Für Admin und Kassier.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="load">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <template v-if="config">
      <section class="surface-card setup-card">
        <div class="status"><strong>{{ config.active ? `Aktiv: ${config.active.name} · Version ${config.active.revision}` : 'Aktiv: neutrales Standardlayout' }}</strong><span>Entwurf · Version {{ config.revision }}{{ dirty ? ' · ungespeichert' : '' }}</span></div>
        <details><summary>So richten Sie Ihr Briefpapier ein</summary><ol><li>Laden Sie ein PDF mit ein oder zwei A4-Seiten im Hochformat hoch: erste Seite, danach Folgeseite. Maximal 10 MiB, ohne Passwort oder interaktive Formularfelder.</li><li>Die Vorlage wird als Briefpapier verwendet. Aufgedruckte Texte bleiben sichtbar. Entfernen Sie Beispielinhalte und veraltete Kontodaten mit den orange markierten Bereinigungsflächen. Vorbelegt ist eine Aufteilung mit DRK-Randspalte.</li><li>Verschieben oder vergrößern Sie den blauen Rechnungsbereich und die grünen Textfelder. Alle Maße beziehen sich auf die linke obere Ecke in Millimetern. Die Tabellenbreite richtet sich nach dem schmaleren Rechnungsbereich beider Seiten.</li><li>Fügen Sie Platzhalter aus der Liste ein. Sie werden aus den geprüften Rechnungsdaten gefüllt. Platzhalter sind Felder in diesem Editor; im hochgeladenen PDF werden keine Wörter automatisch ersetzt.</li><li>Erzeugen Sie eine Musterrechnung, kontrollieren Sie alle Seiten und aktivieren Sie die Vorlage. Gespeicherte Rechnungsdateien bleiben erhalten. Alte Vorschauen und offene Rechnungserfassungen müssen nach der Aktivierung neu geladen werden.</li></ol></details>
        <div class="setup-grid"><label class="form-field">Name der Vorlage<input v-model="config.name" :disabled="busy" maxlength="100" @input="change"></label><label class="form-field">Briefpapier als PDF<input ref="fileInput" type="file" accept="application/pdf,.pdf" :disabled="busy" @change="upload"></label></div>
        <div class="actions"><button v-if="config.first_image" class="secondary-button" :disabled="busy" @click="removeSource">Hintergrund im Entwurf entfernen</button><button v-if="config.active" class="secondary-button" :disabled="busy || dirty" @click="publish(false)">Neutrales Layout verwenden</button></div>
      </section>
      <div class="tabs page-tabs" role="group" aria-label="Seitentyp"><button class="secondary-button" :aria-pressed="page==='first'" @click="page='first'">Erste Seite</button><button class="secondary-button" :aria-pressed="page==='following'" @click="page='following'">Folgeseiten</button></div>
      <div class="editor-grid">
        <section class="surface-card canvas-card" aria-label="Grafischer Vorlageneditor">
          <label class="toggle"><input v-model="showClears" type="checkbox"> Bereinigungsflächen anzeigen</label>
          <div class="paper">
            <img v-if="imageUrl" :src="imageUrl" alt="Hochgeladenes Briefpapier" draggable="false">
            <div v-for="(area,i) in sheet?.clear" :key="i" class="whiteout" :style="areaStyle(area)" />
            <svg ref="stage" class="overlay" role="group" viewBox="0 0 210 297" aria-label="Seitenlayout; alternativ die Bereichsauswahl und Maße rechts verwenden" @pointermove="move" @pointerup="drag=null" @pointercancel="drag=null" @lostpointercapture="drag=null">
              <g v-for="area in areas.filter(a=>a.kind!=='clear'||showClears)" :key="area.id" :class="['area',area.kind,{selected:selected===area.id}]" role="button" tabindex="0" :aria-label="area.label+' positionieren'" :aria-pressed="selected===area.id" @keydown="keyboard($event,area.id)" @focus="selected=area.id" @pointerdown.stop="start($event,area.id)">
                <rect :x="area.box.x" :y="area.box.y" :width="area.box.width" :height="area.box.height" />
                <text v-if="area.kind!=='clear' || selected===area.id" :x="area.box.x+1.5" :y="area.box.y+4">{{ area.label }}</text>
                <rect v-if="selected===area.id" class="resize" :x="area.box.x+area.box.width-3" :y="area.box.y+area.box.height-3" width="3" height="3" @pointerdown.stop="start($event,area.id,true)" />
              </g>
            </svg>
          </div>
          <p class="subtle">Blau: Rechnungsinhalt · Grün: Textfelder · Orange: Bereinigung. A4 · 210 × 297 mm. Pfeiltasten verschieben den gewählten Bereich um 1 mm; Umschalt + Pfeiltasten ändern die Größe.</p>
        </section>
        <section class="surface-card controls-card">
          <h2 class="section-title">Bereiche bearbeiten</h2>
          <fieldset :disabled="busy">
            <label class="form-field">Bereich auswählen<select v-model="selected"><option v-for="area in areas" :key="area.id" :value="area.id">{{ area.label }}</option></select></label>
            <div v-if="current" class="dimensions">
              <label class="form-field">Links (mm)<input v-model.number="current.box.x" type="number" min="0" max="205" step="0.1" @input="change"></label>
              <label class="form-field">Oben (mm)<input v-model.number="current.box.y" type="number" min="0" max="292" step="0.1" @input="change"></label>
              <label class="form-field">Breite (mm)<input v-model.number="current.box.width" type="number" :min="current.kind==='body'?120:3" max="210" step="0.1" @input="change"></label>
              <label class="form-field">Höhe (mm)<input v-model.number="current.box.height" type="number" :min="current.kind==='body'?120:3" max="297" step="0.1" @input="change"></label>
            </div>
            <template v-if="current?.kind==='body'">
              <label class="form-field">Schriftart im Rechnungsbereich<select v-model="config.layout.body_font_family" aria-describedby="body-font-hint" @change="change"><option v-for="font in fontFamilies" :key="font.value" :value="font.value">{{ font.label }}</option></select></label>
              <p id="body-font-hint" class="subtle">Gilt für den gesamten Rechnungsinhalt: Überschrift, Angaben, Positionen und Summen – auf der ersten Seite und allen Folgeseiten. Freie Textfelder behalten ihre eigene Schrift.</p>
              <p class="subtle">Empfohlene Mindestgröße: 120 × 120 mm. Rechnungstabellen werden bei Bedarf auf Folgeseiten fortgesetzt. Nach einer Schriftänderung bitte die Musterrechnung erneut prüfen.</p>
            </template>
            <p v-if="current?.kind==='clear'" class="subtle">Dieser Teil des Hintergrundbilds wird weiß. Der Beispielinhalt wird vor dem Einbetten entfernt; neu eingefügte Texte bleiben sichtbar.</p>
            <template v-if="textField">
              <AdminLetterheadTextEditor :key="`${page}-${selected}`" :model-value="formattedText" :placeholders="config.placeholders" :disabled="busy" :align="textField.align" :line-spacing="textField.line_spacing" :font-family="textField.font_family" :font-size="textField.font_size" @update:model-value="editText" />
              <details><summary>Feldstandard</summary><p class="subtle">Gilt für Text ohne eigene Schriftformatierung.</p><div class="dimensions">
                <label class="form-field">Standardschrift<select v-model="textField.font_family" @change="change"><option v-for="font in fontFamilies" :key="font.value" :value="font.value">{{ font.label }}</option></select></label>
                <label class="form-field">Standardgröße (pt)<input v-model.number="textField.font_size" type="number" min="6" max="18" step="0.5" @input="change"></label>
              </div></details>
              <div class="dimensions">
                <label class="form-field">Ausrichtung<select v-model="textField.align" @change="change"><option value="left">Linksbündig</option><option value="center">Zentriert</option><option value="right">Rechtsbündig</option></select></label>
                <label class="form-field">Zeilenabstand<select v-model.number="textField.line_spacing" @change="change"><option :value="1">Einfach</option><option :value="1.15">1,15-fach</option><option :value="1.35">1,35-fach (Standard)</option><option :value="1.5">1,5-fach</option><option :value="2">Doppelt</option></select></label>
              </div>
              <p v-if="!textField.text" class="error-box" role="alert">Bitte Text eingeben oder das leere Textfeld entfernen.</p>
            </template>
            <div class="actions"><button class="secondary-button" :disabled="(sheet?.fields.length || 0)>=12" @click="add('field')">Textfeld hinzufügen</button><button class="secondary-button" :disabled="(sheet?.clear.length || 0)>=12" @click="add('clear')">Bereinigung hinzufügen</button><button v-if="current?.kind!=='body'" class="secondary-button" @click="remove">Bereich entfernen</button></div>
          </fieldset>
          <div class="save-actions"><button class="secondary-button" :disabled="busy || !dirty || invalidText" @click="task(saveDraft)">Entwurf speichern</button><button class="primary-button" :disabled="busy || invalidText" @click="preview">{{ busy ? 'Wird verarbeitet …' : 'Musterrechnung prüfen' }}</button></div>
        </section>
      </div>
      <section v-if="previewUrl" class="surface-card preview-card">
        <h2 class="section-title">Musterrechnung mit Folgeseiten</h2><p>Diese Vorschau prüft das Layout mit Beispieldaten und Ihren Rechnungsstellerdaten. Tatsächliche E-Rechnungen durchlaufen zusätzlich die bestehende XML- und PDF/A-Prüfung.</p>
        <a :href="previewUrl" download="Briefpapier-Vorschau.pdf" class="secondary-button">Vorschau herunterladen</a>
        <iframe :src="previewUrl" title="Mehrseitige Musterrechnung auf dem Briefpapier" />
        <label class="toggle"><input v-model="confirmed" type="checkbox" :disabled="dirty"> Ich habe die Seiten, alle Platzhalter und die Kontaktdaten in der Vorschau geprüft.</label>
        <button class="primary-button" :disabled="busy || dirty || !confirmed || config.preview_revision!==config.revision" @click="publish(true)">Diese Vorlage aktivieren</button>
      </section>
    </template>
  </div>
</template>

<style scoped>
.page-tabs{margin-bottom:16px}.setup-card,.canvas-card,.controls-card,.preview-card{padding:24px;min-width:0}.setup-card{display:grid;gap:18px;margin-bottom:24px}.status,.actions,.tabs,.save-actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.status{justify-content:space-between}.status span,.subtle{color:var(--text-muted)}.setup-grid,.dimensions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.editor-grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(290px,1fr);gap:24px;align-items:start}.canvas-card{display:grid;gap:16px}.paper{position:relative;background:#fff;aspect-ratio:210/297;box-shadow:0 2px 12px #0002;isolation:isolate}.paper>img,.overlay{position:absolute;inset:0;width:100%;height:100%}.paper>img{object-fit:contain}.whiteout{position:absolute;background:#fff;pointer-events:none}.overlay{touch-action:none}.area{cursor:move}.area>rect{stroke:#2670af;fill:#3c92ef18;stroke-width:.4}.area>text{font-size:3px;fill:#185383;pointer-events:none;font-family:Arial,sans-serif}.area.field>rect{stroke:#12815b;fill:#20ad7430}.area.field>text{fill:#096441}.area.clear>rect{stroke:#ac660d;fill:#d18b2920;stroke-dasharray:1 1}.area.clear>text{fill:#794806}.area.selected>rect{stroke-width:.9}.area .resize{fill:#185383;cursor:nwse-resize;stroke-width:.3}.controls-card{display:grid;gap:20px}.controls-card fieldset{border:0;padding:0;min-width:0;display:grid;gap:18px}.tabs [aria-pressed=true]{border-color:var(--accent);box-shadow:inset 0 -3px var(--accent)}.toggle{display:flex;align-items:flex-start;gap:10px}.toggle input{margin-top:4px;flex-shrink:0}.preview-card{margin-top:24px;display:grid;gap:18px}.preview-card iframe{width:100%;height:75vh;min-height:420px;border:1px solid var(--line);border-radius:8px;background:white}.preview-card>a,.preview-card>button{justify-self:start}.notice{background:var(--surface-subtle);padding:16px;border-radius:10px;margin-bottom:16px}.error-box{white-space:pre-line}.letterhead-page details summary{cursor:pointer;font-weight:700}.letterhead-page details li{margin:10px 0}.letterhead-page input[type=file]{max-width:100%}@media(max-width:1000px){.editor-grid{grid-template-columns:minmax(0,1fr)}.controls-card{order:-1}}@media(max-width:600px){.setup-card,.canvas-card,.controls-card,.preview-card{padding:16px}.setup-grid{grid-template-columns:minmax(0,1fr)}.save-actions>button{width:100%}.actions>button{max-width:100%;white-space:normal}.status{align-items:flex-start;flex-direction:column}}
</style>

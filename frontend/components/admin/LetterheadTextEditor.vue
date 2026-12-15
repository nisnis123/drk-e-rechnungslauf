<script setup lang="ts">
import { EditorContent, useEditor } from '@tiptap/vue-3';
import StarterKit from '@tiptap/starter-kit';
import { documentText, textDocument, fontFamilies, fontSizes, fontCss, safeFontFamily, safeFontSize, type FormattedText, type FontFamily } from '~/utils/letterheadText';
import { LetterheadTypography } from '~/utils/letterheadTypography';
import '~/assets/css/invoice-fonts.css';

const props = withDefaults(defineProps<{
  modelValue: FormattedText;
  placeholders: Record<string, string>;
  disabled?: boolean;
  align?: 'left' | 'center' | 'right';
  lineSpacing?: number;
  fontFamily?: FontFamily;
  fontSize?: number;
}>(), { disabled: false, align: 'left', lineSpacing: 1.35, fontFamily: 'sans', fontSize: 8 });
const emit = defineEmits<{ 'update:modelValue': [value: FormattedText] }>();
const editor = useEditor({
  extensions: [StarterKit.configure({ blockquote: false, bulletList: false, code: false, codeBlock: false,
    heading: false, horizontalRule: false, link: false, listItem: false, listKeymap: false,
    orderedList: false, strike: false, trailingNode: false }), LetterheadTypography],
  content: textDocument(props.modelValue),
  editable: !props.disabled,
  enableInputRules: false,
  enablePasteRules: false,
  editorProps: { attributes: { role: 'textbox', 'aria-label': 'Text und Platzhalter', 'aria-multiline': 'true' } },
  onUpdate: ({ editor }) => emit('update:modelValue', documentText(editor.getJSON())),
});
const tooLong = computed(() => props.modelValue.text.length > 1800);
const tooComplex = computed(() => (props.modelValue.runs?.length ?? 0) > 256);
const arialMissing = ref(false);
const usesArial = computed(() => props.fontFamily === 'arial' || props.modelValue.runs?.some(run => run.font_family === 'arial'));
onMounted(async () => {
  // Use the installed font; Arial font binaries are not redistributed as web fonts.
  try { await new FontFace('ArialAvailability', 'local("Arial")').load(); }
  catch { arialMissing.value = true; }
});
const selectionStyle = computed(() => {
  const state = editor.value?.state;
  const families = new Set<string>(), sizes = new Set<string>();
  if (state) {
    const inspect = (marks: readonly { type: { name: string }; attrs: Record<string, unknown> }[]) => {
      const attrs = marks.find(mark => mark.type.name === 'invoiceTypography')?.attrs;
      families.add(safeFontFamily(attrs?.fontFamily) ?? '');
      sizes.add(String(safeFontSize(attrs?.fontSize) ?? ''));
    };
    if (state.selection.empty) inspect(state.storedMarks ?? state.selection.$from.marks());
    else state.doc.nodesBetween(state.selection.from, state.selection.to, node => { if (node.isText) inspect(node.marks); });
  }
  return { family: families.size > 1 ? 'mixed' : [...families][0] ?? '', size: sizes.size > 1 ? 'mixed' : [...sizes][0] ?? '' };
});
const availableSizes = computed(() => {
  const current = Number(selectionStyle.value.size);
  return [...new Set([...fontSizes, ...(safeFontSize(current) ? [current] : [])])].sort((a,b) => a-b);
});
const editorLeading = computed(() => Math.max(props.fontSize, ...((props.modelValue.runs ?? []).map(run => run.font_size ?? props.fontSize))) * props.lineSpacing);
function typography(event: Event, attribute: 'fontFamily' | 'fontSize') {
  const value = (event.target as HTMLSelectElement).value;
  if (props.disabled || value === 'mixed') return;
  const sanitized = attribute === 'fontFamily' ? safeFontFamily(value) : safeFontSize(Number(value));
  editor.value?.chain().focus().setMark('invoiceTypography', { [attribute]: sanitized }).run();
}
watch(() => props.disabled, disabled => editor.value?.setEditable(!disabled));
watch(() => props.modelValue, value => {
  if (editor.value && JSON.stringify(documentText(editor.value.getJSON())) !== JSON.stringify(value)) {
    editor.value.commands.setContent(textDocument(value), { emitUpdate: false });
  }
}, { deep: true });
function insertPlaceholder(event: Event) {
  const select = event.target as HTMLSelectElement;
  if (!props.placeholders[select.value]) return;
  editor.value?.chain().focus().insertContent({ type: 'text', text: `{{${select.value}}}` }).run();
  select.value = '';
}
</script>

<template>
  <div class="letterhead-text-editor">
    <span class="editor-label">Text und Platzhalter</span>
    <div v-if="editor" class="format-toolbar" role="group" aria-label="Text formatieren">
      <label class="font-choice">Schriftart<select :value="selectionStyle.family" :disabled="disabled" @change="typography($event, 'fontFamily')"><option value="">Feldstandard</option><option v-if="selectionStyle.family === 'mixed'" value="mixed" disabled>Gemischt</option><option v-for="font in fontFamilies" :key="font.value" :value="font.value">{{ font.label }}</option></select></label>
      <label class="size-choice">Größe<select :value="selectionStyle.size" :disabled="disabled" aria-label="Schriftgröße für markierten Text" @change="typography($event, 'fontSize')"><option value="">{{ fontSize.toLocaleString('de-DE') }} pt · Standard</option><option v-if="selectionStyle.size === 'mixed'" value="mixed" disabled>Gemischt</option><option v-for="size in availableSizes" :key="size" :value="String(size)">{{ size.toLocaleString('de-DE') }} pt</option></select></label>
      <div class="format-buttons">
      <button type="button" aria-label="Fett" title="Fett (Strg/⌘ + B)" :aria-pressed="editor.isActive('bold')" :disabled="disabled" @click="editor.chain().focus().toggleBold().run()"><b>F</b></button>
      <button type="button" aria-label="Kursiv" title="Kursiv (Strg/⌘ + I)" :aria-pressed="editor.isActive('italic')" :disabled="disabled" @click="editor.chain().focus().toggleItalic().run()"><i>K</i></button>
      <button type="button" aria-label="Unterstrichen" title="Unterstreichen (Strg/⌘ + U)" :aria-pressed="editor.isActive('underline')" :disabled="disabled" @click="editor.chain().focus().toggleUnderline().run()"><u>U</u></button>
      <button type="button" aria-label="Formatierung entfernen" :disabled="disabled" @click="editor.chain().focus().unsetAllMarks().run()">Normal</button>
      <button type="button" aria-label="Rückgängig" :disabled="disabled || !editor.can().undo()" @click="editor.chain().focus().undo().run()">↶</button>
      <button type="button" aria-label="Wiederholen" :disabled="disabled || !editor.can().redo()" @click="editor.chain().focus().redo().run()">↷</button>
      </div>
    </div>
    <EditorContent :editor="editor" class="formatted-input" :class="{ invalid: tooLong || tooComplex }" :style="{ textAlign: align, fontFamily: `'${fontCss(fontFamily)}'`, fontSize: `${fontSize}pt`, lineHeight: `${editorLeading}pt` }" />
    <p class="editor-help">Text markieren und Schriftart, Größe oder Hervorhebung wählen. Ohne Markierung gilt die Auswahl für neu eingegebenen Text. „Normal“ setzt auf den Feldstandard zurück. Platzhalter möglichst vollständig markieren.</p>
    <p v-if="usesArial && arialMissing" class="editor-help" role="status">Arial ist auf diesem Gerät nicht installiert. Im Editor erscheint eine Ersatzschrift; die PDF-Vorschau und die Rechnung verwenden die eingebettete Arial-Schrift.</p>
    <p v-if="tooLong || tooComplex" class="error-box" role="alert">{{ tooLong ? 'Das Textfeld darf höchstens 1.800 Zeichen enthalten. Bitte kürzen.' : 'Zu viele einzelne Formatierungen. Bitte einen Abschnitt markieren und mit „Normal“ vereinfachen.' }}</p>
    <label class="form-field">Platzhalter an der Textposition einfügen<select value="" :disabled="disabled" @change="insertPlaceholder"><option value="" disabled>Bitte wählen …</option><option v-for="(label,key) in placeholders" :key="key" :value="key">{{ label }}</option></select></label>
  </div>
</template>

<style scoped>
.letterhead-text-editor{min-width:0}.editor-label{display:block;font-size:14px;font-weight:600;margin-bottom:8px}
.format-toolbar{display:flex;align-items:end;gap:8px;flex-wrap:wrap;padding:10px;border:1px solid var(--line);border-radius:10px 10px 0 0;background:var(--surface-subtle)}
.format-toolbar label{display:grid;gap:4px;font-size:11px;font-weight:600;color:var(--muted);min-width:0}.font-choice{flex:1 1 140px}.size-choice{flex:1 1 110px}.format-toolbar select{width:100%;min-height:40px;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--text);font-size:12px}.format-buttons{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) minmax(0,1.5fr) repeat(2,minmax(0,1fr));gap:4px;width:100%}
.format-toolbar button{min-width:0;min-height:40px;padding:6px 4px;font-size:12px;background:var(--surface);color:var(--text);border:1px solid var(--line);border-radius:6px}
.format-toolbar [aria-pressed=true]{background:var(--accent);color:var(--on-accent,#fff)}
.format-toolbar button:disabled{opacity:.45}.format-toolbar button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.formatted-input{border:1px solid var(--line);border-top:0;border-radius:0 0 10px 10px;background:var(--surface);color:var(--text);font:14px/1.35 Arial,sans-serif;overflow-wrap:anywhere}
.formatted-input:focus-within{outline:2px solid var(--accent);outline-offset:2px}.formatted-input.invalid{border-color:var(--danger,#b42318)}
.formatted-input :deep(.tiptap){padding:12px;min-height:180px;outline:none;white-space:pre-wrap;line-height:inherit}
.formatted-input :deep(p){margin:0;line-height:inherit}.formatted-input :deep(strong){font-weight:700}.formatted-input :deep(em){font-style:italic}.formatted-input :deep(u){text-decoration:underline}
.editor-help{font-size:12px;color:var(--muted);margin:10px 0 16px}
</style>

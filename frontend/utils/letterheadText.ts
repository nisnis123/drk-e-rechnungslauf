import type { JSONContent } from '@tiptap/core';

export const fontFamilies = [
  { value: 'arial', label: 'Arial', css: 'Arial' },
  { value: 'sans', label: 'DejaVu Sans', css: 'Invoice Sans' },
  { value: 'serif', label: 'DejaVu Serif', css: 'Invoice Serif' },
  { value: 'mono', label: 'DejaVu Sans Mono', css: 'Invoice Mono' },
] as const;
export type FontFamily = typeof fontFamilies[number]['value'];
export const fontSizes = [6, 6.5, 7, 7.5, 8, 9, 10, 11, 12, 14, 16, 18];
export const safeFontFamily = (value: unknown): FontFamily | null => fontFamilies.find(font => font.value === value)?.value ?? null;
export const safeFontSize = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) && value >= 6 && value <= 18 ? value : null;
export const fontCss = (value: unknown) => fontFamilies.find(font => font.value === value)?.css ?? 'Invoice Sans';
export type TextRun = { text: string; bold?: boolean; italic?: boolean; underline?: boolean; font_family?: FontFamily | null; font_size?: number | null };
export type FormattedText = { text: string; runs?: TextRun[] | null };
const marks = ['bold', 'italic', 'underline'] as const;

export function textDocument(value: FormattedText): JSONContent {
  const content: JSONContent[] = [{ type: 'paragraph', content: [] }];
  for (const run of value.runs ?? [{ text: value.text }]) {
    run.text.split('\n').forEach((text, index) => {
      if (index) content.push({ type: 'paragraph', content: [] });
      if (text) content.at(-1)!.content!.push({ type: 'text', text,
        marks: [
          ...marks.filter(mark => run[mark]).map(type => ({ type })),
          ...(safeFontFamily(run.font_family) || safeFontSize(run.font_size) ? [{ type: 'invoiceTypography', attrs: {
            fontFamily: safeFontFamily(run.font_family), fontSize: safeFontSize(run.font_size),
          } }] : []),
        ] });
    });
  }
  return { type: 'doc', content };
}

export function documentText(doc: JSONContent): FormattedText {
  const runs: TextRun[] = [];
  const append = (text: string, node: JSONContent = {}) => {
    if (!text) return;
    const run: TextRun = { text, ...Object.fromEntries(marks.map(mark => [mark, !!node.marks?.some(m => m.type === mark)])) };
    const typography = node.marks?.find(mark => mark.type === 'invoiceTypography')?.attrs;
    const family = safeFontFamily(typography?.fontFamily), size = safeFontSize(typography?.fontSize);
    if (family) run.font_family = family;
    if (size) run.font_size = size;
    const last = runs.at(-1);
    if (last && marks.every(mark => last[mark] === run[mark]) && last.font_family === run.font_family && last.font_size === run.font_size) last.text += text;
    else runs.push(run);
  };
  const walk = (node: JSONContent) => {
    if (node.type === 'text') append(node.text ?? '', node);
    else if (node.type === 'hardBreak') append('\n');
    else node.content?.forEach(walk);
  };
  doc.content?.forEach((paragraph, index) => {
    if (index) append('\n');
    walk(paragraph);
  });
  return { text: runs.map(run => run.text).join(''), runs: runs.length ? runs : null };
}

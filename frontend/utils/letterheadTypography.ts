import { Mark } from '@tiptap/core';
import { fontCss, safeFontFamily, safeFontSize } from './letterheadText';

// Only our fixed families and bounded point sizes cross the clipboard/editor
// boundary. Never persist or re-emit arbitrary CSS, URLs or font source paths.
export const LetterheadTypography = Mark.create({
  name: 'invoiceTypography',
  addAttributes() {
    return {
      fontFamily: { default: null, rendered: false,
        parseHTML: element => safeFontFamily(element.getAttribute('data-invoice-font')) },
      fontSize: { default: null, rendered: false,
        parseHTML: element => safeFontSize(Number(element.getAttribute('data-invoice-size'))) },
    };
  },
  parseHTML() { return [{ tag: 'span[data-invoice-font]' }, { tag: 'span[data-invoice-size]' }]; },
  renderHTML({ mark }) {
    const family = safeFontFamily(mark.attrs.fontFamily), size = safeFontSize(mark.attrs.fontSize);
    const attrs: Record<string, string> = {};
    const styles: string[] = [];
    if (family) { attrs['data-invoice-font'] = family; styles.push(`font-family: '${fontCss(family)}'`); }
    if (size) { attrs['data-invoice-size'] = String(size); styles.push(`font-size: ${size}pt`); }
    if (styles.length) attrs.style = styles.join('; ');
    return ['span', attrs, 0];
  },
});

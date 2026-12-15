import { test } from 'node:test';
import assert from 'node:assert/strict';
import { documentText, textDocument, fontFamilies, fontCss } from '../utils/letterheadText.ts';

test('legacy plain text and blank lines survive editing without losing literal markup or tokens', () => {
  for (const text of ['', '\n', '\nVerein\n\n{{organisation}}\n', '<img src="file:///etc/passwd"> & Text']) {
    const doc = textDocument({ text });
    assert.equal(documentText(doc).text, text);
    assert.ok(doc.content.every(p => p.type === 'paragraph'));
  }
});

test('mixed bold, italic and underline round trip with adjacent equal styles combined', () => {
  const value = { text: 'Verein\nKontakt und Bank', runs: [
    { text: 'Verein', bold: true }, { text: '\n' },
    { text: 'Kontakt ', italic: true }, { text: 'und ', italic: true },
    { text: 'Bank', bold: true, italic: true, underline: true },
  ] };
  const converted = documentText(textDocument(value));
  assert.equal(converted.text, value.text);
  assert.equal(converted.runs.length, 4);
  assert.deepEqual(converted.runs[2], { text: 'Kontakt und ', bold: false, italic: true, underline: false });
  assert.equal(converted.runs[3].underline, true);
  assert.deepEqual(documentText(textDocument(converted)), converted);
});

test('editor output persists only text and the supported marks, no HTML attributes or URLs', () => {
  const value = documentText({ type: 'doc', content: [{ type: 'paragraph', content: [
    { type: 'text', text: 'Test', marks: [{ type: 'link', attrs: { href: 'https://example.org' } }, { type: 'bold' }] },
    { type: 'hardBreak' }, { type: 'text', text: '{{seite}}' },
  ] }] });
  assert.equal(value.text, 'Test\n{{seite}}');
  assert.equal(value.runs[0].bold, true);
  assert.ok(!JSON.stringify(value).includes('href'));
});

test('font families and decimal point sizes round trip without merging different styles', () => {
  const input = { text: 'Organisation Kontakt', runs: [
    { text: 'Organisation', bold: true, font_family: 'serif', font_size: 14 },
    { text: ' ', font_family: 'serif', font_size: 14 },
    { text: 'Kontakt', italic: true, font_family: 'mono', font_size: 7.5 },
  ] };
  const result = documentText(textDocument(input));
  assert.equal(result.text, input.text);
  assert.equal(result.runs.length, 3);
  assert.equal(result.runs[0].font_family, 'serif');
  assert.equal(result.runs[0].font_size, 14);
  assert.equal(result.runs[2].font_family, 'mono');
  assert.equal(result.runs[2].font_size, 7.5);
  assert.deepEqual(documentText(textDocument(result)), result);
});

test('Arial is an explicit font choice and survives every emphasis combination', () => {
  assert.equal(fontFamilies.find(font => font.value === 'arial').label, 'Arial');
  assert.equal(fontCss('arial'), 'Arial');
  assert.equal(fontCss('unknown'), 'Invoice Sans');
  for (const bold of [false, true]) for (const italic of [false, true]) {
    const value = { text: 'Arial ÄÖÜ €', runs: [{ text: 'Arial ÄÖÜ €', font_family: 'arial', font_size: 12, bold, italic, underline: true }] };
    assert.deepEqual(documentText(textDocument(value)), value);
  }
});

test('untrusted editor attributes cannot persist font URLs, CSS or out-of-bounds sizes', () => {
  for (const value of ['url(https://example.org/font)', 'file:///etc/passwd', '<img>', null]) {
    const result = documentText({ type: 'doc', content: [{ type: 'paragraph', content: [
      { type: 'text', text: 'Test', marks: [{ type: 'invoiceTypography', attrs: { fontFamily: value, fontSize: value, style: 'color:red' } }] },
    ] }] });
    assert.deepEqual(result.runs[0], { text: 'Test', bold: false, italic: false, underline: false });
  }
  for (const size of [0, 5, 19, Infinity, NaN, true]) {
    const result = documentText(textDocument({ text: 'T', runs: [{ text: 'T', font_size: size }] }));
    assert.equal(result.runs[0].font_size, undefined);
  }
});

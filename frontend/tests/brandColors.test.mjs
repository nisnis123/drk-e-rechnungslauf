import test from 'node:test';
import assert from 'node:assert/strict';
import { brandColors, brandStyle, contrast } from '../utils/brandColors.ts';

test('untrusted accent values can never inject CSS declarations or remote resources', () => {
  for (const value of ['', 'red', '#fff', '#123456\n', '#ffffff; background:url(https://example.invalid)', '#123456\nbody{}', '</style>', 'url(javascript:alert(1))']) {
    assert.equal(brandColors(value).accent, '#e60005');
    for (const color of Object.values(brandStyle(value))) assert.match(color, /^#[a-f0-9]{6}$/);
  }
});

test('custom accent, hover and text variants retain readable contrast in both themes', () => {
  for (let r = 0; r <= 255; r += 17) for (let g = 0; g <= 255; g += 17) for (let b = 0; b <= 255; b += 17) {
    const color = '#' + [r, g, b].map(c => c.toString(16).padStart(2, '0')).join('');
    const palette = brandColors(color);
    assert.equal(palette.accent, color);
    assert.ok(contrast(palette.accent, palette.foreground) >= 4.5, color);
    assert.ok(contrast(palette.hover, palette.foreground) >= 4.5, color + ' hover');
    for (const surface of ['#ffffff', '#f5f6f8', '#f1f4f8', '#e9eef5']) assert.ok(contrast(palette.lightText, surface) >= 4.5, color + ' light');
    for (const surface of ['#101722', '#182231', '#202c3e']) assert.ok(contrast(palette.darkText, surface) >= 4.5, color + ' dark');
  }
});

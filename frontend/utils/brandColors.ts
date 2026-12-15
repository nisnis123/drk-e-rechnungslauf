const validColor = (value: string) => value.length === 7 && /^#[\da-f]{6}$/i.test(value);
export function luminance(color: string): number {
  const rgb = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16) / 255)
    .map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
  return .2126 * rgb[0]! + .7152 * rgb[1]! + .0722 * rgb[2]!;
}
export function contrast(a: string, b: string): number {
  const x = luminance(a); const y = luminance(b);
  return (Math.max(x, y) + .05) / (Math.min(x, y) + .05);
}
function readable(color: string, background: string, toward: number) {
  const channels = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
  for (let step = 0; step <= 100; step++) {
    const result = '#' + channels.map(c => Math.round(c + (toward - c) * step / 100).toString(16).padStart(2, '0')).join('');
    if (contrast(result, background) >= 5) return result;
  }
  return toward ? '#ffffff' : '#000000';
}
export function brandColors(value?: string) {
  const accent = value && validColor(value) ? value.toLowerCase() : '#e60005';
  const foreground = contrast(accent, '#000000') >= contrast(accent, '#ffffff') ? '#000000' : '#ffffff';
  const toward = foreground === '#000000' ? 255 : 0;
  const hover = '#' + [1, 3, 5].map(i => { const c = parseInt(accent.slice(i, i + 2), 16); return Math.round(c + (toward - c) * .16).toString(16).padStart(2, '0'); }).join('');
  return { accent, foreground, hover,
    lightText: readable(accent, '#f5f6f8', 0), darkText: readable(accent, '#202c3e', 255) };
}
export function brandStyle(value?: string) {
  const palette = brandColors(value);
  return { '--brand-accent': palette.accent, '--brand-foreground': palette.foreground,
    '--brand-hover': palette.hover,
    '--brand-text-light': palette.lightText, '--brand-text-dark': palette.darkText };
}

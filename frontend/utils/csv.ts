/** Quote every field and neutralize spreadsheet formulas in exported text. */
export function csvCell(value: unknown): string {
  const text = String(value ?? '');
  // Control characters must be recognized before checking spreadsheet formulas.
  // eslint-disable-next-line no-control-regex
  const safe = /^[\s\u0000-\u001f]*[=+\-@]/u.test(text) ? "'" + text : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

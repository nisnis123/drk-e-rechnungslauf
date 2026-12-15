export const invoiceUnitCategories = [
  ['all', 'Alle Einheiten'],
  ['length', 'Länge und Fläche'],
  ['service', 'Zeit und Leistung'],
  ['mass', 'Gewicht und Volumen'],
  ['transport', 'Verpackung und Transport'],
  ['energy', 'Energie und Elektrik'],
  ['technical', 'Technik und Naturwissenschaft'],
  ['other', 'Weitere Einheiten'],
] as const;

export type UnitCategory = typeof invoiceUnitCategories[number][0];

export interface InvoiceUnitEntry {
  code: string;
  name: string;
  pdf: string;
  pdf_plural?: string;
  category: Exclude<UnitCategory, 'all'>;
}

export function invoicePdfUnit(unit: InvoiceUnitEntry, quantity: string): string {
  const singular = /^0*1(?:[.,]0+)?$/.test(quantity);
  return singular ? unit.pdf : unit.pdf_plural ?? unit.pdf;
}

function searchKey(value: string) {
  return value.toLocaleLowerCase('de-DE').normalize('NFKD').replace(/\p{M}/gu, '')
    .replace(/([aou])e/g, '$1').replaceAll('ß', 'ss');
}

const commonUnits = ['MTK', 'MTQ', 'E48', '1I', 'KWH', 'XCT', 'XPX', 'E54'];
const collator = new Intl.Collator('de', { numeric: true });

export function indexInvoiceUnits(entries: readonly InvoiceUnitEntry[]) {
  const ordered = [...entries].sort((a, b) => collator.compare(a.name, b.name) || collator.compare(a.code, b.code));
  const favorites = commonUnits.flatMap(code => ordered.find(unit => unit.code === code) ?? []);
  return [...favorites, ...ordered.filter(unit => !commonUnits.includes(unit.code))].map(unit => ({
    unit,
    name: searchKey(unit.name),
    code: searchKey(unit.code),
    pdf: searchKey(unit.pdf),
    plural: searchKey(unit.pdf_plural ?? ''),
  }));
}

export function findInvoiceUnits(index: ReturnType<typeof indexInvoiceUnits>, query: string, category: UnitCategory) {
  const search = query.trim();
  const terms = searchKey(search).split(/\s+/).filter(Boolean);
  const matches = index.filter(entry => (category === 'all' || entry.unit.category === category) &&
    terms.every(term => [entry.name, entry.code, entry.pdf, entry.plural].some(value => value.includes(term))));
  const [term] = terms;
  if (term && terms.length === 1) {
    const code = search.toUpperCase();
    const rank = (entry: typeof index[number]) => {
      if (entry.unit.code === code || entry.unit.pdf === search) return 0;
      if (entry.name === term || entry.pdf === term || entry.plural === term) return 1;
      if (entry.name.startsWith(term)) return 2;
      return 3;
    };
    matches.sort((a, b) => rank(a) - rank(b));
  }
  return matches.map(entry => entry.unit);
}

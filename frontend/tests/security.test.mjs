import assert from 'node:assert/strict';
import test from 'node:test';
import { csvCell } from '../utils/csv.ts';
import { notificationReturnTo } from '../utils/notificationReturnTo.ts';

test('spreadsheet formulas cannot execute when budget descriptions are exported', () => {
  for (const payload of ['=1+1', '+SUM(A1:A2)', '-1+2', '@SUM(A1)', ' \t=HYPERLINK("https://example.invalid")']) {
    assert.ok(csvCell(payload).startsWith('"\''));
  }
});

test('CSV quotes, separators and line breaks stay in their original cell', () => {
  assert.equal(csvCell('Name; "Test"\nFolgezeile'), '"Name; ""Test""\nFolgezeile"');
  assert.equal(csvCell('Bereitschaft'), '"Bereitschaft"');
  assert.equal(csvCell(null), '""');
});

test('notification login returns to the specific inbox case without accepting external redirects', () => {
  const inbox = '/posteingang?document=00000000-1111-2222-3333-444444444444';
  for (const path of [inbox, '/posteingang', '/rechnungen/zuordnungsregeln', '/rechnungen/RechnungseingangEinzelansicht?id=1',
    '/rechnungen/RechnungsausgangEinzelansicht?id=2', '/rechnungen/RechnungsDetails?id=2', '/budget/buchungen?budget=3']) {
    assert.equal(notificationReturnTo(path), path);
  }
  for (const path of [undefined, [inbox], '//evil.example.org', 'https://evil.example.org',
    inbox + '&redirect=https://evil.example.org', '/posteingang?document=../../secret']) {
    assert.equal(notificationReturnTo(path), '/startseite');
  }
});

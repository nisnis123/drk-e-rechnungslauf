import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flattenOrgTree, orgUnitChoices, visibleOrgTree } from '../utils/organizationTree.ts';

const unit = (id, name, children = [], extra = {}) => ({ id, name, children, parent_id: null,
  full_path: name, created_at: '', updated_at: '', ...extra });
const tree = [unit(1, 'Ortsverein', [unit(4, 'Jugend'), unit(2, 'Bereitschaft', [
  unit(3, 'Ausbildung', [], { description: 'Erste Hilfe' }),
])])];
const ids = nodes => flattenOrgTree(nodes).map(node => node.id);

test('hierarchy stays parent-first and siblings sort naturally without changing source data', () => {
  const original = JSON.stringify(tree);
  assert.deepEqual(ids(visibleOrgTree(tree)), [1, 2, 3, 4]);
  assert.equal(JSON.stringify(tree), original);
  assert.deepEqual(ids(visibleOrgTree([unit(10, 'Gruppe 10'), unit(2, 'Gruppe 2')])), [2, 10]);
});

test('search keeps the entire ancestor path, labels context and searches descriptions', () => {
  for (const query of ['  AUSBILDUNG ', 'erste hilfe']) {
    const found = visibleOrgTree(tree, query);
    assert.deepEqual(ids(found), [1, 2, 3]);
    assert.deepEqual(flattenOrgTree(found).filter(node => node.matched).map(node => node.id), [3]);
    assert.deepEqual(flattenOrgTree(found).filter(node => node.contextOnly).map(node => node.id), [1, 2]);
  }
  assert.deepEqual(visibleOrgTree(tree, 'Kein Treffer'), []);
  assert.deepEqual(ids(visibleOrgTree(tree, ' ')), [1, 2, 3, 4]);
});

test('archived ancestors keep active descendants in their actual place', () => {
  const source = [unit(1, 'Verein', [
    unit(2, 'Archivierter Bereich', [unit(3, 'Aktive Gruppe')], { is_archived: true }),
    unit(4, 'Archiviertes Blatt', [], { is_archived: true }),
  ])];
  const normal = visibleOrgTree(source);
  assert.deepEqual(ids(normal), [1, 2, 3]);
  assert.equal(normal[0].children[0].contextOnly, true);
  assert.equal(normal[0].children[0].is_archived, true);
  assert.deepEqual(ids(visibleOrgTree(source, '', true)), [1, 2, 3, 4]);
  assert.deepEqual(ids(visibleOrgTree(source, 'Aktive Gruppe')), [1, 2, 3]);
  assert.deepEqual(visibleOrgTree(source, 'Archivierter Bereich'), []);
});

test('restricted server subtrees remain roots without inventing hidden parents', () => {
  const restricted = [unit(3, 'Sichtbare Gruppe')];
  assert.deepEqual(ids(visibleOrgTree(restricted)), [3]);
  assert.equal(visibleOrgTree(restricted)[0].full_path, 'Sichtbare Gruppe');
  assert.deepEqual(visibleOrgTree(restricted, 'Geheimer Verein'), []);
});

test('search reaches descendants beyond a former 20-entry page boundary', () => {
  const large = [unit(100, 'Ortsverein', Array.from({ length: 35 }, (_, i) => unit(i + 1, `Gruppe ${i + 1}`)))];
  assert.equal(flattenOrgTree(visibleOrgTree(large)).length, 36);
  assert.deepEqual(ids(visibleOrgTree(large, 'Gruppe 35')), [100, 35]);
});

test('budget choices include active units beyond 100 and only use visible ancestors for context', () => {
  const root = unit(1, 'Verband', [
    ...Array.from({ length: 125 }, (_, i) => unit(i + 2, 'Gruppe ' + i)),
    unit(201, 'Ehemaliger Bereich', [unit(202, 'Aktive Gruppe')], { is_archived: true }),
  ], { full_path: 'Nicht sichtbar > Verband' });
  const rows = orgUnitChoices([root]);
  assert.equal(rows.length, 127);
  assert.equal(rows[0].subtitle, 'Oberste sichtbare Ebene');
  assert.equal(rows[125].subtitle, 'Übergeordnet: Verband');
  assert.equal(rows.at(-1).subtitle, 'Übergeordnet: Verband › Ehemaliger Bereich (archiviert)');
  assert.equal(rows.some(row => row.id === 201), false);
  assert.doesNotMatch(JSON.stringify(rows), /Nicht sichtbar/);
});

import type { OrgUnitTree } from '../services/orgUnitService';

export interface VisibleOrgUnit extends Omit<OrgUnitTree, 'children'> {
  children: VisibleOrgUnit[];
  matched: boolean;
  contextOnly: boolean;
}

const names = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });
export function flattenOrgTree<T extends { children: T[] }>(tree: T[]): T[] {
  return tree.flatMap(node => [node, ...flattenOrgTree(node.children)]);
}

/** Only names from the visible tree may appear in a choice or its search index. */
export function orgUnitChoices(tree: OrgUnitTree[]) {
  const choices: { id: number; name: string; organization: string; subtitle: string }[] = [];
  function visit(nodes: OrgUnitTree[], parents: string[]) {
    for (const node of nodes) {
      if (!node.is_archived) {
        const path = parents.join(' › ');
        choices.push({
          id: node.id, name: node.name, organization: path,
          subtitle: path ? 'Übergeordnet: ' + path : 'Oberste sichtbare Ebene',
        });
      }
      visit(node.children, [...parents, node.name + (node.is_archived ? ' (archiviert)' : '')]);
    }
  }
  visit(tree, []);
  return choices;
}

/** Filter only the authorized server tree. Keep the complete visible ancestry
 * of matches, including archived parents needed to explain active children. */
export function visibleOrgTree(tree: OrgUnitTree[], search = '', includeArchived = false): VisibleOrgUnit[] {
  const query = search.trim().toLocaleLowerCase('de');
  return [...tree].sort((a, b) => names.compare(a.name, b.name) || a.id - b.id).flatMap(node => {
    const children = visibleOrgTree(node.children, search, includeArchived);
    const matchesText = !query || [node.name, node.description || ''].some(text => text.toLocaleLowerCase('de').includes(query));
    const matched = (includeArchived || !node.is_archived) && matchesText;
    if (!matched && !children.length) return [];
    return [{ ...node, children, matched, contextOnly: !matched }];
  });
}

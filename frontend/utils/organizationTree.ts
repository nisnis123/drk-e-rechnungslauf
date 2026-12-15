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

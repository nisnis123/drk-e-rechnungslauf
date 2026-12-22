import type { BundleOriginal, InboxBundle } from '../types/inboxBundle';

export type AttachmentFiles = Pick<InboxBundle, 'pending' | 'targets' | 'companions'>;
export type AttachmentPlan = Record<string, string>;

export function initialPlan(files: AttachmentFiles): AttachmentPlan {
  return Object.fromEntries(files.pending.map(item => [
    item.id, item.can_retry ? '' : item.kind === 'pdf' ? item.suggested_target_id || '' : item.id,
  ]));
}

export function destinations(files: AttachmentFiles, plan: AttachmentPlan, id: string) {
  const pending = files.pending.find(file => file.id === id);
  if (!pending || pending.kind !== 'pdf' || pending.can_retry) return [];
  // With invoice folders present, an unassigned sidecar is not itself a
  // destination until the user explicitly gives it its own folder.
  const hasInvoice = files.targets.some(t => t.kind !== 'pdf');
  return files.targets.filter(t => t.id !== id &&
    (!Object.hasOwn(plan, t.id) || plan[t.id] === t.id || (!hasInvoice && !plan[t.id])));
}

// The API accepts only direct links. A PDF that becomes an attachment takes
// its attachments with it, without creating an intermediate folder.
export function moveFile(files: AttachmentFiles, plan: AttachmentPlan, id: string, target: string): AttachmentPlan {
  const item = files.pending.find(file => file.id === id);
  if (!item || plan[id] === target || (!item.can_retry && item.kind !== 'pdf')) return plan;
  if (target !== id && !destinations(files, plan, id).some(t => t.id === target)) return plan;
  const next = { ...plan, [id]: target };
  if (Object.hasOwn(plan, target)) next[target] = target;
  for (const [other, parent] of Object.entries(plan)) {
    if (parent === id) next[other] = target;
  }
  return next;
}

export function folders(files: AttachmentFiles, plan: AttachmentPlan) {
  const all = [...new Map([...files.targets, ...files.pending].map(f => [f.id, f])).values()];
  const open = files.pending.filter(f => !plan[f.id]);
  const roots = all.filter(f => !Object.hasOwn(plan, f.id) || plan[f.id] === f.id);
  const groups: { id: string; main?: BundleOriginal; items: BundleOriginal[] }[] = [];
  if (open.length) groups.push({ id: '', items: open });
  let attachments = 0;
  for (const main of roots) {
    const items = [main, ...files.pending.filter(f => f.id !== main.id && plan[f.id] === main.id)];
    attachments += items.length - 1;
    groups.push({ id: main.id, main, items });
  }
  for (const file of files.companions ?? []) {
    const parent = file.related_to;
    const group = parent && groups.find(g => g.id === (plan[parent] ?? parent));
    if (!group) continue;
    const index = group.items.findIndex(item => item.id === parent);
    if (index !== -1) group.items.splice(index + 1, 0, file);
    if (file.role === 'supporting') attachments++;
  }
  return { groups, remaining: open.length, count: roots.length, attachments, total: all.length + (files.companions?.length ?? 0) };
}

export function folderLabel(item: BundleOriginal) {
  return String(item.metadata?.rechnungsnummer || item.filename);
}

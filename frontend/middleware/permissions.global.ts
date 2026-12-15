import { navigationPath, navigationTopics, topicEntry, visibleTopics } from '~/utils/navigation';

const pagePermissions = new Map(navigationTopics.flatMap(topic =>
  topic.items.map(item => [navigationPath(item.to), item.permission] as const)));

export default defineNuxtRouteMiddleware(async (to) => {
  if (import.meta.server) return;
  const path = navigationPath(to.path);
  const isOverview = path.startsWith('/themen/');
  const permission = pagePermissions.get(path) ?? (
    path === '/auditprotokoll' || path === '/administration/ereignisse' ? 'audit.read'
      : path === '/versand' ? 'mail.manage'
      : path.startsWith('/organisationseinheit') ? 'organization.read'
      : path.startsWith('/budget') ? 'budget.read'
      : path === '/rechnungen/zuordnungsregeln' ? 'inbox.rules.manage'
      : path.startsWith('/rechnungen') ? 'invoice.read'
      : path.startsWith('/ocr') ? 'invoice.write'
      : path.startsWith('/administration') ? 'system.manage' : null);
  if (!permission && !isOverview) return;
  const auth = useAuth();
  const access = useAccess();
  if (!await auth.initAuth()) return navigateTo({ path: '/login', query: { returnTo: to.fullPath } });
  if (!access.access.value) await access.load();
  if (isOverview) {
    const topic = visibleTopics(access.can, auth.providerKind.value).find(item => item.to === path);
    if (!topic) return navigateTo('/startseite', { replace: true });
    if (topic.items.length === 1) return navigateTo(topicEntry(topic).to, { replace: true });
    return;
  }
  if (permission && !access.can(permission) && !(path === '/rechnungen/vorlagen' && access.can('templates.manage')) && !(path === '/rechnungen/adressbuch' && access.can('contacts.manage'))) return navigateTo('/startseite');
});

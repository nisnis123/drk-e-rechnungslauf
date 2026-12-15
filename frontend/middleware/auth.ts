export default defineNuxtRouteMiddleware(async (to) => {
  if (import.meta.server) return;
  const auth = useAuth();
  if (!await auth.initAuth()) return navigateTo({ path: '/login', query: { returnTo: to.fullPath } });
});

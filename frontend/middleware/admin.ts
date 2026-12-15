// middleware/admin.ts
export default defineNuxtRouteMiddleware(async (to) => {
    const { checkRole, isAuthenticated } = useAuth();
    
    // Prüfe erst ob User überhaupt authentifiziert ist
    if (!isAuthenticated.value) {
      return navigateTo({ path: '/login', query: { returnTo: to.fullPath } });
    }
    
    // Prüfe Admin-Rolle
    const isAdmin = await checkRole('admin');
    
    if (!isAdmin) {
      throw createError({
        statusCode: 403,
        statusMessage: 'Zugriff nur für Administratoren erlaubt'
      });
    }
  });
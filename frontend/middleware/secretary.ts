// middleware/secretary.ts
export default defineNuxtRouteMiddleware(async (to) => {
    const { checkRole, isAuthenticated } = useAuth();
    
    // Prüfe erst ob User überhaupt authentifiziert ist
    if (!isAuthenticated.value) {
      return navigateTo({ path: '/login', query: { returnTo: to.fullPath } });
    }
    
    // Prüfe Secretary-Rolle
    const isSecretary = await checkRole('secretary');
    
    if (!isSecretary) {
      throw createError({
        statusCode: 403,
        statusMessage: 'Zugriff nur für Sekretariat erlaubt'
      });
    }
  });
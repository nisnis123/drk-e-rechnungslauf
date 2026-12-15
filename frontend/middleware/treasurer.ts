// middleware/treasurer.ts
export default defineNuxtRouteMiddleware(async () => {
    const { checkRole } = useAuth();
    
    const isTreasurer = await checkRole('treasurer');
    
    if (!isTreasurer) {
      throw createError({
        statusCode: 403,
        statusMessage: 'Zugriff nur für Kassierer erlaubt'
      });
    }
  });
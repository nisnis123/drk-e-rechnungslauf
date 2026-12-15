export default defineEventHandler(() => {
  throw createError({ statusCode: 410, statusMessage: 'Please sign in again using the current login page.' });
});

export default defineEventHandler((event) => {
  // The API proxy must preserve the backend's document-specific CSP.
  const { pathname } = getRequestURL(event);
  if (pathname === '/api' || pathname.startsWith('/api/')) return;

  setResponseHeaders(event, {
    'Content-Security-Policy': "frame-ancestors 'none'",
    'X-Frame-Options': 'DENY',
  });
});

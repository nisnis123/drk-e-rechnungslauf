// Presentation only. Keep Keycloak's original language control and handlers.
// Never read form values, authentication URLs or storage.
document.addEventListener('DOMContentLoaded', () => {
  // Move decorative elements out of the glass panel's backdrop-filter context.
  for (const selector of ['.drk-backdrop', '.drk-wordmark']) {
    const element = document.querySelector(selector);
    if (element) document.body.prepend(element);
  }
  const language = document.getElementById('login-select-toggle')
    ?.closest('.pf-v5-c-login__main-header-utilities');
  const footer = document.querySelector('.drk-footer');
  if (language && footer) footer.append(language);
  document.body.classList.add('drk-ready');
  const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
  function update() {
    document.body.classList.toggle('drk-moving', !preference.matches && !document.hidden);
  }
  preference.addEventListener('change', update);
  document.addEventListener('visibilitychange', update);
  update();
});

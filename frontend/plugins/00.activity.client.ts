import { activityFetch } from '~/utils/activityFetch';

export default defineNuxtPlugin(nuxtApp => {
  const activity = useActivity();
  const original = globalThis.$fetch;
  const tracked = activityFetch(original, activity.begin);
  globalThis.$fetch = tracked;
  let navigation: ReturnType<typeof activity.begin> | undefined;
  nuxtApp.hook('page:loading:start', () => {
    navigation?.finish();
    navigation = activity.begin('Ansicht wird geladen …', 'navigation');
  });
  const finishNavigation = () => { navigation?.finish(); navigation = undefined; };
  nuxtApp.hook('page:loading:end', finishNavigation);
  nuxtApp.hook('app:error', finishNavigation);
  const removeError = nuxtApp.$router.onError(finishNavigation);
  nuxtApp.vueApp.onUnmount(() => {
    removeError(); finishNavigation();
    if (globalThis.$fetch === tracked) globalThis.$fetch = original;
  });
});

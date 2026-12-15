import { Chart } from 'chart.js';

export default defineNuxtPlugin(nuxtApp => {
  const preference = window.matchMedia('(prefers-color-scheme: dark)');
  const sync = () => {
    const dark = preference.matches;
    Chart.defaults.color = dark ? '#b5c1d3' : '#586577';
    Chart.defaults.borderColor = dark ? '#3a495f' : '#d8dfe8';
    for (const chart of Object.values(Chart.instances)) chart.update('none');
  };
  sync();
  preference.addEventListener('change', sync);
  nuxtApp.vueApp.onUnmount(() => preference.removeEventListener('change', sync));
});

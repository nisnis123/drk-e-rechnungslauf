// DRK graphic palette: https://styleguide.drk.de/deutsches-rotes-kreuz/basiselemente/farben
export const DRK_CHART_COLORS = ['#e60005', '#002d55', '#eb8264', '#698caf', '#fac3af', '#b4c3d7', '#7f7f7f'];
const DEFAULT_COLORS = ['#3578b5', '#d87838', '#548d63', '#9164a8', '#bf5364', '#529a9d', '#818b98'];
export const chartPalette = (drk: boolean, count: number): string[] => {
  const palette = drk ? DRK_CHART_COLORS : DEFAULT_COLORS;
  return Array.from({ length: count }, (_, i) => palette[i % palette.length]!);
};

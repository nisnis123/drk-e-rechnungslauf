/** @type {import('tailwindcss').Config} */
export default {
  content: {
    relative: true,
    files: [
      './{app,error}.vue',
      './app.config.{js,ts,mjs}',
      './{components,layouts,pages}/**/*.{vue,js,ts,mjs}',
      './{composables,plugins,utils}/**/*.{js,ts,mjs}',
      './spa-loading-template.html',
    ],
  },
  theme: {
    extend: {
      colors: {
        drk_rot: '#e60005',
        softrot: '#e46450',
        dunkelrot: '#a51e0f',
        dunkelblau: '#002d55',
        mittelblau: '#008ccd',
        volltonblau: '#2275d0',
        hellblau: '#ebf5ff',
        dunkelgrau: '#554f4a',
        mittelgrau: '#b4b4b4',
        hellgrau: '#efeeea',
      },
    },
  },
  plugins: [],
}

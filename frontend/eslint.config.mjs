// @ts-check
import withNuxt from './.nuxt/eslint.config.mjs'

export default withNuxt(
  // Reproducible upstream code/types; local adapters, generation and tests remain linted.
  { ignores: ['vendor/rollup-node-resolve/runtime/**', 'vendor/rollup-node-resolve/types/**'] },
)

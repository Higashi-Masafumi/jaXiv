/// <reference types="vitest/config" />
import { reactRouter } from '@react-router/dev/vite'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import tsconfigPaths from 'vite-tsconfig-paths'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { storybookTest } from '@storybook/addon-vitest/vitest-plugin'
import { cloudflare } from '@cloudflare/vite-plugin'
import { unstable_readConfig } from 'wrangler'
const dirname =
  typeof __dirname !== 'undefined'
    ? __dirname
    : path.dirname(fileURLToPath(import.meta.url))

// Workers Builds and Wrangler runtime variables are configured separately.
const define: Record<string, string> = {}
if (process.env.WORKERS_CI === '1') {
  const config = unstable_readConfig({
    config: path.join(dirname, 'wrangler.jsonc'),
  })
  const apiBaseUrl = config.vars.VITE_API_BASE_URL
  if (typeof apiBaseUrl !== 'string' || !apiBaseUrl) {
    throw new Error('VITE_API_BASE_URL is required in wrangler.jsonc')
  }
  define['import.meta.env.VITE_API_BASE_URL'] = JSON.stringify(apiBaseUrl)
  // The commit Workers Builds is building, shown on /licenses so users can get this version's
  // source (AGPL-3.0).
  define['import.meta.env.VITE_SOURCE_COMMIT'] = JSON.stringify(
    process.env.WORKERS_CI_COMMIT_SHA,
  )
}

// More info at: https://storybook.js.org/docs/next/writing-tests/integrations/vitest-addon
export default defineConfig({
  define,
  plugins: [
    tailwindcss(),
    reactRouter(),
    tsconfigPaths(),
    cloudflare({
      viteEnvironment: {
        name: 'ssr',
      },
    }),
  ],
  test: {
    projects: [
      {
        extends: true,
        plugins: [
          // The plugin will run tests for the stories defined in your Storybook config
          // See options at: https://storybook.js.org/docs/next/writing-tests/integrations/vitest-addon#storybooktest
          storybookTest({
            configDir: path.join(dirname, '.storybook'),
          }),
        ],
        test: {
          name: 'storybook',
          browser: {
            enabled: true,
            headless: true,
            provider: 'playwright',
            instances: [
              {
                browser: 'chromium',
              },
            ],
          },
          setupFiles: ['.storybook/vitest.setup.ts'],
        },
      },
    ],
  },
})

import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    include: ['app/lib/pdf-blog-markdown.test.ts'],
    browser: {
      enabled: true,
      headless: true,
      provider: 'playwright',
      instances: [{ browser: 'chromium' }],
    },
  },
})

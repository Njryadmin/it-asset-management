import { defineConfig, devices } from '@playwright/test'

/**
 * E2E 套件独立于前端镜像，直接对已部署的站点跑。
 *
 * 用法（在 e2e/ 目录）：
 *   $env:E2E_BASE_URL='http://192.168.10.250:13080'
 *   $env:E2E_USERNAME='admin'
 *   $env:E2E_PASSWORD='<密码>'
 *   npx playwright test
 */
const baseURL = process.env.E2E_BASE_URL || 'http://192.168.10.250:13080'

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    actionTimeout: 15_000,
    navigationTimeout: 30_000
  },
  projects: [
    {
      name: 'setup',
      testMatch: /.*\.setup\.ts/
    },
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1440, height: 900 },
        storageState: '.auth/admin.json'
      },
      dependencies: ['setup']
    }
  ]
})

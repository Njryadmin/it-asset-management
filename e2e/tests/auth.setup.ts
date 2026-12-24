import { test as setup, expect } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'

const AUTH_DIR = path.join(process.cwd(), '.auth')
const AUTH_FILE = path.join(AUTH_DIR, 'admin.json')

const username = process.env.E2E_USERNAME || 'admin'
const password = process.env.E2E_PASSWORD || ''

setup('登录并保存会话', async ({ page }) => {
  if (!password) {
    throw new Error('请通过环境变量 E2E_PASSWORD 提供登录密码')
  }

  fs.mkdirSync(AUTH_DIR, { recursive: true })

  await page.goto('/login')
  await expect(page.locator('input[type="password"]')).toBeVisible()

  // 登录页的表单控件可能带 id/name，这里用最稳妥的方式定位
  const userInput = page.locator('input[type="text"], input:not([type])').first()
  await userInput.fill(username)
  await page.locator('input[type="password"]').first().fill(password)

  await Promise.all([
    page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 30_000 }),
    page.locator('button[type="submit"], .login-btn, button:has-text("登录")').first().click()
  ])

  // 首次登录会被强制改密；出现时直接失败，提示先手动改密
  if (page.url().includes('/change-password')) {
    throw new Error('该账号仍处于强制改密状态，请先在浏览器里完成改密再跑 E2E')
  }

  await expect(page.locator('.sidebar')).toBeVisible()
  await page.context().storageState({ path: AUTH_FILE })
})

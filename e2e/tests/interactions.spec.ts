import { test, expect, type Page } from '@playwright/test'

/**
 * 交互冒烟：覆盖纯导航测试碰不到的组件行为（全局搜索、页签切换）。
 * 每个用例都同时断言控制台无错误、无 5xx。
 */

const IGNORED_CONSOLE = [
  /favicon/i,
  /Download the Vue Devtools/i,
  /\[vite\]/i
]

function watch(page: Page) {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(`pageerror: ${error.message}`))
  page.on('console', message => {
    if (message.type() !== 'error') return
    const text = message.text()
    if (IGNORED_CONSOLE.some(pattern => pattern.test(text))) return
    errors.push(`console.error: ${text}`)
  })
  page.on('response', response => {
    if (response.status() >= 500) {
      errors.push(`HTTP ${response.status()} ${response.url()}`)
    }
  })
  return errors
}

test.describe('关键交互', () => {
  test('全局搜索：Ctrl+K 打开、输入关键词、Esc 关闭', async ({ page }) => {
    const errors = watch(page)

    await page.goto('/dashboard')
    await expect(page.locator('.sidebar')).toBeVisible()

    await page.keyboard.press('Control+k')
    const dialog = page.locator('.global-search-dialog')
    await expect(dialog).toBeVisible()

    await dialog.locator('input').first().fill('资产')
    // 组件有 300ms 防抖，等请求落地后再判定
    await page.waitForTimeout(1200)
    await page.waitForLoadState('networkidle')
    await expect(dialog.locator('.gs__results')).toBeVisible()

    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()

    expect(errors, `全局搜索过程中出现错误：\n${errors.join('\n')}`).toEqual([])
  })

  test('智能助手：四个页签都能切换', async ({ page }) => {
    const errors = watch(page)

    await page.goto('/ai')
    await expect(page.locator('.header__title')).toContainText('智能助手')

    for (const label of ['智能问答', '智能建议', '智能导入', '智能导出']) {
      const tab = page.locator('.el-tabs__item', { hasText: label }).first()
      await expect(tab, `页签「${label}」应可见`).toBeVisible()
      await tab.click()
      await expect(tab, `页签「${label}」应处于激活状态`).toHaveClass(/is-active/)
      await page.waitForLoadState('networkidle')
    }

    expect(errors, `切换智能助手页签时出现错误：\n${errors.join('\n')}`).toEqual([])
  })

  test('系统设置：邮件通知与智能助手页签可切换', async ({ page }) => {
    const errors = watch(page)

    await page.goto('/settings')
    await expect(page.locator('.header__title')).toContainText('系统设置')

    for (const label of ['邮件通知', '智能助手']) {
      const tab = page.locator('.el-tabs__item', { hasText: label }).first()
      await expect(tab, `页签「${label}」应可见`).toBeVisible()
      await tab.click()
      await expect(tab, `页签「${label}」应处于激活状态`).toHaveClass(/is-active/)
      await page.waitForLoadState('networkidle')
    }

    expect(errors, `切换设置页签时出现错误：\n${errors.join('\n')}`).toEqual([])
  })
})

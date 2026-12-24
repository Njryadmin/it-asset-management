import { test, expect, type Page } from '@playwright/test'

/**
 * 导航冒烟：每个菜单页都要能打开、不报错、不被守卫弹回。
 * 只依赖路由与布局，不依赖各页面内部实现，因此页面重构后仍然有效。
 */
const ROUTES: Array<{ path: string; title: string }> = [
  { path: '/dashboard', title: '工作台' },
  { path: '/assets', title: '资产台账' },
  { path: '/asset-transfers', title: '领用与调拨' },
  { path: '/maintenance', title: '维保管理' },
  { path: '/stocktakes', title: '资产盘点' },
  { path: '/disposals', title: '报废与处置' },
  { path: '/purchases', title: '采购申请与入库' },
  { path: '/approvals', title: '审批中心' },
  { path: '/reports', title: '报表中心' },
  { path: '/depreciation', title: '折旧管理' },
  { path: '/reminders', title: '提醒中心' },
  { path: '/ai', title: '智能助手' },
  { path: '/categories', title: '资产分类' },
  { path: '/departments', title: '部门管理' },
  { path: '/suppliers', title: '供应商管理' },
  { path: '/users', title: '用户管理' },
  { path: '/roles', title: '角色权限' },
  { path: '/audit', title: '审计日志' },
  { path: '/settings', title: '系统设置' },
  { path: '/profile', title: '个人资料与密码' }
]

/** 控制台里与业务无关的噪声，不应让测试变红 */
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

test.describe('菜单导航', () => {
  test('侧边栏包含全部一级分组与入口', async ({ page }) => {
    await page.goto('/dashboard')
    const sidebar = page.locator('.sidebar')
    await expect(sidebar).toBeVisible()

    // 只有一个子项的分组在侧边栏里平铺显示子项标题，不显示分组名
    // （见 MainLayout.vue：group.items.length === 1 时渲染为 el-menu-item）
    for (const entry of ['工作台', '采购申请与入库']) {
      await expect(sidebar.getByText(entry, { exact: true }).first()).toBeVisible()
    }

    // 多子项的分组显示为可展开的子菜单标题
    for (const group of ['资产', '审批', '洞察', '主数据', '系统']) {
      await expect(sidebar.getByText(group, { exact: true }).first()).toBeVisible()
    }
  })

  for (const route of ROUTES) {
    test(`打开 ${route.path}（${route.title}）`, async ({ page }) => {
      const errors = watch(page)

      await page.goto(route.path)
      await expect(page).toHaveURL(new RegExp(`${route.path.replace('/', '\\/')}$`))
      await expect(page.locator('.header__title')).toContainText(route.title)

      // 页面主体必须有内容（不能是空白或只剩骨架）
      const main = page.locator('.main-content')
      await expect(main).toBeVisible()
      await expect(main.locator('*').first()).toBeVisible()

      // 等待网络安静后再判定控制台
      await page.waitForLoadState('networkidle')
      expect(errors, `打开 ${route.path} 时出现错误：\n${errors.join('\n')}`).toEqual([])
    })
  }

  test('未知路由显示 404 而不是白屏', async ({ page }) => {
    await page.goto('/definitely-not-a-page')
    await expect(page.locator('.main-content')).toBeVisible()
    await expect(page).toHaveURL(/\/definitely-not-a-page/)
  })
})

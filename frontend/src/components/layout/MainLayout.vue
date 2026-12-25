<template>
  <el-container class="layout-container">

    <!-- Mobile Overlay -->
    <div
      v-if="sidebarVisible"
      class="sidebar-overlay"
      @click="sidebarVisible = false"
    />

    <!-- Sidebar -->
    <el-aside
      class="sidebar"
      :class="{ 'sidebar--open': sidebarVisible }"
    >
      <div class="sidebar__header">
        <div class="sidebar__logo" @click="$router.push('/')">
          <img v-if="siteLogo" :src="siteLogo" class="sidebar__logo-img" alt="logo" />
          <span v-else class="sidebar__logo-icon">💻</span>
        </div>
      </div>

      <el-menu
        :default-active="activePath"
        router
        class="sidebar__menu"
        :collapse="false"
        :unique-opened="true"
        @select="onMenuSelect"
      >
        <template v-for="group in visibleGroups" :key="group.key">
          <!-- Single-entry groups stay flat -->
          <el-menu-item v-if="group.items.length === 1" :index="group.items[0].path">
            <el-icon aria-hidden="true"><component :is="group.items[0].icon" /></el-icon>
            <span>{{ group.items[0].title }}</span>
          </el-menu-item>

          <el-sub-menu v-else :index="group.key">
            <template #title>
              <el-icon aria-hidden="true"><component :is="group.icon" /></el-icon>
              <span>{{ group.title }}</span>
            </template>
            <el-menu-item
              v-for="item in group.items"
              :key="item.path"
              :index="item.path"
            >
              <el-icon aria-hidden="true"><component :is="item.icon" /></el-icon>
              <span>{{ item.title }}</span>
            </el-menu-item>
          </el-sub-menu>
        </template>
      </el-menu>

      <div class="sidebar__footer">
        <div class="sidebar__version">{{ appVersion }}</div>
      </div>
    </el-aside>

    <!-- Main Area -->
    <el-container class="main-area">

      <!-- Breadcrumb (derived from route meta, no hardcoded path checks) -->
      <div class="breadcrumb-bar" v-if="breadcrumbs.length > 1">
        <el-breadcrumb separator="/">
          <el-breadcrumb-item
            v-for="crumb in breadcrumbs"
            :key="crumb.label"
            :to="crumb.to"
          >
            {{ crumb.label }}
          </el-breadcrumb-item>
        </el-breadcrumb>
      </div>

      <!-- Header -->
      <el-header class="header">
        <!-- Hamburger (mobile only) -->
        <button
          class="hamburger"
          :class="{ 'hamburger--active': sidebarVisible }"
          @click="sidebarVisible = !sidebarVisible"
          aria-label="切换菜单"
        >
          <span /><span /><span />
        </button>

        <!-- Page title -->
        <div class="header__title">
          {{ pageTitle }}
        </div>

        <div class="header__right">
          <!-- Global search (Ctrl+K / Cmd+K) -->
          <button
            type="button"
            class="theme-toggle"
            @click="searchVisible = true"
            title="全局搜索（Ctrl+K）"
            aria-label="全局搜索"
          >
            <el-icon :size="18"><Search /></el-icon>
          </button>

          <!-- Theme Toggle (Lobe Theme style) -->
          <button
            type="button"
            class="theme-toggle"
            @click="toggleTheme"
            :title="currentTheme === 'dark' ? '切换浅色主题' : '切换深色主题'"
            :aria-label="currentTheme === 'dark' ? '切换浅色主题' : '切换深色主题'"
          >
            <el-icon :size="18">
              <Sunny v-if="currentTheme === 'dark'" />
              <Moon v-else />
            </el-icon>
          </button>

          <!-- User dropdown -->
          <el-dropdown trigger="click" @command="handleCommand">
            <button type="button" class="user-info" aria-label="用户菜单">
              <span class="user-avatar" aria-hidden="true">
                <el-icon><User /></el-icon>
              </span>
              <span class="user-name">{{ authStore.user?.fullName || authStore.user?.username }}</span>
              <el-icon class="chevron" aria-hidden="true"><ArrowDown /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">
                  <el-icon><User /></el-icon>
                  个人资料与密码
                </el-dropdown-item>
                <el-dropdown-item v-if="has('settings:read')" command="settings">
                  <el-icon><Setting /></el-icon>
                  系统设置
                </el-dropdown-item>
                <el-dropdown-item command="logout" divided>
                  <el-icon><SwitchButton /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <!-- Content -->
      <!-- 不要用 <transition mode="out-in"> 包裹动态路由组件：Vue 3.5 下第二次切换会丢失
           离场回调（afterLeave 不触发 → transition 的 isLeaving 永久为 true），内容区白屏
           且之后所有路由切换都只渲染空占位。淡入效果改由 CSS 动画实现（见 global.css）。 -->
      <el-main class="main-content">
        <router-view v-slot="{ Component }">
          <component :is="Component" />
        </router-view>
      </el-main>

    </el-container>

    <!-- 全局搜索对话框（el-dialog 自带 append-to-body，不会影响布局） -->
    <GlobalSearch v-model:visible="searchVisible" />
  </el-container>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import type { Component } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { usePermissions } from '@/composables/usePermissions'
import { settingsApi } from '@/api/settings'
import GlobalSearch from '@/components/common/GlobalSearch.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Sunny, Moon, ArrowDown, SwitchButton, Search,
  Odometer, Box, ShoppingCart, DocumentChecked, DataAnalysis, Grid, Setting, User,
  Tools, RefreshRight, Wallet, Histogram, Clock, OfficeBuilding, Shop,
  Bell, Cpu, Delete, Key, Checked
} from '@element-plus/icons-vue'

interface MenuItem {
  path: string
  title: string
  icon: Component
  permission?: string
}

interface MenuGroup {
  key: string
  title: string
  icon: Component
  items: MenuItem[]
}

/** Menu structure: 工作台 / 资产 / 采购 / 审批 / 洞察 / 主数据 / 系统 */
const MENU_GROUPS: MenuGroup[] = [
  {
    key: 'workbench',
    title: '工作台',
    icon: Odometer,
    items: [
      { path: '/dashboard', title: '工作台', icon: Odometer }
    ]
  },
  {
    key: 'assets',
    title: '资产',
    icon: Box,
    items: [
      { path: '/assets', title: '资产台账', icon: Box, permission: 'assets:read' },
      { path: '/asset-transfers', title: '领用与调拨', icon: RefreshRight, permission: 'transfers:read' },
      { path: '/maintenance', title: '维保管理', icon: Tools, permission: 'maintenance:read' },
      { path: '/stocktakes', title: '资产盘点', icon: Checked, permission: 'stocktakes:read' },
      { path: '/disposals', title: '报废与处置', icon: Delete, permission: 'disposals:read' }
    ]
  },
  {
    key: 'purchase',
    title: '采购',
    icon: ShoppingCart,
    items: [
      { path: '/purchases', title: '采购申请与入库', icon: ShoppingCart, permission: 'purchases:read' }
    ]
  },
  {
    key: 'approval',
    title: '审批',
    icon: DocumentChecked,
    items: [
      { path: '/approvals', title: '审批中心', icon: Clock, permission: 'approvals:read' },
      { path: '/approval-flows', title: '流程配置', icon: Setting, permission: 'approvals:config' }
    ]
  },
  {
    key: 'insight',
    title: '洞察',
    icon: DataAnalysis,
    items: [
      { path: '/reports', title: '报表中心', icon: DataAnalysis, permission: 'reports:read' },
      { path: '/depreciation', title: '折旧管理', icon: Wallet, permission: 'depreciation:read' },
      { path: '/reminders', title: '提醒中心', icon: Bell },
      { path: '/ai', title: '智能助手', icon: Cpu, permission: 'ai:use' }
    ]
  },
  {
    key: 'master',
    title: '主数据',
    icon: Grid,
    items: [
      { path: '/categories', title: '资产分类', icon: Grid, permission: 'categories:read' },
      { path: '/departments', title: '部门管理', icon: OfficeBuilding, permission: 'departments:read' },
      { path: '/suppliers', title: '供应商管理', icon: Shop, permission: 'suppliers:read' }
    ]
  },
  {
    key: 'system',
    title: '系统',
    icon: Setting,
    items: [
      { path: '/users', title: '用户管理', icon: User, permission: 'users:read' },
      { path: '/roles', title: '角色权限', icon: Key, permission: 'roles:read' },
      { path: '/audit', title: '审计日志', icon: Histogram, permission: 'audit:read' },
      { path: '/settings', title: '系统设置', icon: Setting, permission: 'settings:read' }
    ]
  }
]

/** Detail routes highlight their list entry in the sidebar */
const ACTIVE_PATH_ALIASES: Array<[string, string]> = [
  ['/assets/', '/assets'],
  ['/stocktakes/', '/stocktakes'],
  ['/approval-instances/', '/approvals']
]

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const { has } = usePermissions()
const sidebarVisible = ref(false)
const searchVisible = ref(false)
const loggingOut = ref(false)
const siteLogo = ref('')
const siteName = ref('')
const appVersion = ref('v3.1.0')
const currentTheme = ref((window as any).__getTheme?.() || 'default')

// Global search shortcut: Ctrl+K / Cmd+K (ignored while typing in a field)
function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  return target.isContentEditable
}

function onGlobalKeydown(event: KeyboardEvent) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return
  if (event.key.toLowerCase() !== 'k') return
  if (isEditableTarget(event.target)) return
  event.preventDefault()
  searchVisible.value = true
}

function toggleTheme() {
  ;(window as any).__toggleTheme?.()
  currentTheme.value = (window as any).__getTheme?.() || 'default'
}

const visibleGroups = computed<MenuGroup[]>(() =>
  MENU_GROUPS
    .map(group => ({ ...group, items: group.items.filter(item => !item.permission || has(item.permission)) }))
    .filter(group => group.items.length > 0)
)

const activePath = computed(() => {
  const path = route.path
  for (const [prefix, target] of ACTIVE_PATH_ALIASES) {
    if (path.startsWith(prefix) && path !== prefix) return target
  }
  return path
})

const pageTitle = computed(() => route.meta?.title || 'IT资产管理系统')

const breadcrumbs = computed(() => {
  const crumbs: Array<{ label: string; to?: { path: string } }> = [
    { label: '首页', to: { path: '/dashboard' } }
  ]
  const group = route.meta?.group
  const title = route.meta?.title
  if (group && group !== title) {
    crumbs.push({ label: group })
  }
  if (title) {
    crumbs.push({ label: title })
  }
  return crumbs
})

function onMenuSelect() {
  // Close sidebar on mobile after selecting a menu item
  if (window.innerWidth < 768) {
    sidebarVisible.value = false
    document.body.style.overflow = ''
  }
}

function handleCommand(command: string) {
  if (command === 'logout') {
    if (loggingOut.value) return
    ElMessageBox.confirm('确定要退出登录吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    }).then(async () => {
      if (loggingOut.value) return
      loggingOut.value = true
      try {
        // Revokes the token server-side before clearing local state
        await authStore.logout()
        ElMessage.success('已退出登录')
        await router.push('/login')
      } finally {
        loggingOut.value = false
      }
    }).catch(() => {})
  } else if (command === 'settings') {
    router.push('/settings')
  } else if (command === 'profile') {
    router.push('/profile')
  }
}

// Close the mobile sidebar when the viewport becomes desktop-sized.
// matchMedia fires a real event (window.innerWidth is not reactive).
const desktopQuery = window.matchMedia('(min-width: 768px)')

function onViewportChange(event: MediaQueryListEvent | MediaQueryList) {
  if (event.matches) {
    sidebarVisible.value = false
    document.body.style.overflow = ''
  }
}

// Prevent body scroll when mobile sidebar is open
watch(sidebarVisible, (visible) => {
  if (window.innerWidth < 768) {
    document.body.style.overflow = visible ? 'hidden' : ''
  }
})

// Fetch user and settings on mount
onMounted(async () => {
  desktopQuery.addEventListener('change', onViewportChange)
  onViewportChange(desktopQuery)
  window.addEventListener('keydown', onGlobalKeydown)
  if (authStore.token && !authStore.user) {
    authStore.fetchUser().catch(() => {})
  }
  // Branding comes from the public endpoint so it renders without settings:read
  try {
    const res = await settingsApi.getPublic()
    const data = (res.data || {}) as any
    siteLogo.value = data.logoUrl || ''
    siteName.value = data.systemName || data.siteName || 'IT资产'
    appVersion.value = data.version || 'v3.1.0'
  } catch {
    // ignore — defaults stay
  }
})

onBeforeUnmount(() => {
  desktopQuery.removeEventListener('change', onViewportChange)
  window.removeEventListener('keydown', onGlobalKeydown)
  document.body.style.overflow = ''
})
</script>

<style scoped>
/* ── Layout ── */
.layout-container {
  height: 100vh;
  display: flex;
  overflow: hidden;
}

/* ── Sidebar ── */
.sidebar {
  width: 220px !important;
  min-width: 220px;
  background-color: var(--sidebar-bg);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: transform var(--transition-normal), background-color var(--transition-slow);
  z-index: 100;
  flex-shrink: 0;
  box-shadow: 2px 0 12px rgba(0, 0, 0, 0.06);
  border-right: 1px solid var(--sidebar-border);
}

.sidebar__header {
  height: 60px;
  display: flex;
  align-items: center;
  padding: 8px 12px;
  border-bottom: 1px solid var(--sidebar-border);
  flex-shrink: 0;
}

.sidebar__logo {
  display: flex;
  align-items: center;
  cursor: pointer;
  width: 100%;
  padding: 16px 20px;
  min-height: 72px;
  box-sizing: border-box;
}

.sidebar__logo-img {
  width: 100%;
  max-height: 80px;
  object-fit: contain;
  border-radius: var(--radius-md);
}

.sidebar__logo-icon {
  font-size: 20px;
}

.sidebar__logo-text {
  font-size: 16px;
  font-weight: 700;
  color: var(--sidebar-text);
  letter-spacing: 1px;
}

/* ── Menu ── */
.sidebar__menu {
  flex: 1;
  border-right: none !important;
  background-color: transparent !important;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 6px 0;
}

.sidebar__menu :deep(.el-menu-item) {
  height: 48px;
  line-height: 48px;
  margin: 2px 10px;
  border-radius: var(--radius-md);
  padding-left: 16px !important;
  padding-right: 16px !important;
  font-size: 14px;
  color: var(--sidebar-text) !important;
  background-color: transparent !important;
  transition: background-color var(--transition-fast), color var(--transition-fast);
  display: flex;
  align-items: center;
  gap: 10px;
}

.sidebar__menu :deep(.el-menu-item:hover) {
  background-color: var(--sidebar-bg-hover) !important;
  color: var(--sidebar-text-active) !important;
}

.sidebar__menu :deep(.el-menu-item.is-active) {
  background-color: var(--sidebar-bg-active) !important;
  color: var(--sidebar-text-active) !important;
}

.sidebar__menu :deep(.el-menu-item.is-active .el-icon) {
  color: var(--sidebar-icon-active) !important;
}

.sidebar__menu :deep(.el-menu-item .el-icon) {
  font-size: 17px;
  color: var(--sidebar-icon);
  flex-shrink: 0;
}

.sidebar__menu :deep(.el-menu-item span) {
  font-weight: 500;
}

/* Sub-menu */
.sidebar__menu :deep(.el-sub-menu__title) {
  height: 48px;
  line-height: 48px;
  margin: 2px 10px;
  border-radius: var(--radius-md);
  padding-left: 16px !important;
  padding-right: 16px !important;
  font-size: 14px;
  color: var(--sidebar-text) !important;
  background-color: transparent !important;
  transition: background-color var(--transition-fast), color var(--transition-fast);
  display: flex;
  align-items: center;
  gap: 10px;
}

.sidebar__menu :deep(.el-sub-menu__title:hover) {
  background-color: var(--sidebar-bg-hover) !important;
  color: var(--sidebar-text-active) !important;
}

.sidebar__menu :deep(.el-sub-menu__title .el-icon) {
  font-size: 17px;
  color: var(--sidebar-icon);
  flex-shrink: 0;
}

.sidebar__menu :deep(.el-sub-menu__title span) {
  font-weight: 500;
}

.sidebar__menu :deep(.el-sub-menu .el-menu-item) {
  height: 44px;
  line-height: 44px;
  margin: 1px 10px 1px 16px;
  padding-left: 44px !important;
  padding-right: 16px !important;
  font-size: 13px;
  min-width: 0;
}

.sidebar__menu :deep(.el-sub-menu .el-menu-item .el-icon) {
  font-size: 16px;
}

/* Sub-menu item active state */
.sidebar__menu :deep(.el-sub-menu .el-menu-item.is-active) {
  background-color: var(--sidebar-bg-active) !important;
  color: var(--sidebar-text-active) !important;
  border-radius: var(--radius-md);
}

.sidebar__menu :deep(.el-sub-menu .el-menu-item.is-active .el-icon) {
  color: var(--sidebar-icon-active) !important;
}

/* Sub-menu opened state - parent title icon */
.sidebar__menu :deep(.el-sub-menu.is-opened > .el-sub-menu__title .el-icon) {
  color: var(--sidebar-icon-active) !important;
}

.sidebar__footer {
  padding: 12px 20px;
  border-top: 1px solid var(--sidebar-border);
  flex-shrink: 0;
}

.sidebar__version {
  font-size: 11px;
  color: var(--text-muted);
  text-align: center;
}

/* ── Overlay (mobile) ── */
.sidebar-overlay {
  display: none;
  position: fixed;
  inset: 0;
  background: var(--overlay-bg);
  backdrop-filter: var(--overlay-blur);
  z-index: 99;
}

/* ── Breadcrumb ── */
.breadcrumb-bar {
  padding: 8px 20px;
  background: var(--bg-page);
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

/* ── Header ── */
.header {
  height: var(--header-height) !important;
  display: flex;
  align-items: center;
  padding: 0 20px !important;
  background-color: var(--header-bg);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border-bottom: 1px solid var(--header-border);
  box-shadow: var(--header-shadow);
  z-index: 10;
  flex-shrink: 0;
  gap: 12px;
  transition: background-color var(--transition-slow), border-color var(--transition-base);
  overflow: hidden;
}

.header__title {
  flex: 1;
  font-size: 15px;
  font-weight: 600;
  color: var(--header-text);
}

.header__right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
  overflow: hidden;
}

/* ── Theme Toggle Button ── */
.theme-toggle {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border: none;
  background: var(--bg-hover);
  border-radius: var(--radius-md);
  cursor: pointer;
  color: var(--text-secondary);
  transition: background-color var(--transition-fast), color var(--transition-fast), box-shadow var(--transition-fast), transform var(--transition-fast);
  flex-shrink: 0;
}
.theme-toggle:hover {
  background: var(--bg-active);
  color: var(--text-primary);
  box-shadow: var(--shadow-sm);
  transform: scale(1.05);
}
.theme-toggle:active {
  transform: scale(0.94);
}

/* ── Hamburger ── */
.hamburger {
  display: none;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  width: 36px;
  height: 36px;
  background: none;
  border: none;
  cursor: pointer;
  padding: 6px;
  border-radius: var(--radius-sm);
  transition: background-color var(--transition-fast);
}
.hamburger:hover {
  background-color: var(--bg-hover);
}
.hamburger span {
  display: block;
  height: 2px;
  background-color: var(--header-text);
  border-radius: 1px;
  transition: all var(--transition-fast);
}
.hamburger--active span:nth-child(1) {
  transform: translateY(7px) rotate(45deg);
}
.hamburger--active span:nth-child(2) {
  opacity: 0;
}
.hamburger--active span:nth-child(3) {
  transform: translateY(-7px) rotate(-45deg);
}

/* ── User Info ── */
.user-info {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  padding: 5px 10px;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  border-radius: var(--radius-md);
  transition: background-color var(--transition-fast);
  max-width: 180px;
  overflow: hidden;
}
.user-info:hover {
  background-color: var(--bg-hover);
}
.theme-toggle:focus-visible,
.user-info:focus-visible,
.hamburger:focus-visible {
  outline: 2px solid var(--border-focus);
  outline-offset: 2px;
}
.user-avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--primary);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 14px;
  flex-shrink: 0;
}
.user-name {
  font-size: 14px;
  font-weight: 500;
  color: var(--header-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex-shrink: 0;
  max-width: 100px;
}
.chevron {
  color: var(--header-text-secondary);
  font-size: 12px;
}

/* ── Main Content ── */
.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  min-width: 0;
}

.main-content {
  flex: 1;
  overflow-y: auto;
  background: var(--bg-page);
  padding: var(--space-4);
  transition: background-color var(--transition-slow);
}

/* ── 路由页面淡入由 CSS 动画实现（见 global.css 的 .main-content > *），
      不再使用 <transition mode="out-in">
      ── */

/* ── Responsive: Mobile ── */
@media (max-width: 768px) {
  .hamburger {
    display: flex;
  }

  .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    width: 220px !important;
    min-width: 220px;
    transform: translateX(-100%);
    z-index: var(--z-fixed);
    box-shadow: 4px 0 24px rgba(0, 0, 0, 0.2);
  }

  .sidebar--open {
    transform: translateX(0);
  }

  .sidebar-overlay {
    display: block;
  }

  .user-name {
    display: none;
  }

  .header {
    padding: 0 16px !important;
  }

  .main-content {
    padding: var(--space-3);
  }
}

/* Dropdown menu fix - ensure proper rendering */
.el-dropdown-menu {
  border-radius: var(--radius-lg) !important;
  border: 1px solid var(--border) !important;
  box-shadow: var(--shadow-xl) !important;
  background-color: var(--card-bg) !important;
  overflow: visible;
  z-index: var(--z-dropdown) !important;
  max-width: calc(100vw - 32px);
  position: relative;
}
.el-dropdown-menu::before {
  display: none;
}
</style>

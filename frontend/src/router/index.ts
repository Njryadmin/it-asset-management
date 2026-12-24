import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

// Extend route meta type
declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    requiresAuth?: boolean
    /** Permission code(s) required to enter the route (any of them grants access) */
    permission?: string | string[]
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    meta: { title: '登录', requiresAuth: false },
    name: 'Login',
    component: () => import('@/views/auth/Login.vue'),
  },
  {
    path: '/change-password',
    meta: { title: '修改密码', requiresAuth: true },
    name: 'ChangePassword',
    component: () => import('@/views/auth/ChangePassword.vue'),
  },
  {
    path: '/',
    component: () => import('@/components/layout/MainLayout.vue'),
    meta: { requiresAuth: true },
    children: [
      {
        path: '',
        redirect: '/dashboard'
      },
      {
        path: 'dashboard',
        meta: { title: '仪表盘' },
        name: 'Dashboard',
        component: () => import('@/views/dashboard/Dashboard.vue')
      },
      {
        path: 'assets',
        meta: { title: '资产管理', permission: 'assets:read' },
        name: 'Assets',
        component: () => import('@/views/assets/AssetList.vue')
      },
      {
        path: 'assets/create',
        meta: { title: '新增资产', permission: 'assets:write' },
        name: 'AssetCreate',
        component: () => import('@/views/assets/AssetForm.vue')
      },
      {
        path: 'assets/:id/edit',
        meta: { title: '编辑资产', permission: 'assets:write' },
        name: 'AssetEdit',
        component: () => import('@/views/assets/AssetForm.vue')
      },
      {
        path: 'assets/:id',
        meta: { title: '资产详情', permission: 'assets:read' },
        name: 'AssetDetail',
        component: () => import('@/views/assets/AssetDetail.vue'),
      },
      {
        path: 'categories',
        meta: { title: '分类管理', permission: 'categories:read' },
        name: 'Categories',
        component: () => import('@/views/categories/CategoryList.vue')
      },
      {
        path: 'suppliers',
        meta: { title: '供应商管理', permission: 'suppliers:read' },
        name: 'Suppliers',
        component: () => import('@/views/suppliers/SupplierList.vue')
      },
      {
        path: 'purchases',
        meta: { title: '采购管理', permission: 'purchases:read' },
        name: 'Purchases',
        component: () => import('@/views/purchases/PurchaseList.vue')
      },
      {
        path: 'maintenance',
        meta: { title: '维保记录', permission: 'maintenance:read' },
        name: 'Maintenance',
        component: () => import('@/views/maintenance/AssetMaintenance.vue')
      },
      {
        path: 'users',
        meta: { title: '用户管理', permission: 'users:read' },
        name: 'Users',
        component: () => import('@/views/users/UserList.vue')
      },
      {
        path: 'settings',
        meta: { title: '系统设置', permission: 'settings:read' },
        name: 'Settings',
        component: () => import('@/views/settings/Settings.vue')
      },
      {
        path: 'departments',
        meta: { title: '部门管理', permission: 'departments:read' },
        name: 'Departments',
        component: () => import('@/views/departments/DepartmentList.vue')
      },
      {
        path: 'audit',
        meta: { title: '审计日志', permission: 'audit:read' },
        name: 'AuditLog',
        component: () => import('@/views/audit/AuditLogList.vue'),
      },
      {
        path: 'approvals',
        meta: { title: '我的申请', permission: 'approvals:read' },
        name: 'Approvals',
        component: () => import('@/views/approvals/ApprovalList.vue'),
      },
      {
        path: 'approval-instances/:id',
        meta: { title: '审批详情', permission: 'approvals:read' },
        name: 'ApprovalInstanceDetail',
        component: () => import('@/views/approvals/ApprovalInstanceDetail.vue'),
      },
      {
        path: 'approval-flows',
        meta: { title: '审批流程', permission: 'approvals:config' },
        name: 'ApprovalFlowConfig',
        component: () => import('@/views/approvals/ApprovalFlowConfig.vue'),
      },
      {
        path: 'reports',
        meta: { title: '统计报表', permission: 'reports:read' },
        name: 'AssetReports',
        component: () => import('@/views/reports/AssetReports.vue'),
      },
      {
        path: 'depreciation',
        meta: { title: '折旧管理', permission: 'depreciation:read' },
        name: 'Depreciation',
        component: () => import('@/views/reports/DepreciationReport.vue'),
      },
      {
        path: 'asset-transfers',
        meta: { title: '资产调拨', permission: 'transfers:read' },
        name: 'AssetTransfers',
        component: () => import('@/views/assets/AssetTransferList.vue'),
      },
      {
        path: '403',
        meta: { title: '无权限访问' },
        name: 'Forbidden',
        component: () => import('@/views/error/Forbidden.vue'),
      },
      {
        path: ':pathMatch(.*)*',
        meta: { title: '页面不存在' },
        name: 'NotFound',
        component: () => import('@/views/error/NotFound.vue'),
      }
    ]
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach(async (to) => {
  const authStore = useAuthStore()

  // Login page is the only anonymous route
  if (to.name === 'Login') {
    return authStore.isLoggedIn() ? { path: '/' } : true
  }

  if (!authStore.isLoggedIn()) {
    return {
      path: '/login',
      query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : undefined
    }
  }

  // Re-check /auth/me on every navigation: password_change_required, permissions and roles
  // can change server-side mid-session (the login response flag is not authoritative).
  try {
    await authStore.fetchUser()
  } catch (error: any) {
    if (error?.response?.status === 401) {
      authStore.clearSession()
      return { path: '/login' }
    }
    // Transient failure: fall back to the cached profile when we have one
    if (!authStore.user) {
      return { path: '/login' }
    }
  }

  const mustChangePassword = authStore.user?.passwordChangeRequired === true
  if (mustChangePassword) {
    return to.name === 'ChangePassword' ? true : { path: '/change-password' }
  }
  if (to.name === 'ChangePassword') {
    return { path: '/' }
  }

  // Permission-gated routes
  const required = to.meta.permission
  if (required) {
    const codes = Array.isArray(required) ? required : [required]
    if (!authStore.hasAnyPermission(codes)) {
      ElMessage.error('您没有访问该页面的权限')
      return { name: 'Forbidden' }
    }
  }

  return true
})

// Dynamic document title
router.afterEach((to) => {
  const title = to.meta?.title
    ? to.meta.title + ' - IT资产管理系统'
    : 'IT资产管理系统'
  document.title = title
})

export default router

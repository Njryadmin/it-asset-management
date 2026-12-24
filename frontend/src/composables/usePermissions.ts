import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'

/**
 * Single permission layer for the UI.
 * Permission codes come from GET /auth/me (`permissions: string[]`).
 * `isSuperuser` is treated as a superset of every permission (backward compatible).
 */
export function usePermissions() {
  const authStore = useAuthStore()

  const isSuperuser = computed(() => authStore.isSuperuser)
  const permissions = computed<string[]>(() => authStore.permissionCodes)

  function has(code: string): boolean {
    return authStore.hasPermission(code)
  }

  function hasAny(codes: string[]): boolean {
    return authStore.hasAnyPermission(codes)
  }

  return { has, hasAny, isSuperuser, permissions }
}

export type PermissionCode =
  | 'assets:read' | 'assets:write' | 'assets:delete' | 'assets:import' | 'assets:export' | 'assets:assign'
  | 'categories:read' | 'categories:write'
  | 'suppliers:read' | 'suppliers:write'
  | 'departments:read' | 'departments:write'
  | 'purchases:read' | 'purchases:create' | 'purchases:approve' | 'purchases:purchase'
  | 'approvals:read' | 'approvals:act' | 'approvals:config'
  | 'transfers:read' | 'transfers:write'
  | 'maintenance:read' | 'maintenance:write'
  | 'depreciation:read' | 'depreciation:write'
  | 'reports:read'
  | 'audit:read'
  | 'users:read' | 'users:write'
  | 'settings:read' | 'settings:write'
  | 'roles:read' | 'roles:write'
  | 'attachments:read' | 'attachments:write'
  | 'disposals:read' | 'disposals:write' | 'disposals:approve'
  | 'stocktakes:read' | 'stocktakes:write'
  | 'notifications:read' | 'notifications:write'
  | 'ai:use'

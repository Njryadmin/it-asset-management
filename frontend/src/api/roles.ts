import request from './request'

export interface Role {
  id?: number
  code: string
  name?: string | null
  description?: string | null
  /** Permission codes granted by this role (backend may name it permissionCodes / permissions / permission_codes) */
  permissionCodes?: string[]
  permissions?: string[]
  isSystem?: boolean
}

export type ScopeType = 'global' | 'department'

export interface RoleAssignment {
  role_code: string
  scope_type: ScopeType
  scope_id: number | null
}

/** Chinese display names for the seeded role codes (fallback when backend gives no name) */
export const ROLE_LABELS: Record<string, string> = {
  admin: '系统管理员',
  asset_manager: '资产管理员',
  approver: '审批人',
  auditor: '审计员',
  viewer: '只读用户',
  dept_owner: '部门负责人'
}

function toArray<T>(data: any): T[] {
  if (Array.isArray(data)) return data
  if (data && Array.isArray(data.items)) return data.items
  if (data && Array.isArray(data.roles)) return data.roles
  if (data && Array.isArray(data.assignments)) return data.assignments
  return []
}

export const rolesApi = {
  /** GET /roles — requires roles:read. Returns roles with their permission codes. */
  async list(): Promise<Role[]> {
    const res = await request.get('/roles')
    return toArray<Role>(res.data)
  },

  /** GET /users/{id}/roles — current assignments of a user. */
  async getUserRoles(userId: number): Promise<RoleAssignment[]> {
    const res = await request.get(`/users/${userId}/roles`)
    const raw = toArray<any>(res.data)
    return raw
      .filter(item => item && (item.roleCode || item.role_code || item.code))
      .map(item => ({
        role_code: item.roleCode || item.role_code || item.code,
        scope_type: (item.scopeType || item.scope_type || 'global') as ScopeType,
        scope_id: item.scopeId ?? item.scope_id ?? null
      }))
  },

  /** PUT /users/{id}/roles — replaces the user's role assignments. Requires users:write. */
  setUserRoles(userId: number, assignments: RoleAssignment[]) {
    return request.put(`/users/${userId}/roles`, { assignments })
  },

  /** GET /roles/permissions — map of permission code → Chinese label. */
  async listPermissions(): Promise<Record<string, string>> {
    const res = await request.get('/roles/permissions')
    const data = res.data
    if (data && typeof data === 'object' && !Array.isArray(data)) {
      return data as Record<string, string>
    }
    return {}
  }
}

import request from './request'

/**
 * 全局搜索（Ctrl+K）。
 *
 * 响应是**分组数组** `[{ type, items }]`：实体类型放在 `type` 值里，
 * 因为前端响应拦截器会把 snake_case 字典键改写成 camelCase。
 * 调用者无权限的分组不会出现在数组里；关键词不足 2 个字符时各组 items 为空。
 */
export type SearchGroupType = 'assets' | 'purchases' | 'suppliers' | 'departments' | 'users'

export interface SearchAssetItem {
  id: number
  assetCode: string
  name: string
  status: string
  departmentName: string | null
}

export interface SearchPurchaseItem {
  id: number
  title: string
  status: string
}

export interface SearchNameItem {
  id: number
  name: string
}

export interface SearchUserItem {
  id: number
  username: string
  fullName: string | null
}

export interface SearchGroup {
  type: SearchGroupType | string
  items: Array<SearchAssetItem | SearchPurchaseItem | SearchNameItem | SearchUserItem>
}

export const SEARCH_GROUP_LABELS: Record<string, string> = {
  assets: '资产',
  purchases: '采购申请',
  suppliers: '供应商',
  departments: '部门',
  users: '用户'
}

export const searchApi = {
  /** GET /search?q=关键词&limit=每组条数（默认 10，最大 50） */
  query(q: string, limit = 10) {
    return request.get<SearchGroup[]>('/search', { params: { q, limit } })
  }
}

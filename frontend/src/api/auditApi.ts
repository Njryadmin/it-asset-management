import request from './request'

export interface AuditLogItem {
  id: number
  bizType: string
  bizId: number | null
  action: 'CREATE' | 'UPDATE' | 'DELETE' | 'APPROVE' | 'REJECT'
  assetCode: string | null
  actorId: number | null
  actorName: string | null
  actorIp: string | null
  beforeState: Record<string, any> | null
  afterState: Record<string, any> | null
  changeSummary: string | null
  createdAt: string
  bizTypeLabel?: string
  actionLabel?: string
}

export const auditApi = {
  list(params?: {
    action?: string
    actor_id?: number
    biz_type?: string
    /** 业务对象 ID（后端 GET /audit-logs 已支持按 biz_type + biz_id 精确过滤） */
    biz_id?: number
    start_date?: string
    end_date?: string
    page?: number
    page_size?: number
    keyword?: string
  }) {
    return request.get<{ items: AuditLogItem[]; total: number }>('/audit-logs', { params })
  },
  detail(id: number) {
    return request.get<AuditLogItem>(`/audit-logs/${id}`)
  }
}

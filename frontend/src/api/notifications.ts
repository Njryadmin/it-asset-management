import request from './request'

/**
 * 邮件通知 API 客户端（v3.1）。
 *
 * SMTP 密码只从环境变量读取，接口不接收也不回显密码，仅返回 `passwordConfigured`。
 * `events` 是数组（事件码在 `key` 值里），不能写成以事件码为键的字典。
 */

export interface NotificationEventToggle {
  key: string
  label: string
  enabled: boolean
  channels: string[]
}

export interface NotificationTemplateRef {
  key: string
  subject: string
}

export interface NotificationSettings {
  enabled: boolean
  smtpHost: string | null
  smtpPort: number
  smtpUser: string | null
  smtpFrom: string | null
  smtpFromName: string | null
  useTls: boolean
  events: NotificationEventToggle[]
  passwordConfigured: boolean
  availableEvents: string[]
  templates: NotificationTemplateRef[]
}

export interface NotificationSettingsUpdate {
  enabled?: boolean
  smtpHost?: string | null
  smtpPort?: number
  smtpUser?: string | null
  smtpFrom?: string | null
  smtpFromName?: string | null
  useTls?: boolean
  events?: Array<{ key: string; enabled: boolean; channels?: string[] }>
}

export type OutboxStatus = 'queued' | 'sent' | 'failed' | 'skipped'

export const OUTBOX_STATUS_LABELS: Record<OutboxStatus, string> = {
  queued: '待发送',
  sent: '已发送',
  failed: '发送失败',
  skipped: '已跳过'
}

export interface OutboxItem {
  id: number
  templateKey: string
  toAddr: string
  subject: string
  bizType: string | null
  bizId: number | null
  status: OutboxStatus | string
  attempts: number
  lastError: string | null
  scheduledAt: string | null
  sentAt: string | null
  createdAt: string | null
}

export interface MailTemplate {
  key: string
  subject: string
  variables: string[]
}

export const notificationsApi = {
  /** GET /notifications/settings — 不含密码，仅 passwordConfigured */
  getSettings() {
    return request.get<NotificationSettings>('/notifications/settings')
  },

  /** PUT /notifications/settings */
  updateSettings(payload: NotificationSettingsUpdate) {
    return request.put<NotificationSettings>('/notifications/settings', payload)
  },

  /** POST /notifications/test — 入队并立即尝试发送一封测试邮件 */
  sendTest(to: string) {
    return request.post<{ queued: boolean; sent: boolean; error?: string }>('/notifications/test', {
      to
    })
  },

  /** GET /notifications/outbox */
  listOutbox(params?: { status?: string; page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: OutboxItem[] }>('/notifications/outbox', { params })
  },

  /** POST /notifications/digest — 立即生成日报 / 周报并入队 */
  sendDigest(type: 'daily' | 'weekly') {
    return request.post<{ queued: number }>('/notifications/digest', { type })
  },

  /** GET /notifications/templates */
  listTemplates() {
    return request.get<{ items: MailTemplate[] }>('/notifications/templates')
  }
}

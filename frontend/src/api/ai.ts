import request from './request'

/**
 * 智能助手 API 客户端（v3.1）。
 *
 * 密钥只来自环境变量 `AI_API_KEY`：`GET /ai/config` 仅返回 `hasApiKey`，
 * `PUT /ai/config` 传 `apiKey` 会被后端以 422 拒绝，因此这里不提供密钥字段。
 */

export type AISeverity = 'info' | 'warning' | 'critical'

export interface AIConfig {
  baseUrl: string
  model: string
  /** 用户保存的开关值 */
  enabled: boolean
  /** 开关已开且 baseUrl + model 都已填写（真正会调用模型） */
  ready?: boolean
  timeoutSeconds: number
  maxRows: number
  hasApiKey: boolean
  provider: string
}

export interface AIConfigUpdate {
  baseUrl?: string
  model?: string
  enabled?: boolean
  timeoutSeconds?: number
  maxRows?: number
}

export interface AIExample {
  question: string
  intent: string
}

export interface AISuggestion {
  key: string
  severity: AISeverity | string
  title: string
  detail: string
  metric: number
  action: { type: string; params: Record<string, any> }
}

export interface AIColumn {
  key: string
  label: string
}

export interface AIMetric {
  label: string
  value: any
}

export interface AISuggestionBrief {
  key: string
  title: string
  detail: string
  severity: AISeverity | string
}

export interface AIAskResponse {
  question: string
  intent: string
  confidence: number
  source: 'rule' | 'llm' | string
  answer: string
  columns: AIColumn[]
  rows: Record<string, any>[]
  rowCount: number
  truncated: boolean
  metrics: AIMetric[]
  suggestions: AISuggestionBrief[]
  explanation: string
}

export interface AIField {
  key: string
  label: string
  required: boolean
}

export interface AIRowIssue {
  field: string
  level: 'error' | 'warning' | string
  message: string
}

export interface AIAnalyzedRow {
  rowNumber: number
  values: Record<string, any>
  normalized: Record<string, any>
  issues: AIRowIssue[]
  duplicate: boolean
}

export interface AIImportStats {
  total: number
  ready: number
  duplicates: number
  errors: number
}

export interface AIImportAnalysis {
  analysisId: string
  sheet: string
  headers: string[]
  mapping: Record<string, string>
  fields: AIField[]
  rows: AIAnalyzedRow[]
  stats: AIImportStats
  unmapped: string[]
  /** 字段默认值（字段键 -> 文本），单元格为空时使用 */
  defaults: Record<string, string>
  /** 自动映射被值域校验剔除的列：源表头 -> 原因 */
  dropped: Record<string, string>
}

export interface AIImportRemapPayload {
  analysisId: string
  /** 源表头 -> 系统字段键；null 表示「不导入」 */
  mapping: Record<string, string | null>
  defaults: Record<string, string>
}

export interface AIImportCommitResult {
  created: number
  skipped: number
  errors: string[]
}

export interface AIExportPlanSort {
  field: string
  order: 'asc' | 'desc' | string
}

export interface AIExportPlan {
  fields: AIField[]
  filters: Record<string, any>
  sort: AIExportPlanSort[]
  format: 'csv' | 'xlsx' | string
  explanation: string
  matchedIntent: string
  supported: boolean
  reason: string | null
}

export const aiApi = {
  /** GET /ai/config — 需要 settings:read，永不返回密钥 */
  getConfig() {
    return request.get<AIConfig>('/ai/config')
  },

  /** PUT /ai/config — 需要 settings:write，不接受 apiKey */
  updateConfig(payload: AIConfigUpdate) {
    return request.put<AIConfig>('/ai/config', payload)
  },

  /** GET /ai/examples — 需要 ai:use */
  examples() {
    return request.get<AIExample[]>('/ai/examples')
  },

  /** GET /ai/suggestions — 需要 ai:use */
  suggestions(limit = 8) {
    return request.get<AISuggestion[]>('/ai/suggestions', { params: { limit } })
  },

  /** POST /ai/ask — 需要 ai:use */
  ask(question: string) {
    return request.post<AIAskResponse>('/ai/ask', { question })
  },

  /** POST /ai/import/analyze — multipart（字段名 file，仅 .csv/.xlsx），需要 assets:import */
  analyzeImport(file: File) {
    const formData = new FormData()
    formData.append('file', file)
    return request.post<AIImportAnalysis>('/ai/import/analyze', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000
    })
  },

  /** POST /ai/import/remap — 按调整后的映射/默认值重新分析（复用缓存，不重新上传），需要 assets:import */
  remapImport(payload: AIImportRemapPayload) {
    // 请求体里的键是源表头与系统字段键（属于数据），不能被全局 camelCase→snake_case 改写
    return request.post<AIImportAnalysis>('/ai/import/remap', payload, {
      timeout: 120000,
      skipSnakeConversion: true
    } as any)
  },

  /** POST /ai/import/commit — 需要 assets:import */
  commitImport(analysisId: string, onlyValid = true) {
    return request.post<AIImportCommitResult>('/ai/import/commit', { analysisId, onlyValid })
  },

  /** POST /ai/export/plan — 需要 assets:export（仅生成方案，不执行导出） */
  planExport(instruction: string) {
    return request.post<AIExportPlan>('/ai/export/plan', { instruction })
  }
}

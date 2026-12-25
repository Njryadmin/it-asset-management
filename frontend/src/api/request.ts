import axios from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { saveBlob } from '@/utils/download'

const request = axios.create({
  baseURL: '/api/v1',
  timeout: 30000
})

// Check if value is a plain object (not null, not array, not class instance)
function isPlainObject(obj: any): boolean {
  if (obj === null || typeof obj !== 'object' || Array.isArray(obj)) return false
  return Object.getPrototypeOf(obj) === Object.prototype || Object.getPrototypeOf(obj) === null
}

// snake_case to camelCase
function snakeToCamel(obj: any): any {
  if (Array.isArray(obj)) {
    return obj.map(item => snakeToCamel(item))
  } else if (isPlainObject(obj)) {
    return Object.keys(obj).reduce((acc, key) => {
      const camelKey = key.replace(/_([a-z])/g, (_, letter) => letter.toUpperCase())
      acc[camelKey] = snakeToCamel(obj[key])
      return acc
    }, {} as any)
  }
  return obj
}

// camelCase to snake_case
function camelToSnake(obj: any): any {
  if (Array.isArray(obj)) {
    return obj.map(item => camelToSnake(item))
  } else if (isPlainObject(obj)) {
    return Object.keys(obj).reduce((acc, key) => {
      const snakeKey = key.replace(/[A-Z]/g, letter => `_${letter.toLowerCase()}`)
      acc[snakeKey] = camelToSnake(obj[key])
      return acc
    }, {} as any)
  }
  return obj
}

// Only idempotent requests may be retried automatically (retrying a POST can duplicate a mutation)
const IDEMPOTENT_METHODS = ['get', 'head']

// Endpoints where a 401 is a credential/anonymous error rather than an expired session
function isAuthEndpoint(url?: string): boolean {
  if (!url) return false
  return url.includes('/auth/login') || url.includes('/auth/logout')
}

function statusMessage(status: number): string {
  switch (status) {
    case 400:
      return '请求参数有误'
    case 401:
      return '用户名或密码错误'
    case 403:
      return '无权限访问'
    case 404:
      return '请求的资源不存在'
    case 409:
      return '数据冲突，请检查后重试'
    case 422:
      return '提交的数据校验未通过'
    case 429:
      return '操作过于频繁或账号已锁定，请稍后再试'
    default:
      return status >= 500 ? '服务器异常，请稍后重试' : '请求失败，请稍后重试'
  }
}

// FastAPI validation errors return detail as an array of objects
function extractDetailMessage(detail: any): string | null {
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    const parts = detail
      .map(item => (item && typeof item === 'object' ? item.msg || item.message : String(item)))
      .filter(Boolean)
    if (parts.length > 0) return parts.join('；')
  }
  if (detail && typeof detail === 'object' && typeof detail.message === 'string') return detail.message
  return null
}

// Guards against a burst of 401s pushing several /login navigations
let unauthorizedRedirecting = false

// Response interceptor — also the single owner of error toasts
request.interceptors.response.use(
  (response) => {
    if (response.data && typeof response.data === 'object' && !(response.data instanceof Blob)) {
      response.data = snakeToCamel(response.data)
    }
    return response
  },
  async (error) => {
    const originalRequest = error.config || {}

    // Retry once on network errors (no response) — idempotent methods only, never after a restart
    const method = String(originalRequest.method || 'get').toLowerCase()
    if (
      !originalRequest._retry &&
      !error.response &&
      axios.isAxiosError(error) &&
      IDEMPOTENT_METHODS.includes(method)
    ) {
      originalRequest._retry = true
      try {
        return await request(originalRequest)
      } catch (retryError) {
        error = retryError as any
      }
    }

    const status = error.response?.status
    const detail = extractDetailMessage(error.response?.data?.detail)

    if (status === 401 && !isAuthEndpoint(originalRequest.url)) {
      // Clear the pinia session (token ref + localStorage) BEFORE navigating, otherwise the
      // router guard still sees isLoggedIn() === true and bounces /login back to '/'.
      const { useAuthStore } = await import('@/stores/auth')
      useAuthStore().clearSession()
      if (!unauthorizedRedirecting) {
        unauthorizedRedirecting = true
        ElMessage.error('登录已过期，请重新登录')
        const current = router.currentRoute.value
        if (current.name !== 'Login') {
          await router.push({
            path: '/login',
            query: current.fullPath && current.fullPath !== '/' ? { redirect: current.fullPath } : undefined
          })
        }
        setTimeout(() => { unauthorizedRedirecting = false }, 800)
      }
    } else if (status === 403) {
      ElMessage.error(detail || '无权限访问')
    } else if (detail) {
      ElMessage.error(detail)
    } else if (status) {
      ElMessage.error(statusMessage(status))
    } else if (!originalRequest._retry) {
      ElMessage.error('网络异常，请稍后重试')
    }

    return Promise.reject(error)
  }
)

// Request interceptor - add token and convert camelCase to snake_case
request.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }

    // Convert camelCase to snake_case for request body (skip FormData/URLSearchParams/Blob)
    // 也可用 skipSnakeConversion 跳过：某些请求体的键本身就是数据（如源表头、系统字段键），不能被改写
    if (config.data && typeof config.data === 'object' &&
        !(config.data instanceof FormData) &&
        !(config.data instanceof URLSearchParams) &&
        !(config.data instanceof Blob) &&
        !(config as any).skipSnakeConversion) {
      config.data = camelToSnake(config.data)
    }

    // Convert params
    if (config.params && typeof config.params === 'object') {
      config.params = camelToSnake(config.params)
    }

    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

export default request

/**
 * Authenticated file download through the shared axios instance.
 * Throws when the request fails, so callers can decide when to toast success.
 */
export async function downloadFile(url: string, params?: Record<string, any>, filename?: string): Promise<void> {
  const response = await request.get<Blob>(url, { params, responseType: 'blob' })
  const blob = response.data instanceof Blob ? response.data : new Blob([response.data as any])
  saveBlob(blob, filename || `${url.split('/').pop()}_${Date.now()}.csv`)
}

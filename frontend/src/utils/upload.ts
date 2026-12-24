/**
 * Client-side upload validation: explicit extension whitelists + size limits.
 * All extension checks are case-insensitive (".CSV" and ".csv" are both accepted).
 */

export const IMPORT_ACCEPT = '.csv,.xlsx'
export const IMPORT_EXTS = ['.csv', '.xlsx']
export const IMPORT_MAX_SIZE = 5 * 1024 * 1024 // 5MB

export const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.svg,.webp,.ico'
export const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.svg', '.webp', '.ico']
export const IMAGE_MAX_SIZE = 2 * 1024 * 1024 // 2MB

export const ATTACHMENT_ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.csv,.zip,.png,.jpg,.jpeg,.gif,.webp'
export const ATTACHMENT_EXTS = ATTACHMENT_ACCEPT.split(',')
export const ATTACHMENT_MAX_SIZE = 10 * 1024 * 1024 // 10MB

export function formatByteSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))}MB`
  return `${Math.round(bytes / 1024)}KB`
}

/**
 * Returns an error message when the file is rejected, or null when it is accepted.
 */
export function validateUploadFile(
  file: File,
  exts: string[],
  maxSize: number,
  label: string
): string | null {
  const name = (file.name || '').toLowerCase()
  const allowed = exts.some(ext => name.endsWith(ext.toLowerCase()))
  if (!allowed) {
    return `仅支持 ${label} 格式的文件`
  }
  if (file.size > maxSize) {
    return `文件大小不能超过 ${formatByteSize(maxSize)}`
  }
  return null
}

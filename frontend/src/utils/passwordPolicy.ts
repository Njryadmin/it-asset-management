/**
 * 前端密码策略 —— 与后端 `app.core.security.validate_password_strength` 保持一致。
 *
 * 后端始终是最终裁决者（不满足时返回 422）。这里的作用是让表单在提交前就给出
 * 同样的提示，避免出现「前端放行、后端拒绝」的不一致。改后端策略时必须同步改这里。
 */

export const MIN_PASSWORD_LENGTH = 10
export const MAX_PASSWORD_LENGTH = 128
/** bcrypt 只使用前 72 字节 */
export const BCRYPT_MAX_BYTES = 72

export const PASSWORD_POLICY_HINT =
  `密码至少 ${MIN_PASSWORD_LENGTH} 位，且需包含大写字母、小写字母、数字、符号中的至少三类。`

/** 与后端 `_WEAK_PASSWORDS` 一致（比较时统一小写） */
const WEAK_PASSWORDS = new Set([
  'password', 'password1', 'passw0rd', '123456', '12345678', '123456789',
  'qwerty', 'qwerty123', 'admin123', 'administrator', 'letmein', 'welcome1',
  'iloveyou', 'abc12345', 'changeme', 'itasset123', 'asset12345'
])

/**
 * 字符类别数：小写 / 大写 / 数字 / 符号。
 * 符号用 `[^\p{L}\p{N}]` 而不是 `[^A-Za-z0-9]`，与后端 `not c.isalnum()` 对齐
 * （否则中文等 Unicode 字母会被前端误判成符号）。
 */
export function passwordClassCount(value: string): number {
  return [
    /\p{Ll}/u.test(value),
    /\p{Lu}/u.test(value),
    /\p{Nd}/u.test(value),
    /[^\p{L}\p{N}]/u.test(value)
  ].filter(Boolean).length
}

/** 返回错误信息；通过校验时返回 null。 */
export function validatePassword(value: string): string | null {
  if (!value) return '请输入密码'
  if (value.length < MIN_PASSWORD_LENGTH) return `密码长度至少 ${MIN_PASSWORD_LENGTH} 位`
  if (value.length > MAX_PASSWORD_LENGTH) return `密码长度不能超过 ${MAX_PASSWORD_LENGTH} 位`
  if (new TextEncoder().encode(value).length > BCRYPT_MAX_BYTES) {
    return `密码过长（UTF-8 编码后不能超过 ${BCRYPT_MAX_BYTES} 字节）`
  }
  if (passwordClassCount(value) < 3) {
    return '密码需包含大写字母、小写字母、数字、符号中的至少三类'
  }
  if (WEAK_PASSWORDS.has(value.toLowerCase())) return '密码过于常见，请更换'
  return null
}

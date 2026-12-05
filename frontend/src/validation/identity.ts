import type { Credentials } from '@/types'

const usernamePattern = /^[A-Za-z0-9_]{3,32}$/
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

/** Registration policy must not prevent an existing local account from logging in. */
export function credentialInputError(input: Credentials, mode: 'login' | 'register'): string {
  if (!usernamePattern.test(input.username)) return '用户名请使用 3–32 位字母、数字或下划线。'
  const bytes = new TextEncoder().encode(input.password).length
  if (mode === 'register') {
    if (bytes < 10 || bytes > 72) return '注册密码长度须为 10–72 个 UTF-8 字节，中文字符会占多个字节。'
  } else {
    if (bytes === 0) return '请输入登录密码。'
    if (bytes > 72) return '密码不能超过 72 个 UTF-8 字节，中文字符会占多个字节。'
  }
  return ''
}

/** Only user identities accept username IDs; other business resource IDs remain UUIDs. */
export function normalizeUserIdentifier(value: string): string | null {
  const normalized = value.trim().toLowerCase()
  return uuidPattern.test(normalized) || usernamePattern.test(normalized) ? normalized : null
}

import { useAuthStore } from '@/stores/auth'
import { ApiError, newIdempotencyKey } from '@/api/client'

interface PendingCommand<T> { key: string; input: T }

// Keep the original intent across navigation/reloads until its outcome is known.
// Only business input is stored; credentials and tokens never enter these records.
export function pendingCommand<T>(scope: string) {
  const storageKey = `six.admin.pending.${useAuthStore().user?.id ?? 'unknown'}.${scope}`
  return {
    read(): PendingCommand<T> | null {
      try {
        const raw = sessionStorage.getItem(storageKey)
        if (!raw) return null
        const parsed: unknown = JSON.parse(raw)
        if (!parsed || typeof parsed !== 'object' || !('key' in parsed) || !('input' in parsed)
          || typeof parsed.key !== 'string' || !/^[A-Za-z0-9._:-]{1,64}$/.test(parsed.key)
          || !parsed.input || typeof parsed.input !== 'object') throw new Error('Invalid pending command')
        return parsed as PendingCommand<T>
      } catch {
        throw new Error('无法读取未确认请求记录。为避免重复写入，操作已暂停，请联系项目维护者核对之前的操作结果。')
      }
    },
    begin(input: T, existingKey?: string): string {
      const key = existingKey || newIdempotencyKey()
      sessionStorage.setItem(storageKey, JSON.stringify({ key, input }))
      return key
    },
    clear() {
      try { sessionStorage.removeItem(storageKey) }
      catch { /* A retained completed intent safely replays its original key on the next visit. */ }
    },
  }
}

export function outcomeUnknown(cause: unknown, previouslyUnknown = false): boolean {
  return !(cause instanceof ApiError) || cause.status === 0 || cause.status >= 500 || cause.code === 'INVALID_RESPONSE'
    || (previouslyUnknown && (cause.status === 401 || cause.status === 403))
}

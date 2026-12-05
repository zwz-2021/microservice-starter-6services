import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { outcomeUnknown, pendingCommand } from './pendingCommand'

const auth = vi.hoisted(() => ({ user: { id: 'admin-a' } as { id: string } | null }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))

describe('administrator command recovery', () => {
  const records = new Map<string, string>()
  beforeEach(() => {
    auth.user = { id: 'admin-a' }
    records.clear()
    vi.stubGlobal('sessionStorage', {
      getItem: (key: string) => records.get(key) ?? null,
      setItem: (key: string, value: string) => records.set(key, value),
      removeItem: (key: string) => records.delete(key),
    })
  })
  afterEach(() => vi.unstubAllGlobals())

  it('restores the exact original inventory intent and key after page recreation', () => {
    const input = { productId: 'product-1', delta: -3, expectedVersion: 12, reason: '盘点修正' }
    const firstPage = pendingCommand<typeof input>('inventory')
    firstPage.begin(input, 'inventory-original-intent')
    const nextPage = pendingCommand<typeof input>('inventory')
    expect(nextPage.read()).toEqual({ key: 'inventory-original-intent', input })
  })

  it('keeps commands isolated by administrator and captures the initiating account', () => {
    const firstAdmin = pendingCommand<{ name: string }>('products')
    firstAdmin.begin({ name: 'First' }, 'first-admin-intent')
    auth.user = { id: 'admin-b' }
    const secondAdmin = pendingCommand<{ name: string }>('products')
    expect(secondAdmin.read()).toBeNull()
    secondAdmin.begin({ name: 'Second' }, 'second-admin-intent')
    // An in-flight response from the old account must not erase the new account's intent.
    firstAdmin.clear()
    expect(secondAdmin.read()?.key).toBe('second-admin-intent')
    expect(records.has('six.admin.pending.admin-a.products')).toBe(false)
  })

  it('refuses to silently discard corrupt or invalid-key pending records', () => {
    const command = pendingCommand('users')
    records.set('six.admin.pending.admin-a.users', 'not-json')
    expect(() => command.read()).toThrow('操作已暂停')
    records.set('six.admin.pending.admin-a.users', JSON.stringify({ key: 'invalid key', input: {} }))
    expect(() => command.read()).toThrow('操作已暂停')
  })

  it('retains an earlier unknown outcome when a replay hits expired authentication', () => {
    const expired = new ApiError(401, { code: 'UNAUTHENTICATED' })
    expect(outcomeUnknown(expired, true)).toBe(true)
    expect(outcomeUnknown(expired, false)).toBe(false)
    expect(outcomeUnknown(new ApiError(0, { code: 'NETWORK_ERROR' }))).toBe(true)
    expect(outcomeUnknown(new ApiError(503, { code: 'DB_UNAVAILABLE' }))).toBe(true)
    expect(outcomeUnknown(new ApiError(409, { code: 'VERSION_CONFLICT' }), true)).toBe(false)
  })
})

import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  clearCheckoutIntent,
  clearOrderAction,
  createCheckoutIntent,
  orderActionKey,
  readCheckoutIntent,
  readOrderAction,
  saveOrderAction,
} from '@/components/shop/checkoutIntent'
import { pendingCommand, outcomeUnknown } from '@/views/admin/pendingCommand'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from './client'

beforeEach(() => {
  const values = new Map<string, string>()
  vi.stubGlobal('sessionStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value) },
    removeItem: (key: string) => { values.delete(key) },
  })
  vi.stubGlobal('window', new EventTarget())
  setActivePinia(createPinia())
})

afterEach(() => { vi.unstubAllGlobals() })

describe('checkout and payment recovery intents', () => {
  it('keeps the original key and snapshot version when a pending checkout is retried', () => {
    const original = createCheckoutIntent('user-one', 4)
    expect(readCheckoutIntent('user-one')).toEqual(original)
    expect(createCheckoutIntent('user-one', 8)).toEqual(original)
    expect(original.key).toMatch(/^[A-Za-z0-9._:-]{1,64}$/)
  })

  it('isolates checkout recovery between accounts and clears only the confirmed intent', () => {
    const first = createCheckoutIntent('user-one', 4)
    const second = createCheckoutIntent('user-two', 8)
    expect(first.key).not.toBe(second.key)
    clearCheckoutIntent('user-one')
    expect(readCheckoutIntent('user-one')).toBeNull()
    expect(readCheckoutIntent('user-two')).toEqual(second)
    expect(createCheckoutIntent('user-one', 5).key).not.toBe(first.key)
  })

  it('refuses to replace a corrupted unresolved checkout with a fresh order key', () => {
    sessionStorage.setItem('six:checkout:user-one', '{"key":"corrupt","cartVersion":-1}')
    expect(() => createCheckoutIntent('user-one', 5)).toThrow()
    expect(sessionStorage.getItem('six:checkout:user-one')).toContain('corrupt')
  })

  it('reuses action keys per account and order while retaining the unresolved action across reloads', () => {
    const key = orderActionKey('user-one', 'order-one', 'pay')
    saveOrderAction('user-one', 'order-one', 'pay')
    expect(readOrderAction('user-one', 'order-one')).toBe('pay')
    expect(orderActionKey('user-one', 'order-one', 'pay')).toBe(key)
    expect(orderActionKey('user-two', 'order-one', 'pay')).not.toBe(key)
    expect(orderActionKey('user-one', 'order-two', 'pay')).not.toBe(key)
    expect(orderActionKey('user-one', 'order-one', 'cancel')).not.toBe(key)
    clearOrderAction('user-one', 'order-one')
    expect(readOrderAction('user-one', 'order-one')).toBeNull()
    expect(orderActionKey('user-one', 'order-one', 'pay')).toBe(key)
  })
})

describe('administrator write recovery', () => {
  function setAdmin(id: string) {
    useAuthStore().user = {
      id, username: id, status: 'ACTIVE', roles: ['ADMIN'], version: 0, createdAt: '2026-01-01T00:00:00Z',
    }
  }

  it('retains ownership when an in-flight command finishes after the active account changes', () => {
    setAdmin('admin-one')
    const first = pendingCommand<{ initialQty: number }>('inventory')
    first.begin({ initialQty: 4 }, 'original-command')
    setAdmin('admin-two')
    const second = pendingCommand<{ initialQty: number }>('inventory')
    second.begin({ initialQty: 8 }, 'other-command')
    first.clear()
    expect(second.read()).toEqual({ key: 'other-command', input: { initialQty: 8 } })
    expect(first.read()).toBeNull()
  })

  it('blocks unreadable pending records instead of permitting an accidental duplicate write', () => {
    setAdmin('admin-one')
    sessionStorage.setItem('six.admin.pending.admin-one.products', 'invalid-json')
    expect(() => pendingCommand('products').read()).toThrow('避免重复写入')
  })

  it('retains an unresolved command if a later replay is rejected by authentication', () => {
    expect(outcomeUnknown(new ApiError(401, { code: 'UNAUTHENTICATED' }), true)).toBe(true)
    expect(outcomeUnknown(new ApiError(403, { code: 'FORBIDDEN' }), true)).toBe(true)
    expect(outcomeUnknown(new ApiError(409, { code: 'VERSION_CONFLICT' }), false)).toBe(false)
    expect(outcomeUnknown(new ApiError(200, { code: 'INVALID_RESPONSE' }))).toBe(true)
  })
})

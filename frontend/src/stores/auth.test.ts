import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AUTH_EXPIRED_EVENT, setAccessToken } from '@/api/client'
import { SESSION_STORAGE_KEY, useAuthStore } from './auth'
import type { Role, User } from '@/types'

function profile(roles: Role[]): User {
  return {
    id: '11111111-1111-4111-8111-111111111111', username: 'test_user', status: 'ACTIVE', roles,
    createdAt: '2026-01-01T00:00:00Z', version: 0,
  }
}

function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status })
}

const loginResponse = {
  accessToken: 'unit-test-only-token', tokenType: 'Bearer', expiresIn: 900,
  userId: '11111111-1111-4111-8111-111111111111',
}

describe('separate user and administrator authentication', () => {
  beforeEach(() => {
    const values = new Map<string, string>()
    vi.stubGlobal('sessionStorage', {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => { values.set(key, value) },
      removeItem: (key: string) => { values.delete(key) },
    })
    vi.stubGlobal('window', new EventTarget())
    vi.useFakeTimers()
    setActivePinia(createPinia())
    setAccessToken(null)
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('rejects a valid ordinary account at the admin entrance after checking /me', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response(loginResponse))
      .mockResolvedValueOnce(response(profile(['USER'])))
    vi.stubGlobal('fetch', fetchMock)
    const auth = useAuthStore()
    await expect(auth.login({ username: 'test_user', password: 'test-only-password' }, 'admin'))
      .rejects.toMatchObject({ status: 403, code: 'ADMIN_REQUIRED' })
    expect(fetchMock.mock.calls[1]![0]).toBe('/api/users/me')
    expect(auth.isAuthenticated).toBe(false)
    expect(sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull()
  })

  it('uses the server profile to establish admin identity and expires it on schedule', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response(loginResponse))
      .mockResolvedValueOnce(response(profile(['ADMIN']))))
    const auth = useAuthStore()
    await auth.login({ username: 'test_admin', password: 'test-only-password' }, 'admin')
    expect(auth.isAuthenticated).toBe(true)
    expect(auth.isAdmin).toBe(true)
    expect(auth.user?.roles).toEqual(['ADMIN'])
    const saved = JSON.parse(sessionStorage.getItem(SESSION_STORAGE_KEY)!)
    expect(saved).not.toHaveProperty('password')
    expect(saved).not.toHaveProperty('roles')
    await vi.advanceTimersByTimeAsync(900_000)
    expect(auth.isAuthenticated).toBe(false)
    expect(sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull()
  })

  it('revalidates saved identity through /me instead of trusting a stored role', async () => {
    sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify({
      token: 'unit-test-only-token', expiresAt: Date.now() + 60_000, roles: ['ADMIN'],
    }))
    const fetchMock = vi.fn().mockResolvedValue(response(profile(['USER'])))
    vi.stubGlobal('fetch', fetchMock)
    const auth = useAuthStore()
    await auth.restore()
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0]![0]).toBe('/api/users/me')
    expect(auth.isAuthenticated).toBe(true)
    expect(auth.isAdmin).toBe(false)
  })

  it('clears the local session when a protected request signals expiration', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response(loginResponse))
      .mockResolvedValueOnce(response(profile(['USER']))))
    const auth = useAuthStore()
    await auth.login({ username: 'test_user', password: 'test-only-password' })
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
    expect(auth.user).toBeNull()
    expect(auth.isAdmin).toBe(false)
    expect(sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull()
  })
})

import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { authApi } from '@/api'
import { ApiError, AUTH_EXPIRED_EVENT, errorMessage, setAccessToken } from '@/api/client'
import type { Credentials, User } from '@/types'

export const SESSION_STORAGE_KEY = 'sixshop.auth.session'

interface SavedSession {
  token: string
  expiresAt: number
}

function readSession(): SavedSession | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(SESSION_STORAGE_KEY) || 'null')
    if (value && typeof value === 'object' && 'token' in value && 'expiresAt' in value
      && typeof value.token === 'string' && typeof value.expiresAt === 'number'
      && value.expiresAt > Date.now()) {
      return value as SavedSession
    }
  } catch {
    // A corrupt or unavailable browser storage is not a valid authenticated session.
  }
  return null
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const ready = ref(false)
  const initializationError = ref('')
  const expiresAt = ref(0)
  const isAuthenticated = computed(() => user.value !== null)
  const isAdmin = computed(() => user.value?.roles.includes('ADMIN') ?? false)
  let expiryTimer: ReturnType<typeof setTimeout> | undefined
  let restoring: Promise<void> | null = null

  function logout(): void {
    clearTimeout(expiryTimer)
    setAccessToken(null)
    user.value = null
    expiresAt.value = 0
    ready.value = true
    try { sessionStorage.removeItem(SESSION_STORAGE_KEY) } catch { /* Memory-only session. */ }
  }

  function installSession(token: string, expiration: number, profile: User): void {
    clearTimeout(expiryTimer)
    setAccessToken(token)
    user.value = profile
    expiresAt.value = expiration
    ready.value = true
    initializationError.value = ''
    try {
      sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify({ token, expiresAt: expiration }))
    } catch {
      // Authentication still works in memory when browser storage is disabled.
    }
    expiryTimer = setTimeout(() => {
      logout()
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
    }, Math.max(0, expiration - Date.now()))
  }

  async function login(credentials: Credentials, portal: 'user' | 'admin' = 'user'): Promise<User> {
    const response = await authApi.login(credentials)
    const profile = await authApi.me(response.accessToken)
    if (portal === 'admin' && !profile.roles.includes('ADMIN')) {
      throw new ApiError(403, { code: 'ADMIN_REQUIRED' })
    }
    installSession(response.accessToken, Date.now() + response.expiresIn * 1000, profile)
    return profile
  }

  async function register(credentials: Credentials): Promise<User> {
    await authApi.register(credentials)
    return login(credentials, 'user')
  }

  async function restore(): Promise<void> {
    if (ready.value) return
    if (restoring) return restoring
    restoring = (async () => {
      const saved = readSession()
      if (!saved) {
        logout()
        return
      }
      try {
        const profile = await authApi.me(saved.token)
        installSession(saved.token, saved.expiresAt, profile)
      } catch (error) {
        initializationError.value = errorMessage(error)
        logout()
      }
    })().finally(() => {
      ready.value = true
      restoring = null
    })
    return restoring
  }

  window.addEventListener(AUTH_EXPIRED_EVENT, logout)

  return { user, ready, initializationError, expiresAt, isAuthenticated, isAdmin, login, register, restore, logout }
})

export interface CartEditIntent { id: string; quantity?: number; version: number; key: string }
export interface CartAddIntent { productId: string; quantity: number; expectedVersion: number; key: string }

function readIntent<T>(storageKey: string, valid: (value: Record<string, unknown>) => boolean): T | null {
  const raw = sessionStorage.getItem(storageKey)
  if (!raw) return null
  const value: unknown = JSON.parse(raw)
  if (!value || typeof value !== 'object' || !('key' in value) || typeof value.key !== 'string' || !/^[A-Za-z0-9._:-]{1,64}$/.test(value.key) || !valid(value as Record<string, unknown>)) throw new Error('无法读取上次购物车操作，请先核对购物车状态。')
  return value as T
}
const validVersion = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const validQuantity = (value: unknown) => typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= 999
export function readAddIntent(userId: string, productId: string) {
  return readIntent<CartAddIntent>(`six:cart-add:${userId}:${productId}`, value => value.productId === productId && validVersion(value.expectedVersion) && validQuantity(value.quantity))
}
export function saveAddIntent(userId: string, intent: CartAddIntent) { sessionStorage.setItem(`six:cart-add:${userId}:${intent.productId}`, JSON.stringify(intent)) }
export function clearAddIntent(userId: string, productId: string) { sessionStorage.removeItem(`six:cart-add:${userId}:${productId}`) }
export function readEditIntent(userId: string) { return readIntent<CartEditIntent>(`six:cart-edit:${userId}`, value => typeof value.id === 'string' && validVersion(value.version) && (value.quantity === undefined || validQuantity(value.quantity))) }
export function saveEditIntent(userId: string, intent: CartEditIntent) { sessionStorage.setItem(`six:cart-edit:${userId}`, JSON.stringify(intent)) }
export function clearEditIntent(userId: string) { sessionStorage.removeItem(`six:cart-edit:${userId}`) }

import { newIdempotencyKey } from '@/api/client'

export interface CheckoutIntent { key: string; cartVersion: number }
const checkoutKey = (userId: string) => `six:checkout:${userId}`
export function readCheckoutIntent(userId: string): CheckoutIntent | null {
  const raw = sessionStorage.getItem(checkoutKey(userId))
  if (!raw) return null
  const parsed: unknown = JSON.parse(raw)
  if (!parsed || typeof parsed !== 'object' || !('key' in parsed) || !('cartVersion' in parsed) || typeof parsed.key !== 'string' || !/^[A-Za-z0-9._:-]{1,64}$/.test(parsed.key) || typeof parsed.cartVersion !== 'number' || !Number.isSafeInteger(parsed.cartVersion) || parsed.cartVersion < 0) throw new Error('待确认的下单记录无法读取，请先在订单列表核对已有订单。')
  return { key: parsed.key, cartVersion: parsed.cartVersion }
}
export function createCheckoutIntent(userId: string, cartVersion: number): CheckoutIntent {
  const previous = readCheckoutIntent(userId)
  if (previous) return previous
  const intent = { key: newIdempotencyKey(), cartVersion }
  sessionStorage.setItem(checkoutKey(userId), JSON.stringify(intent))
  return intent
}
export function clearCheckoutIntent(userId: string) { sessionStorage.removeItem(checkoutKey(userId)) }
export function orderActionKey(userId: string, orderId: string, action: 'pay' | 'cancel'): string {
  const storageKey = `six:order:${userId}:${orderId}:${action}`
  const previous = sessionStorage.getItem(storageKey)
  if (previous && /^[A-Za-z0-9._:-]{1,64}$/.test(previous)) return previous
  const key = newIdempotencyKey()
  sessionStorage.setItem(storageKey, key)
  return key
}
export function readOrderAction(userId: string, orderId: string): 'pay' | 'cancel' | null {
  const value = sessionStorage.getItem(`six:order-pending:${userId}:${orderId}`)
  return value === 'pay' || value === 'cancel' ? value : null
}
export function saveOrderAction(userId: string, orderId: string, action: 'pay' | 'cancel') {
  sessionStorage.setItem(`six:order-pending:${userId}:${orderId}`, action)
}
export function clearOrderAction(userId: string, orderId: string) {
  sessionStorage.removeItem(`six:order-pending:${userId}:${orderId}`)
}

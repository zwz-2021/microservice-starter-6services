import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, AUTH_EXPIRED_EVENT, request, setAccessToken } from './client'
import { cartApi, normalizeOrderMutation, orderApi } from './index'
import { formatMoney, sumAmounts, toMinorUnits } from './money'

describe('public business API client', () => {
  beforeEach(() => {
    vi.stubGlobal('window', new EventTarget())
    setAccessToken(null)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('sends the original order intent without client-controlled price or state', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 'ORDER_ACCEPTED_RECOVERY_PENDING',
      details: { orderId: '11111111-1111-4111-8111-111111111111', accepted: true },
    }), { status: 202, headers: { 'Retry-After': '2' } }))
    vi.stubGlobal('fetch', fetchMock)
    setAccessToken('unit-test-only-token')

    const result = await orderApi.create(7, 'same-order-intent')
    const [path, options] = fetchMock.mock.calls[0]!
    expect(path).toBe('/api/orders')
    expect(JSON.parse(options.body)).toEqual({ cartVersion: 7 })
    expect(options.headers.get('Idempotency-Key')).toBe('same-order-intent')
    expect(options.headers.get('Authorization')).toBe('Bearer unit-test-only-token')
    expect(result).toEqual({
      order: null,
      orderId: '11111111-1111-4111-8111-111111111111',
      accepted: true,
      retryAfter: 2,
    })
  })

  it('keeps an order recovery address on a business rejection', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 'INSUFFICIENT_STOCK',
      requestId: 'test-request',
      retryable: false,
      details: { orderId: 'recovery-order', status: 'CREATE_FAILED' },
    }), { status: 409 })))

    await expect(orderApi.create(1, 'original-key')).rejects.toMatchObject({
      status: 409,
      code: 'INSUFFICIENT_STOCK',
      details: { orderId: 'recovery-order', status: 'CREATE_FAILED' },
      requestId: 'test-request',
    })
  })

  it('keeps cart deletion version in the query and the idempotency key in its header', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await cartApi.remove('product-id', 42, 'delete-original-key')
    const [path, options] = fetchMock.mock.calls[0]!
    expect(path).toBe('/api/cart/items/product-id?expectedVersion=42')
    expect(options.method).toBe('DELETE')
    expect(options.body).toBeUndefined()
    expect(options.headers.get('Idempotency-Key')).toBe('delete-original-key')
  })

  it('expires protected sessions on 401 but never sends JWT to public product reads', async () => {
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('{}', { status: 200 }))
      .mockResolvedValueOnce(new Response('{"code":"UNAUTHENTICATED"}', { status: 401 }))
    vi.stubGlobal('fetch', fetchMock)
    setAccessToken('unit-test-only-token')
    await request('/api/products', { anonymous: true })
    expect(fetchMock.mock.calls[0]![1].headers.has('Authorization')).toBe(false)
    await expect(request('/api/cart')).rejects.toBeInstanceOf(ApiError)
    expect(expired).toHaveBeenCalledOnce()
  })

  it('does not automatically replay a timed-out mutation', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn((_path: string, options: RequestInit) => new Promise<Response>((_resolve, reject) => {
      options.signal!.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    }))
    vi.stubGlobal('fetch', fetchMock)
    const command = request('/api/orders', { method: 'POST', body: { cartVersion: 2 }, key: 'retained', timeoutMs: 50 })
    const check = expect(command).rejects.toMatchObject({ code: 'REQUEST_TIMEOUT', status: 0, retryable: true })
    await vi.advanceTimersByTimeAsync(50)
    await check
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it('does not let a late 401 for an old token log out a newly established session', async () => {
    let finishOldRequest: (response: Response) => void = () => undefined
    const expired = vi.fn()
    window.addEventListener(AUTH_EXPIRED_EVENT, expired)
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => { finishOldRequest = resolve })))
    setAccessToken('unit-test-old-token')
    const oldRequest = request('/api/cart')
    setAccessToken('unit-test-new-token')
    finishOldRequest(new Response('{"code":"UNAUTHENTICATED"}', { status: 401 }))
    await expect(oldRequest).rejects.toMatchObject({ status: 401 })
    expect(expired).not.toHaveBeenCalled()
  })

  it('refuses service-internal and remote API paths', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    await expect(request('/internal/payments')).rejects.toThrow('same-origin public')
    await expect(request('https://example.test/api/cart')).rejects.toThrow('same-origin public')
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('accepted order responses', () => {
  it('uses a relative Location to recover a 202 receipt without an order snapshot', async () => {
    const response = {
      data: { code: 'ORDER_ACCEPTED_RECOVERY_PENDING' as const, details: { orderId: '', accepted: true as const } },
      status: 202,
      headers: new Headers({ Location: '/api/orders/11111111-1111-4111-8111-111111111111', 'Retry-After': '3' }),
    }
    await expect(normalizeOrderMutation(response)).resolves.toEqual({
      order: null, orderId: '11111111-1111-4111-8111-111111111111', accepted: true, retryAfter: 3,
    })
  })

  it('does not follow an external Location or invent an order ID', async () => {
    await expect(normalizeOrderMutation({
      data: { code: 'ORDER_ACCEPTED_RECOVERY_PENDING', details: { orderId: '', accepted: true } },
      status: 202,
      headers: new Headers({ Location: 'https://example.test/api/orders/11111111-1111-4111-8111-111111111111' }),
    })).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })
})

describe('decimal money', () => {
  it('preserves cents when multiplying and adding fractional decimal prices', () => {
    expect(sumAmounts([{ unitPrice: '0.10', quantity: 3 }, { unitPrice: '0.20', quantity: 1 }])).toBe('0.50')
    expect(formatMoney('123456789012.99')).toBe('¥123,456,789,012.99')
    expect(formatMoney(null)).toBe('待确认')
  })

  it('rejects malformed input instead of silently rounding a product price', () => {
    expect(() => toMinorUnits('0.001')).toThrow()
    expect(() => sumAmounts([{ unitPrice: '0.10', quantity: 1.5 }])).toThrow()
  })
})

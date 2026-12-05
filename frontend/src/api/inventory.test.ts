import { afterEach, expect, it, vi } from 'vitest'
import { inventoryApi } from './index'
import { setAccessToken } from './client'

afterEach(() => {
  setAccessToken(null)
  vi.unstubAllGlobals()
})

it('reads complete administrator stock with JWT while keeping public stock anonymous', async () => {
  const id = '11111111-1111-4111-8111-111111111111'
  const publicStock = { productId: id, availableQty: 12, updatedAt: '2026-11-03T00:00:00Z' }
  const completeStock = { ...publicStock, reservedQty: 2, soldQty: 3, version: 8 }
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(completeStock), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(publicStock), { status: 200 }))
  vi.stubGlobal('fetch', fetchMock)
  setAccessToken('unit-test-admin-token')

  await expect(inventoryApi.getAdmin(id)).resolves.toEqual(completeStock)
  await expect(inventoryApi.get(id)).resolves.toEqual(publicStock)
  const [adminPath, adminRequest] = fetchMock.mock.calls[0]!
  const [publicPath, publicRequest] = fetchMock.mock.calls[1]!
  expect(adminPath).toBe(`/api/admin/inventory/${id}`)
  expect(adminRequest.headers.get('Authorization')).toBe('Bearer unit-test-admin-token')
  expect(adminRequest.headers.has('Idempotency-Key')).toBe(false)
  expect(adminRequest.body).toBeUndefined()
  expect(publicPath).toBe(`/api/inventory/${id}`)
  expect(publicRequest.headers.has('Authorization')).toBe(false)
})

it('rejects malformed success and another product snapshot before callers discard an original intent', async () => {
  const id = '11111111-1111-4111-8111-111111111111'
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response('{}', { status: 201 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ productId: 'different-product', availableQty: 1, reservedQty: 0, soldQty: 0, version: 4, updatedAt: '2026-11-03T00:00:00Z' }), { status: 200 })))
  await expect(inventoryApi.adjust(id, { delta: 1, expectedVersion: 3, reason: '补货' }, 'retained-key')).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  await expect(inventoryApi.getAdmin(id)).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
})

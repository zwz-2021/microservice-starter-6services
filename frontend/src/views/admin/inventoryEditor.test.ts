import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import type { Product, Stock, StockAdjustment } from '@/types'
import { createInventoryEditor, type InventoryIntent } from './inventoryEditor'

const firstId = '11111111-1111-4111-8111-111111111111'
const secondId = '22222222-2222-4222-8222-222222222222'
const now = '2026-11-03T00:00:00Z'
const product = (id: string): Product => ({ id, name: '测试商品', description: '', unitPrice: '39.90', currency: 'CNY', status: 'ON_SALE', version: 0, createdAt: now, updatedAt: now })
const stock = (id: string, version = 4, availableQty = 10): Stock => ({ productId: id, version, availableQty, reservedQty: 2, soldQty: 3, updatedAt: now })
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => { resolve = resolvePromise; reject = rejectPromise })
  return { promise, resolve, reject }
}
function setup() {
  let saved: { key: string; input: InventoryIntent } | null = null
  let serial = 0
  const dependencies = {
    getProduct: vi.fn(async (id: string) => product(id)),
    getStock: vi.fn(async (id: string) => stock(id)),
    initialize: vi.fn(async (id: string, qty: number, _key: string) => stock(id, 0, qty)),
    adjust: vi.fn(async (id: string, input: StockAdjustment, _key: string) => ({ stock: stock(id, input.expectedVersion + 1, 10 + input.delta) })),
    pending: {
      read: vi.fn(() => saved),
      begin: vi.fn((input: InventoryIntent, key?: string) => {
        const nextKey = key || `intent-${++serial}`
        saved = { key: nextKey, input: structuredClone(input) }
        return nextKey
      }),
      clear: vi.fn(() => { saved = null }),
    },
    onSuccess: vi.fn(),
  }
  return { dependencies, editor: createInventoryEditor(dependencies) }
}

describe('administrator inventory editor', () => {
  it('automatically reads the complete snapshot and refreshes the version for existing stock', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    expect(editor.stock.value).toEqual(stock(firstId))
    expect(editor.form.expectedVersion).toBe(4)
    expect(editor.mode.value).toBe('adjust')
    expect(editor.canSubmit.value).toBe(true)
    dependencies.getStock.mockResolvedValueOnce(stock(firstId, 9, 6))
    await editor.load()
    expect(editor.form.expectedVersion).toBe(9)
    expect(editor.stock.value?.availableQty).toBe(6)
    expect(dependencies.adjust).not.toHaveBeenCalled()
  })

  it('keeps stock and automatic version-based adjustments usable when Product is unavailable', async () => {
    const { editor, dependencies } = setup()
    dependencies.getProduct.mockRejectedValueOnce(new ApiError(503, { code: 'DEPENDENCY_UNAVAILABLE' }))
    await editor.load(firstId)
    expect(editor.product.value).toBeNull()
    expect(editor.stock.value).toEqual(stock(firstId))
    expect(editor.form.expectedVersion).toBe(4)
    expect(editor.canSubmit.value).toBe(true)
    expect(editor.productNotice.value).toContain('库存仍可正常管理')
    editor.form.reason = '补货'
    await editor.submit()
    expect(dependencies.adjust).toHaveBeenCalledWith(firstId, { delta: 1, expectedVersion: 4, reason: '补货' }, 'intent-1')
  })

  it('refreshes after a version conflict and requires another explicit confirmation with a new key', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    editor.form.delta = -1
    editor.form.reason = '盘点修正'
    dependencies.adjust.mockRejectedValueOnce(new ApiError(409, { code: 'VERSION_CONFLICT' }))
    dependencies.getStock.mockResolvedValueOnce(stock(firstId, 5, 13))
    await editor.submit()
    expect(dependencies.adjust).toHaveBeenCalledTimes(1)
    expect(editor.form.expectedVersion).toBe(5)
    expect(editor.form.delta).toBe(-1)
    expect(editor.form.reason).toBe('盘点修正')
    expect(editor.saveError.value).toContain('不会自动重发')
    expect(editor.stock.value?.availableQty).toBe(13)
    await editor.submit()
    expect(dependencies.adjust).toHaveBeenCalledTimes(2)
    expect(dependencies.adjust.mock.calls[0]).toEqual([firstId, { delta: -1, expectedVersion: 4, reason: '盘点修正' }, 'intent-1'])
    expect(dependencies.adjust.mock.calls[1]).toEqual([firstId, { delta: -1, expectedVersion: 5, reason: '盘点修正' }, 'intent-2'])
  })

  it('does not overwrite an unknown command with GET data and restores the exact original body and key', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    editor.form.delta = -2
    editor.form.reason = '库存盘点'
    dependencies.adjust.mockRejectedValueOnce(new ApiError(0, { code: 'REQUEST_TIMEOUT' }))
    await editor.submit()
    expect(editor.unresolved.value).toBe(true)
    await editor.load(secondId)
    expect(dependencies.getStock).toHaveBeenCalledTimes(1)
    expect(editor.activeId.value).toBe(firstId)
    const restored = createInventoryEditor(dependencies)
    expect(restored.restore()).toBe(true)
    await restored.load(secondId)
    expect(dependencies.getStock).toHaveBeenCalledTimes(1)
    // The immutable saved request remains authoritative even if reactive state is changed.
    restored.form.expectedVersion = 999
    restored.form.delta = 200
    await restored.submit()
    expect(dependencies.adjust.mock.calls[1]).toEqual(dependencies.adjust.mock.calls[0])
    expect(restored.unresolved.value).toBe(false)
    expect(restored.activeId.value).toBe(firstId)
  })

  it('retains the original intent when the API rejects a malformed success response', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    editor.form.reason = '补货'
    dependencies.adjust.mockRejectedValueOnce(new ApiError(201, { code: 'INVALID_RESPONSE' }))
    await editor.submit()
    expect(editor.unresolved.value).toBe(true)
    expect(dependencies.pending.read()?.key).toBe('intent-1')
    expect(dependencies.pending.clear).not.toHaveBeenCalled()
    const restored = createInventoryEditor(dependencies)
    restored.restore()
    await restored.submit()
    expect(dependencies.adjust.mock.calls[1]).toEqual(dependencies.adjust.mock.calls[0])
  })

  it('does not let an old unmounted write response clear a newer pending command', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    editor.form.reason = '第一笔补货'
    const oldResponse = deferred<{ stock: Stock }>()
    dependencies.adjust.mockReturnValueOnce(oldResponse.promise)
    const oldWrite = editor.submit()
    editor.dispose()
    const nextPage = createInventoryEditor(dependencies)
    nextPage.restore()
    await nextPage.submit()
    nextPage.form.reason = '第二笔补货'
    const newResponse = deferred<{ stock: Stock }>()
    dependencies.adjust.mockReturnValueOnce(newResponse.promise)
    const newWrite = nextPage.submit()
    expect(dependencies.pending.read()?.key).toBe('intent-2')
    oldResponse.resolve({ stock: stock(firstId, 5, 11) })
    await oldWrite
    expect(dependencies.pending.read()?.key).toBe('intent-2')
    newResponse.resolve({ stock: stock(firstId, 6, 12) })
    await newWrite
  })

  it('ignores a late stock response for a previously selected product', async () => {
    const { editor, dependencies } = setup()
    const oldResponse = deferred<Stock>()
    dependencies.getStock.mockImplementation((id) => id === firstId ? oldResponse.promise : Promise.resolve(stock(id, 12, 20)))
    const firstRead = editor.load(firstId)
    await Promise.resolve()
    const secondRead = editor.load(secondId)
    await secondRead
    oldResponse.resolve(stock(firstId, 99, 100))
    await firstRead
    expect(editor.activeId.value).toBe(secondId)
    expect(editor.product.value?.id).toBe(secondId)
    expect(editor.stock.value).toEqual(stock(secondId, 12, 20))
    expect(editor.form.expectedVersion).toBe(12)
    expect(editor.loading.value).toBe(false)
  })

  it('offers initialization only after the administrator read confirms stock is missing', async () => {
    const { editor, dependencies } = setup()
    dependencies.getStock.mockRejectedValueOnce(new ApiError(404, { code: 'RESOURCE_NOT_FOUND' }))
    await editor.load(firstId)
    expect(editor.missing.value).toBe(true)
    expect(editor.mode.value).toBe('initialize')
    expect(editor.form.expectedVersion).toBeUndefined()
    editor.form.initialQty = 7
    await editor.submit()
    expect(dependencies.initialize).toHaveBeenCalledWith(firstId, 7, 'intent-1')
    expect(editor.form.expectedVersion).toBe(0)
    expect(editor.mode.value).toBe('adjust')
    expect(editor.stock.value?.availableQty).toBe(7)
  })

  it('blocks adjustment if the refresh following a conflict fails', async () => {
    const { editor, dependencies } = setup()
    await editor.load(firstId)
    editor.form.reason = '补货'
    dependencies.adjust.mockRejectedValueOnce(new ApiError(409, { code: 'VERSION_CONFLICT' }))
    dependencies.getStock.mockRejectedValueOnce(new ApiError(503, { code: 'DB_UNAVAILABLE' }))
    await editor.submit()
    expect(editor.form.expectedVersion).toBeUndefined()
    expect(editor.canSubmit.value).toBe(false)
    await editor.submit()
    expect(dependencies.adjust).toHaveBeenCalledTimes(1)
    expect(editor.error.value).not.toBe('')
  })

  it('ignores a read response after the route view has unmounted', async () => {
    const { editor, dependencies } = setup()
    const response = deferred<Stock>()
    dependencies.getStock.mockReturnValueOnce(response.promise)
    const request = editor.load(firstId)
    await Promise.resolve()
    editor.dispose()
    response.resolve(stock(firstId))
    await request
    expect(editor.stock.value).toBeNull()
    expect(editor.form.expectedVersion).toBeUndefined()
  })
})

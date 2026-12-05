import { computed, reactive, ref } from 'vue'
import { ApiError, errorMessage } from '@/api/client'
import type { Product, Stock, StockAdjustment } from '@/types'
import { outcomeUnknown } from './pendingCommand'

export type InventoryMode = 'initialize' | 'adjust'
export interface InventoryForm {
  initialQty: number
  delta: number
  expectedVersion: number | undefined
  reason: string
}
export interface InventoryIntent { id: string; mode: InventoryMode; form: InventoryForm }
interface Dependencies {
  getProduct(id: string): Promise<Product>
  getStock(id: string): Promise<Stock>
  initialize(id: string, initialQty: number, key: string): Promise<Stock>
  adjust(id: string, input: StockAdjustment, key: string): Promise<{ stock: Stock }>
  pending: {
    read(): { key: string; input: InventoryIntent } | null
    begin(input: InventoryIntent, key?: string): string
    clear(): void
  }
  onSuccess(): void
}
const validId = (id: string) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)

/** One inventory editor owns one visible snapshot and at most one unresolved command. */
export function createInventoryEditor(dependencies: Dependencies) {
  const productId = ref('')
  const activeId = ref('')
  const product = ref<Product | null>(null)
  const stock = ref<Stock | null>(null)
  const missing = ref(false)
  const loading = ref(false)
  const error = ref('')
  const productNotice = ref('')
  const saveError = ref('')
  const busy = ref(false)
  const unresolved = ref(false)
  const recoveryBlocked = ref(false)
  const mode = ref<InventoryMode>('initialize')
  const form = reactive<InventoryForm>({ initialQty: 0, delta: 1, expectedVersion: undefined, reason: '' })
  const canSubmit = computed(() => !busy.value && !loading.value && !recoveryBlocked.value
    && (unresolved.value || (mode.value === 'initialize' ? missing.value : !!stock.value)))
  let key = ''
  let lockedIntent: InventoryIntent | null = null
  let readSequence = 0
  let alive = true

  function snapshot(input: InventoryIntent): InventoryIntent {
    return { id: input.id, mode: input.mode, form: { ...input.form } }
  }
  function currentRead(sequence: number, id: string): boolean {
    return alive && sequence === readSequence && id === activeId.value && !busy.value && !unresolved.value
  }
  function clearOwnIntent(commandKey: string) {
    if (dependencies.pending.read()?.key === commandKey) dependencies.pending.clear()
  }

  async function load(requestedId = productId.value): Promise<void> {
    if (!alive || busy.value || unresolved.value || recoveryBlocked.value) return
    const id = requestedId.trim().toLowerCase()
    const sequence = ++readSequence
    error.value = ''
    productNotice.value = ''
    productId.value = id
    if (activeId.value !== id) {
      form.initialQty = 0
      form.delta = 1
      form.reason = ''
      saveError.value = ''
    }
    activeId.value = id
    product.value = null
    stock.value = null
    form.expectedVersion = undefined
    missing.value = false
    loading.value = false
    if (!validId(id)) { error.value = '请输入完整的商品 UUID。'; return }
    loading.value = true
    // Product metadata is optional. Inventory reads and adjustments must remain usable
    // when Product is unavailable; initialization validates the product on the backend.
    void dependencies.getProduct(id).then((found) => {
      if (currentRead(sequence, id)) product.value = found
    }).catch(() => {
      if (currentRead(sequence, id)) productNotice.value = '商品名称暂时无法读取；已查询到的库存仍可正常管理。'
    })
    try {
      const latest = await dependencies.getStock(id)
      if (!currentRead(sequence, id)) return
      stock.value = latest
      form.expectedVersion = latest.version
      mode.value = 'adjust'
    } catch (cause) {
      if (!currentRead(sequence, id)) return
      if (cause instanceof ApiError && cause.status === 404) {
        missing.value = true
        mode.value = 'initialize'
      } else error.value = errorMessage(cause)
    } finally {
      if (currentRead(sequence, id)) loading.value = false
    }
  }

  async function submit(): Promise<void> {
    if (!alive || !canSubmit.value) return
    saveError.value = ''
    const intent = unresolved.value && lockedIntent
      ? snapshot(lockedIntent)
      : snapshot({ id: activeId.value, mode: mode.value, form })
    const input = intent.form
    if (!validId(intent.id)) { saveError.value = '请先通过商品 ID 读取商品。'; return }
    if (intent.mode === 'initialize' && (!Number.isInteger(input.initialQty) || input.initialQty < 0 || input.initialQty > 1000000000)) {
      saveError.value = '初始库存须为 0 至 1000000000 的整数。'; return
    }
    if (intent.mode === 'adjust') {
      if (!Number.isInteger(input.delta) || input.delta === 0 || Math.abs(input.delta) > 1000000000000) { saveError.value = '调整数量须为非零整数，正数入库，负数出库。'; return }
      if (input.expectedVersion === undefined || !Number.isSafeInteger(input.expectedVersion) || input.expectedVersion < 0) { saveError.value = '请先刷新库存，获取当前库存版本。'; return }
      if (!input.reason.trim()) { saveError.value = '请填写调整原因。'; return }
    }
    const wasUnresolved = unresolved.value
    let conflict = false
    let submittedKey = ''
    busy.value = true
    ++readSequence
    try {
      key = dependencies.pending.begin(intent, key)
      submittedKey = key
      lockedIntent = snapshot(intent)
      const result = intent.mode === 'initialize'
        ? await dependencies.initialize(intent.id, input.initialQty, key)
        : (await dependencies.adjust(intent.id, { delta: input.delta, expectedVersion: input.expectedVersion!, reason: input.reason.trim() }, key)).stock
      clearOwnIntent(submittedKey)
      if (!alive) return
      stock.value = result
      form.expectedVersion = result.version
      missing.value = false
      mode.value = 'adjust'
      unresolved.value = false
      key = ''
      lockedIntent = null
      form.reason = ''
      dependencies.onSuccess()
    } catch (cause) {
      const unknown = outcomeUnknown(cause, wasUnresolved)
      if (!unknown) { key = ''; lockedIntent = null; clearOwnIntent(submittedKey) }
      if (!alive) return
      saveError.value = errorMessage(cause)
      unresolved.value = unknown
      if (cause instanceof ApiError && cause.code === 'VERSION_CONFLICT') {
        form.expectedVersion = undefined
        stock.value = null
        saveError.value = '库存已发生变化，正在读取最新库存。原调整没有自动重发，请核对数量后再次点击“确认调整”。'
        conflict = true
      }
    } finally {
      if (alive) busy.value = false
    }
    if (alive && conflict) {
      await load(intent.id)
      if (alive && activeId.value === intent.id && stock.value?.productId === intent.id) saveError.value = '已读取最新库存与版本。请重新核对调整数量和原因，再点击“确认调整”；系统不会自动重发。'
    }
  }

  function restore(): boolean {
    try {
      const prior = dependencies.pending.read()
      if (!prior) return false
      if (!validId(prior.input.id) || !prior.input.form || !['initialize', 'adjust'].includes(prior.input.mode)) throw new Error('未确认的库存请求记录损坏，请联系项目维护者核对原操作结果。')
      productId.value = prior.input.id
      activeId.value = prior.input.id
      mode.value = prior.input.mode
      Object.assign(form, prior.input.form)
      key = prior.key
      lockedIntent = snapshot(prior.input)
      unresolved.value = true
      return true
    } catch (cause) {
      saveError.value = cause instanceof Error ? cause.message : '未确认请求读取失败，请联系项目维护者。'
      unresolved.value = true
      recoveryBlocked.value = true
      return true
    }
  }
  function dispose() { alive = false; ++readSequence }

  return { productId, activeId, product, stock, missing, loading, error, productNotice, saveError, busy, unresolved, recoveryBlocked, mode, form, canSubmit, load, submit, restore, dispose }
}

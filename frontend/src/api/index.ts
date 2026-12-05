import type {
  Cart,
  Credentials,
  LoginResponse,
  Order,
  OrderMutationResult,
  Page,
  PageQuery,
  Product,
  ProductInput,
  ProductUpdate,
  PublicStock,
  Stock,
  StockAdjustment,
  User,
  UserStatus,
} from '@/types'
import { ApiError, newIdempotencyKey, queryString, request, type ApiResponse } from './client'

export { ApiError, errorMessage, newIdempotencyKey } from './client'

const data = async <T>(response: Promise<ApiResponse<T>>): Promise<T> => (await response).data
const idPath = (id: string) => encodeURIComponent(id)

/** Never accept another product's version, or clear a pending command on malformed success. */
function stockDto(value: unknown, productId: string, status: number): Stock {
  if (!value || typeof value !== 'object') throw new ApiError(status, { code: 'INVALID_RESPONSE' })
  const record = value as Record<string, unknown>
  const quantities = [record.availableQty, record.reservedQty, record.soldQty]
  if (record.productId !== productId || quantities.some((quantity) => typeof quantity !== 'number' || !Number.isSafeInteger(quantity) || quantity < 0 || quantity > 1_000_000_000_000)
    || typeof record.version !== 'number' || !Number.isSafeInteger(record.version) || record.version < 0
    || typeof record.updatedAt !== 'string' || !record.updatedAt.endsWith('Z') || !Number.isFinite(Date.parse(record.updatedAt))) {
    throw new ApiError(status, { code: 'INVALID_RESPONSE' })
  }
  return value as Stock
}

async function stockData(response: Promise<ApiResponse<unknown>>, productId: string): Promise<Stock> {
  const result = await response
  return stockDto(result.data, productId, result.status)
}

export const authApi = {
  login: (credentials: Credentials) =>
    data(request<LoginResponse>('/api/auth/login', { method: 'POST', body: credentials, anonymous: true })),
  register: (credentials: Credentials) =>
    data(request<User>('/api/users/register', { method: 'POST', body: credentials, anonymous: true })),
  me: (token?: string) =>
    data(request<User>('/api/users/me', { token, suppressUnauthorized: token !== undefined })),
}

export const productApi = {
  list: (query: PageQuery & { q?: string } = {}) =>
    data(request<Page<Product>>(`/api/products${queryString({ ...query })}`, { anonymous: true })),
  get: (id: string) => data(request<Product>(`/api/products/${idPath(id)}`, { anonymous: true })),
  create: (input: ProductInput, key = newIdempotencyKey()) =>
    data(request<Product>('/api/admin/products', { method: 'POST', body: input, key })),
  update: (id: string, input: ProductUpdate, key = newIdempotencyKey()) =>
    data(request<Product>(`/api/admin/products/${idPath(id)}`, { method: 'PATCH', body: input, key })),
}

export const inventoryApi = {
  get: (id: string) => data(request<PublicStock>(`/api/inventory/${idPath(id)}`, { anonymous: true })),
  getAdmin: (id: string) => stockData(request(`/api/admin/inventory/${idPath(id)}`), id),
  initialize: (id: string, initialQty: number, key = newIdempotencyKey()) =>
    stockData(request(`/api/admin/inventory/${idPath(id)}/stock`, {
      method: 'PUT', body: { initialQty }, key,
    }), id),
  adjust: async (id: string, input: StockAdjustment, key = newIdempotencyKey()): Promise<{ adjustmentId: string; stock: Stock }> => {
    const response = await request<{ adjustmentId?: unknown; stock?: unknown }>(`/api/admin/inventory/${idPath(id)}/adjustments`, {
      method: 'POST', body: input, key,
    })
    const stock = stockDto(response.data?.stock, id, response.status)
    if (typeof response.data.adjustmentId !== 'string' || !response.data.adjustmentId) throw new ApiError(response.status, { code: 'INVALID_RESPONSE' })
    return { adjustmentId: response.data.adjustmentId, stock }
  },
}

export const userApi = {
  setStatus: (id: string, input: { status: UserStatus; expectedVersion: number }, key = newIdempotencyKey()) =>
    data(request<User>(`/api/admin/users/${idPath(id)}/status`, { method: 'PATCH', body: input, key })),
}

export const cartApi = {
  get: () => data(request<Cart>('/api/cart')),
  add: (input: { productId: string; quantity: number; expectedVersion: number }, key = newIdempotencyKey()) =>
    data(request<Cart>('/api/cart/items', { method: 'POST', body: input, key })),
  update: (id: string, input: { quantity: number; expectedVersion: number }, key = newIdempotencyKey()) =>
    data(request<Cart>(`/api/cart/items/${idPath(id)}`, { method: 'PATCH', body: input, key })),
  remove: (id: string, expectedVersion: number, key = newIdempotencyKey()) =>
    data(request<Cart>(`/api/cart/items/${idPath(id)}${queryString({ expectedVersion })}`, { method: 'DELETE', key })),
}

interface AcceptedReceipt {
  code: 'ORDER_ACCEPTED_RECOVERY_PENDING'
  details: { orderId: string; accepted: true }
}

/** A 202 may be a persisted acceptance receipt without a readable Order DTO yet. */
export async function normalizeOrderMutation(response: ApiResponse<Order | AcceptedReceipt>): Promise<OrderMutationResult> {
  const body = response.data
  const order = body && 'id' in body && typeof body.id === 'string' ? body as Order : null
  const receiptId = body && 'details' in body ? body.details?.orderId : undefined
  const location = response.headers.get('Location')
  const locationId = location?.match(/^\/api\/orders\/([0-9a-f-]{36})$/)?.[1]
  const orderId = order?.id || receiptId || locationId
  if (!orderId) throw new ApiError(response.status, { code: 'INVALID_RESPONSE' })
  const retryAfter = Number(response.headers.get('Retry-After'))
  return {
    order,
    orderId,
    accepted: response.status === 202,
    retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? Math.min(retryAfter, 30) : 2,
  }
}

export const orderApi = {
  list: (query: PageQuery = {}) => data(request<Page<Order>>(`/api/orders${queryString({ ...query })}`)),
  get: (id: string) => data(request<Order>(`/api/orders/${idPath(id)}`)),
  create: async (cartVersion: number, key: string) =>
    normalizeOrderMutation(await request<Order | AcceptedReceipt>('/api/orders', {
      method: 'POST', body: { cartVersion }, key,
    })),
  pay: async (id: string, key: string) =>
    normalizeOrderMutation(await request<Order | AcceptedReceipt>(`/api/orders/${idPath(id)}/pay`, {
      method: 'POST', body: {}, key,
    })),
  cancel: async (id: string, key: string) =>
    normalizeOrderMutation(await request<Order | AcceptedReceipt>(`/api/orders/${idPath(id)}/cancel`, {
      method: 'POST', body: {}, key,
    })),
}

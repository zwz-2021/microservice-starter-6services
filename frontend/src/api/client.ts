export const AUTH_EXPIRED_EVENT = 'auth:expired'

let accessToken: string | null = null

export function setAccessToken(token: string | null): void {
  accessToken = token
}

export interface ErrorEnvelope {
  code?: string
  message?: string
  requestId?: string | null
  traceId?: string | null
  retryable?: boolean
  details?: Record<string, unknown>
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  readonly requestId: string | null
  readonly traceId: string | null
  readonly retryable: boolean

  constructor(status: number, envelope: ErrorEnvelope) {
    super(envelope.message || envelope.code || '请求未完成')
    this.name = 'ApiError'
    this.status = status
    this.code = envelope.code || 'HTTP_ERROR'
    this.details = envelope.details || {}
    this.requestId = envelope.requestId || null
    this.traceId = envelope.traceId || null
    this.retryable = envelope.retryable ?? status >= 500
  }
}

const messages: Record<string, string> = {
  UNAUTHENTICATED: '登录信息无效或已过期，请重新登录。',
  ADMIN_REQUIRED: '此入口仅允许管理员登录，请使用管理员账号或前往用户登录。',
  FORBIDDEN: '当前账号没有执行此操作的权限。',
  USER_DISABLED: '该账号已停用，请联系管理员。',
  USERNAME_EXISTS: '用户名已被使用，请更换用户名。',
  VALIDATION_ERROR: '提交的信息不符合要求，请检查填写内容。',
  RESOURCE_NOT_FOUND: '未找到该资源，可能已不可用或不属于当前账号。',
  VERSION_CONFLICT: '数据已发生变化，请刷新后再次操作。',
  CART_VERSION_MISMATCH: '购物车已更新，请刷新并重新确认订单。',
  CART_EMPTY: '购物车为空，请先添加商品。',
  PRODUCT_NOT_PURCHASABLE: '商品当前不可购买，请刷新商品状态。',
  INSUFFICIENT_STOCK: '商品库存不足，请调整数量后重新确认。',
  STOCK_NOT_INITIALIZED: '商品尚未初始化库存，请联系管理员。',
  IDEMPOTENCY_CONFLICT: '此操作编号已用于不同请求，请核对原操作结果。',
  STATE_CONFLICT: '当前状态不支持此操作，请刷新查看最新状态。',
  PAYMENT_CLOSED: '该订单的支付已关闭，不能再次付款。',
  STOCK_ADJUSTMENT_CONFLICT: '本次调整会导致库存不足或超出上限，请核对数量。',
  RATE_LIMITED: '操作过于频繁，请稍后再试。',
  DEPENDENCY_UNAVAILABLE: '依赖服务暂时不可用，请稍后查询或重试原操作。',
  DEPENDENCY_TIMEOUT: '依赖服务响应超时，请先查询原操作结果。',
  DB_UNAVAILABLE: '数据服务暂时不可用，请稍后查询原操作结果。',
  STOCK_BUSY: '库存正在处理其他操作，请稍后重试原请求。',
  NETWORK_ERROR: '暂时无法连接服务；写入结果可能未知，请查询或重试原操作。',
  REQUEST_TIMEOUT: '请求超时，操作可能仍在处理；请查询或重试原操作。',
  INVALID_RESPONSE: '服务返回了无法识别的响应，请查询原操作结果。',
  HTTP_ERROR: '服务暂时无法完成请求，请稍后重试。',
  INTERNAL_ERROR: '服务处理失败，请保留请求编号并稍后查询原操作结果。',
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const message = messages[error.code] || error.message || messages.HTTP_ERROR
    return error.requestId ? `${message} 请求编号：${error.requestId}` : message!
  }
  return error instanceof Error ? error.message : '操作未完成，请稍后再试。'
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  key?: string
  anonymous?: boolean
  token?: string
  suppressUnauthorized?: boolean
  timeoutMs?: number
}

export interface ApiResponse<T> {
  data: T
  status: number
  headers: Headers
}

/** Deliberately no automatic retries: callers must retain the original write intent. */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<ApiResponse<T>> {
  if (!path.startsWith('/api/') || path.includes('://')) {
    throw new Error('API requests must use a same-origin public /api path')
  }
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), options.timeoutMs ?? 12_000)
  const headers = new Headers({ Accept: 'application/json' })
  const token = options.token ?? accessToken
  if (token && !options.anonymous) headers.set('Authorization', `Bearer ${token}`)
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')
  if (options.key) headers.set('Idempotency-Key', options.key)
  try {
    const response = await fetch(path, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
    })
    const text = await response.text()
    let data: unknown
    try {
      data = text ? JSON.parse(text) : null
    } catch {
      throw new ApiError(response.status, {
        code: response.ok ? 'INVALID_RESPONSE' : 'HTTP_ERROR',
        requestId: response.headers.get('X-Request-Id'),
      })
    }
    if (!response.ok) {
      const envelope = data && typeof data === 'object' ? (data as ErrorEnvelope) : {}
      const error = new ApiError(response.status, {
        ...envelope,
        requestId: envelope.requestId || response.headers.get('X-Request-Id'),
      })
      if (response.status === 401 && !options.anonymous && !options.suppressUnauthorized && token === accessToken) {
        setAccessToken(null)
        window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
      }
      throw error
    }
    return { data: data as T, status: response.status, headers: response.headers }
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(0, {
      code: controller.signal.aborted ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR',
      retryable: true,
    })
  } finally {
    clearTimeout(timeout)
  }
}

export function queryString(values: Record<string, string | number | undefined>): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return query.size ? `?${query}` : ''
}

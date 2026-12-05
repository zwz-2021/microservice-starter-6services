export type Role = 'USER' | 'ADMIN'
export type UserStatus = 'ACTIVE' | 'DISABLED'

export interface User {
  id: string
  username: string
  status: UserStatus
  roles: Role[]
  createdAt: string
  version: number
}

export interface Credentials {
  username: string
  password: string
}

export interface LoginResponse {
  accessToken: string
  tokenType: 'Bearer'
  expiresIn: number
  userId: string
}

export interface Page<T> {
  items: T[]
  page: number
  size: number
  totalElements: number
}

export interface PageQuery {
  page?: number
  size?: number
}

export type ProductStatus = 'DRAFT' | 'ON_SALE' | 'OFF_SALE'

export interface Product {
  id: string
  name: string
  description: string
  unitPrice: string
  currency: 'CNY'
  status: ProductStatus
  version: number
  createdAt: string
  updatedAt: string
}

export interface ProductInput {
  name: string
  description: string
  unitPrice: string
  currency: 'CNY'
  status: ProductStatus
}

export interface ProductUpdate {
  expectedVersion: number
  name?: string
  description?: string
  unitPrice?: string
  status?: ProductStatus
}

export interface PublicStock {
  productId: string
  availableQty: number
  updatedAt: string
}

export interface Stock extends PublicStock {
  reservedQty: number
  soldQty: number
  version: number
}

export interface StockAdjustment {
  delta: number
  expectedVersion: number
  reason: string
}

export interface CartItem {
  productId: string
  quantity: number
  itemRevision: number
}

export interface Cart {
  id: string | null
  userId: string
  version: number
  items: CartItem[]
  updatedAt: string | null
}

export type OrderStatus =
  | 'CREATING'
  | 'PENDING_PAYMENT'
  | 'PAYING'
  | 'PAYMENT_RECONCILING'
  | 'STOCK_CONFIRMING'
  | 'COMPENSATING'
  | 'PAID'
  | 'CANCELLED'
  | 'EXPIRED'
  | 'PAYMENT_FAILED'
  | 'CREATE_FAILED'

export interface OrderItem {
  productId: string
  productName: string
  productVersion: number
  unitPrice: string
  quantity: number
  lineAmount: string
  itemRevision: number
}

export interface Order {
  id: string
  userId: string
  status: OrderStatus
  cartVersion: number
  items: OrderItem[]
  totalAmount: string | null
  currency: 'CNY' | null
  reservationId: string | null
  reservationStatus: 'UNKNOWN' | 'RESERVED' | 'CONFIRMED' | 'RELEASED' | 'EXPIRED'
  paymentId: string | null
  paymentStatus: 'NOT_STARTED' | 'UNKNOWN' | 'PROCESSING' | 'SUCCESS' | 'FAILED' | 'CLOSED'
  expiresAt: string | null
  failureCode: string | null
  compensationTarget: 'CREATE_FAILED' | 'CANCELLED' | 'EXPIRED' | 'PAYMENT_FAILED' | null
  manualReviewRequired: boolean
  version: number
  createdAt: string
  updatedAt: string
}

/** Accepted is transport state, never evidence of payment or cancellation success. */
export interface OrderMutationResult {
  order: Order | null
  orderId: string
  accepted: boolean
  retryAfter: number
}

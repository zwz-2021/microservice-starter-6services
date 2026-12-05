export function money(value: string | null | undefined): string {
  if (value == null) return '待确认'
  const [whole, fraction = '00'] = value.split('.')
  return `¥${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${fraction.padEnd(2, '0')}`
}

export function lineAmount(price: string, quantity: number): string {
  const cents = BigInt(price.replace('.', '')) * BigInt(quantity)
  return `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`
}

export function sumAmounts(values: string[]): string {
  const cents = values.reduce((total, value) => total + BigInt(value.replace('.', '')), 0n)
  return `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return '—'
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export const orderLabels: Record<string, string> = {
  CREATING: '订单创建中', PENDING_PAYMENT: '等待付款', PAYING: '付款处理中',
  PAYMENT_RECONCILING: '正在确认付款', STOCK_CONFIRMING: '正在确认库存',
  COMPENSATING: '订单处理中', PAID: '已付款', CANCELLED: '已取消',
  EXPIRED: '已过期', PAYMENT_FAILED: '付款失败', CREATE_FAILED: '创建失败',
}

export const terminalStatuses = new Set(['PAID', 'CANCELLED', 'EXPIRED', 'PAYMENT_FAILED', 'CREATE_FAILED'])

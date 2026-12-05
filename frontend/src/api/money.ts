/** Amounts remain decimal strings at every API boundary; never multiply binary floats. */
export function toMinorUnits(amount: string): bigint {
  if (!/^\d+\.\d{2}$/.test(amount)) throw new Error('金额格式必须保留两位小数')
  return BigInt(amount.replace('.', ''))
}

export function fromMinorUnits(amount: bigint): string {
  const negative = amount < 0n
  const absolute = negative ? -amount : amount
  return `${negative ? '-' : ''}${absolute / 100n}.${String(absolute % 100n).padStart(2, '0')}`
}

export function sumAmounts(items: { unitPrice: string; quantity: number }[]): string {
  return fromMinorUnits(items.reduce((total, item) => {
    if (!Number.isSafeInteger(item.quantity) || item.quantity < 0) throw new Error('商品数量无效')
    return total + toMinorUnits(item.unitPrice) * BigInt(item.quantity)
  }, 0n))
}

export function formatMoney(amount: string | null | undefined): string {
  if (amount == null) return '待确认'
  const normalized = fromMinorUnits(toMinorUnits(amount))
  const [integer, fraction] = normalized.split('.')
  return `¥${integer!.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${fraction}`
}

export function formatCompact(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 'N/A'
  const num = Number(value)
  const abs = Math.abs(num)
  const sign = num < 0 ? '-' : ''
  if (abs >= 1e12) return `${sign}$${(abs / 1e12).toFixed(2)}T`
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`
  return `${sign}$${abs.toFixed(2)}`
}

export function formatPct(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 'N/A'
  return `${Number(value).toFixed(2)}%`
}

export function formatNum(value, suffix = '') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return 'N/A'
  return `${Number(value).toFixed(2)}${suffix}`
}

export function formatUtcShort(iso) {
  if (!iso) return '—'
  return String(iso).replace('T', ' ').slice(0, 19) + 'Z'
}

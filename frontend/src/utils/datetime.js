// 后端统一以 naive UTC 存储时间；接口返回的 "YYYY-MM-DDTHH:mm:ss" 不带时区。
// 展示时必须先按 UTC 解析，再转成北京时间，否则会少 8 小时。
const TIME_ZONE = 'Asia/Shanghai'
const DATE_ONLY_RE = /^\d{4}-\d{2}-\d{2}$/
const NAIVE_DATETIME_RE =
  /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?)$/

export function parseBackendDate(value) {
  if (value === null || value === undefined || value === '') return null
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value
  }
  if (typeof value === 'number') {
    const date = new Date(value)
    return Number.isNaN(date.getTime()) ? null : date
  }

  const text = String(value).trim()
  if (!text) return null

  if (DATE_ONLY_RE.test(text)) {
    const date = new Date(`${text}T00:00:00+08:00`)
    return Number.isNaN(date.getTime()) ? null : date
  }

  const naive = text.match(NAIVE_DATETIME_RE)
  const normalized = naive ? `${naive[1]}T${naive[2]}Z` : text
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatDateTime(value) {
  const date = parseBackendDate(value)
  if (!date) return '-'
  return date.toLocaleString('zh-CN', {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function formatDate(value) {
  if (typeof value === 'string' && DATE_ONLY_RE.test(value.trim())) {
    return value.trim()
  }
  const date = parseBackendDate(value)
  if (!date) return '-'
  return date.toLocaleDateString('zh-CN', {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  })
}

export function todayLocalDate(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now)
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}

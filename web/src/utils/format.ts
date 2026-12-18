/** 展示格式化工具（时间 UTC 存储、ISO-8601 输出 → 本地展示） */

export function fmtBytes(n?: number | null): string {
  if (n === undefined || n === null || Number.isNaN(n)) return '—'
  if (n === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let v = n
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i += 1
  }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`
}

export function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

export function fmtTimeShort(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  const now = new Date()
  const sameDay = d.toDateString() === now.toDateString()
  return d.toLocaleString('zh-CN', {
    ...(sameDay ? {} : { month: '2-digit', day: '2-digit' }),
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function fmtDuration(seconds?: number | null): string {
  if (seconds === undefined || seconds === null || Number.isNaN(seconds)) return '—'
  if (seconds < 60) return `${Math.round(seconds)} 秒`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒`
  if (seconds < 86400) {
    const h = Math.floor(seconds / 3600)
    const m = Math.floor((seconds % 3600) / 60)
    return `${h} 小时 ${m} 分`
  }
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  return `${d} 天 ${h} 小时`
}

/** 知识库/文档/索引状态 → 展示文案与徽章色 */
export const DOC_STATUS_TEXT: Record<string, string> = {
  processing: '解析中',
  ready: '就绪',
  failed: '失败',
}
export const DOC_STATUS_TONE: Record<string, string> = {
  processing: 'info',
  ready: 'ok',
  failed: 'err',
}

export const INDEX_STATUS_TEXT: Record<string, string> = {
  empty: '空',
  ready: '就绪',
  stale: '待重建',
  rebuilding: '重建中',
}
export const INDEX_STATUS_TONE: Record<string, string> = {
  empty: 'gray',
  ready: 'ok',
  stale: 'warn',
  rebuilding: 'info',
}

export const JOB_STATUS_TEXT: Record<string, string> = {
  pending: '排队中',
  running: '进行中',
  done: '已完成',
  failed: '失败',
}
export const JOB_STATUS_TONE: Record<string, string> = {
  pending: 'gray',
  running: 'info',
  done: 'ok',
  failed: 'err',
}

export const JOB_STAGE_TEXT: Record<string, string> = {
  queued: '排队',
  parse: '解析',
  chunk: '切块',
  embed: '向量化',
  index: '索引',
  swap: '原子交换',
  done: '完成',
}

export const ROLE_TEXT: Record<string, string> = {
  admin: '管理员',
  member: '成员',
  owner: '所有者',
  editor: '编辑者',
  viewer: '浏览者',
}

/** 上传支持格式（api.yaml 上传端点描述） */
export const ACCEPT_EXTENSIONS = [
  'pdf', 'docx', 'xlsx', 'pptx', 'txt', 'md', 'csv',
  'png', 'jpg', 'jpeg', 'bmp', 'tif', 'tiff', 'webp',
]

export function fileExt(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i + 1).toLowerCase() : ''
}

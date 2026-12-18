/**
 * Prometheus 文本指标解析（DATA-MODEL.md §5 指标清单）。
 * /api/metrics 需 admin 鉴权；解析失败/指标缺失时按 undefined 处理（界面显示 —）。
 *
 * 标签解析实现说明：指标行格式为 `name{labels} value`，标签值用双引号包裹
 * 且可含转义与大括号（如 route="/api/kb/{id}/chat"），因此必须按「配对
 * 花括号 + 引号内跳过」扫描，不能用单字符类正则（t8 复现：HTTP 请求恒 0）。
 */

export interface MetricsSnapshot {
  rssBytes?: number
  virtualBytes?: number
  cpuSecondsTotal?: number
  wsConnections?: number
  jobsActive?: number
  jobsQueue?: number
  ocrLoaded?: boolean
  llmRequests?: { ok: number; failed: number }
  rateLimitRejections?: number
  httpRequestsTotal?: number
  httpTopRoutes?: { route: string; count: number }[]
  kb: { kbId: string; chunks: number; indexBytes: number; denseBytes: number }[]
}

const METRIC_NAME_RE = /^[a-zA-Z_:][a-zA-Z0-9_:]*/

interface ParsedLine {
  name: string
  labels: string | undefined
  value: number
}

/** 解析单行：指标名 +（可选）配对标签块 + 数值 */
function parseMetricLine(line: string): ParsedLine | null {
  const trimmed = line.trim()
  if (!trimmed || trimmed.startsWith('#')) return null
  const nameMatch = METRIC_NAME_RE.exec(trimmed)
  if (!nameMatch) return null
  const name = nameMatch[0]
  let i = name.length

  let labels: string | undefined
  if (trimmed[i] === '{') {
    // 扫描到配对的右花括号：引号内的 { } 与 \" 转义一律跳过
    let depth = 0
    let inStr = false
    let escaped = false
    let j = i
    for (; j < trimmed.length; j++) {
      const ch = trimmed[j]
      if (escaped) {
        escaped = false
        continue
      }
      if (inStr && ch === '\\') {
        escaped = true
        continue
      }
      if (ch === '"') {
        inStr = !inStr
        continue
      }
      if (inStr) continue
      if (ch === '{') depth += 1
      else if (ch === '}') {
        depth -= 1
        if (depth === 0) {
          j += 1
          break
        }
      }
    }
    if (depth !== 0) return null // 标签块不配对，丢弃该行
    labels = trimmed.slice(i, j)
    i = j
  }

  while (i < trimmed.length && (trimmed[i] === ' ' || trimmed[i] === '\t')) i += 1
  const value = parseFloat(trimmed.slice(i))
  if (Number.isNaN(value)) return null
  return { name, labels, value }
}

/** 解析标签块字符串（含大括号）为键值表 */
function parseLabels(raw: string | undefined): Record<string, string> {
  const out: Record<string, string> = {}
  if (!raw) return out
  const re = /([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*"((?:[^"\\]|\\.)*)"/g
  let m: RegExpExecArray | null
  while ((m = re.exec(raw)) !== null) {
    out[m[1]] = m[2].replace(/\\(.)/g, '$1')
  }
  return out
}

export function parseMetrics(text: string): MetricsSnapshot {
  const out: MetricsSnapshot = { kb: [] }
  const kbMap = new Map<string, { chunks?: number; indexBytes?: number; denseBytes?: number }>()
  const httpCounts = new Map<string, number>()
  let llmOk = 0
  let llmFailed = 0

  for (const rawLine of text.split('\n')) {
    const parsed = parseMetricLine(rawLine)
    if (!parsed) continue
    const { name, labels, value } = parsed

    switch (name) {
      case 'process_resident_memory_bytes':
        out.rssBytes = value
        break
      case 'process_virtual_memory_bytes':
        out.virtualBytes = value
        break
      case 'process_cpu_seconds_total':
        out.cpuSecondsTotal = value
        break
      case 'ws_connections_active':
        out.wsConnections = value
        break
      case 'jobs_active':
        out.jobsActive = value
        break
      case 'jobs_queue_length':
        out.jobsQueue = value
        break
      case 'ocr_model_loaded':
        out.ocrLoaded = value > 0
        break
      case 'rate_limit_rejections_total':
        out.rateLimitRejections = value
        break
      case 'llm_requests_total': {
        const lb = parseLabels(labels)
        if (lb.ok === 'true' || lb.ok === '1') llmOk += value
        else llmFailed += value
        break
      }
      case 'http_requests_total': {
        const lb = parseLabels(labels)
        const route = lb.route || 'unknown'
        httpCounts.set(route, (httpCounts.get(route) ?? 0) + value)
        break
      }
      case 'kb_chunk_count':
      case 'kb_index_size_bytes':
      case 'kb_dense_size_bytes': {
        const lb = parseLabels(labels)
        const id = lb.kb_id || '?'
        let row = kbMap.get(id)
        if (!row) {
          row = {}
          kbMap.set(id, row)
        }
        if (name === 'kb_chunk_count') row.chunks = value
        if (name === 'kb_index_size_bytes') row.indexBytes = value
        if (name === 'kb_dense_size_bytes') row.denseBytes = value
        break
      }
      default:
        // 直方图/未知指标：忽略
        break
    }
  }

  out.llmRequests = { ok: llmOk, failed: llmFailed }
  let httpTotal = 0
  for (const v of httpCounts.values()) httpTotal += v
  out.httpRequestsTotal = httpTotal
  out.httpTopRoutes = Array.from(httpCounts.entries())
    .map(([route, count]) => ({ route, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 6)

  out.kb = Array.from(kbMap.entries()).map(([kbId, v]) => ({
    kbId,
    chunks: v.chunks ?? 0,
    indexBytes: v.indexBytes ?? 0,
    denseBytes: v.denseBytes ?? 0,
  }))

  return out
}

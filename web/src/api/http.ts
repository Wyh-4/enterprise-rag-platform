/**
 * HTTP 客户端封装：
 * - 统一 base /api、Bearer 鉴权、错误信封解析与中文提示
 * - access_token 过期（401）→ 单飞刷新 → 重放一次；刷新失败 → 登出回登录页
 * - REST 是事实来源：所有状态以 REST 响应为准，SSE/WS 仅做通知
 */
import type { ErrorEnvelope } from './types'

export class ApiError extends Error {
  status: number
  code: string
  detail?: string

  constructor(status: number, env: ErrorEnvelope) {
    super(env.message || '请求失败')
    this.status = status
    this.code = env.code
    this.detail = env.detail
  }
}

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    return e.detail ? `${e.message}（${e.detail}）` : e.message
  }
  if (e instanceof Error) return e.message
  return '网络异常，稍后重试'
}

// 业务错误码 → 用户可读提示（覆盖 api.yaml 错误码表）
const CODE_HINTS: Record<string, string> = {
  '40001': '请求参数校验失败',
  '40101': '登录状态无效，需重新登录',
  '40102': '登录已过期，需重新登录',
  '40103': '令牌已撤销或账号被禁用',
  '40301': '权限不足',
  '40302': '对该知识库无此操作权限',
  '40303': '注册已关闭，联系管理员',
  '40401': '资源不存在或已被删除',
  '40901': '用户名已存在',
  '40902': '知识库名称已存在',
  '40903': '相同内容的文档已存在',
  '42301': '知识库正忙（已有重建任务进行中）',
  '41301': '文件超过大小上限',
  '41501': '文件类型不支持',
  '42201': '文件解析失败',
  '42202': '压缩炸弹防护已触发',
  '42901': '操作过于频繁，稍后再试',
  '50201': '大模型服务暂不可用，稍后再试',
  '50301': '知识库索引不可用（无文档或未就绪）',
  '50001': '服务器内部错误',
}

function friendlyMessage(env: ErrorEnvelope): string {
  return env.message || CODE_HINTS[env.code] || '请求失败'
}

type TokenProvider = () => string | null
type RefreshHandler = () => Promise<boolean>
type LogoutHandler = () => void

let accessTokenProvider: TokenProvider = () => null
let refreshHandler: RefreshHandler | null = null
let logoutHandler: LogoutHandler | null = null

export function configureHttp(opts: {
  accessToken: TokenProvider
  refresh: RefreshHandler
  onSessionLost: LogoutHandler
}) {
  accessTokenProvider = opts.accessToken
  refreshHandler = opts.refresh
  logoutHandler = opts.onSessionLost
}

// 单飞刷新：并发 401 只触发一次 refresh
let refreshing: Promise<boolean> | null = null

async function ensureFresh(): Promise<boolean> {
  if (!refreshHandler) return false
  if (!refreshing) {
    refreshing = refreshHandler().finally(() => {
      refreshing = null
    })
  }
  return refreshing
}

export interface RequestOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
  query?: Record<string, string | number | boolean | undefined>
  /** 跳过鉴权（登录/刷新/注册/健康检查等公开接口） */
  auth?: boolean
  /** 响应为文本（metrics / csv 导出） */
  text?: boolean
  signal?: AbortSignal
}

function buildUrl(path: string, query?: Record<string, string | number | boolean | undefined>) {
  const base = path.startsWith('/api') ? path : `/api${path}`
  if (!query) return base
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== '') params.append(k, String(v))
  }
  const qs = params.toString()
  return qs ? `${base}?${qs}` : base
}

async function parseError(res: Response): Promise<ApiError> {
  let env: ErrorEnvelope = { code: String(res.status), message: `请求失败（${res.status}）` }
  try {
    const data = (await res.json()) as ErrorEnvelope
    if (data && typeof data.code === 'string') {
      env = { code: data.code, message: friendlyMessage(data), detail: data.detail }
    }
  } catch {
    // 非 JSON 错误体（如网关 502 页面），保留默认
  }
  return new ApiError(res.status, env)
}

async function raw<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, headers, query, auth = true, text = false, signal } = opts
  const url = buildUrl(path, query)
  const doFetch = async (): Promise<Response> => {
    const h: Record<string, string> = { ...headers }
    if (body !== undefined && !(body instanceof FormData) && !(body instanceof Blob)) {
      h['Content-Type'] = 'application/json'
    }
    if (auth) {
      const token = accessTokenProvider()
      if (token) h['Authorization'] = `Bearer ${token}`
    }
    return fetch(url, {
      method,
      headers: h,
      body:
        body === undefined
          ? undefined
          : body instanceof FormData || body instanceof Blob
            ? body
            : JSON.stringify(body),
      signal,
    })
  }

  let res = await doFetch()

  // 401 且带鉴权：尝试刷新一次并重放
  if (res.status === 401 && auth && refreshHandler) {
    const ok = await ensureFresh()
    if (ok) res = await doFetch()
  }

  // 刷新后仍 401 → 会话失效
  if (res.status === 401 && auth) {
    logoutHandler?.()
    throw await parseError(res)
  }

  if (!res.ok) {
    throw await parseError(res)
  }

  if (res.status === 204) {
    return undefined as T
  }
  if (text) {
    return (await res.text()) as T
  }
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('application/json')) {
    return (await res.json()) as T
  }
  return (await res.text()) as unknown as T
}

export const http = {
  get: <T>(
    path: string,
    query?: Record<string, string | number | boolean | undefined>,
    opts?: RequestOptions,
  ) => raw<T>(path, { ...opts, method: 'GET', query }),
  post: <T>(path: string, body?: unknown, opts?: RequestOptions) => raw<T>(path, { ...opts, method: 'POST', body }),
  put: <T>(path: string, body?: unknown, opts?: RequestOptions) => raw<T>(path, { ...opts, method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown, opts?: RequestOptions) => raw<T>(path, { ...opts, method: 'PATCH', body }),
  del: <T>(path: string, opts?: RequestOptions) => raw<T>(path, { ...opts, method: 'DELETE' }),
}

/**
 * WebSocket 客户端（docs/WS-PROTOCOL.md 唯一契约实现）：
 * - 连接 /api/ws?token=<access_token>，支持 auth 消息兜底
 * - 心跳：每 25s 发送 ping；服务端 60s 无消息断开
 * - 断线重连：指数退避 1s→2s→4s→…→30s（封顶）+ ±20% 抖动，无限重试
 * - 重连成功后自动重新订阅；调用方通过 'reconnected' 事件触发 REST 补齐
 * - close 4401/4403（未鉴权/已撤销）→ 停止重连，通知登出
 * - 事件按 ts 去重（WS-PROTOCOL.md §2.2）
 */
import type { WsEnvelope } from './types'

export type WsStatus = 'idle' | 'connecting' | 'connected' | 'session-lost'

export type WsEventMap = {
  'auth_ok': { user_id: number; role: string; server_time: string }
  'auth_fail': { reason?: string }
  'pong': { server_time?: string }
  'job.progress': { job_id: number; kb_id: number; kind: string; target: string; status: string; progress: number; stage: string; message?: string }
  'doc.status': { kb_id: number; doc_id: number; status: string; chunk_count?: number; error_message?: string }
  'kb.index': { kb_id: number; index_status: string; chunk_count?: number }
  'notification': { level: string; code: string; message: string; resource_type?: string; resource_id?: string; ts?: string }
  'presence': { user_id: number; username: string; online: boolean }
  'server.shutdown': { reason?: string }
  /** 自定义：连接建立（auth_ok 后） */
  'open': void
  /** 自定义：重连成功（订阅已恢复，需 REST 补齐） */
  'reconnected': void
  /** 自定义：连接状态变化 */
  'status': WsStatus
}

const BACKOFF_MIN = 1000
const BACKOFF_MAX = 30000
const HEARTBEAT_MS = 25000

function jitter(ms: number): number {
  const factor = 0.8 + Math.random() * 0.4 // ±20%
  return Math.min(BACKOFF_MAX, Math.round(ms * factor))
}

export class WsClient {
  private ws: WebSocket | null = null
  private token: string | null = null
  private topics = new Set<string>()
  private attempt = 0
  private reconnectTimer: number | null = null
  private heartbeatTimer: number | null = null
  private closedByUs = false
  private lastTs = new Map<string, string>()
  private listeners = new Map<string, Set<(data: unknown) => void>>()
  private statusValue: WsStatus = 'idle'
  private urlFor: (() => string) | null = null

  get status(): WsStatus {
    return this.statusValue
  }

  private setStatus(s: WsStatus) {
    if (this.statusValue === s) return
    this.statusValue = s
    this.emit('status', s)
  }

  on<K extends keyof WsEventMap>(type: K, handler: (data: WsEventMap[K]) => void): () => void {
    let set = this.listeners.get(type)
    if (!set) {
      set = new Set()
      this.listeners.set(type, set)
    }
    set.add(handler as (data: unknown) => void)
    return () => {
      set.delete(handler as (data: unknown) => void)
    }
  }

  private emit<K extends keyof WsEventMap>(type: K, data: WsEventMap[K]) {
    const set = this.listeners.get(type)
    if (!set) return
    for (const fn of Array.from(set)) {
      try {
        ;(fn as (d: WsEventMap[K]) => void)(data)
      } catch (e) {
        console.error('[ws] 事件处理器异常', type, e)
      }
    }
  }

  /** 登录后调用；token 变化（刷新）时重连 */
  connect(token: string) {
    if (this.token === token && this.ws) {
      // 同 token 且已有连接，仅恢复订阅（幂等）
      this.resubscribe()
      return
    }
    this.token = token
    this.closedByUs = false
    this.attempt = 0
    this.teardown()
    this.open()
  }

  /** 登出时调用：停止一切，不再重连 */
  disconnect() {
    this.closedByUs = true
    this.teardown()
    this.token = null
    this.topics.clear()
    this.setStatus('idle')
  }

  private wsUrl(): string {
    if (this.urlFor) return this.urlFor()
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    return `${proto}://${location.host}/api/ws?token=${encodeURIComponent(this.token ?? '')}`
  }

  /** 桌面端/自定义 host 场景：覆盖 WS 地址构造 */
  setUrlBuilder(fn: (() => string) | null) {
    this.urlFor = fn
  }

  private open() {
    if (!this.token || this.closedByUs) return
    this.setStatus('connecting')
    let ws: WebSocket
    try {
      ws = new WebSocket(this.wsUrl())
    } catch {
      this.scheduleReconnect()
      return
    }
    this.ws = ws

    ws.onopen = () => {
      // 查询参数已带 token；契约允许连接后 10s 内 auth 兜底，一并发送（幂等）
      this.sendRaw({ type: 'auth', data: { token: this.token as string } })
      this.startHeartbeat()
    }

    ws.onmessage = (ev: MessageEvent<string>) => {
      try {
        const msg = JSON.parse(ev.data) as WsEnvelope
        this.handleMessage(msg)
      } catch {
        // 非法帧忽略
      }
    }

    ws.onclose = (ev: CloseEvent) => {
      this.stopHeartbeat()
      this.ws = null
      if (this.closedByUs) {
        this.setStatus('idle')
        return
      }
      if (ev.code === 4401 || ev.code === 4403) {
        // 未鉴权/令牌已撤销 → 会话失效，停止重连
        this.setStatus('session-lost')
        this.emit('auth_fail', { reason: `WS 鉴权失败（close ${ev.code}）` })
        return
      }
      this.setStatus('connecting')
      this.scheduleReconnect()
    }

    ws.onerror = () => {
      // onclose 必然随后触发，这里只做静默处理
    }
  }

  private handleMessage(msg: WsEnvelope) {
    if (!msg || typeof msg.type !== 'string') return
    const type = msg.type
    // ts 去重：早于已应用的最新同类事件则丢弃（WS-PROTOCOL.md §2.2）
    if (msg.ts) {
      const last = this.lastTs.get(type)
      if (last && msg.ts <= last) return
      this.lastTs.set(type, msg.ts)
    }
    switch (type) {
      case 'auth_ok':
        this.attempt = 0
        this.setStatus('connected')
        this.resubscribe()
        this.emit('auth_ok', msg.data as WsEventMap['auth_ok'])
        this.emit('open', undefined)
        break
      case 'pong':
        this.emit('pong', (msg.data ?? {}) as WsEventMap['pong'])
        break
      case 'auth_fail':
        this.emit('auth_fail', (msg.data ?? {}) as WsEventMap['auth_fail'])
        break
      case 'job.progress':
        this.emit('job.progress', msg.data as WsEventMap['job.progress'])
        break
      case 'doc.status':
        this.emit('doc.status', msg.data as WsEventMap['doc.status'])
        break
      case 'kb.index':
        this.emit('kb.index', msg.data as WsEventMap['kb.index'])
        break
      case 'notification':
        this.emit('notification', {
          ...((msg.data ?? {}) as WsEventMap['notification']),
          ts: msg.ts,
        })
        break
      case 'presence':
        this.emit('presence', msg.data as WsEventMap['presence'])
        break
      case 'server.shutdown':
        // 优雅停机预告：静默等待重连（WS-PROTOCOL.md §3.2）
        this.emit('server.shutdown', (msg.data ?? {}) as WsEventMap['server.shutdown'])
        break
      default:
        break
    }
  }

  subscribe(topics: string[]) {
    let changed = false
    for (const t of topics) {
      if (!this.topics.has(t)) {
        this.topics.add(t)
        changed = true
      }
    }
    if (changed) this.resubscribe()
  }

  unsubscribe(topics: string[]) {
    for (const t of topics) this.topics.delete(t)
    if (this.isOpen()) this.sendSubscribe()
  }

  private resubscribe() {
    if (this.isOpen()) this.sendSubscribe()
  }

  private sendSubscribe() {
    if (this.topics.size === 0) return
    this.sendRaw({ type: 'subscribe', data: { topics: Array.from(this.topics) } })
  }

  private sendRaw(obj: unknown) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      try {
        this.ws.send(JSON.stringify(obj))
      } catch {
        // 忽略发送失败，心跳机制会兜底
      }
    }
  }

  private isOpen(): boolean {
    return !!this.ws && this.ws.readyState === WebSocket.OPEN
  }

  private startHeartbeat() {
    this.stopHeartbeat()
    this.heartbeatTimer = window.setInterval(() => {
      this.sendRaw({ type: 'ping', data: {} })
    }, HEARTBEAT_MS)
  }

  private stopHeartbeat() {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  private scheduleReconnect() {
    if (this.reconnectTimer !== null) return
    const delay = jitter(Math.min(BACKOFF_MAX, BACKOFF_MIN * Math.pow(2, this.attempt)))
    this.attempt += 1
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      this.open()
    }, delay)
  }

  private teardown() {
    this.stopHeartbeat()
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.ws) {
      const ws = this.ws
      this.ws = null
      ws.onclose = null
      ws.onmessage = null
      ws.onopen = null
      ws.onerror = null
      try {
        ws.close(1000)
      } catch {
        // 已关闭
      }
    }
  }
}

/** 全局单例 */
export const wsClient = new WsClient()

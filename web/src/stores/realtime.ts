/**
 * 实时状态（Pinia）：封装 WS 客户端，维护：
 * - 连接状态指示（connected/connecting/disconnected/session-lost）
 * - 通知中心（notification 事件）
 * - 在线状态（presence，admin 仪表用）
 * - 任务进度（job.progress）与文档/索引状态快照（界面即时更新；REST 仍为事实来源）
 * - 重连成功 → reconnectTick++ 触发各视图 REST 补齐（WS-PROTOCOL.md §2）
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { wsClient, type WsStatus } from '@/api/ws'
import type { IndexStatus, DocStatus } from '@/api/types'
import { toast } from '@/utils/toast'

export interface NotificationItem {
  id: number
  ts: string
  level: 'info' | 'warning' | 'critical'
  code: string
  message: string
  resource_type?: string
  resource_id?: string
  read: boolean
  /** 是否曾在右下角弹过 toast */
  toasted: boolean
}

export interface PresenceEntry {
  user_id: number
  username: string
  online: boolean
  last_seen: string
}

const MAX_NOTIFICATIONS = 100

let notifySeq = 0

export const useRealtimeStore = defineStore('realtime', () => {
  const status = ref<WsStatus>('idle')
  const connected = computed(() => status.value === 'connected')
  const notifications = ref<NotificationItem[]>([])
  const unreadCount = computed(() => notifications.value.filter((n) => !n.read).length)
  const presence = ref<Map<number, PresenceEntry>>(new Map())
  const onlineUsers = computed(() =>
    Array.from(presence.value.values()).filter((p) => p.online),
  )
  /** 重连次数：视图 watch 该值以 REST 补齐断线期间状态 */
  const reconnectTick = ref(0)
  /** job_id → 最新进度快照 */
  const jobProgress = ref<Map<number, { status: string; progress: number; stage: string }>>(new Map())
  /** doc_id → 最新状态 */
  const docStatus = ref<Map<number, DocStatus>>(new Map())
  /** kb_id → 最新索引状态 */
  const kbIndex = ref<Map<number, IndexStatus>>(new Map())

  const statusText = computed(() => {
    switch (status.value) {
      case 'connected':
        return '已连接'
      case 'connecting':
        return '连接中'
      case 'session-lost':
        return '会话失效'
      default:
        return '未连接'
    }
  })

  let coreWired = false

  function connect(token: string) {
    wsClient.connect(token)
  }

  function subscribe(topics: string[]) {
    wsClient.subscribe(topics)
  }

  function unsubscribe(topics: string[]) {
    wsClient.unsubscribe(topics)
  }

  /** 视图注册 WS 事件监听（视图自行在 onUnmounted 注销） */
  function onWsEvent<K extends keyof import('@/api/ws').WsEventMap>(
    type: K,
    handler: (data: import('@/api/ws').WsEventMap[K]) => void,
  ): () => void {
    return wsClient.on(type, handler)
  }

  function pushNotification(level: NotificationItem['level'], code: string, message: string, ts: string) {
    const item: NotificationItem = {
      id: ++notifySeq,
      ts,
      level,
      code,
      message,
      read: false,
      toasted: false,
    }
    notifications.value.unshift(item)
    if (notifications.value.length > MAX_NOTIFICATIONS) {
      notifications.value.length = MAX_NOTIFICATIONS
    }
    // critical 即时弹出，其余进中心
    if (level === 'critical' && !item.toasted) {
      item.toasted = true
      toast.err(message)
    }
  }

  function markAllRead() {
    for (const n of notifications.value) n.read = true
  }

  function clearNotifications() {
    notifications.value = []
  }

  function reset() {
    notifications.value = []
    presence.value = new Map()
    jobProgress.value = new Map()
    docStatus.value = new Map()
    kbIndex.value = new Map()
    status.value = 'idle'
  }

  function init() {
    // 核心监听只注册一次（store 单例贯穿应用生命周期；reset 只清数据，不再注销）
    if (coreWired) return
    coreWired = true
    wsClient.on('status', (s) => {
      status.value = s
    })
    // auth_ok 后：若之前已连接过则视为重连成功 → 触发 REST 补齐（WS-PROTOCOL.md §2）
    let hadConnection = false
    wsClient.on('auth_ok', () => {
      if (hadConnection) {
        reconnectTick.value += 1
      }
      hadConnection = true
      status.value = 'connected'
    })
    wsClient.on('auth_fail', () => {
      status.value = 'session-lost'
    })
    wsClient.on('job.progress', (d) => {
      jobProgress.value.set(d.job_id, {
        status: d.status,
        progress: Math.max(0, Math.min(100, d.progress)),
        stage: d.stage,
      })
    })
    wsClient.on('doc.status', (d) => {
      docStatus.value.set(d.doc_id, d.status as DocStatus)
    })
    wsClient.on('kb.index', (d) => {
      kbIndex.value.set(d.kb_id, d.index_status as IndexStatus)
    })
    wsClient.on('notification', (d) => {
      pushNotification(
        (d.level as NotificationItem['level']) ?? 'info',
        d.code,
        d.message,
        d.ts ?? new Date().toISOString(),
      )
    })
    wsClient.on('presence', (d) => {
      const map = new Map(presence.value)
      map.set(d.user_id, {
        user_id: d.user_id,
        username: d.username,
        online: d.online,
        last_seen: new Date().toISOString(),
      })
      presence.value = map
    })
  }

  // store 创建时即挂接（reset 幂等）
  init()

  return {
    status,
    connected,
    statusText,
    notifications,
    unreadCount,
    presence,
    onlineUsers,
    reconnectTick,
    jobProgress,
    docStatus,
    kbIndex,
    connect,
    subscribe,
    unsubscribe,
    onWsEvent,
    markAllRead,
    clearNotifications,
    reset,
  }
})

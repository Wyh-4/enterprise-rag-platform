/**
 * 认证状态（Pinia）：
 * - 令牌对 + 用户信息持久化 localStorage（登录态持久化验收）
 * - 启动时校验 /auth/me；401 → 刷新 → 失败则清空回登录页
 * - access_token 到期前主动刷新（expires_in - 60s 定时器）
 * - 会话失效统一走 forceLogout → 路由守卫跳转 /login
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import router from '@/router'
import { configureHttp } from '@/api/http'
import { apiLogin, apiLogout, apiMe, apiRefresh, apiRegister } from '@/api/endpoints'
import type { AuthResponse, User } from '@/api/types'
import { wsClient } from '@/api/ws'
import { useRealtimeStore } from './realtime'
import { toast } from '@/utils/toast'

const STORAGE_KEY = 'kb.auth.v1'

interface StoredAuth {
  access_token: string
  refresh_token: string
  expires_in: number
  expires_at: number
  user: User
}

function loadStored(): StoredAuth | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as StoredAuth
    if (!parsed.access_token || !parsed.refresh_token) return null
    return parsed
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const stored = ref<StoredAuth | null>(loadStored())
  const booting = ref(true)

  const accessToken = computed(() => stored.value?.access_token ?? null)
  const refreshToken = computed(() => stored.value?.refresh_token ?? null)
  const user = computed(() => stored.value?.user ?? null)
  const isAuthenticated = computed(() => !!stored.value)
  const isAdmin = computed(() => stored.value?.user.role === 'admin')

  let refreshTimer: number | null = null

  function persist(auth: AuthResponse) {
    const expires_in = auth.expires_in ?? 1800
    stored.value = {
      access_token: auth.access_token,
      refresh_token: auth.refresh_token,
      expires_in,
      expires_at: Date.now() + expires_in * 1000,
      user: auth.user,
    }
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(stored.value))
    } catch {
      // localStorage 不可用时仅内存保存
    }
    scheduleProactiveRefresh()
    // token 轮换后同步 WS 连接（携带新 token）
    useRealtimeStore().connect(auth.access_token)
  }

  function clear() {
    stored.value = null
    if (refreshTimer !== null) {
      clearTimeout(refreshTimer)
      refreshTimer = null
    }
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      // 忽略
    }
  }

  function scheduleProactiveRefresh() {
    if (refreshTimer !== null) clearTimeout(refreshTimer)
    if (!stored.value) return
    // 到期前 60 秒主动刷新；上限 30 分钟，避免长时间停留页面
    const delay = Math.max(10_000, Math.min(stored.value.expires_in * 1000 - 60_000, 1_800_000))
    refreshTimer = window.setTimeout(() => {
      void doRefresh()
    }, delay)
  }

  async function doRefresh(): Promise<boolean> {
    const rt = stored.value?.refresh_token
    if (!rt) return false
    try {
      const auth = await apiRefresh(rt)
      persist(auth)
      return true
    } catch {
      return false
    }
  }

  /** 会话失效：清状态 + 断开 WS + 回登录页（携带原因） */
  function forceLogout(reason = '登录已过期，需重新登录') {
    const wasLoggedIn = !!stored.value
    const rt = stored.value?.refresh_token
    clear()
    if (wasLoggedIn) {
      useRealtimeStore().reset()
      wsClient.disconnect()
      if (rt) {
        // 尽力通知服务端撤销（失败忽略）
        void apiLogout(rt).catch(() => undefined)
      }
      if (router.currentRoute.value.name !== 'login') {
        toast.warn(reason)
        void router.push({ name: 'login', query: { reason: 'expired' } })
      }
    }
  }

  async function login(username: string, password: string): Promise<User> {
    const auth = await apiLogin({ username, password })
    persist(auth)
    return auth.user
  }

  async function register(username: string, password: string): Promise<User> {
    const auth = await apiRegister({ username, password })
    persist(auth)
    return auth.user
  }

  async function logout() {
    const rt = stored.value?.refresh_token
    clear()
    useRealtimeStore().reset()
    wsClient.disconnect()
    if (rt) {
      await apiLogout(rt).catch(() => undefined)
    }
    await router.push({ name: 'login' })
  }

  /** 应用启动：恢复登录态（/auth/me 校验，401 走刷新，失败回登录页） */
  async function boot(): Promise<void> {
    booting.value = true
    if (!stored.value) {
      booting.value = false
      return
    }
    try {
      const me = await apiMe()
      if (stored.value) {
        stored.value.user = me
        scheduleProactiveRefresh()
        useRealtimeStore().connect(stored.value.access_token)
      }
    } catch (e) {
      // 401 已由 http 层尝试刷新；仍失败则会话失效
      if (!stored.value) {
        // http 层已触发 forceLogout
      } else {
        const ok = await doRefresh()
        if (!ok) forceLogout()
      }
    } finally {
      booting.value = false
    }
  }

  return {
    stored,
    booting,
    accessToken,
    refreshToken,
    user,
    isAuthenticated,
    isAdmin,
    login,
    register,
    logout,
    boot,
    forceLogout,
    doRefresh,
  }
})

/** 初始化 http 层回调（app 启动时调用一次） */
export function wireHttpToAuth() {
  const store = useAuthStore()
  configureHttp({
    accessToken: () => store.accessToken,
    refresh: async () => store.doRefresh(),
    onSessionLost: () => store.forceLogout(),
  })
}

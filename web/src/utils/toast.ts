import { reactive } from 'vue'

export interface ToastItem {
  id: number
  level: 'ok' | 'warn' | 'err' | 'info'
  message: string
  duration: number
}

const state = reactive<{ items: ToastItem[] }>({ items: [] })

let seq = 0

function push(level: ToastItem['level'], message: string, duration = 3800) {
  const id = ++seq
  state.items.push({ id, level, message, duration })
  if (duration > 0) {
    window.setTimeout(() => dismiss(id), duration)
  }
}

export const toast = {
  ok: (msg: string, duration?: number) => push('ok', msg, duration),
  info: (msg: string, duration?: number) => push('info', msg, duration),
  warn: (msg: string, duration?: number) => push('warn', msg, duration),
  err: (msg: string, duration?: number) => push('err', msg, duration ?? 5200),
}

export function dismiss(id: number) {
  const i = state.items.findIndex((t) => t.id === id)
  if (i >= 0) state.items.splice(i, 1)
}

export function useToasts() {
  return state
}

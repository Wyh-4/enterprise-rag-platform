/**
 * SSE 流式问答客户端（api.yaml /kb/{kb_id}/chat 事件序列）：
 * 1. event: meta    data: {"conversation_id":..,"kb_id":..}（首条）
 * 2. event: delta   data: {"text":"…"}（若干条增量 token）
 * 3. event: sources data: {"sources":[SourceItem,…]}（一次性）
 * 4. event: done    data: {"message_id":..,"no_hit":bool}
 * 出错：event: error data: {"code":"50201","message":"…"} 后结束
 */
import type { SourceItem } from './types'

export interface ChatStreamHandlers {
  onMeta?: (meta: { conversation_id: number; kb_id: number }) => void
  onDelta?: (text: string) => void
  onSources?: (sources: SourceItem[]) => void
  onDone?: (done: { message_id: number; no_hit: boolean }) => void
  onError?: (err: { code: string; message: string }) => void
}

interface SseEvent {
  event: string
  data: string
}

/** 逐块解析 text/event-stream 帧 */
function parseSseChunk(buffer: string): { events: SseEvent[]; rest: string } {
  const events: SseEvent[] = []
  // 帧以空行分隔（\n\n 或 \r\n\r\n）
  const parts = buffer.split(/\r?\n\r?\n/)
  const rest = parts.pop() ?? ''
  for (const part of parts) {
    let event = 'message'
    const dataLines: string[] = []
    for (const line of part.split(/\r?\n/)) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
    }
    if (dataLines.length > 0) {
      events.push({ event, data: dataLines.join('\n') })
    }
  }
  return { events, rest }
}

export async function chatStream(
  kbId: number,
  question: string,
  accessToken: string,
  handlers: ChatStreamHandlers,
  opts: { conversation_id?: number; top_k?: number; rerank?: boolean; signal?: AbortSignal } = {},
): Promise<void> {
  const res = await fetch(`/api/kb/${kbId}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({
      question,
      conversation_id: opts.conversation_id,
      stream: true,
      top_k: opts.top_k,
      rerank: opts.rerank,
    }),
    signal: opts.signal,
  })

  if (!res.ok) {
    let msg = `请求失败（${res.status}）`
    try {
      const env = (await res.json()) as { code?: string; message?: string }
      if (env && env.code) msg = env.message || msg
    } catch {
      // 忽略非 JSON 错误体
    }
    throw new Error(msg)
  }

  if (!res.body) {
    throw new Error('浏览器不支持流式读取')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const dispatch = (e: SseEvent) => {
    switch (e.event) {
      case 'meta': {
        try {
          const meta = JSON.parse(e.data) as { conversation_id: number; kb_id: number }
          handlers.onMeta?.(meta)
        } catch {
          // 忽略坏帧
        }
        break
      }
      case 'delta': {
        try {
          const d = JSON.parse(e.data) as { text?: string }
          if (d && typeof d.text === 'string') handlers.onDelta?.(d.text)
        } catch {
          // 忽略坏帧
        }
        break
      }
      case 'sources': {
        try {
          const d = JSON.parse(e.data) as { sources?: SourceItem[] }
          handlers.onSources?.(d.sources ?? [])
        } catch {
          // 忽略坏帧
        }
        break
      }
      case 'done': {
        try {
          const d = JSON.parse(e.data) as { message_id: number; no_hit: boolean }
          handlers.onDone?.(d)
        } catch {
          handlers.onDone?.({ message_id: 0, no_hit: false })
        }
        break
      }
      case 'error': {
        try {
          const d = JSON.parse(e.data) as { code: string; message: string }
          handlers.onError?.(d)
        } catch {
          handlers.onError?.({ code: '50001', message: '流式响应中断' })
        }
        break
      }
      default:
        break
    }
  }

  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const parsed = parseSseChunk(buffer)
      buffer = parsed.rest
      for (const e of parsed.events) dispatch(e)
    }
    // 流结束，处理尾帧
    if (buffer.trim()) {
      const parsed = parseSseChunk(buffer + '\n\n')
      for (const e of parsed.events) dispatch(e)
    }
  } catch (e) {
    // AbortError 原样上抛，由调用方识别为用户取消
    throw e
  }
}

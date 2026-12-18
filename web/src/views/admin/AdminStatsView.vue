<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import { apiAdminStats, apiMetrics } from '@/api/endpoints'
import { parseMetrics, type MetricsSnapshot } from '@/api/metrics'
import type { AdminStats } from '@/api/types'
import { fmtBytes, fmtDuration } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useRealtimeStore } from '@/stores/realtime'

defineOptions({ name: 'AdminStatsView' })

const rt = useRealtimeStore()

const stats = ref<AdminStats | null>(null)
const metrics = ref<MetricsSnapshot>({ kb: [] })
const metricsError = ref('')
const loading = ref(true)
const pollTimer = ref<number | null>(null)
const cpuSamples = ref<number[]>([])
const memSamples = ref<number[]>([])
const maxSamples = 40

async function loadStats() {
  try {
    stats.value = await apiAdminStats()
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function loadMetrics() {
  try {
    const text = await apiMetrics()
    metrics.value = parseMetrics(text)
    metricsError.value = ''
    if (metrics.value.rssBytes !== undefined) {
      memSamples.value.push(metrics.value.rssBytes)
      if (memSamples.value.length > maxSamples) memSamples.value.shift()
    }
    if (metrics.value.cpuSecondsTotal !== undefined) {
      cpuSamples.value.push(metrics.value.cpuSecondsTotal)
      if (cpuSamples.value.length > maxSamples) cpuSamples.value.shift()
    }
  } catch (e) {
    metricsError.value = errorMessage(e)
  }
}

async function refreshAll() {
  await Promise.allSettled([loadStats(), loadMetrics()])
  loading.value = false
}

/** 近两次采样间的 CPU 使用率（%），仅服务端暴露 counter 时可用 */
const cpuUsage = computed<number | null>(() => {
  const s = cpuSamples.value
  if (s.length < 2) return null
  const dt = 5
  const delta = s[s.length - 1] - s[s.length - 2]
  if (delta < 0) return null
  return Math.min(100, Math.max(0, (delta / dt) * 100))
})

/** 采样序列 → 朴素柱状条高度（相对最大值，无动画） */
function barHeights(values: number[], maxBars = 24): number[] {
  const tail = values.slice(-maxBars)
  const max = Math.max(...tail)
  const min = Math.min(...tail)
  const range = max - min || 1
  return tail.map((v) => Math.max(8, Math.round(((v - min) / range) * 100)))
}

const diskBytes = computed(() => {
  const m = metrics.value
  let sum = 0
  for (const k of m.kb) sum += k.indexBytes + k.denseBytes
  return sum
})

onMounted(() => {
  void refreshAll()
  pollTimer.value = window.setInterval(() => {
    void refreshAll()
  }, 5000)
})

onUnmounted(() => {
  if (pollTimer.value !== null) clearInterval(pollTimer.value)
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="chart" :size="16" style="color: var(--brand)" />
          统计监控
        </div>
        <div class="page-sub">
          数据来自 /api/admin/stats 与 /api/metrics（每 5 秒采样），WS 在线状态实时推送
        </div>
      </div>
      <AppBadge :tone="rt.connected ? 'ok' : 'warn'" dot>
        WS {{ rt.statusText }}
      </AppBadge>
    </div>

    <!-- 统计卡片 -->
    <div class="grid grid-stats">
      <div class="stat-card">
        <div class="stat-label"><Icon name="users" :size="12" /> 用户总数</div>
        <div class="stat-val mono">{{ stats?.users_total ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label"><Icon name="link" :size="12" /> 在线用户</div>
        <div class="stat-val mono">{{ stats?.online_users ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label"><Icon name="layers" :size="12" /> 知识库</div>
        <div class="stat-val mono">{{ stats?.kb_total ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label"><Icon name="docs" :size="12" /> 文档总数</div>
        <div class="stat-val mono">{{ stats?.docs_total ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label"><Icon name="db" :size="12" /> 文本块总数</div>
        <div class="stat-val mono">{{ stats?.chunks_total ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label"><Icon name="chat" :size="12" /> 问答消息</div>
        <div class="stat-val mono">{{ stats?.chats_total ?? '—' }}</div>
      </div>
    </div>

    <!-- 系统监控 -->
    <div class="mt-24">
      <div class="card-title"><Icon name="cpu" :size="14" /> 系统监控</div>
      <div v-if="metricsError" class="field-error mb-8">{{ metricsError }}</div>
      <div class="mon-grid">
        <div class="mon-card">
          <div class="row spread">
            <span class="muted small"><Icon name="ram" :size="12" /> 进程内存（RSS）</span>
            <div class="bar-strip" v-if="memSamples.length > 1">
              <span
                v-for="(h, i) in barHeights(memSamples.map((v) => v / 1048576))"
                :key="`m${i}`"
                class="bar"
                :style="{ height: `${h}%` }"
              ></span>
            </div>
          </div>
          <div class="mon-big mono">{{ fmtBytes(metrics.rssBytes) }}</div>
          <div class="small muted">虚拟内存 {{ fmtBytes(metrics.virtualBytes) }} · 预算 800MB@5k 块</div>
        </div>
        <div class="mon-card">
          <div class="row spread">
            <span class="muted small"><Icon name="cpu" :size="12" /> CPU 使用率</span>
            <div class="bar-strip" v-if="cpuSamples.length > 1">
              <span
                v-for="(h, i) in barHeights(cpuSamples)"
                :key="`c${i}`"
                class="bar"
                :style="{ height: `${h}%` }"
              ></span>
            </div>
          </div>
          <div class="mon-big mono">
            {{ cpuUsage === null ? '—' : `${cpuUsage.toFixed(1)}%` }}
          </div>
          <div class="small muted">基于 process_cpu_seconds_total 差分估算（未采集则显示 —）</div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="disk" :size="12" /> 索引磁盘占用</span>
          <div class="mon-big mono">{{ fmtBytes(diskBytes) }}</div>
          <div class="small muted">全库合计 {{ fmtBytes(stats?.index_size_bytes) }}</div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="clock" :size="12" /> 服务运行时长</span>
          <div class="mon-big mono">{{ fmtDuration(stats?.server?.uptime_seconds) }}</div>
          <div class="small muted">版本 {{ stats?.server?.version ?? '—' }}</div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="link" :size="12" /> WS 连接数</span>
          <div class="mon-big mono">{{ metrics.wsConnections ?? '—' }}</div>
          <div class="small muted">任务队列 {{ metrics.jobsActive ?? '—' }} 进行中 / {{ metrics.jobsQueue ?? '—' }} 排队</div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="scan" :size="12" /> OCR 模型</span>
          <div class="mon-big mono">{{ metrics.ocrLoaded === undefined ? '—' : metrics.ocrLoaded ? '已加载' : '已卸载' }}</div>
          <div class="small muted">空闲 10 分钟自动卸载</div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="cpu" :size="12" /> LLM 调用</span>
          <div class="mon-big mono">{{ metrics.llmRequests ? metrics.llmRequests.ok + metrics.llmRequests.failed : '—' }}</div>
          <div class="small muted">
            成功 {{ metrics.llmRequests?.ok ?? '—' }} · 失败 {{ metrics.llmRequests?.failed ?? '—' }} ·
            限流拒绝 {{ metrics.rateLimitRejections ?? '—' }}
          </div>
        </div>
        <div class="mon-card">
          <span class="muted small"><Icon name="chart" :size="12" /> HTTP 请求</span>
          <div class="mon-big mono">{{ metrics.httpRequestsTotal ?? '—' }}</div>
          <div class="small muted" v-if="metrics.httpTopRoutes && metrics.httpTopRoutes.length">
            TOP：{{ metrics.httpTopRoutes.slice(0, 2).map((r) => `${r.route}×${r.count}`).join(' · ') }}
          </div>
        </div>
      </div>
    </div>

    <!-- 知识库索引明细 -->
    <div v-if="metrics.kb.length > 0" class="mt-24">
      <div class="card-title"><Icon name="layers" :size="14" /> 知识库索引明细（/metrics 标签）</div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead>
            <tr>
              <th>知识库 ID</th>
              <th>块数</th>
              <th>稀疏索引大小</th>
              <th>稠密向量大小</th>
              <th>合计</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="k in metrics.kb" :key="k.kbId">
              <td class="mono">#{{ k.kbId }}</td>
              <td class="mono">{{ k.chunks }}</td>
              <td class="mono">{{ fmtBytes(k.indexBytes) }}</td>
              <td class="mono">{{ fmtBytes(k.denseBytes) }}</td>
              <td class="mono">{{ fmtBytes(k.indexBytes + k.denseBytes) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 在线用户 -->
    <div class="mt-24">
      <div class="card-title"><Icon name="users" :size="14" /> 在线用户（presence 实时推送）</div>
      <div v-if="rt.onlineUsers.length === 0" class="empty" style="padding: 20px">
        <Icon name="users" :size="22" class="e-ic" />
        <div class="small">暂未收到在线状态事件（presence 仅推送给管理员）</div>
      </div>
      <div v-else class="row wrap">
        <span v-for="u in rt.onlineUsers" :key="u.user_id" class="online-chip">
          <span class="online-dot"></span>
          {{ u.username }}
          <span class="muted small mono">#{{ u.user_id }}</span>
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stat-card {
  background: var(--bg-1);
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.stat-label {
  font-size: 11.5px;
  color: var(--tx-2);
  display: flex;
  align-items: center;
  gap: 5px;
}
.stat-val {
  font-size: 18px;
  font-weight: 600;
}
.mon-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 8px;
}
.mon-card {
  background: var(--bg-1);
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mon-big {
  font-size: 16px;
  font-weight: 600;
}
/* 朴素柱状条：单一品牌灰蓝、无动画 */
.bar-strip {
  display: flex;
  align-items: flex-end;
  gap: 1px;
  height: 28px;
  width: 120px;
}
.bar {
  flex: 1;
  min-width: 2px;
  background: var(--brand);
  border-radius: 1px;
}
.online-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  background: var(--bg-1);
  font-size: 12.5px;
}
.online-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ok);
}
</style>

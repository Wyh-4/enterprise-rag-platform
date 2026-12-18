<script setup lang="ts">
import { onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppPagination from '@/components/ui/AppPagination.vue'
import AppEmpty from '@/components/ui/AppEmpty.vue'
import AppModal from '@/components/ui/AppModal.vue'
import { apiAdminAudit, apiAdminAuditExport } from '@/api/endpoints'
import type { AuditLog } from '@/api/types'
import { fmtTime } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'

defineOptions({ name: 'AdminAuditView' })

// SECURITY.md §10 动作枚举
const ACTION_OPTIONS = [
  { value: 'register', label: '注册' },
  { value: 'login_success', label: '登录成功' },
  { value: 'login_failed', label: '登录失败' },
  { value: 'logout', label: '登出' },
  { value: 'token_refresh', label: '令牌刷新' },
  { value: 'token_reuse_detected', label: '令牌重用告警' },
  { value: 'device_login', label: '设备登录' },
  { value: 'device_revoked', label: '设备撤销' },
  { value: 'password_changed', label: '修改口令' },
  { value: 'user_created', label: '创建用户' },
  { value: 'user_updated', label: '修改用户' },
  { value: 'user_deleted', label: '删除用户' },
  { value: 'kb_created', label: '创建知识库' },
  { value: 'kb_updated', label: '修改知识库' },
  { value: 'kb_deleted', label: '删除知识库' },
  { value: 'member_updated', label: '成员变更' },
  { value: 'doc_uploaded', label: '上传文档' },
  { value: 'doc_deleted', label: '删除文档' },
  { value: 'rebuild_started', label: '重建开始' },
  { value: 'rebuild_finished', label: '重建完成' },
  { value: 'rebuild_failed', label: '重建失败' },
  { value: 'settings_updated', label: '设置变更' },
  { value: 'audit_exported', label: '审计导出' },
  { value: 'rate_limited', label: '限流触发' },
]

const items = ref<AuditLog[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const loading = ref(true)

const filter = ref({ action: '', user_id: '', from: '', to: '' })
const exporting = ref(false)

// 详情弹窗
const detailOpen = ref(false)
const detail = ref<AuditLog | null>(null)

async function load() {
  loading.value = true
  try {
    const res = await apiAdminAudit({
      page: page.value,
      page_size: pageSize,
      action: filter.value.action || undefined,
      user_id: filter.value.user_id ? Number(filter.value.user_id) : undefined,
      from: filter.value.from ? new Date(filter.value.from).toISOString() : undefined,
      to: filter.value.to ? new Date(filter.value.to).toISOString() : undefined,
    })
    items.value = res.items
    total.value = res.total
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

function applyFilter() {
  page.value = 1
  void load()
}

function resetFilter() {
  filter.value = { action: '', user_id: '', from: '', to: '' }
  applyFilter()
}

async function exportCsv() {
  exporting.value = true
  try {
    const csv = await apiAdminAuditExport({
      from: filter.value.from ? new Date(filter.value.from).toISOString() : undefined,
      to: filter.value.to ? new Date(filter.value.to).toISOString() : undefined,
    })
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `audit-${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
    toast.ok('审计日志已导出（本次导出已记入审计）')
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    exporting.value = false
  }
}

function showDetail(item: AuditLog) {
  detail.value = item
  detailOpen.value = true
}

function prettyDetail(json?: string): string {
  if (!json) return '—'
  try {
    return JSON.stringify(JSON.parse(json), null, 2)
  } catch {
    return json
  }
}

const actionLabel = (a: string) => ACTION_OPTIONS.find((o) => o.value === a)?.label ?? a

onMounted(() => void load())
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="audit" :size="16" style="color: var(--brand)" />
          审计日志
        </div>
        <div class="page-sub">全部安全与数据操作留痕，支持筛选与 CSV 导出</div>
      </div>
      <AppButton variant="primary" :loading="exporting" @click="exportCsv">
        <Icon name="download" :size="14" />
        导出 CSV
      </AppButton>
    </div>

    <!-- 筛选 -->
    <div class="card mb-16">
      <div class="row wrap">
        <div style="width: 200px">
          <AppSelect v-model="filter.action" placeholder="全部动作" :options="ACTION_OPTIONS" />
        </div>
        <div style="width: 140px">
          <AppInput v-model="filter.user_id" placeholder="用户 ID" type="number" />
        </div>
        <div style="width: 190px">
          <AppInput v-model="filter.from" label="起始时间" type="datetime-local" />
        </div>
        <div style="width: 190px">
          <AppInput v-model="filter.to" label="结束时间" type="datetime-local" />
        </div>
        <AppButton variant="primary" @click="applyFilter">
          <Icon name="search" :size="13" />
          查询
        </AppButton>
        <AppButton @click="resetFilter">重置</AppButton>
      </div>
    </div>

    <div class="tbl-wrap">
      <table class="tbl">
        <thead>
          <tr>
            <th>ID</th>
            <th>时间</th>
            <th>用户</th>
            <th>动作</th>
            <th>资源</th>
            <th>IP</th>
            <th>结果</th>
            <th style="width: 70px">详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="l in items" :key="l.id">
            <td class="mono">{{ l.id }}</td>
            <td class="small">{{ fmtTime(l.created_at) }}</td>
            <td>
              <span v-if="l.username" style="color: var(--tx-0)">{{ l.username }}</span>
              <span v-else class="muted">—</span>
            </td>
            <td>
              <span class="act-chip">{{ actionLabel(l.action) }}</span>
              <span class="mono small muted" style="margin-left: 6px">{{ l.action }}</span>
            </td>
            <td class="small muted">
              <span v-if="l.resource_type">{{ l.resource_type }}<template v-if="l.resource_id"> #{{ l.resource_id }}</template></span>
              <span v-else>—</span>
            </td>
            <td class="mono small muted">{{ l.ip ?? '—' }}</td>
            <td>
              <AppBadge :tone="l.success ? 'ok' : 'err'">{{ l.success ? '成功' : '失败' }}</AppBadge>
            </td>
            <td>
              <button class="btn link sm" @click="showDetail(l)">查看</button>
            </td>
          </tr>
        </tbody>
      </table>
      <AppEmpty v-if="!loading && items.length === 0" icon="audit" text="无匹配的审计记录" />
    </div>

    <AppPagination :page="page" :page-size="pageSize" :total="total" @change="page = $event; void load()" />

    <!-- 详情 -->
    <AppModal v-model:open="detailOpen" title="审计详情">
      <template v-if="detail">
        <div class="grid" style="grid-template-columns: 110px 1fr; gap: 10px 16px; font-size: 13.5px">
          <span class="muted">动作</span><span>{{ actionLabel(detail.action) }}（{{ detail.action }}）</span>
          <span class="muted">时间</span><span>{{ fmtTime(detail.created_at) }}</span>
          <span class="muted">用户</span><span>{{ detail.username ?? '—' }}<template v-if="detail.user_id">（#{{ detail.user_id }}）</template></span>
          <span class="muted">资源</span><span>{{ detail.resource_type ?? '—' }}<template v-if="detail.resource_id"> #{{ detail.resource_id }}</template></span>
          <span class="muted">IP</span><span class="mono">{{ detail.ip ?? '—' }}</span>
          <span class="muted">User-Agent</span><span class="small">{{ detail.user_agent ?? '—' }}</span>
          <span class="muted">结果</span>
          <span><AppBadge :tone="detail.success ? 'ok' : 'err'">{{ detail.success ? '成功' : '失败' }}</AppBadge></span>
          <span class="muted">详情</span>
          <pre class="detail-json">{{ prettyDetail(detail.detail_json) }}</pre>
        </div>
      </template>
      <template #footer>
        <AppButton @click="detailOpen = false">关闭</AppButton>
      </template>
    </AppModal>
  </div>
</template>

<style scoped>
.act-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 5px;
  background: var(--brand-soft);
  color: #9db8ff;
  font-size: 12px;
  font-weight: 550;
}
.detail-json {
  background: var(--bg-0);
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  padding: 10px 12px;
  font-size: 12px;
  overflow-x: auto;
  color: var(--tx-1);
  white-space: pre-wrap;
  word-break: break-all;
  font-family: var(--mono);
}
</style>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppProgress from '@/components/ui/AppProgress.vue'
import AppEmpty from '@/components/ui/AppEmpty.vue'
import AppPagination from '@/components/ui/AppPagination.vue'
import AppModal from '@/components/ui/AppModal.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import {
  apiDeleteDoc,
  apiGetDoc,
  apiGetKb,
  apiIndexStatus,
  apiListDocs,
  apiRebuildIndex,
  apiUploadDoc,
  apiAdminJobs,
} from '@/api/endpoints'
import type { Document, Job, KB, IndexStatusInfo } from '@/api/types'
import {
  ACCEPT_EXTENSIONS,
  DOC_STATUS_TEXT,
  DOC_STATUS_TONE,
  INDEX_STATUS_TEXT,
  INDEX_STATUS_TONE,
  JOB_STAGE_TEXT,
  JOB_STATUS_TEXT,
  JOB_STATUS_TONE,
  fmtBytes,
  fmtTime,
  fileExt,
} from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useRealtimeStore } from '@/stores/realtime'

defineOptions({ name: 'KbDocsView' })

const props = defineProps<{ id: string }>()
const kbId = computed(() => Number(props.id))

const rt = useRealtimeStore()

const kb = ref<KB | null>(null)
const docs = ref<Document[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const statusFilter = ref('')
const loading = ref(false)

const indexInfo = ref<{ index_status: string; chunk_count: number; last_job?: Job } | null>(null)
const rebuilding = ref(false)
const jobs = ref<Job[]>([])

// 上传
const dragging = ref(false)
const uploading = ref<string[]>([])
const fileInput = ref<HTMLInputElement | null>(null)

// 详情弹窗
const detailOpen = ref(false)
const detailDoc = ref<Document | null>(null)

// 本地进度缓存：doc_id → {progress, stage}
const docProgress = ref<Map<number, { progress: number; stage: string; status?: string }>>(new Map())

const fileKindIcon = (d: Document): string => {
  switch (d.file_kind) {
    case 'pdf': return 'pdf'
    case 'docx': return 'doc'
    case 'xlsx': return 'sheet'
    case 'pptx': return 'slides'
    case 'txt': return 'txt'
    case 'md': return 'md'
    case 'csv': return 'csv'
    case 'image': return 'img'
    default: return 'file'
  }
}

const statusTone = (s: string) => (DOC_STATUS_TONE[s] ?? 'gray') as 'ok' | 'warn' | 'err' | 'info' | 'gray'
const jobTone = (s: string) => (JOB_STATUS_TONE[s] ?? 'gray') as 'ok' | 'warn' | 'err' | 'info' | 'gray'
const indexTone = computed(
  () => (INDEX_STATUS_TONE[kb.value?.index_status ?? 'empty'] ?? 'gray') as 'ok' | 'warn' | 'err' | 'info' | 'gray',
)

async function loadKb() {
  try {
    kb.value = await apiGetKb(kbId.value)
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function loadIndexStatus() {
  try {
    indexInfo.value = await apiIndexStatus(kbId.value)
  } catch {
    // 部分实现可能未返回 last_job，忽略
  }
}

async function loadDocs() {
  loading.value = true
  try {
    const res = await apiListDocs(kbId.value, page.value, pageSize, statusFilter.value || undefined)
    docs.value = res.items
    total.value = res.total
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

async function loadJobs() {
  try {
    const res = await apiAdminJobs({ kb_id: kbId.value, page: 1, page_size: 10 })
    jobs.value = res.items
  } catch {
    // 非 admin 或接口异常时忽略（任务列表为辅助信息）
  }
}

function onPickFiles(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files) {
    void uploadFiles(Array.from(input.files))
  }
  input.value = ''
}

function onDrop(e: DragEvent) {
  dragging.value = false
  if (e.dataTransfer?.files) {
    void uploadFiles(Array.from(e.dataTransfer.files))
  }
}

async function uploadFiles(files: File[]) {
  const okExt = new Set(ACCEPT_EXTENSIONS)
  const valid = files.filter((f) => okExt.has(fileExt(f.name)))
  const invalid = files.filter((f) => !okExt.has(fileExt(f.name)))
  if (invalid.length > 0) {
    toast.warn(`已忽略不支持的文件：${invalid.map((f) => f.name).join('、')}`)
  }
  for (const f of valid) {
    uploading.value.push(f.name)
    try {
      const res = await apiUploadDoc(kbId.value, f)
      docProgress.value.set(res.document.id, {
        progress: res.job.progress,
        stage: res.job.stage,
        status: res.document.status,
      })
      toast.ok(`「${f.name}」已接收，开始解析`)
      await refreshAfterUpload()
    } catch (e) {
      toast.err(`「${f.name}」上传失败：${errorMessage(e)}`)
    } finally {
      uploading.value = uploading.value.filter((n) => n !== f.name)
    }
  }
}

async function refreshAfterUpload() {
  await loadDocs()
  await loadKb()
  await loadIndexStatus()
}

async function removeDoc(d: Document) {
  if (!window.confirm(`删除文档「${d.original_name}」？其文本块与索引条目将一并删除。`)) return
  try {
    await apiDeleteDoc(kbId.value, d.id)
    toast.ok('文档已删除')
    await refreshAfterUpload()
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function showDetail(d: Document) {
  try {
    detailDoc.value = await apiGetDoc(kbId.value, d.id)
  } catch (e) {
    detailDoc.value = d
    toast.warn(errorMessage(e))
  }
  detailOpen.value = true
}

async function rebuild() {
  rebuilding.value = true
  try {
    const job = await apiRebuildIndex(kbId.value)
    toast.info(`重建任务已受理（任务 #${job.id}），旧索引期间照常服务`)
    await loadIndexStatus()
    await loadJobs()
    void loadKb()
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    rebuilding.value = false
  }
}

// WS 事件 → 本地进度即时更新（REST 仍为事实来源）
let unsubs: (() => void)[] = []

function wireWs() {
  unsubs = [
    rt.onWsEvent('job.progress', (d) => {
      if (d.kb_id !== kbId.value) return
      const target = Number(d.target)
      if (!Number.isNaN(target)) {
        docProgress.value.set(target, {
          progress: d.progress,
          stage: d.stage,
          status: d.status === 'done' ? 'ready' : d.status,
        })
      }
      // 重建任务进度 → 更新任务列表与索引状态
      if (d.kind === 'rebuild_index') {
        const j = jobs.value.find((x) => x.id === d.job_id)
        if (j) {
          j.progress = d.progress
          j.stage = d.stage as Job['stage']
          j.status = d.status as Job['status']
        }
        if (kb.value && (d.status === 'running' || d.stage === 'rebuild' || d.stage === 'swap')) {
          kb.value.index_status = 'rebuilding'
        }
      }
    }),
    rt.onWsEvent('doc.status', (d) => {
      if (d.kb_id !== kbId.value) return
      const doc = docs.value.find((x) => x.id === d.doc_id)
      if (doc) {
        doc.status = d.status as Document['status']
        if (d.chunk_count !== undefined) doc.chunk_count = d.chunk_count
        if (d.error_message !== undefined) doc.error_message = d.error_message
      }
      if (d.status === 'ready') {
        toast.ok('文档解析完成，已进入索引')
        // 文档就绪后块数变化 → 立即补齐知识库与索引状态，避免头部显示陈旧值
        void loadKb()
        void loadIndexStatus()
      }
      if (d.status === 'failed') toast.err(d.error_message || '文档解析失败')
    }),
    rt.onWsEvent('kb.index', (d) => {
      if (d.kb_id !== kbId.value) return
      if (kb.value) {
        kb.value.index_status = d.index_status as KB['index_status']
        if (d.chunk_count !== undefined) kb.value.chunk_count = d.chunk_count
      }
      // 同步索引状态卡片的就绪块数（kb 对象与 indexInfo 两处保持一致）
      if (indexInfo.value) {
        indexInfo.value = {
          ...indexInfo.value,
          index_status: d.index_status as IndexStatusInfo['index_status'],
          ...(d.chunk_count !== undefined ? { chunk_count: d.chunk_count } : {}),
        }
      }
      if (d.index_status === 'ready') toast.ok('索引重建完成，已原子切换')
    }),
  ]
}

watch(
  () => rt.reconnectTick,
  () => {
    // 断线重连 → REST 补齐（WS-PROTOCOL.md §2）
    void loadKb()
    void loadDocs()
    void loadIndexStatus()
    void loadJobs()
  },
)

onMounted(() => {
  rt.subscribe([`kb:${kbId.value}`])
  wireWs()
  void loadKb()
  void loadDocs()
  void loadIndexStatus()
  void loadJobs()
})

onUnmounted(() => {
  unsubs.forEach((u) => u())
  rt.unsubscribe([`kb:${kbId.value}`])
})

const canEdit = computed(() => {
  const role = kb.value?.my_role
  return role === 'owner' || role === 'editor' || role === undefined
})

function progressOf(d: Document): { progress: number; stage: string } | undefined {
  return docProgress.value.get(d.id)
}

function progressValue(d: Document): number | undefined {
  return progressOf(d)?.progress
}

function progressLabel(d: Document): string {
  const p = progressOf(d)
  return p ? (JOB_STAGE_TEXT[p.stage] ?? '处理中') : '处理中'
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="docs" :size="16" style="color: var(--brand)" />
          {{ kb?.name ?? '文档管理' }}
        </div>
        <div class="page-sub row wrap" style="gap: 10px">
          <AppBadge v-if="kb" :tone="indexTone" dot>
            索引：{{ INDEX_STATUS_TEXT[kb.index_status] ?? kb.index_status }}
          </AppBadge>
          <span v-if="indexInfo" class="muted">就绪块数 {{ indexInfo.chunk_count }}</span>
          <span v-if="indexInfo?.last_job" class="muted">
            最近重建：{{ fmtTime(indexInfo.last_job.finished_at ?? indexInfo.last_job.created_at) }}
          </span>
        </div>
      </div>
      <AppButton
        variant="primary"
        :loading="rebuilding"
        :disabled="kb?.index_status === 'rebuilding'"
        @click="rebuild"
      >
        <Icon name="refresh" :size="14" />
        重建索引
      </AppButton>
    </div>

    <!-- 上传区 -->
    <div
      class="upload-zone"
      :class="{ dragging }"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
      @click="fileInput?.click()"
    >
      <input
        ref="fileInput"
        type="file"
        multiple
        hidden
        :accept="ACCEPT_EXTENSIONS.map((e) => `.${e}`).join(',')"
        @change="onPickFiles"
      />
      <Icon name="upload" :size="22" style="color: var(--brand)" />
      <div>
        <b>点击选择</b> 或拖拽文件到此处上传
      </div>
      <div class="small muted">
        支持 PDF / DOCX / XLSX / PPTX / TXT / MD / CSV / PNG / JPG / BMP / TIFF / WEBP，
        上传后自动解析并入库（图片走 OCR）
      </div>
      <div v-if="uploading.length" class="uploading mt-8 col">
        <div v-for="n in uploading" :key="n" class="row small" style="gap: 8px">
          <span class="spinner"></span>
          <span class="ellipsis">{{ n }}</span>
          <span class="muted">上传中</span>
        </div>
      </div>
    </div>

    <!-- 筛选 -->
    <div class="row spread wrap mt-16">
      <AppSelect
        v-model="statusFilter"
        style="width: 180px"
        placeholder="全部状态"
        :options="[
          { value: 'processing', label: '解析中' },
          { value: 'ready', label: '就绪' },
          { value: 'failed', label: '失败' },
        ]"
        @update:model-value="page = 1; void loadDocs()"
      />
      <span class="small muted">共 {{ total }} 个文档</span>
    </div>

    <!-- 文档表格 -->
    <div class="tbl-wrap mt-8">
      <table class="tbl">
        <thead>
          <tr>
            <th style="width: 44px"></th>
            <th>文件</th>
            <th>状态</th>
            <th>进度</th>
            <th>大小</th>
            <th>块数</th>
            <th>上传时间</th>
            <th style="width: 120px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in docs" :key="d.id">
            <td><Icon :name="fileKindIcon(d)" :size="18" style="color: var(--tx-2)" /></td>
            <td>
              <div class="ellipsis" style="max-width: 300px; color: var(--tx-0)" :title="d.original_name">
                {{ d.original_name }}
              </div>
              <div v-if="d.error_message" class="small" style="color: #fca5a5" :title="d.error_message">
                {{ d.error_message }}
              </div>
            </td>
            <td>
              <AppBadge :tone="statusTone(d.status)" dot>
                {{ DOC_STATUS_TEXT[d.status] ?? d.status }}
              </AppBadge>
            </td>
            <td style="min-width: 160px">
              <template v-if="d.status === 'processing'">
                <AppProgress
                  v-if="progressValue(d) !== undefined"
                  :value="progressValue(d)"
                  :label="progressLabel(d)"
                />
                <AppProgress v-else label="处理中" />
              </template>
              <span v-else class="muted small">—</span>
            </td>
            <td class="mono small">{{ fmtBytes(d.file_size) }}</td>
            <td class="mono">{{ d.chunk_count ?? '—' }}</td>
            <td class="small muted">{{ fmtTime(d.created_at) }}</td>
            <td>
              <div class="row">
                <button class="btn link sm" @click="showDetail(d)">详情</button>
                <button v-if="canEdit" class="btn link sm" style="color: #fca5a5" @click="removeDoc(d)">
                  删除
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <AppEmpty v-if="!loading && docs.length === 0" icon="upload" text="还没有文档" sub="上传第一个文档，开始构建知识库" />
    </div>

    <AppPagination :page="page" :page-size="pageSize" :total="total" @change="page = $event; void loadDocs()" />

    <!-- 最近任务 -->
    <div v-if="jobs.length > 0" class="mt-24">
      <div class="card-title"><Icon name="clock" :size="15" /> 最近任务</div>
      <div class="tbl-wrap">
        <table class="tbl">
          <thead>
            <tr>
              <th>任务</th>
              <th>类型</th>
              <th>状态</th>
              <th>阶段</th>
              <th>进度</th>
              <th>创建时间</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in jobs" :key="j.id">
              <td class="mono">#{{ j.id }}</td>
              <td>{{ j.kind === 'ingest_doc' ? '文档解析' : '索引重建' }}</td>
              <td><AppBadge :tone="jobTone(j.status)">{{ JOB_STATUS_TEXT[j.status] ?? j.status }}</AppBadge></td>
              <td class="small muted">{{ JOB_STAGE_TEXT[j.stage] ?? j.stage }}</td>
              <td style="min-width: 140px">
                <AppProgress v-if="j.status === 'running' || j.status === 'pending'" :value="j.progress" />
                <span v-else class="small muted">{{ j.progress }}%</span>
              </td>
              <td class="small muted">{{ fmtTime(j.created_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 文档详情 -->
    <AppModal v-model:open="detailOpen" title="文档详情">
      <template v-if="detailDoc">
        <div class="grid" style="grid-template-columns: 1fr 1fr; gap: 12px 20px">
          <div class="small muted">原始文件名</div>
          <div>{{ detailDoc.original_name }}</div>
          <div class="small muted">类型</div>
          <div>{{ detailDoc.file_kind.toUpperCase() }}（{{ detailDoc.mime_type }}）</div>
          <div class="small muted">大小</div>
          <div class="mono">{{ fmtBytes(detailDoc.file_size) }}</div>
          <div class="small muted">状态</div>
          <div>
            <AppBadge :tone="statusTone(detailDoc.status)">{{ DOC_STATUS_TEXT[detailDoc.status] ?? detailDoc.status }}</AppBadge>
          </div>
          <div class="small muted">文本块数</div>
          <div class="mono">{{ detailDoc.chunk_count ?? '—' }}</div>
          <div class="small muted">页数</div>
          <div class="mono">{{ detailDoc.page_count ?? '—' }}</div>
          <div class="small muted">OCR</div>
          <div>{{ detailDoc.ocr_used ? '已使用' : '未使用' }}</div>
          <div class="small muted">SHA-256</div>
          <div class="mono small" style="word-break: break-all">{{ detailDoc.sha256 }}</div>
          <div class="small muted">上传时间</div>
          <div>{{ fmtTime(detailDoc.created_at) }}</div>
          <div v-if="detailDoc.error_message" class="small muted">错误信息</div>
          <div v-if="detailDoc.error_message" style="color: #fca5a5">{{ detailDoc.error_message }}</div>
        </div>
      </template>
      <template #footer>
        <AppButton @click="detailOpen = false">关闭</AppButton>
      </template>
    </AppModal>
  </div>
</template>

<style scoped>
.upload-zone {
  border: 2px dashed var(--line-2);
  border-radius: var(--r-l);
  background: var(--bg-1);
  padding: 30px 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  text-align: center;
  cursor: pointer;
  transition: all 0.18s ease;
}
.upload-zone:hover,
.upload-zone.dragging {
  border-color: var(--brand-line);
  background: var(--brand-soft);
}
.uploading {
  align-items: flex-start;
  max-width: 480px;
}
</style>

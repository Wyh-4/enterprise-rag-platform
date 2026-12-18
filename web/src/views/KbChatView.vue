<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppEmpty from '@/components/ui/AppEmpty.vue'
import AppTabs from '@/components/ui/AppTabs.vue'
import MessageItem from '@/components/chat/MessageItem.vue'
import MarkdownView from '@/components/chat/MarkdownView.vue'
import {
  apiGetKb,
  apiListConversations,
  apiListMessages,
  apiDeleteConversation,
  apiRenameConversation,
  apiSearch,
} from '@/api/endpoints'
import { chatStream } from '@/api/sse'
import type { Conversation, KB, Message, SearchResponse, SourceItem } from '@/api/types'
import { INDEX_STATUS_TEXT, INDEX_STATUS_TONE, fmtTimeShort } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useAuthStore } from '@/stores/auth'
import { useRealtimeStore } from '@/stores/realtime'

defineOptions({ name: 'KbChatView' })

const props = defineProps<{ id: string }>()
const kbId = computed(() => Number(props.id))

const auth = useAuthStore()
const rt = useRealtimeStore()

const kb = ref<KB | null>(null)
const conversations = ref<Conversation[]>([])
const currentConvId = ref<number | null>(null)
const messages = ref<Message[]>([])
const loadingHistory = ref(false)

const tab = ref('chat')

// 流式状态
const question = ref('')
const streaming = ref(false)
const streamText = ref('')
const streamSources = ref<SourceItem[]>([])
const streamNoHit = ref(false)
const abortCtrl = ref<AbortController | null>(null)

// 检索调试
const searchQuery = ref('')
const searching = ref(false)
const searchResult = ref<SearchResponse | null>(null)
const searchError = ref('')

const scrollRef = ref<HTMLElement | null>(null)
const inputRef = ref<HTMLTextAreaElement | null>(null)

const canSend = computed(() => question.value.trim().length > 0 && !streaming.value)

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

async function loadConversations() {
  try {
    const page = await apiListConversations(kbId.value, 1, 100)
    conversations.value = page.items
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function openConversation(id: number) {
  currentConvId.value = id
  loadingHistory.value = true
  messages.value = []
  try {
    const res = await apiListMessages(id)
    messages.value = res.items
    scrollToBottom()
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loadingHistory.value = false
  }
}

function newConversation() {
  currentConvId.value = null
  messages.value = []
  streamText.value = ''
  streamSources.value = []
  nextTick(() => inputRef.value?.focus())
}

async function renameConversation(conv: Conversation) {
  const title = window.prompt('重命名会话', conv.title)
  if (title === null) return
  const t = title.trim()
  if (!t) return
  try {
    const updated = await apiRenameConversation(conv.id, t.slice(0, 120))
    const i = conversations.value.findIndex((c) => c.id === conv.id)
    if (i >= 0) conversations.value[i] = updated
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function removeConversation(conv: Conversation) {
  if (!window.confirm(`删除会话「${conv.title}」？其消息将一并删除。`)) return
  try {
    await apiDeleteConversation(conv.id)
    conversations.value = conversations.value.filter((c) => c.id !== conv.id)
    if (currentConvId.value === conv.id) newConversation()
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

function scrollToBottom() {
  nextTick(() => {
    if (scrollRef.value) {
      scrollRef.value.scrollTop = scrollRef.value.scrollHeight
    }
  })
}

async function send() {
  if (!canSend.value) return
  const q = question.value.trim()
  question.value = ''
  const token = auth.accessToken
  if (!token) return

  // 用户消息先行展示
  const userMsg: Message = {
    id: -Date.now(),
    role: 'user',
    content: q,
    created_at: new Date().toISOString(),
  }
  messages.value.push(userMsg)
  streaming.value = true
  streamText.value = ''
  streamSources.value = []
  streamNoHit.value = false
  scrollToBottom()

  abortCtrl.value = new AbortController()
  let streamError: string | null = null

  try {
    await chatStream(
      kbId.value,
      q,
      token,
      {
        onMeta: (meta) => {
          if (meta.conversation_id && currentConvId.value !== meta.conversation_id) {
            currentConvId.value = meta.conversation_id
            void loadConversations()
          }
        },
        onDelta: (text) => {
          streamText.value += text
          scrollToBottom()
        },
        onSources: (sources) => {
          streamSources.value = sources
        },
        onDone: (d) => {
          streamNoHit.value = d.no_hit
        },
        onError: (err) => {
          streamError = err.message || '流式响应出错'
        },
      },
      {
        conversation_id: currentConvId.value ?? undefined,
        signal: abortCtrl.value.signal,
      },
    )
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) {
      streamError = errorMessage(e)
    }
  }

  // 落定 assistant 消息
  const finalText = streamText.value
  const finalSources = streamSources.value
  if (finalText || streamError) {
    messages.value.push({
      id: -Date.now() - 1,
      role: 'assistant',
      content: streamError ? `${finalText}\n\n> ⚠️ ${streamError}` : finalText,
      sources: finalSources,
      created_at: new Date().toISOString(),
    })
  }
  streaming.value = false
  streamText.value = ''
  streamSources.value = []
  abortCtrl.value = null
  scrollToBottom()
  void loadConversations()
}

function stop() {
  abortCtrl.value?.abort()
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    void send()
  }
}

async function runSearch() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  searchError.value = ''
  searchResult.value = null
  try {
    searchResult.value = await apiSearch(kbId.value, {
      query: searchQuery.value.trim(),
      top_k: 5,
      rerank: false,
    })
  } catch (e) {
    searchError.value = errorMessage(e)
  } finally {
    searching.value = false
  }
}

function scorePct(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  return `${(v * 100).toFixed(1)}%`
}

// 重连 → REST 补齐（WS-PROTOCOL.md §2）
watch(
  () => rt.reconnectTick,
  () => {
    void loadKb()
    void loadConversations()
    if (currentConvId.value) void openConversation(currentConvId.value)
  },
)

let unsub: (() => void) | null = null

onMounted(() => {
  rt.subscribe([`kb:${kbId.value}`])
  unsub = rt.onWsEvent('kb.index', (d) => {
    if (d.kb_id === kbId.value && kb.value) {
      kb.value.index_status = d.index_status as KB['index_status']
      if (d.chunk_count !== undefined) kb.value.chunk_count = d.chunk_count
    }
  })
  void loadKb()
  void loadConversations()
  nextTick(() => inputRef.value?.focus())
})

onUnmounted(() => {
  unsub?.()
  rt.unsubscribe([`kb:${kbId.value}`])
  abortCtrl.value?.abort()
})
</script>

<template>
  <div class="chat-page">
    <!-- 会话列表 -->
    <aside class="conv-side">
      <div class="conv-head">
        <div class="kb-title ellipsis" :title="kb?.name">
          {{ kb?.name ?? '加载中' }}
        </div>
        <div class="row mt-4">
          <AppBadge v-if="kb" :tone="indexTone" dot>
            {{ INDEX_STATUS_TEXT[kb.index_status] ?? kb.index_status }}
          </AppBadge>
          <span v-if="kb" class="small muted">{{ kb.chunk_count }} 块</span>
        </div>
      </div>
      <button class="btn sm block mt-8" @click="newConversation">
        <Icon name="plus" :size="12" />
        新建会话
      </button>
      <div class="conv-list">
        <div
          v-for="c in conversations"
          :key="c.id"
          class="conv-item"
          :class="{ active: currentConvId === c.id }"
          @click="openConversation(c.id)"
        >
          <Icon name="chat" :size="13" class="conv-ic" />
          <div class="grow ellipsis" :title="c.title">{{ c.title }}</div>
          <div class="conv-ops">
            <button class="conv-op" title="重命名" @click.stop="renameConversation(c)">
              <Icon name="edit" :size="12" />
            </button>
            <button class="conv-op" title="删除" @click.stop="removeConversation(c)">
              <Icon name="trash" :size="12" />
            </button>
          </div>
        </div>
        <AppEmpty v-if="conversations.length === 0" icon="chat" text="暂无会话" sub="发送第一条提问自动创建" />
      </div>
    </aside>

    <!-- 主区域 -->
    <section class="chat-main">
      <AppTabs
        v-model="tab"
        :tabs="[
          { key: 'chat', label: '检索问答' },
          { key: 'search', label: '检索调试' },
        ]"
      />

      <!-- 问答控制台 -->
      <template v-if="tab === 'chat'">
        <div ref="scrollRef" class="msg-scroll">
          <div class="msg-inner">
            <div v-if="messages.length === 0 && !streaming" class="console-empty">
              <div class="console-empty-title">输入问题开始检索</div>
              <div class="small muted">
                回答基于知识库内容生成，并附带脚注式引用来源。Enter 发送，Shift+Enter 换行。
              </div>
            </div>

            <div v-if="loadingHistory" class="center-loading">
              <div class="spinner"></div>
              加载中
            </div>

            <MessageItem
              v-for="m in messages"
              :key="m.id"
              :message="m"
            />

            <!-- 流式输出中的回答（文档块，无光标动画） -->
            <article v-if="streaming" class="qa-doc a">
              <header class="qa-head">
                <span class="qa-role">回答</span>
                <span class="qa-state">处理中</span>
              </header>
              <div class="qa-body">
                <MarkdownView v-if="streamText" :source="streamText" />
                <span v-else class="muted small">检索中</span>
                <span v-if="streamSources.length > 0" class="small muted" style="display: block; margin-top: 8px">
                  已找到 {{ streamSources.length }} 个引用来源
                </span>
              </div>
            </article>
          </div>
        </div>

        <div class="chat-input-bar">
          <div class="chat-input-box">
            <div class="cmd-row">
              <span class="cmd-prompt">&gt;</span>
              <textarea
                ref="inputRef"
                v-model="question"
                class="chat-input"
                rows="2"
                placeholder="输入检索问题（Enter 发送，Shift+Enter 换行）"
                :disabled="streaming"
                @keydown="onKeydown"
              ></textarea>
            </div>
            <div class="row spread" style="margin-top: 4px">
              <span class="small muted">
                引用来源以脚注展示 · 回答基于知识库内容，以原文为准
              </span>
              <AppButton v-if="!streaming" variant="primary" size="sm" :disabled="!canSend" @click="send">
                <Icon name="send" :size="12" />
                发送
              </AppButton>
              <AppButton v-else variant="danger" size="sm" @click="stop">
                <Icon name="stop" :size="12" />
                停止
              </AppButton>
            </div>
          </div>
        </div>
      </template>

      <!-- 检索调试 -->
      <template v-else>
        <div class="search-panel">
          <div class="row">
            <div class="grow">
              <input
                v-model="searchQuery"
                class="inp"
                placeholder="输入检索词，查看 BM25 / 向量 / RRF 融合得分"
                @keydown.enter="runSearch"
              />
            </div>
            <AppButton variant="primary" :loading="searching" @click="runSearch">
              <Icon name="search" :size="13" />
              检索
            </AppButton>
          </div>

          <div v-if="searchError" class="field-error mt-8">{{ searchError }}</div>

          <div v-if="searchResult" class="mt-16">
            <div class="row wrap mb-8">
              <AppBadge :tone="searchResult.no_hit ? 'warn' : 'ok'">
                {{ searchResult.no_hit ? '未命中' : `命中 ${searchResult.hits.length} 条` }}
              </AppBadge>
              <span v-if="searchResult.sparse_stats" class="small muted">
                稀疏路 top={{ scorePct(searchResult.sparse_stats.top_score) }} ·
                {{ searchResult.sparse_stats.candidates }} 候选
              </span>
              <span v-if="searchResult.dense_stats" class="small muted">
                稠密路 top={{ scorePct(searchResult.dense_stats.top_score) }} ·
                {{ searchResult.dense_stats.candidates }} 候选
              </span>
              <span v-else class="small muted">稠密路未启用</span>
            </div>

            <div class="hit-list">
              <div v-for="(h, i) in searchResult.hits" :key="h.chunk_id" class="hit-card">
                <div class="row spread">
                  <div class="hit-name ellipsis">
                    <span class="hit-no">{{ i + 1 }}</span>
                    {{ h.doc_name }}
                    <span v-if="h.page" class="muted small">第 {{ h.page }} 页</span>
                  </div>
                  <div class="row">
                    <span class="hit-score mono" title="RRF 融合分">{{ h.score.toFixed(3) }}</span>
                    <span class="hit-sub mono" title="稀疏归一化分">BM25 {{ scorePct(h.sparse_score) }}</span>
                    <span class="hit-sub mono" title="稠密余弦相似度">Dense {{ scorePct(h.dense_score) }}</span>
                  </div>
                </div>
                <div v-if="h.heading_path && h.heading_path.length" class="small muted mt-4">
                  {{ h.heading_path.join(' / ') }}
                </div>
                <div class="hit-content mt-8">{{ h.content }}</div>
              </div>
            </div>
          </div>

          <AppEmpty v-else icon="search" text="输入检索词查看混合检索结果" sub="两路分数与 RRF 融合分用于评测与调参" />
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  height: 100%;
}
.conv-side {
  width: 240px;
  flex-shrink: 0;
  border-right: 1px solid var(--line-1);
  background: var(--bg-1);
  display: flex;
  flex-direction: column;
  padding: 10px 10px;
  overflow: hidden;
}
.kb-title {
  font-size: 13.5px;
  font-weight: 600;
}
.conv-list {
  flex: 1;
  overflow-y: auto;
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.conv-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 8px;
  border-radius: var(--r-s);
  cursor: pointer;
  color: var(--tx-1);
  font-size: 12.5px;
  border: 1px solid transparent;
  transition: background 0.12s ease;
}
.conv-item:hover {
  background: var(--bg-3);
}
.conv-item.active {
  background: var(--brand-soft);
  color: var(--brand);
  border-color: var(--brand-line);
  font-weight: 600;
}
.conv-ic {
  flex-shrink: 0;
  opacity: 0.7;
}
.conv-ops {
  display: none;
  gap: 1px;
}
.conv-item:hover .conv-ops {
  display: flex;
}
.conv-op {
  background: none;
  border: none;
  color: var(--tx-3);
  padding: 2px;
  border-radius: 3px;
  display: flex;
}
.conv-op:hover {
  color: var(--tx-0);
  background: var(--bg-4);
}
.chat-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  padding: 10px 16px 0;
}
.msg-scroll {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.msg-inner {
  max-width: 860px;
  margin: 0 auto;
  padding: 4px 0 16px;
}
.console-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 36px 16px 24px;
  gap: 4px;
  color: var(--tx-3);
}
.console-empty-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--tx-1);
}
/* 命令条 */
.chat-input-bar {
  flex-shrink: 0;
  padding: 8px 0 12px;
}
.chat-input-box {
  max-width: 860px;
  margin: 0 auto;
  background: var(--bg-1);
  border: 1px solid var(--line-2);
  border-radius: var(--r-s);
  padding: 6px 8px;
  transition: border-color 0.12s ease;
}
.chat-input-box:focus-within {
  border-color: var(--line-3);
}
.cmd-row {
  display: flex;
  align-items: flex-start;
  gap: 5px;
}
.cmd-prompt {
  font-family: var(--mono);
  color: var(--tx-2);
  font-weight: 600;
  font-size: 13px;
  line-height: 1.6;
  user-select: none;
}
.chat-input {
  flex: 1;
  background: none;
  border: none;
  outline: none;
  color: var(--tx-0);
  resize: none;
  font-size: 13px;
  line-height: 1.6;
  font-family: var(--mono);
}
.chat-input::placeholder {
  color: var(--tx-3);
  font-family: var(--font);
}
/* 流式回答文档块 */
.qa-doc {
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  background: var(--bg-1);
  margin: 6px 0;
}
.qa-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-bottom: 1px solid var(--line-1);
  background: var(--bg-0);
}
.qa-role {
  font-size: 12px;
  font-weight: 600;
  color: var(--tx-1);
}
.qa-state {
  font-size: 11.5px;
  color: var(--tx-2);
  margin-left: auto;
}
.qa-body {
  padding: 8px 10px;
}
.search-panel {
  max-width: 860px;
  margin: 0 auto;
  padding-bottom: 24px;
}
.hit-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.hit-card {
  border: 1px solid var(--line-1);
  border-radius: var(--r-m);
  background: var(--bg-1);
  padding: 10px 12px;
}
.hit-name {
  font-weight: 600;
  font-size: 12.5px;
  display: flex;
  align-items: center;
  gap: 7px;
}
.hit-no {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  border-radius: 4px;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--mono);
}
.hit-score {
  color: var(--brand);
  font-size: 12.5px;
  font-weight: 600;
}
.hit-sub {
  color: var(--tx-2);
  font-size: 11px;
  border: 1px solid var(--line-1);
  border-radius: 4px;
  padding: 1px 6px;
}
.hit-content {
  font-size: 12.5px;
  color: var(--tx-1);
  line-height: 1.7;
  white-space: pre-wrap;
}
@media (max-width: 900px) {
  .conv-side {
    display: none;
  }
}
</style>

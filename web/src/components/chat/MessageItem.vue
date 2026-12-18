<script setup lang="ts">
import { nextTick, ref } from 'vue'
import MarkdownView from './MarkdownView.vue'
import type { Message, SourceItem } from '@/api/types'
import { fmtTimeShort } from '@/utils/format'

defineOptions({ name: 'MessageItem' })

const props = defineProps<{
  message: Message
  /** 流式输出中的临时内容（assistant 进行中） */
  streamingText?: string
  streaming?: boolean
  /** 流式输出中已收到的 sources */
  streamingSources?: SourceItem[]
}>()

const isUser = () => props.message.role === 'user'
const isStreaming = () => props.streaming === true

const finalSources = (): SourceItem[] => {
  if (isStreaming()) return props.streamingSources ?? []
  return props.message.sources ?? []
}

const content = (): string => {
  if (isStreaming()) return props.streamingText ?? ''
  return props.message.content
}

/** 引用标记点击 → 定位对应脚注 */
function onCite(index: number) {
  void nextTick(() => {
    const el = document.querySelector(`[data-footnote="${index}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      el.classList.add('fn-flash')
      window.setTimeout(() => el.classList.remove('fn-flash'), 1200)
    }
  })
}
</script>

<template>
  <article class="qa-doc" :class="isUser() ? 'q' : 'a'">
    <header class="qa-head">
      <span class="qa-role">{{ isUser() ? '问题' : '回答' }}</span>
      <span class="qa-time small muted">{{ fmtTimeShort(message.created_at) }}</span>
      <span v-if="isStreaming()" class="qa-state">处理中</span>
    </header>

    <div v-if="isUser()" class="qa-body">{{ content() }}</div>
    <div v-else class="qa-body">
      <MarkdownView :source="content()" @cite="onCite" />

      <!-- 脚注式引用来源 -->
      <footer v-if="!isStreaming() && finalSources().length > 0" class="qa-footnotes">
        <div class="fn-title">引用来源</div>
        <ol class="fn-list">
          <li
            v-for="(s, i) in finalSources()"
            :key="`${s.doc_id}-${i}`"
            class="fn-item"
            :data-footnote="i + 1"
          >
            <span class="fn-no">{{ i + 1 }}.</span>
            <span class="fn-text">
              <span class="fn-doc">{{ s.doc_name }}</span>
              <span v-if="s.heading_path && s.heading_path.length" class="muted"> · {{ s.heading_path.join(' / ') }}</span>
              <span v-if="s.page" class="muted"> · 第 {{ s.page }} 页</span>
              <span class="fn-snippet">{{ s.snippet }}</span>
            </span>
          </li>
        </ol>
      </footer>
    </div>
  </article>
</template>

<style scoped>
.qa-doc {
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  background: var(--bg-1);
  margin: 6px 0;
}
.qa-doc.q {
  background: var(--bg-0);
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
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}
.qa-footnotes {
  margin-top: 10px;
  border-top: 1px solid var(--line-1);
  padding-top: 8px;
}
.fn-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--tx-2);
  margin-bottom: 6px;
}
.fn-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.fn-item {
  display: flex;
  gap: 6px;
  font-size: 12px;
  line-height: 1.6;
  padding: 4px 6px;
  border: 1px solid transparent;
  border-radius: var(--r-s);
  transition: background 0.2s ease;
}
.fn-item.fn-flash {
  background: var(--brand-soft);
  border-color: var(--line-2);
}
.fn-no {
  font-family: var(--mono);
  color: var(--tx-2);
  flex-shrink: 0;
}
.fn-text {
  min-width: 0;
}
.fn-doc {
  font-weight: 600;
  color: var(--tx-0);
}
.fn-snippet {
  display: block;
  color: var(--tx-2);
  margin-top: 1px;
}
</style>

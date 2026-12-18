<script setup lang="ts">
import { computed } from 'vue'
import { renderMarkdownWithCitations } from '@/utils/markdown'

defineOptions({ name: 'MarkdownView' })

const props = defineProps<{
  source: string
}>()

const emit = defineEmits<{ (e: 'cite', index: number): void }>()

const html = computed(() => renderMarkdownWithCitations(props.source))

function onClick(e: MouseEvent) {
  const target = e.target as HTMLElement
  const cite = target.closest('.cite') as HTMLElement | null
  if (cite && cite.dataset.cite) {
    emit('cite', Number(cite.dataset.cite))
    return
  }
  const link = target.closest('a') as HTMLAnchorElement | null
  if (link) {
    e.preventDefault()
    window.open(link.href, '_blank', 'noopener,noreferrer')
  }
}
</script>

<template>
  <div class="markdown" @click="onClick" v-html="html"></div>
</template>

<style scoped>
.markdown {
  line-height: 1.7;
  font-size: 13px;
  word-break: break-word;
}
.markdown :deep(p) {
  margin: 0 0 8px;
}
.markdown :deep(p:last-child) {
  margin-bottom: 0;
}
.markdown :deep(h1),
.markdown :deep(h2),
.markdown :deep(h3),
.markdown :deep(h4) {
  margin: 12px 0 6px;
  font-weight: 600;
  line-height: 1.4;
}
.markdown :deep(h1) { font-size: 17px; }
.markdown :deep(h2) { font-size: 15.5px; }
.markdown :deep(h3) { font-size: 14px; }
.markdown :deep(ul),
.markdown :deep(ol) {
  padding-left: 20px;
  margin: 0 0 8px;
}
.markdown :deep(li) {
  margin: 2px 0;
}
.markdown :deep(blockquote) {
  border-left: 2px solid var(--line-2);
  background: var(--bg-0);
  border-radius: 0 var(--r-s) var(--r-s) 0;
  padding: 5px 10px;
  margin: 0 0 8px;
  color: var(--tx-1);
}
.markdown :deep(code) {
  font-family: var(--mono);
  font-size: 0.88em;
  background: var(--bg-3);
  border: 1px solid var(--line-1);
  border-radius: 3px;
  padding: 1px 5px;
}
.markdown :deep(pre) {
  background: var(--bg-0);
  border: 1px solid var(--line-1);
  border-radius: var(--r-m);
  padding: 10px 12px;
  overflow-x: auto;
  margin: 0 0 8px;
}
.markdown :deep(pre code) {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  line-height: 1.6;
}
.markdown :deep(table) {
  border-collapse: collapse;
  margin: 0 0 8px;
  font-size: 12.5px;
  width: 100%;
}
.markdown :deep(th),
.markdown :deep(td) {
  border: 1px solid var(--line-1);
  padding: 4px 10px;
  text-align: left;
}
.markdown :deep(th) {
  background: var(--bg-3);
  font-weight: 600;
}
.markdown :deep(hr) {
  border: none;
  border-top: 1px solid var(--line-1);
  margin: 10px 0;
}
/* 引用标记 [n] */
.markdown :deep(.cite) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  margin: 0 2px;
  border: 1px solid var(--line-2);
  border-radius: 3px;
  background: var(--bg-3);
  color: var(--brand);
  font-size: 10.5px;
  font-weight: 600;
  font-family: var(--mono);
  cursor: pointer;
  vertical-align: 1px;
  transition: background 0.12s ease;
}
.markdown :deep(.cite:hover) {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
}
.markdown :deep(a) {
  color: var(--brand);
  text-decoration: underline;
  text-underline-offset: 2px;
}
</style>

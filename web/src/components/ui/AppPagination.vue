<script setup lang="ts">
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'

defineOptions({ name: 'AppPagination' })

const props = withDefaults(
  defineProps<{
    page: number
    pageSize: number
    total: number
  }>(),
  { page: 1, pageSize: 20, total: 0 },
)

const emit = defineEmits<{ (e: 'change', page: number): void }>()

const totalPages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))

const pages = computed(() => {
  const t = totalPages.value
  const p = props.page
  const out = new Set<number>([1, t, p - 1, p, p + 1])
  const arr = Array.from(out).filter((n) => n >= 1 && n <= t).sort((a, b) => a - b)
  const result: (number | '...')[] = []
  let prev = 0
  for (const n of arr) {
    if (prev && n - prev > 1) result.push('...')
    result.push(n)
    prev = n
  }
  return result
})
</script>

<template>
  <div class="row wrap spread mt-16" v-if="total > 0">
    <span class="small muted">共 {{ total }} 条 · 第 {{ page }}/{{ totalPages }} 页</span>
    <div class="row">
      <button class="btn sm" :disabled="page <= 1" @click="emit('change', page - 1)">
        <Icon name="chevronRight" :size="13" style="transform: rotate(180deg)" />
        上一页
      </button>
      <template v-for="(p, i) in pages" :key="`${p}-${i}`">
        <span v-if="p === '...'" class="muted">…</span>
        <button v-else class="btn sm" :class="{ primary: p === page }" @click="emit('change', p)">
          {{ p }}
        </button>
      </template>
      <button class="btn sm" :disabled="page >= totalPages" @click="emit('change', page + 1)">
        下一页
        <Icon name="chevronRight" :size="13" />
      </button>
    </div>
  </div>
</template>

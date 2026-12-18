<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { apiGetKb } from '@/api/endpoints'

defineOptions({ name: 'AppBreadcrumb' })

const route = useRoute()
const router = useRouter()

interface Crumb {
  label: string
  to?: string
}

const kbNameCache = new Map<number, string>()
const kbName = ref('')

const ADMIN_LABELS: Record<string, string> = {
  'admin-stats': '统计监控',
  'admin-users': '用户管理',
  'admin-audit': '审计日志',
  'admin-settings': '系统设置',
}

const KB_LABELS: Record<string, string> = {
  'kb-chat': '检索问答',
  'kb-docs': '文档管理',
  'kb-settings': '知识库设置',
}

function kbIdOf(): number | null {
  const id = route.params.id
  return typeof id === 'string' && id ? Number(id) : null
}

async function refreshKbName() {
  const id = kbIdOf()
  if (id === null) return
  const cached = kbNameCache.get(id)
  if (cached !== undefined) {
    kbName.value = cached
    return
  }
  try {
    const kb = await apiGetKb(id)
    kbNameCache.set(id, kb.name)
    kbName.value = kb.name
  } catch {
    kbName.value = `#${id}`
  }
}

const crumbs = computed<Crumb[]>(() => {
  const name = String(route.name ?? '')
  if (name === 'kb-list') return [{ label: '知识库' }]
  if (name.startsWith('kb-')) {
    const label = KB_LABELS[name]
    return [{ label: '知识库', to: '/kb' }, { label: kbName.value || '…' }, ...(label ? [{ label }] : [])]
  }
  if (name.startsWith('admin-')) {
    return [{ label: '管理面板' }, ...(ADMIN_LABELS[name] ? [{ label: ADMIN_LABELS[name] }] : [])]
  }
  if (name === 'me') return [{ label: '个人中心' }]
  return []
})

watch(
  () => route.fullPath,
  () => {
    void refreshKbName()
  },
  { immediate: true },
)

onMounted(() => void refreshKbName())
</script>

<template>
  <nav v-if="crumbs.length > 0" class="crumbs" aria-label="面包屑">
    <template v-for="(c, i) in crumbs" :key="`${c.label}-${i}`">
      <span v-if="i > 0" class="crumb-sep">/</span>
      <button
        v-if="c.to && i < crumbs.length - 1"
        class="crumb"
        type="button"
        @click="router.push(c.to)"
      >
        {{ c.label }}
      </button>
      <span v-else class="crumb current" :class="{ last: i === crumbs.length - 1 }">{{ c.label }}</span>
    </template>
  </nav>
  <span v-else></span>
</template>

<style scoped>
.crumbs {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--tx-2);
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
}
.crumb {
  background: none;
  border: none;
  color: var(--tx-2);
  font-size: 12.5px;
  padding: 0;
}
.crumb:hover {
  color: var(--brand);
}
.crumb.current {
  color: var(--tx-0);
  font-weight: 600;
}
.crumb-sep {
  color: var(--tx-3);
}
</style>

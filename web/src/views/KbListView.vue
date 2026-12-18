<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppModal from '@/components/ui/AppModal.vue'
import AppTextarea from '@/components/ui/AppTextarea.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppEmpty from '@/components/ui/AppEmpty.vue'
import { apiCreateKb, apiListKbs } from '@/api/endpoints'
import type { KB } from '@/api/types'
import {
  INDEX_STATUS_TEXT,
  INDEX_STATUS_TONE,
  ROLE_TEXT,
  fmtTimeShort,
} from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'

defineOptions({ name: 'KbListView' })

const router = useRouter()

const kbs = ref<KB[]>([])
const loading = ref(true)

// 创建弹窗
const createOpen = ref(false)
const creating = ref(false)
const form = ref({ name: '', description: '', chunk_size: 500, chunk_overlap: 75 })
const createError = ref('')

async function load() {
  loading.value = true
  try {
    const page = await apiListKbs(1, 100)
    kbs.value = page.items
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

async function create() {
  createError.value = ''
  if (!form.value.name.trim()) {
    createError.value = '知识库名称不能为空'
    return
  }
  creating.value = true
  try {
    const kb = await apiCreateKb({
      name: form.value.name.trim(),
      description: form.value.description.trim() || undefined,
      chunk_size: form.value.chunk_size,
      chunk_overlap: form.value.chunk_overlap,
    })
    toast.ok(`知识库「${kb.name}」创建成功`)
    createOpen.value = false
    form.value = { name: '', description: '', chunk_size: 500, chunk_overlap: 75 }
    await load()
    await router.push(`/kb/${kb.id}/docs`)
  } catch (e) {
    createError.value = errorMessage(e)
  } finally {
    creating.value = false
  }
}

onMounted(() => {
  void load()
})

const toneOf = (t: string) => (INDEX_STATUS_TONE[t] ?? 'gray') as 'ok' | 'warn' | 'err' | 'info' | 'gray'
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="layers" :size="16" style="color: var(--brand)" />
          知识库
        </div>
        <div class="page-sub">管理你的企业知识资产，点击卡片进入对话与文档管理</div>
      </div>
      <AppButton variant="primary" @click="createOpen = true">
        <Icon name="plus" :size="14" />
        新建知识库
      </AppButton>
    </div>

    <div v-if="loading" class="center-loading">
      <div class="spinner"></div>
      加载中
    </div>

    <AppEmpty
      v-else-if="kbs.length === 0"
      icon="kb"
      text="还没有知识库"
      sub="创建第一个知识库，上传文档开始检索问答"
    >
      <AppButton variant="primary" class="mt-8" @click="createOpen = true">
        <Icon name="plus" :size="14" />
        新建知识库
      </AppButton>
    </AppEmpty>

    <div v-else class="grid grid-cards">
      <div
        v-for="kb in kbs"
        :key="kb.id"
        class="card hoverable"
        @click="router.push(`/kb/${kb.id}/chat`)"
      >
        <div class="row spread">
          <div class="kb-name ellipsis grow">{{ kb.name }}</div>
          <AppBadge :tone="toneOf(kb.index_status)" dot>
            {{ INDEX_STATUS_TEXT[kb.index_status] ?? kb.index_status }}
          </AppBadge>
        </div>
        <div class="kb-desc small muted mt-8" :class="{ ellipsis: true }" :title="kb.description">
          {{ kb.description || '暂无描述' }}
        </div>
        <div class="kb-meta small muted mt-16 row spread">
          <span><Icon name="docs" :size="12" /> {{ kb.chunk_count }} 块</span>
          <span class="hide-sm">{{ ROLE_TEXT[kb.my_role] ?? kb.my_role }}</span>
          <span class="hide-sm">{{ fmtTimeShort(kb.created_at) }}</span>
        </div>
        <div class="kb-actions mt-12">
          <button class="btn sm" @click.stop="router.push(`/kb/${kb.id}/chat`)">
            <Icon name="chat" :size="13" /> 对话
          </button>
          <button class="btn sm" @click.stop="router.push(`/kb/${kb.id}/docs`)">
            <Icon name="docs" :size="13" /> 文档
          </button>
          <button class="btn sm" @click.stop="router.push(`/kb/${kb.id}/settings`)">
            <Icon name="gear" :size="13" /> 设置
          </button>
        </div>
      </div>
    </div>

    <AppModal v-model:open="createOpen" title="新建知识库">
      <div class="col">
        <AppInput v-model="form.name" label="名称" placeholder="例如：产品手册库" />
        <AppTextarea v-model="form.description" label="描述（可选）" :rows="3" placeholder="该知识库的用途说明" />
        <div class="row mt-8">
          <div class="grow">
            <AppInput v-model.number="form.chunk_size" label="文本块大小" type="number" hint="100-2000 字符，默认 500" />
          </div>
          <div class="grow">
            <AppInput v-model.number="form.chunk_overlap" label="重叠长度" type="number" hint="0 起，默认 75" />
          </div>
        </div>
        <div v-if="createError" class="field-error">{{ createError }}</div>
      </div>
      <template #footer>
        <AppButton @click="createOpen = false">取消</AppButton>
        <AppButton variant="primary" :loading="creating" @click="create">
          <Icon name="check" :size="14" />
          创建
        </AppButton>
      </template>
    </AppModal>
  </div>
</template>

<style scoped>
.kb-name {
  font-size: 15px;
  font-weight: 650;
}
.kb-desc {
  min-height: 20px;
  line-height: 1.5;
}
.kb-meta {
  border-top: 1px solid var(--line-1);
  padding-top: 10px;
}
.kb-meta span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.kb-actions {
  display: flex;
  gap: 8px;
}
</style>

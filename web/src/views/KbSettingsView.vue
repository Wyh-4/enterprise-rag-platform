<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppTextarea from '@/components/ui/AppTextarea.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppModal from '@/components/ui/AppModal.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import {
  apiDeleteKb,
  apiGetKb,
  apiListMembers,
  apiUpdateKb,
  apiUpdateMembers,
  apiAdminUsers,
} from '@/api/endpoints'
import type { KB, KBMember, User } from '@/api/types'
import { INDEX_STATUS_TEXT, INDEX_STATUS_TONE, ROLE_TEXT, fmtTime } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'KbSettingsView' })

const props = defineProps<{ id: string }>()
const kbId = computed(() => Number(props.id))

const router = useRouter()
const auth = useAuthStore()

const kb = ref<KB | null>(null)
const members = ref<KBMember[]>([])
const allUsers = ref<User[]>([])
const loading = ref(true)

// 编辑基本信息
const editOpen = ref(false)
const editForm = ref({ name: '', description: '' })
const saving = ref(false)

// 成员管理
const memberOpen = ref(false)
const memberForm = ref({ user_id: '', role: 'viewer' })
const memberSaving = ref(false)

// 删除知识库
const deleteOpen = ref(false)
const deleteConfirm = ref('')
const deleting = ref(false)

const canManage = computed(() => {
  const role = kb.value?.my_role
  return role === 'owner' || role === 'editor'
})
const isOwnerOrAdmin = computed(() => kb.value?.my_role === 'owner' || auth.isAdmin)

async function load() {
  loading.value = true
  try {
    kb.value = await apiGetKb(kbId.value)
    const res = await apiListMembers(kbId.value)
    members.value = res.items
    if (auth.isAdmin) {
      const page = await apiAdminUsers(1, 100)
      allUsers.value = page.items
    }
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

async function saveInfo() {
  if (!editForm.value.name.trim()) {
    toast.warn('名称不能为空')
    return
  }
  saving.value = true
  try {
    kb.value = await apiUpdateKb(kbId.value, {
      name: editForm.value.name.trim(),
      description: editForm.value.description.trim(),
    })
    toast.ok('知识库信息已更新')
    editOpen.value = false
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    saving.value = false
  }
}

const candidates = computed(() => {
  const existing = new Set(members.value.map((m) => m.user_id))
  return allUsers.value.filter((u) => !existing.has(u.id))
})

async function addMember() {
  const uid = Number(memberForm.value.user_id)
  if (!uid || Number.isNaN(uid)) {
    toast.warn('选择或填写用户')
    return
  }
  if (members.value.some((m) => m.user_id === uid)) {
    toast.warn('该用户已是成员')
    return
  }
  memberSaving.value = true
  try {
    const next = [
      ...members.value.filter((m) => m.role !== 'owner').map((m) => ({
        user_id: m.user_id,
        role: m.role as 'editor' | 'viewer',
      })),
      { user_id: uid, role: memberForm.value.role as 'editor' | 'viewer' },
    ]
    const res = await apiUpdateMembers(kbId.value, { members: next })
    members.value = res.items
    toast.ok('成员已添加')
    memberForm.value = { user_id: '', role: 'viewer' }
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    memberSaving.value = false
  }
}

async function changeRole(m: KBMember, role: 'editor' | 'viewer') {
  if (m.role === 'owner') return
  try {
    const next = members.value
      .filter((x) => x.role !== 'owner')
      .map((x) => ({ user_id: x.user_id, role: (x.user_id === m.user_id ? role : x.role) as 'editor' | 'viewer' }))
    const res = await apiUpdateMembers(kbId.value, { members: next })
    members.value = res.items
    toast.ok('权限已更新')
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function removeMember(m: KBMember) {
  if (m.role === 'owner') {
    toast.warn('所有者不可移出')
    return
  }
  if (!window.confirm(`将成员「${m.username}」移出知识库？`)) return
  try {
    const next = members.value
      .filter((x) => x.user_id !== m.user_id && x.role !== 'owner')
      .map((x) => ({ user_id: x.user_id, role: x.role as 'editor' | 'viewer' }))
    const res = await apiUpdateMembers(kbId.value, { members: next })
    members.value = res.items
    toast.ok('成员已移出')
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function doDelete() {
  if (deleteConfirm.value !== kb.value?.name) {
    toast.warn('输入知识库名称以确认删除')
    return
  }
  deleting.value = true
  try {
    await apiDeleteKb(kbId.value)
    toast.ok('知识库已删除')
    await router.push('/kb')
  } catch (e) {
    toast.err(errorMessage(e))
    deleting.value = false
  }
}

onMounted(() => void load())

const indexTone = (s: string) => (INDEX_STATUS_TONE[s] ?? 'gray') as 'ok' | 'warn' | 'err' | 'info' | 'gray'
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="gear" :size="16" style="color: var(--brand)" />
          知识库设置
        </div>
        <div class="page-sub">{{ kb?.name }}</div>
      </div>
    </div>

    <div v-if="loading" class="center-loading">
      <div class="spinner"></div>
      加载中
    </div>

    <template v-else-if="kb">
      <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); align-items: start">
        <!-- 基本信息 -->
        <div class="card">
          <div class="card-title"><Icon name="kb" :size="15" /> 基本信息</div>
          <div class="info-row"><span class="muted">名称</span><span>{{ kb.name }}</span></div>
          <div class="info-row"><span class="muted">描述</span><span>{{ kb.description || '暂无描述' }}</span></div>
          <div class="info-row"><span class="muted">文本块大小 / 重叠</span><span class="mono">{{ kb.chunk_size }} / {{ kb.chunk_overlap }}</span></div>
          <div class="info-row">
            <span class="muted">索引状态</span>
            <AppBadge :tone="indexTone(kb.index_status)" dot>
              {{ INDEX_STATUS_TEXT[kb.index_status] ?? kb.index_status }}
            </AppBadge>
          </div>
          <div class="info-row"><span class="muted">就绪块数</span><span class="mono">{{ kb.chunk_count }}</span></div>
          <div class="info-row"><span class="muted">当前角色</span><span>{{ ROLE_TEXT[kb.my_role] ?? kb.my_role }}</span></div>
          <div class="info-row"><span class="muted">创建时间</span><span>{{ fmtTime(kb.created_at) }}</span></div>
          <AppButton v-if="canManage" class="mt-16" @click="editOpen = true; editForm = { name: kb.name, description: kb.description ?? '' }">
            <Icon name="edit" :size="14" />
            编辑信息
          </AppButton>
        </div>

        <!-- 成员管理 -->
        <div class="card">
          <div class="card-title row spread">
            <span><Icon name="users" :size="15" /> 成员权限（{{ members.length }}）</span>
            <AppButton v-if="isOwnerOrAdmin" size="sm" @click="memberOpen = true">
              <Icon name="plus" :size="13" />
              添加成员
            </AppButton>
          </div>
          <div class="member-list">
            <div v-for="m in members" :key="m.user_id" class="member-row">
              <span class="member-avatar">{{ m.username.slice(0, 1).toUpperCase() }}</span>
              <div class="grow">
                <div class="member-name">{{ m.username }}</div>
                <div class="small muted">加入于 {{ fmtTime(m.created_at ?? '') }}</div>
              </div>
              <template v-if="m.role === 'owner'">
                <AppBadge tone="info">{{ ROLE_TEXT.owner }}</AppBadge>
              </template>
              <template v-else-if="isOwnerOrAdmin">
                <select
                  class="sel"
                  style="width: 110px; padding: 5px 26px 5px 10px"
                  :value="m.role"
                  @change="changeRole(m, ($event.target as HTMLSelectElement).value as 'editor' | 'viewer')"
                >
                  <option value="editor">{{ ROLE_TEXT.editor }}</option>
                  <option value="viewer">{{ ROLE_TEXT.viewer }}</option>
                </select>
                <button class="btn ghost sm" style="color: #fca5a5" @click="removeMember(m)">
                  <Icon name="trash" :size="13" />
                </button>
              </template>
              <AppBadge v-else :tone="m.role === 'editor' ? 'info' : 'gray'">
                {{ ROLE_TEXT[m.role] ?? m.role }}
              </AppBadge>
            </div>
          </div>
          <div class="small muted mt-8">
            所有者拥有全部权限；编辑者可上传文档与重建索引；浏览者仅可检索问答。
          </div>
        </div>
      </div>

      <!-- 危险区 -->
      <div class="card mt-16" style="border-color: rgba(248, 113, 113, 0.3)">
        <div class="card-title" style="color: #fca5a5">
          <Icon name="warn" :size="15" />
          危险操作
        </div>
        <p class="small muted mb-8">
          删除知识库将级联删除全部文档、文本块、索引与磁盘文件，且不可恢复。
        </p>
        <AppButton variant="danger" :disabled="!isOwnerOrAdmin" @click="deleteOpen = true">
          <Icon name="trash" :size="14" />
          删除知识库
        </AppButton>
        <span v-if="!isOwnerOrAdmin" class="small muted">仅所有者或管理员可删除</span>
      </div>
    </template>

    <!-- 编辑信息 -->
    <AppModal v-model:open="editOpen" title="编辑知识库信息">
      <AppInput v-model="editForm.name" label="名称" />
      <div class="mt-12">
        <AppTextarea v-model="editForm.description" label="描述" :rows="3" />
      </div>
      <template #footer>
        <AppButton @click="editOpen = false">取消</AppButton>
        <AppButton variant="primary" :loading="saving" @click="saveInfo">保存</AppButton>
      </template>
    </AppModal>

    <!-- 添加成员 -->
    <AppModal v-model:open="memberOpen" title="添加成员">
      <template v-if="auth.isAdmin && candidates.length > 0">
        <AppSelect
          v-model="memberForm.user_id"
          label="选择用户"
          placeholder="选择用户"
          :options="candidates.map((u) => ({ value: String(u.id), label: `${u.username}（#${u.id}）` }))"
        />
      </template>
      <AppInput
        v-else
        v-model="memberForm.user_id"
        label="用户 ID"
        type="number"
        hint="用户 ID 可在管理面板「用户管理」中查看"
      />
      <div class="mt-12">
        <AppSelect
          v-model="memberForm.role"
          label="角色"
          :options="[
            { value: 'editor', label: '编辑者（上传/重建索引）' },
            { value: 'viewer', label: '浏览者（仅检索问答）' },
          ]"
        />
      </div>
      <template #footer>
        <AppButton @click="memberOpen = false">取消</AppButton>
        <AppButton variant="primary" :loading="memberSaving" @click="addMember">添加</AppButton>
      </template>
    </AppModal>

    <!-- 删除确认 -->
    <AppModal v-model:open="deleteOpen" title="删除知识库">
      <p class="mb-8">
        即将永久删除知识库 <b>{{ kb?.name }}</b>（ID: {{ kb?.id }}）。
        全部文档、文本块、索引与磁盘文件将被级联删除，此操作不可恢复。
      </p>
      <AppInput v-model="deleteConfirm" label="输入知识库名称以确认" :placeholder="kb?.name" />
      <template #footer>
        <AppButton @click="deleteOpen = false">取消</AppButton>
        <AppButton variant="danger" :loading="deleting" :disabled="deleteConfirm !== kb?.name" @click="doDelete">
          确认删除
        </AppButton>
      </template>
    </AppModal>
  </div>
</template>

<style scoped>
.info-row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line-1);
  font-size: 13.5px;
}
.info-row:last-child {
  border-bottom: none;
}
.member-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.member-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--line-1);
  border-radius: var(--r-s);
  background: var(--bg-0);
}
.member-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--bg-4);
  color: var(--tx-0);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12.5px;
  font-weight: 700;
  flex-shrink: 0;
}
.member-name {
  font-size: 13.5px;
  font-weight: 600;
}
</style>

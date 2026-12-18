<script setup lang="ts">
import { onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppModal from '@/components/ui/AppModal.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import AppPagination from '@/components/ui/AppPagination.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import AppSwitch from '@/components/ui/AppSwitch.vue'
import {
  apiAdminCreateUser,
  apiAdminDeleteUser,
  apiAdminResetPassword,
  apiAdminUpdateUser,
  apiAdminUsers,
} from '@/api/endpoints'
import type { User } from '@/api/types'
import { ROLE_TEXT, fmtTime } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'AdminUsersView' })

const auth = useAuthStore()

const users = ref<User[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const loading = ref(true)

// 创建
const createOpen = ref(false)
const createForm = ref({ username: '', password: '', role: 'member' })
const creating = ref(false)
const createError = ref('')

// 重置口令
const resetOpen = ref(false)
const resetTarget = ref<User | null>(null)
const resetPwd = ref('')
const resetting = ref(false)
const resetError = ref('')

async function load() {
  loading.value = true
  try {
    const res = await apiAdminUsers(page.value, pageSize)
    users.value = res.items
    total.value = res.total
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

async function create() {
  createError.value = ''
  if (!/^[A-Za-z0-9_]{2,32}$/.test(createForm.value.username.trim())) {
    createError.value = '用户名需为 2-32 位字母、数字或下划线'
    return
  }
  if (createForm.value.password.length < 8) {
    createError.value = '口令至少 8 位'
    return
  }
  creating.value = true
  try {
    const u = await apiAdminCreateUser({
      username: createForm.value.username.trim(),
      password: createForm.value.password,
      role: createForm.value.role as 'admin' | 'member',
    })
    toast.ok(`用户「${u.username}」创建成功`)
    createOpen.value = false
    createForm.value = { username: '', password: '', role: 'member' }
    await load()
  } catch (e) {
    createError.value = errorMessage(e)
  } finally {
    creating.value = false
  }
}

async function toggleActive(u: User) {
  try {
    const updated = await apiAdminUpdateUser(u.id, { is_active: !u.is_active })
    const i = users.value.findIndex((x) => x.id === u.id)
    if (i >= 0) users.value[i] = updated
    toast.ok(updated.is_active ? `「${u.username}」已启用` : `「${u.username}」已禁用（即时踢下线）`)
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function changeRole(u: User, role: 'admin' | 'member') {
  try {
    const updated = await apiAdminUpdateUser(u.id, { role })
    const i = users.value.findIndex((x) => x.id === u.id)
    if (i >= 0) users.value[i] = updated
    toast.ok(`「${u.username}」角色已更新`)
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

async function doReset() {
  resetError.value = ''
  if (!resetTarget.value) return
  if (resetPwd.value.length < 8 || resetPwd.value.length > 128) {
    resetError.value = '口令长度需为 8-128 位'
    return
  }
  resetting.value = true
  try {
    await apiAdminResetPassword(resetTarget.value.id, resetPwd.value)
    toast.ok(`已重置「${resetTarget.value.username}」的口令，其全部令牌已吊销`)
    resetOpen.value = false
    resetPwd.value = ''
    resetTarget.value = null
  } catch (e) {
    resetError.value = errorMessage(e)
  } finally {
    resetting.value = false
  }
}

async function remove(u: User) {
  if (u.id === auth.user?.id) {
    toast.warn('不能删除自己')
    return
  }
  if (!window.confirm(`删除用户「${u.username}」？该操作不可恢复。`)) return
  try {
    await apiAdminDeleteUser(u.id)
    toast.ok('用户已删除')
    await load()
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="users" :size="16" style="color: var(--brand)" />
          用户管理
        </div>
        <div class="page-sub">增删改查用户、分配角色、启停账号与重置口令</div>
      </div>
      <AppButton variant="primary" @click="createOpen = true">
        <Icon name="plus" :size="14" />
        新建用户
      </AppButton>
    </div>

    <div class="tbl-wrap">
      <table class="tbl">
        <thead>
          <tr>
            <th>ID</th>
            <th>用户名</th>
            <th>角色</th>
            <th>状态</th>
            <th>注册时间</th>
            <th>最近登录</th>
            <th style="width: 240px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in users" :key="u.id">
            <td class="mono">{{ u.id }}</td>
            <td>
              <span style="color: var(--tx-0)">{{ u.username }}</span>
              <span v-if="u.id === auth.user?.id" class="small muted">（当前账号）</span>
            </td>
            <td>
              <AppSelect
                v-if="u.id !== auth.user?.id"
                style="width: 120px; padding: 5px 26px 5px 10px"
                :model-value="u.role"
                :options="[
                  { value: 'admin', label: '管理员' },
                  { value: 'member', label: '成员' },
                ]"
                @update:model-value="changeRole(u, $event as 'admin' | 'member')"
              />
              <AppBadge v-else tone="info">{{ ROLE_TEXT[u.role] ?? u.role }}</AppBadge>
            </td>
            <td>
              <AppSwitch :model-value="u.is_active" :label="u.is_active ? '正常' : '禁用'" @update:model-value="toggleActive(u)" />
            </td>
            <td class="small muted">{{ fmtTime(u.created_at) }}</td>
            <td class="small muted">{{ fmtTime(u.last_login_at) }}</td>
            <td>
              <div class="row wrap">
                <button class="btn link sm" @click="resetTarget = u; resetPwd = ''; resetError = ''; resetOpen = true">
                  重置口令
                </button>
                <button
                  class="btn link sm"
                  style="color: #fca5a5"
                  :disabled="u.id === auth.user?.id"
                  @click="remove(u)"
                >
                  删除
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AppPagination :page="page" :page-size="pageSize" :total="total" @change="page = $event; void load()" />

    <!-- 创建用户 -->
    <AppModal v-model:open="createOpen" title="新建用户">
      <AppInput v-model="createForm.username" label="用户名" placeholder="2-32 位字母、数字或下划线" />
      <div class="mt-12">
        <AppInput v-model="createForm.password" label="初始口令" type="password" placeholder="8-128 位" />
      </div>
      <div class="mt-12">
        <AppSelect
          v-model="createForm.role"
          label="角色"
          :options="[
            { value: 'member', label: '成员' },
            { value: 'admin', label: '管理员' },
          ]"
        />
      </div>
      <div v-if="createError" class="field-error mt-8">{{ createError }}</div>
      <template #footer>
        <AppButton @click="createOpen = false">取消</AppButton>
        <AppButton variant="primary" :loading="creating" @click="create">创建</AppButton>
      </template>
    </AppModal>

    <!-- 重置口令 -->
    <AppModal v-model:open="resetOpen" title="重置口令">
      <p class="mb-8">为用户 <b>{{ resetTarget?.username }}</b> 设置新口令，保存后其全部令牌立即失效。</p>
      <AppInput v-model="resetPwd" label="新口令" type="password" placeholder="8-128 位" />
      <div v-if="resetError" class="field-error mt-8">{{ resetError }}</div>
      <template #footer>
        <AppButton @click="resetOpen = false">取消</AppButton>
        <AppButton variant="primary" :loading="resetting" @click="doReset">保存</AppButton>
      </template>
    </AppModal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppBadge from '@/components/ui/AppBadge.vue'
import { apiChangePassword, apiDevices, apiRevokeDevice } from '@/api/endpoints'
import type { DeviceInfo } from '@/api/types'
import { ROLE_TEXT, fmtTime } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'ProfileView' })

const auth = useAuthStore()
const devices = ref<DeviceInfo[]>([])
const loading = ref(true)

const pwd = ref({ old_password: '', new_password: '', confirm: '' })
const savingPwd = ref(false)
const pwdError = ref('')

async function loadDevices() {
  try {
    const res = await apiDevices()
    devices.value = res.items
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

async function changePassword() {
  pwdError.value = ''
  if (!pwd.value.old_password) {
    pwdError.value = '当前口令不能为空'
    return
  }
  if (pwd.value.new_password.length < 8 || pwd.value.new_password.length > 128) {
    pwdError.value = '新口令长度需为 8-128 位'
    return
  }
  if (pwd.value.new_password !== pwd.value.confirm) {
    pwdError.value = '两次输入的新口令不一致'
    return
  }
  savingPwd.value = true
  try {
    await apiChangePassword({
      old_password: pwd.value.old_password,
      new_password: pwd.value.new_password,
    })
    toast.ok('口令已修改，其它设备登录已失效')
    pwd.value = { old_password: '', new_password: '', confirm: '' }
  } catch (e) {
    pwdError.value = errorMessage(e)
  } finally {
    savingPwd.value = false
  }
}

async function revoke(d: DeviceInfo) {
  if (!window.confirm(`撤销设备「${d.device_name}」的登录状态？该设备将被立即登出。`)) return
  try {
    await apiRevokeDevice(d.device_id)
    devices.value = devices.value.filter((x) => x.device_id !== d.device_id)
    toast.ok('设备已撤销')
  } catch (e) {
    toast.err(errorMessage(e))
  }
}

onMounted(() => void loadDevices())
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="user" :size="16" style="color: var(--brand)" />
          个人中心
        </div>
        <div class="page-sub">账号信息、口令与设备管理</div>
      </div>
    </div>

    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); align-items: start">
      <!-- 账号信息 -->
      <div class="card">
        <div class="card-title"><Icon name="shield" :size="15" /> 账号信息</div>
        <div class="profile-head">
          <span class="profile-avatar">{{ (auth.user?.username ?? '?').slice(0, 1).toUpperCase() }}</span>
          <div>
            <div style="font-size: 17px; font-weight: 700">{{ auth.user?.username }}</div>
            <div class="row mt-4">
              <AppBadge :tone="auth.isAdmin ? 'info' : 'gray'">
                {{ ROLE_TEXT[auth.user?.role ?? 'member'] ?? auth.user?.role }}
              </AppBadge>
              <AppBadge :tone="auth.user?.is_active ? 'ok' : 'err'">
                {{ auth.user?.is_active ? '正常' : '已禁用' }}
              </AppBadge>
            </div>
          </div>
        </div>
        <div class="info-row mt-16"><span class="muted">用户 ID</span><span class="mono">{{ auth.user?.id }}</span></div>
        <div class="info-row"><span class="muted">注册时间</span><span>{{ fmtTime(auth.user?.created_at) }}</span></div>
        <div class="info-row"><span class="muted">最近登录</span><span>{{ fmtTime(auth.user?.last_login_at) }}</span></div>
      </div>

      <!-- 修改口令 -->
      <div class="card">
        <div class="card-title"><Icon name="key" :size="15" /> 修改口令</div>
        <AppInput v-model="pwd.old_password" label="当前口令" type="password" autocomplete="current-password" />
        <div class="mt-12">
          <AppInput v-model="pwd.new_password" label="新口令（8-128 位）" type="password" autocomplete="new-password" />
        </div>
        <div class="mt-12">
          <AppInput v-model="pwd.confirm" label="确认新口令" type="password" autocomplete="new-password" />
        </div>
        <div v-if="pwdError" class="field-error mt-8">{{ pwdError }}</div>
        <AppButton variant="primary" class="mt-16" :loading="savingPwd" @click="changePassword">
          <Icon name="lock" :size="14" />
          修改口令
        </AppButton>
        <div class="small muted mt-8">修改成功后其它设备的登录将全部失效，需重新登录。</div>
      </div>
    </div>

    <!-- 设备管理 -->
    <div class="card mt-16">
      <div class="card-title"><Icon name="device" :size="14" /> 设备列表</div>
      <div v-if="loading" class="center-loading"><div class="spinner"></div></div>
      <div v-else-if="devices.length === 0" class="empty" style="padding: 24px">
        <Icon name="device" :size="28" class="e-ic" />
        <div class="small">暂无桌面端设备登录记录</div>
      </div>
      <div v-else class="tbl-wrap">
        <table class="tbl">
          <thead>
            <tr>
              <th>设备名称</th>
              <th>设备 ID</th>
              <th>最近使用</th>
              <th>登记时间</th>
              <th style="width: 100px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in devices" :key="d.device_id">
              <td>{{ d.device_name }}</td>
              <td class="mono small">{{ d.device_id }}</td>
              <td class="small muted">{{ fmtTime(d.last_used_at) }}</td>
              <td class="small muted">{{ fmtTime(d.created_at) }}</td>
              <td>
                <button class="btn link sm" style="color: #fca5a5" @click="revoke(d)">撤销</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.profile-head {
  display: flex;
  align-items: center;
  gap: 16px;
}
.profile-avatar {
  width: 56px;
  height: 56px;
  border-radius: 4px;
  background: var(--brand);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  font-weight: 700;
}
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
</style>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'

defineOptions({ name: 'RegisterView' })

const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()

const username = ref('')
const password = ref('')
const confirm = ref('')
const loading = ref(false)
const error = ref('')

const USERNAME_RE = /^[A-Za-z0-9_]{2,32}$/

async function submit() {
  error.value = ''
  if (!USERNAME_RE.test(username.value.trim())) {
    error.value = '用户名需为 2-32 位字母、数字或下划线'
    return
  }
  if (password.value.length < 8 || password.value.length > 128) {
    error.value = '口令长度需为 8-128 位'
    return
  }
  if (password.value !== confirm.value) {
    error.value = '两次输入的口令不一致'
    return
  }
  loading.value = true
  try {
    await auth.register(username.value.trim(), password.value)
    toast.ok('注册成功')
    await router.push('/kb')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-card">
      <div class="row mb-16" style="gap: 10px">
        <img v-if="branding.logoUrl" :src="branding.logoUrl" class="auth-logo-img" alt="logo" />
        <span v-else class="auth-logo"><Icon name="db" :size="17" /></span>
        <div>
          <h2>注册账号</h2>
          <div class="muted small">{{ branding.displayName }}</div>
        </div>
      </div>

      <AppInput v-model="username" label="用户名" placeholder="2-32 位字母、数字或下划线" autocomplete="username" />
      <div class="mt-12">
        <AppInput v-model="password" label="口令" type="password" placeholder="8-128 位" autocomplete="new-password" />
      </div>
      <div class="mt-12">
        <AppInput v-model="confirm" label="确认口令" type="password" placeholder="再次输入口令" autocomplete="new-password" />
      </div>

      <div v-if="error" class="auth-error mt-12">
        <Icon name="err" :size="13" />
        {{ error }}
      </div>

      <AppButton type="submit" variant="primary" size="lg" block :loading="loading" class="mt-16" @click="submit">
        注 册
      </AppButton>

      <div class="auth-foot small mt-16">
        <span class="muted">已有账号？</span>
        <RouterLink to="/login">返回登录</RouterLink>
      </div>
    </div>
  </div>
</template>

<style scoped>
.auth-page {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  overflow-y: auto;
  background: var(--bg-0);
}
.auth-card {
  width: 100%;
  max-width: 420px;
  background: var(--bg-1);
  border: 1px solid var(--line-1);
  border-radius: var(--r-xl);
  padding: 28px 26px;
  box-shadow: var(--shadow-1);
}
.auth-card h2 {
  font-size: 18px;
  font-weight: 600;
}
.auth-logo {
  width: 38px;
  height: 38px;
  border-radius: 7px;
  background: var(--brand);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.auth-logo-img {
  width: 38px;
  height: 38px;
  object-fit: contain;
  flex-shrink: 0;
}
.auth-error {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--err);
  background: var(--err-soft);
  border: 1px solid rgba(211, 56, 46, 0.3);
  border-radius: var(--r-s);
  padding: 7px 10px;
  font-size: 12.5px;
}
.auth-foot {
  text-align: center;
}
</style>

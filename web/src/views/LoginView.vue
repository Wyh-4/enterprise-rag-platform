<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'

defineOptions({ name: 'LoginView' })

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const branding = useBrandingStore()

const username = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

async function submit() {
  if (!username.value.trim() || !password.value) {
    error.value = '用户名与口令不能为空'
    return
  }
  loading.value = true
  error.value = ''
  try {
    await auth.login(username.value.trim(), password.value)
    toast.ok(`已登录：${username.value.trim()}`)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/kb'
    await router.push(redirect)
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-form-wrap">
      <form class="auth-card" @submit.prevent="submit">
        <div class="row mb-16" style="gap: 10px">
          <img v-if="branding.logoUrl" :src="branding.logoUrl" class="auth-logo-img" alt="logo" />
          <span v-else class="auth-logo"><Icon name="db" :size="17" /></span>
          <div>
            <h2>{{ branding.displayName }}</h2>
            <div class="muted small">企业知识库管理平台</div>
          </div>
        </div>

        <AppInput v-model="username" label="用户名" placeholder="用户名" autocomplete="username" />
        <div class="mt-12">
          <AppInput
            v-model="password"
            label="口令"
            type="password"
            placeholder="口令"
            autocomplete="current-password"
          />
        </div>

        <div v-if="error" class="auth-error mt-12">
          <Icon name="err" :size="13" />
          {{ error }}
        </div>

        <AppButton type="submit" variant="primary" size="lg" block :loading="loading" class="mt-16">
          登 录
        </AppButton>

        <div class="auth-foot small mt-16">
          <span class="muted">无账号</span>
          <RouterLink to="/register">注册账号</RouterLink>
        </div>
      </form>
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
.auth-form-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}
.auth-card {
  width: 100%;
  max-width: 400px;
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

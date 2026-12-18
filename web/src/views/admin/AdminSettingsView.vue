<script setup lang="ts">
import { onMounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppSwitch from '@/components/ui/AppSwitch.vue'
import { apiAdminSettings, apiAdminUpdateSettings } from '@/api/endpoints'
import type { SystemSettings } from '@/api/types'
import { fmtTime } from '@/utils/format'
import { errorMessage } from '@/api/http'
import { toast } from '@/utils/toast'

defineOptions({ name: 'AdminSettingsView' })

const settings = ref<SystemSettings | null>(null)
const loading = ref(true)
const saving = ref(false)

// 密钥类：留空 = 不变（契约：省略=不变；置空=清除走环境变量——界面上区分「不填=不变」）
const llmKey = ref('')
const embeddingKey = ref('')

async function load() {
  loading.value = true
  try {
    settings.value = await apiAdminSettings()
    syncForm()
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    loading.value = false
  }
}

function syncForm() {
  const s = settings.value
  if (!s) return
  form.value = {
    llm_base_url: s.llm_base_url ?? '',
    llm_model: s.llm_model ?? '',
    embedding_base_url: s.embedding_base_url ?? '',
    embedding_model: s.embedding_model ?? '',
    registration_open: !!s.registration_open,
    max_upload_mb: s.max_upload_mb,
    audit_retention_days: s.audit_retention_days,
    brand_name: s.brand_name ?? '',
  }
  llmKey.value = ''
  embeddingKey.value = ''
}

const form = ref({
  llm_base_url: '',
  llm_model: '',
  embedding_base_url: '',
  embedding_model: '',
  registration_open: false,
  max_upload_mb: 50,
  audit_retention_days: 90,
  brand_name: '',
})

async function save() {
  if (form.value.max_upload_mb < 1 || form.value.max_upload_mb > 500) {
    toast.warn('上传上限需在 1-500 MB 之间')
    return
  }
  if (form.value.audit_retention_days < 1 || form.value.audit_retention_days > 3650) {
    toast.warn('审计保留天数需在 1-3650 之间')
    return
  }
  saving.value = true
  try {
    const payload: Record<string, unknown> = {
      llm_base_url: form.value.llm_base_url,
      llm_model: form.value.llm_model,
      embedding_base_url: form.value.embedding_base_url,
      embedding_model: form.value.embedding_model,
      registration_open: form.value.registration_open,
      max_upload_mb: form.value.max_upload_mb,
      audit_retention_days: form.value.audit_retention_days,
      brand_name: form.value.brand_name,
    }
    // 密钥：填写了才提交（契约：省略=不变）
    if (llmKey.value.trim()) payload.llm_api_key = llmKey.value.trim()
    if (embeddingKey.value.trim()) payload.embedding_api_key = embeddingKey.value.trim()
    settings.value = await apiAdminUpdateSettings(payload)
    llmKey.value = ''
    embeddingKey.value = ''
    toast.ok('系统设置已保存（密钥静态加密落库，不回显明文）')
  } catch (e) {
    toast.err(errorMessage(e))
  } finally {
    saving.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">
          <Icon name="gear" :size="16" style="color: var(--brand)" />
          系统设置
        </div>
        <div class="page-sub">
          大模型与嵌入服务、注册开关、上传上限、审计保留与品牌配置
          <template v-if="settings?.updated_at"> · 最近更新 {{ fmtTime(settings.updated_at) }}</template>
        </div>
      </div>
      <AppButton variant="primary" :loading="saving" @click="save">
        <Icon name="check" :size="14" />
        保存设置
      </AppButton>
    </div>

    <div v-if="loading" class="center-loading">
      <div class="spinner"></div>
      加载中
    </div>

    <template v-else>
      <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(400px, 1fr)); align-items: start">
        <!-- 大模型 -->
        <div class="card">
          <div class="card-title"><Icon name="cpu" :size="14" /> 大模型（问答）</div>
          <AppInput v-model="form.llm_base_url" label="API 地址" placeholder="https://api.deepseek.com/v1" hint="OpenAI 兼容接口地址" />
          <div class="mt-12">
            <AppInput v-model="form.llm_model" label="模型名称" placeholder="deepseek-chat" />
          </div>
          <div class="mt-12">
            <AppInput
              v-model="llmKey"
              label="API 密钥"
              type="password"
              :placeholder="settings?.llm_api_key_masked ? `已配置（${settings.llm_api_key_masked}），留空保持不变` : '未配置，走环境变量'"
              autocomplete="new-password"
            />
          </div>
          <div class="small muted mt-4">
            密钥提交后以 Fernet 静态加密存储，接口永不回显明文。
          </div>
        </div>

        <!-- 嵌入服务 -->
        <div class="card">
          <div class="card-title"><Icon name="layers" :size="15" /> 嵌入服务（稠密向量）</div>
          <AppInput v-model="form.embedding_base_url" label="API 地址" placeholder="留空则禁用稠密检索，仅 BM25" />
          <div class="mt-12">
            <AppInput v-model="form.embedding_model" label="模型名称" placeholder="如 text-embedding-3-small" />
          </div>
          <div class="mt-12">
            <AppInput
              v-model="embeddingKey"
              label="API 密钥"
              type="password"
              :placeholder="settings?.embedding_api_key_masked ? `已配置（${settings.embedding_api_key_masked}），留空保持不变` : '未配置，走环境变量'"
              autocomplete="new-password"
            />
          </div>
        </div>

        <!-- 平台 -->
        <div class="card">
          <div class="card-title"><Icon name="shield" :size="15" /> 平台与安全</div>
          <div class="row spread" style="padding: 8px 0">
            <div>
              <div style="font-size: 13.5px">开放注册</div>
              <div class="small muted">关闭后仅管理员可创建用户</div>
            </div>
            <AppSwitch v-model="form.registration_open" />
          </div>
          <div class="mt-8">
            <AppInput v-model.number="form.max_upload_mb" label="上传大小上限（MB）" type="number" hint="1-500，默认 50" />
          </div>
          <div class="mt-12">
            <AppInput v-model.number="form.audit_retention_days" label="审计日志保留（天）" type="number" hint="1-3650，默认 90" />
          </div>
          <div class="mt-12">
            <AppInput v-model="form.brand_name" label="品牌名称" placeholder="企业知识库" hint="登录页与侧栏展示（也受环境变量 BRAND_NAME 影响）" />
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

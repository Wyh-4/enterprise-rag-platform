<script setup lang="ts">
import { useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'

defineOptions({ name: 'NotFoundView' })

const router = useRouter()
</script>

<template>
  <div class="page" style="display: flex; align-items: center; justify-content: center; height: 100%">
    <div class="empty">
      <Icon name="search" :size="44" class="e-ic" />
      <div style="font-size: 17px; font-weight: 650">页面不存在</div>
      <div class="small muted">访问的地址不存在或已被移除</div>
      <AppButton variant="primary" class="mt-8" @click="router.push('/kb')">
        返回知识库
      </AppButton>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from '@/components/layout/AppShell.vue'
import ToastHost from '@/components/ui/ToastHost.vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const auth = useAuthStore()

const isPublic = computed(() => !!route.meta.public)
const ready = computed(() => !auth.booting)
</script>

<template>
  <ToastHost />
  <template v-if="ready">
    <AppShell v-if="!isPublic">
      <RouterView />
    </AppShell>
    <RouterView v-else />
  </template>
  <div v-else class="boot-splash">
    <div class="spinner"></div>
    <span class="muted small">初始化中</span>
  </div>
</template>

<style scoped>
.boot-splash {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
}
</style>

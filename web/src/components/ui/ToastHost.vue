<script setup lang="ts">
import { useToasts, dismiss } from '@/utils/toast'
import Icon from '@/components/Icon.vue'

const state = useToasts()

const toneIcon: Record<string, string> = {
  ok: 'check',
  warn: 'warn',
  err: 'err',
  info: 'info',
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-host">
      <TransitionGroup name="toast">
        <div v-for="t in state.items" :key="t.id" class="toast" :class="t.level">
          <span class="t-ic" :style="{ color: `var(--${t.level === 'err' ? 'err' : t.level === 'warn' ? 'warn' : t.level === 'ok' ? 'ok' : 'info'})` }">
            <Icon :name="toneIcon[t.level] ?? 'info'" :size="16" />
          </span>
          <span class="t-msg">{{ t.message }}</span>
          <button class="t-close" @click="dismiss(t.id)">✕</button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-enter-active,
.toast-leave-active {
  transition: all 0.22s ease;
}
.toast-enter-from {
  opacity: 0;
  transform: translateX(28px);
}
.toast-leave-to {
  opacity: 0;
  transform: translateX(28px);
}
</style>

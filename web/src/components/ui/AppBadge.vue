<script setup lang="ts">
defineOptions({ name: 'AppBadge' })

withDefaults(
  defineProps<{
    tone?: 'ok' | 'warn' | 'err' | 'info' | 'gray'
    dot?: boolean
  }>(),
  { tone: 'gray', dot: false },
)
</script>

<template>
  <span class="badge" :class="tone">
    <span v-if="dot" class="dot" :class="{ pulse: tone === 'info' }"></span>
    <slot />
  </span>
</template>

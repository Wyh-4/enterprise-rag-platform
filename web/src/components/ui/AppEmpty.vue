<script setup lang="ts">
import Icon from '@/components/Icon.vue'

defineOptions({ name: 'AppEmpty' })

withDefaults(
  defineProps<{
    icon?: string
    text?: string
    sub?: string
  }>(),
  { icon: 'file', text: '暂无数据' },
)
</script>

<template>
  <div class="empty">
    <Icon :name="icon" :size="40" class="e-ic" />
    <div>{{ text }}</div>
    <div v-if="sub" class="small">{{ sub }}</div>
    <slot />
  </div>
</template>

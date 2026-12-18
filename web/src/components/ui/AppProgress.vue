<script setup lang="ts">
defineOptions({ name: 'AppProgress' })

withDefaults(
  defineProps<{
    /** 0-100；undefined 表示不定态 */
    value?: number
    label?: string
  }>(),
  { value: undefined },
)
</script>

<template>
  <div class="col" style="gap: 5px">
    <div v-if="label" class="row spread small">
      <span class="muted">{{ label }}</span>
      <span v-if="value !== undefined" class="mono muted">{{ value }}%</span>
    </div>
    <div class="progress" :class="{ indeterminate: value === undefined }">
      <i :style="value !== undefined ? { width: `${Math.min(100, Math.max(0, value))}%` } : {}"></i>
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'AppButton' })

withDefaults(
  defineProps<{
    variant?: 'default' | 'primary' | 'danger' | 'ghost' | 'link'
    size?: 'sm' | 'md' | 'lg'
    block?: boolean
    loading?: boolean
    disabled?: boolean
    type?: 'button' | 'submit'
  }>(),
  { variant: 'default', size: 'md', block: false, loading: false, disabled: false, type: 'button' },
)
</script>

<template>
  <button
    class="btn"
    :class="[variant === 'default' ? '' : variant, size, { block }]"
    :type="type"
    :disabled="disabled || loading"
  >
    <span v-if="loading" class="spinner spin"></span>
    <slot />
  </button>
</template>

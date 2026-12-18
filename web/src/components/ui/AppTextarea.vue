<script setup lang="ts">
defineOptions({ name: 'AppTextarea' })

withDefaults(
  defineProps<{
    modelValue: string
    label?: string
    placeholder?: string
    rows?: number
    disabled?: boolean
  }>(),
  { rows: 4, disabled: false },
)

const emit = defineEmits<{ (e: 'update:modelValue', v: string): void }>()
</script>

<template>
  <div class="field">
    <label v-if="label" class="field-label">{{ label }}</label>
    <textarea
      class="area"
      :rows="rows"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
    ></textarea>
  </div>
</template>

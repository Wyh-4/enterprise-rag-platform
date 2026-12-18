<script setup lang="ts">
defineOptions({ name: 'AppSelect' })

withDefaults(
  defineProps<{
    modelValue: string
    options: { value: string; label: string }[]
    label?: string
    placeholder?: string
    disabled?: boolean
  }>(),
  { disabled: false },
)

const emit = defineEmits<{ (e: 'update:modelValue', v: string): void }>()
</script>

<template>
  <div class="field">
    <label v-if="label" class="field-label">{{ label }}</label>
    <select
      class="sel"
      :value="modelValue"
      :disabled="disabled"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option v-if="placeholder" value="">{{ placeholder }}</option>
      <option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option>
    </select>
  </div>
</template>

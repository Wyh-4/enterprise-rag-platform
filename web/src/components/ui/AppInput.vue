<script setup lang="ts">
defineOptions({ name: 'AppInput' })

withDefaults(
  defineProps<{
    modelValue: string | number
    label?: string
    placeholder?: string
    type?: string
    error?: string
    hint?: string
    autocomplete?: string
    disabled?: boolean
  }>(),
  { type: 'text', autocomplete: 'off', disabled: false },
)

const emit = defineEmits<{ (e: 'update:modelValue', v: string | number): void }>()

function onInput(e: Event) {
  const el = e.target as HTMLInputElement
  const propsEl = (e.target as HTMLInputElement)
  const isNumber = propsEl.type === 'number'
  emit('update:modelValue', isNumber && el.value !== '' ? Number(el.value) : el.value)
}
</script>

<template>
  <div class="field">
    <label v-if="label" class="field-label">{{ label }}</label>
    <input
      class="inp"
      :class="{ invalid: !!error }"
      :type="type"
      :value="modelValue"
      :placeholder="placeholder"
      :autocomplete="autocomplete"
      :disabled="disabled"
      @input="onInput"
    />
    <span v-if="error" class="field-error">{{ error }}</span>
    <span v-else-if="hint" class="field-hint">{{ hint }}</span>
  </div>
</template>

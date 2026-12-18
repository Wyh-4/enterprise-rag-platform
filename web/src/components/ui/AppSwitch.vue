<script setup lang="ts">
defineOptions({ name: 'AppSwitch' })

withDefaults(
  defineProps<{
    modelValue: boolean
    label?: string
    disabled?: boolean
  }>(),
  { disabled: false },
)

const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()
</script>

<template>
  <label class="switch" :class="{ disabled }">
    <button
      type="button"
      class="switch-track"
      :class="{ on: modelValue }"
      :disabled="disabled"
      role="switch"
      :aria-checked="modelValue"
      @click="emit('update:modelValue', !modelValue)"
    >
      <span class="switch-thumb"></span>
    </button>
    <span v-if="label" class="switch-label">{{ label }}</span>
  </label>
</template>

<style scoped>
.switch {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  cursor: pointer;
}
.switch.disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.switch-track {
  width: 38px;
  height: 21px;
  border-radius: 999px;
  background: var(--bg-4);
  border: 1px solid var(--line-2);
  position: relative;
  transition: all 0.18s ease;
  padding: 0;
}
.switch-track.on {
  background: var(--brand);
  border-color: var(--brand);
}
.switch-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 15px;
  height: 15px;
  border-radius: 3px;
  background: #dbe3f2;
  transition: transform 0.18s ease;
}
.switch-track.on .switch-thumb {
  transform: translateX(17px);
  background: #fff;
}
.switch-label {
  font-size: 13.5px;
  color: var(--tx-1);
}
</style>

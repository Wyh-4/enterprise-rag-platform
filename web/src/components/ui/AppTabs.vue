<script setup lang="ts">
defineOptions({ name: 'AppTabs' })

const props = defineProps<{
  tabs: { key: string; label: string; badge?: number }[]
  modelValue: string
}>()

const emit = defineEmits<{ (e: 'update:modelValue', v: string): void }>()
</script>

<template>
  <div class="tabs">
    <button
      v-for="t in tabs"
      :key="t.key"
      class="tab"
      :class="{ active: modelValue === t.key }"
      type="button"
      @click="emit('update:modelValue', t.key)"
    >
      {{ t.label }}
      <span v-if="t.badge !== undefined" class="tab-badge">{{ t.badge }}</span>
    </button>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--line-1);
  margin-bottom: 18px;
  overflow-x: auto;
}
.tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--tx-2);
  padding: 9px 16px;
  font-size: 14px;
  font-weight: 550;
  transition: color 0.15s ease;
  white-space: nowrap;
}
.tab:hover {
  color: var(--tx-0);
}
.tab.active {
  color: var(--brand);
  border-bottom-color: var(--brand);
}
.tab-badge {
  background: var(--brand-soft);
  color: var(--brand);
  border-radius: 999px;
  font-size: 11px;
  padding: 1px 7px;
}
</style>

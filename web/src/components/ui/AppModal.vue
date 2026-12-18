<script setup lang="ts">
import Icon from '@/components/Icon.vue'

defineOptions({ name: 'AppModal' })

withDefaults(
  defineProps<{
    open: boolean
    title?: string
    width?: number
  }>(),
  { width: 560 },
)

const emit = defineEmits<{ (e: 'update:open', v: boolean): void }>()

function close() {
  emit('update:open', false)
}
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" class="modal-mask" @mousedown.self="close">
        <div class="modal" :style="{ maxWidth: `${width}px` }">
          <div class="modal-head">
            <div class="modal-title">{{ title }}</div>
            <button class="btn ghost sm" @click="close">
              <Icon name="close" :size="14" />
            </button>
          </div>
          <slot />
          <div v-if="$slots.footer" class="modal-foot">
            <slot name="footer" />
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.16s ease;
}
.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}
</style>

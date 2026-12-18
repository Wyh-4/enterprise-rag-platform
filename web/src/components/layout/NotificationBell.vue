<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import Icon from '@/components/Icon.vue'
import { useRealtimeStore } from '@/stores/realtime'
import { fmtTimeShort } from '@/utils/format'

defineOptions({ name: 'NotificationBell' })

const rt = useRealtimeStore()
const open = ref(false)
const root = ref<HTMLElement | null>(null)

const items = computed(() => rt.notifications.slice(0, 30))

function onClickOutside(e: MouseEvent) {
  if (open.value && root.value && !root.value.contains(e.target as Node)) {
    open.value = false
  }
}

function toggle() {
  open.value = !open.value
  if (open.value) rt.markAllRead()
}

onMounted(() => document.addEventListener('mousedown', onClickOutside))
onUnmounted(() => document.removeEventListener('mousedown', onClickOutside))

const levelTone: Record<string, string> = { info: 'info', warning: 'warn', critical: 'err' }
const levelText: Record<string, string> = { info: '信息', warning: '警告', critical: '严重' }
</script>

<template>
  <div ref="root" class="bell">
    <button class="bell-btn" @click="toggle">
      <Icon name="bell" :size="16" />
      <span v-if="rt.unreadCount > 0" class="bell-badge">{{ rt.unreadCount > 99 ? '99+' : rt.unreadCount }}</span>
    </button>

    <Transition name="pop">
      <div v-if="open" class="panel">
        <div class="panel-head row spread">
          <span class="panel-title">通知中心</span>
          <button class="btn link sm" @click="rt.clearNotifications()">清空</button>
        </div>
        <div class="panel-body">
          <div v-if="items.length === 0" class="empty" style="padding: 28px 10px">
            <Icon name="bell" :size="26" class="e-ic" />
            <div class="small">暂无通知</div>
          </div>
          <div v-for="n in items" :key="n.id" class="noti">
            <span class="noti-dot" :class="levelTone[n.level] ?? 'info'"></span>
            <div class="grow">
              <div class="noti-msg">{{ n.message }}</div>
              <div class="small muted row" style="gap: 8px">
                <span>{{ levelText[n.level] ?? n.level }}</span>
                <span>·</span>
                <span>{{ fmtTimeShort(n.ts) }}</span>
                <span v-if="n.code" class="mono">· {{ n.code }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.bell {
  position: relative;
}
.bell-btn {
  position: relative;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 1px solid var(--line-1);
  background: var(--bg-1);
  color: var(--tx-1);
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s ease;
}
.bell-btn:hover {
  color: var(--tx-0);
  border-color: var(--line-3);
}
.bell-badge {
  position: absolute;
  top: -5px;
  right: -6px;
  min-width: 17px;
  height: 17px;
  border-radius: 999px;
  background: var(--err);
  color: #fff;
  font-size: 10.5px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0 4px;
  box-shadow: var(--shadow-1);
}
.panel {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  width: 360px;
  max-width: calc(100vw - 40px);
  background: var(--bg-2);
  border: 1px solid var(--line-2);
  border-radius: var(--r-l);
  box-shadow: var(--shadow-2);
  z-index: 80;
  overflow: hidden;
}
.panel-head {
  padding: 12px 16px;
  border-bottom: 1px solid var(--line-1);
}
.panel-title {
  font-size: 14px;
  font-weight: 650;
}
.panel-body {
  max-height: 380px;
  overflow-y: auto;
}
.noti {
  display: flex;
  gap: 10px;
  padding: 11px 16px;
  border-bottom: 1px solid var(--line-1);
}
.noti:last-child {
  border-bottom: none;
}
.noti-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-top: 6px;
  flex-shrink: 0;
}
.noti-dot.info { background: var(--info); }
.noti-dot.warn { background: var(--warn); }
.noti-dot.err { background: var(--err); }
.noti-msg {
  font-size: 13px;
  color: var(--tx-0);
  margin-bottom: 2px;
  line-height: 1.45;
}
.pop-enter-active,
.pop-leave-active {
  transition: all 0.16s ease;
}
.pop-enter-from,
.pop-leave-to {
  opacity: 0;
  transform: translateY(-6px) scale(0.98);
}
</style>

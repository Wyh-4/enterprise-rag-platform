<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Icon from '@/components/Icon.vue'
import NotificationBell from '@/components/layout/NotificationBell.vue'
import AppBreadcrumb from '@/components/layout/AppBreadcrumb.vue'
import { useAuthStore } from '@/stores/auth'
import { useRealtimeStore } from '@/stores/realtime'
import { useBrandingStore } from '@/stores/branding'

defineOptions({ name: 'AppShell' })

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const rt = useRealtimeStore()
const branding = useBrandingStore()

const sidebarOpen = ref(false)

const isKbContext = computed(() => /^\/kb\/\d+/.test(route.path))
const kbId = computed(() => {
  const id = route.params.id
  return typeof id === 'string' && id ? Number(id) : null
})

const kbNav = computed(() => [
  { to: `/kb/${kbId.value}/chat`, label: '检索问答', icon: 'search', routeName: 'kb-chat' },
  { to: `/kb/${kbId.value}/docs`, label: '文档管理', icon: 'docs', routeName: 'kb-docs' },
  { to: `/kb/${kbId.value}/settings`, label: '知识库设置', icon: 'gear', routeName: 'kb-settings' },
])

function go(to: string) {
  sidebarOpen.value = false
  void router.push(to)
}

const isChatContext = computed(() => isKbContext.value && kbId.value !== null)
</script>

<template>
  <div class="shell">
    <aside class="sidebar" :class="{ open: sidebarOpen }">
      <div class="brand" @click="go('/kb')">
        <img v-if="branding.logoUrl" :src="branding.logoUrl" class="brand-logo" alt="logo" />
        <span v-else class="brand-ic"><Icon name="db" :size="15" /></span>
        <span class="brand-name ellipsis">{{ branding.displayName }}</span>
      </div>

      <nav class="nav">
        <div class="nav-sec">
          <button class="nav-item" :class="{ active: route.name === 'kb-list' }" @click="go('/kb')">
            <Icon name="layers" :size="15" /><span>知识库</span>
          </button>
        </div>

        <template v-if="isChatContext">
          <div class="nav-label">当前知识库</div>
          <div class="nav-sec">
            <button
              v-for="n in kbNav"
              :key="n.label"
              class="nav-item"
              :class="{ active: route.name === n.routeName }"
              @click="go(n.to)"
            >
              <Icon :name="n.icon" :size="15" /><span>{{ n.label }}</span>
            </button>
          </div>
        </template>

        <template v-if="auth.isAdmin">
          <div class="nav-label">管理面板</div>
          <div class="nav-sec">
            <button class="nav-item" :class="{ active: route.name === 'admin-stats' }" @click="go('/admin/stats')">
              <Icon name="chart" :size="15" /><span>统计监控</span>
            </button>
            <button class="nav-item" :class="{ active: route.name === 'admin-users' }" @click="go('/admin/users')">
              <Icon name="users" :size="15" /><span>用户管理</span>
            </button>
            <button class="nav-item" :class="{ active: route.name === 'admin-audit' }" @click="go('/admin/audit')">
              <Icon name="audit" :size="15" /><span>审计日志</span>
            </button>
            <button class="nav-item" :class="{ active: route.name === 'admin-settings' }" @click="go('/admin/settings')">
              <Icon name="gear" :size="15" /><span>系统设置</span>
            </button>
          </div>
        </template>
      </nav>

      <div class="sidebar-foot">
        <button class="nav-item" :class="{ active: route.name === 'me' }" @click="go('/me')">
          <Icon name="user" :size="15" /><span>{{ auth.user?.username ?? '个人中心' }}</span>
        </button>
        <button class="nav-item" @click="auth.logout()">
          <Icon name="logout" :size="15" /><span>退出登录</span>
        </button>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <button class="btn ghost sm menu-btn" @click="sidebarOpen = !sidebarOpen">
          <Icon name="menu" :size="15" />
        </button>
        <AppBreadcrumb class="hide-sm" />
        <div class="row" style="margin-left: auto">
          <span class="conn-ind" :class="rt.status">
            <span class="conn-dot" :class="{ pulse: rt.status === 'connecting' }"></span>
            <span class="conn-text hide-sm">{{ rt.statusText }}</span>
          </span>
          <NotificationBell />
          <div class="user-chip">
            <span class="avatar">{{ (auth.user?.username ?? '?').slice(0, 1).toUpperCase() }}</span>
            <div class="hide-sm" style="line-height: 1.2">
              <div style="font-size: 12px; font-weight: 600">{{ auth.user?.username }}</div>
              <div class="small muted">{{ auth.isAdmin ? '管理员' : '成员' }}</div>
            </div>
          </div>
        </div>
      </header>

      <main class="content">
        <slot />
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100%;
}
.sidebar {
  width: var(--sidebar-w);
  flex-shrink: 0;
  background: var(--bg-1);
  border-right: 1px solid var(--line-1);
  display: flex;
  flex-direction: column;
  height: 100%;
  transition: transform 0.2s ease;
  z-index: 40;
}
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  cursor: pointer;
  border-bottom: 1px solid var(--line-1);
  height: var(--topbar-h);
}
.brand-ic {
  width: 26px;
  height: 26px;
  border-radius: 5px;
  background: var(--brand);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.brand-logo {
  width: 26px;
  height: 26px;
  object-fit: contain;
  flex-shrink: 0;
}
.brand-name {
  font-size: 13.5px;
  font-weight: 600;
}
.nav {
  flex: 1;
  overflow-y: auto;
  padding: 8px 8px;
}
.nav-label {
  font-size: 11px;
  color: var(--tx-3);
  padding: 10px 6px 3px;
  letter-spacing: 0.5px;
}
.nav-sec {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 4px 6px;
  border: none;
  border-radius: var(--r-s);
  background: none;
  color: var(--tx-1);
  font-size: 12.5px;
  text-align: left;
  transition: background 0.12s ease;
}
.nav-item:hover {
  background: var(--bg-3);
  color: var(--tx-0);
}
.nav-item.active {
  background: var(--brand-soft);
  color: var(--brand);
  font-weight: 600;
}
.sidebar-foot {
  padding: 8px;
  border-top: 1px solid var(--line-1);
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
}
.topbar {
  height: var(--topbar-h);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 14px;
  background: var(--bg-1);
  border-bottom: 1px solid var(--line-1);
}
.content {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.conn-ind {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--tx-2);
  padding: 3px 9px;
  border: 1px solid var(--line-1);
  border-radius: 4px;
  background: var(--bg-0);
}
.conn-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--tx-3);
}
.conn-ind.connected .conn-dot {
  background: var(--ok);
}
.conn-ind.connecting .conn-dot {
  background: var(--warn);
}
.conn-ind.session-lost .conn-dot {
  background: var(--err);
}
.user-chip {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 2px 8px 2px 2px;
  border: 1px solid var(--line-1);
  border-radius: 5px;
  background: var(--bg-1);
}
.avatar {
  width: 26px;
  height: 26px;
  border-radius: 4px;
  background: var(--brand);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
}
.menu-btn {
  display: none;
}
@media (max-width: 900px) {
  .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    transform: translateX(-100%);
    box-shadow: var(--shadow-2);
  }
  .sidebar.open {
    transform: translateX(0);
  }
  .menu-btn {
    display: inline-flex;
  }
}
</style>

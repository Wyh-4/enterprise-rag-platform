import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/kb' },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('@/views/RegisterView.vue'),
      meta: { public: true },
    },
    {
      path: '/kb',
      name: 'kb-list',
      component: () => import('@/views/KbListView.vue'),
    },
    {
      path: '/kb/:id/chat',
      name: 'kb-chat',
      component: () => import('@/views/KbChatView.vue'),
      props: true,
    },
    {
      path: '/kb/:id/docs',
      name: 'kb-docs',
      component: () => import('@/views/KbDocsView.vue'),
      props: true,
    },
    {
      path: '/kb/:id/settings',
      name: 'kb-settings',
      component: () => import('@/views/KbSettingsView.vue'),
      props: true,
    },
    {
      path: '/me',
      name: 'me',
      component: () => import('@/views/ProfileView.vue'),
    },
    {
      path: '/admin',
      redirect: '/admin/stats',
    },
    {
      path: '/admin/stats',
      name: 'admin-stats',
      component: () => import('@/views/admin/AdminStatsView.vue'),
      meta: { admin: true },
    },
    {
      path: '/admin/users',
      name: 'admin-users',
      component: () => import('@/views/admin/AdminUsersView.vue'),
      meta: { admin: true },
    },
    {
      path: '/admin/audit',
      name: 'admin-audit',
      component: () => import('@/views/admin/AdminAuditView.vue'),
      meta: { admin: true },
    },
    {
      path: '/admin/settings',
      name: 'admin-settings',
      component: () => import('@/views/admin/AdminSettingsView.vue'),
      meta: { admin: true },
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/views/NotFoundView.vue'),
      meta: { public: true },
    },
  ],
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  if (to.meta.public) {
    // 已登录访问登录页 → 回知识库
    if ((to.name === 'login' || to.name === 'register') && auth.isAuthenticated) {
      return { name: 'kb-list' }
    }
    return true
  }
  if (!auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.meta.admin && !auth.isAdmin) {
    return { name: 'kb-list' }
  }
  return true
})

export default router

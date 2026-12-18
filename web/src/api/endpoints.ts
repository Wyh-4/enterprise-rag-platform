/**
 * 全部 REST 端点（严格对照 docs/api.yaml 路径清单）。
 */
import { http } from './http'
import type {
  AdminStats,
  AuditLog,
  AuthResponse,
  Branding,
  ChatResponse,
  Conversation,
  DeviceInfo,
  Document,
  Health,
  IndexStatusInfo,
  Job,
  KB,
  KBMember,
  MembersUpdate,
  Message,
  Page,
  SearchRequest,
  SearchResponse,
  SystemSettings,
  UploadResponse,
  User,
} from './types'

// ---------- system ----------
export const apiHealth = () => http.get<Health>('/health', undefined, { auth: false })

export const apiBranding = () => http.get<Branding>('/system/branding', undefined, { auth: false })

export const apiMetrics = () => http.get<string>('/metrics', undefined, { text: true })

// ---------- auth ----------
export const apiRegister = (data: { username: string; password: string }) =>
  http.post<AuthResponse>('/auth/register', data, { auth: false })

export const apiLogin = (data: { username: string; password: string }) =>
  http.post<AuthResponse>('/auth/login', data, { auth: false })

export const apiRefresh = (refresh_token: string) =>
  http.post<AuthResponse>('/auth/refresh', { refresh_token }, { auth: false })

export const apiLogout = (refresh_token: string) =>
  http.post<void>('/auth/logout', { refresh_token }, { auth: false })

export const apiDeviceLogin = (data: { username: string; password: string; device_id: string; device_name: string }) =>
  http.post<AuthResponse & { device_id?: string }>('/auth/device-login', data, { auth: false })

export const apiMe = () => http.get<User>('/auth/me')

export const apiChangePassword = (data: { old_password: string; new_password: string }) =>
  http.post<void>('/auth/change-password', data)

export const apiDevices = () => http.get<{ items: DeviceInfo[] }>('/auth/devices')

export const apiRevokeDevice = (device_id: string) => http.del<void>(`/auth/devices/${encodeURIComponent(device_id)}`)

// ---------- kb ----------
export const apiCreateKb = (data: {
  name: string
  description?: string
  chunk_size?: number
  chunk_overlap?: number
}) => http.post<KB>('/kb', data)

export const apiListKbs = (page = 1, page_size = 50) =>
  http.get<Page<KB>>('/kb', { page, page_size })

export const apiGetKb = (kb_id: number) => http.get<KB>(`/kb/${kb_id}`)

export const apiUpdateKb = (kb_id: number, data: { name?: string; description?: string }) =>
  http.patch<KB>(`/kb/${kb_id}`, data)

export const apiDeleteKb = (kb_id: number) => http.del<void>(`/kb/${kb_id}`)

export const apiListMembers = (kb_id: number) => http.get<{ items: KBMember[] }>(`/kb/${kb_id}/members`)

export const apiUpdateMembers = (kb_id: number, data: MembersUpdate) =>
  http.put<{ items: KBMember[] }>(`/kb/${kb_id}/members`, data)

// ---------- docs ----------
export const apiUploadDoc = (kb_id: number, file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  return http.post<UploadResponse>(`/kb/${kb_id}/docs`, fd)
}

export const apiListDocs = (kb_id: number, page = 1, page_size = 20, status?: string) =>
  http.get<Page<Document>>(`/kb/${kb_id}/docs`, { page, page_size, status })

export const apiGetDoc = (kb_id: number, doc_id: number) => http.get<Document>(`/kb/${kb_id}/docs/${doc_id}`)

export const apiDeleteDoc = (kb_id: number, doc_id: number) => http.del<void>(`/kb/${kb_id}/docs/${doc_id}`)

export const apiRebuildIndex = (kb_id: number) => http.post<Job>(`/kb/${kb_id}/rebuild-index`)

export const apiIndexStatus = (kb_id: number) => http.get<IndexStatusInfo>(`/kb/${kb_id}/rebuild-index`)

// ---------- chat ----------
export const apiSearch = (kb_id: number, data: SearchRequest) =>
  http.post<SearchResponse>(`/kb/${kb_id}/search`, data)

export const apiChat = (kb_id: number, data: { question: string; conversation_id?: number; stream?: boolean; top_k?: number; rerank?: boolean }) =>
  http.post<ChatResponse>(`/kb/${kb_id}/chat`, data)

export const apiCreateConversation = (data: { kb_id: number; title?: string }) =>
  http.post<Conversation>('/conversations', data)

export const apiListConversations = (kb_id?: number, page = 1, page_size = 50) =>
  http.get<Page<Conversation>>('/conversations', { kb_id, page, page_size })

export const apiRenameConversation = (conversation_id: number, title: string) =>
  http.patch<Conversation>(`/conversations/${conversation_id}`, { title })

export const apiDeleteConversation = (conversation_id: number) =>
  http.del<void>(`/conversations/${conversation_id}`)

export const apiListMessages = (conversation_id: number) =>
  http.get<{ items: Message[] }>(`/conversations/${conversation_id}/messages`)

// ---------- admin ----------
export const apiAdminUsers = (page = 1, page_size = 20) => http.get<Page<User>>('/admin/users', { page, page_size })

export const apiAdminCreateUser = (data: { username: string; password: string; role: 'admin' | 'member' }) =>
  http.post<User>('/admin/users', data)

export const apiAdminUpdateUser = (user_id: number, data: { role?: 'admin' | 'member'; is_active?: boolean }) =>
  http.patch<User>(`/admin/users/${user_id}`, data)

export const apiAdminDeleteUser = (user_id: number) => http.del<void>(`/admin/users/${user_id}`)

export const apiAdminResetPassword = (user_id: number, new_password: string) =>
  http.post<void>(`/admin/users/${user_id}/reset-password`, { new_password })

export const apiAdminStats = () => http.get<AdminStats>('/admin/stats')

export const apiAdminAudit = (params: {
  page?: number
  page_size?: number
  user_id?: number
  action?: string
  from?: string
  to?: string
}) => http.get<Page<AuditLog>>('/admin/audit', params)

export const apiAdminAuditExport = (params: { from?: string; to?: string }) =>
  http.get<string>('/admin/audit/export', params, { text: true })

export const apiAdminSettings = () => http.get<SystemSettings>('/admin/settings')

export const apiAdminUpdateSettings = (data: Record<string, unknown>) =>
  http.put<SystemSettings>('/admin/settings', data)

export const apiAdminJobs = (params: {
  page?: number
  page_size?: number
  kb_id?: number
  status?: string
}) => http.get<Page<Job>>('/admin/jobs', params)

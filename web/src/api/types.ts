/**
 * API 类型定义 —— 严格镜像 docs/api.yaml components/schemas。
 * 任何字段增改以 api.yaml 为唯一契约，不得在此发明契约外字段。
 */

// ---------- 通用 ----------
export interface ErrorEnvelope {
  code: string
  message: string
  detail?: string
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type UserRole = 'admin' | 'member'
export type KbRole = 'owner' | 'editor' | 'viewer'
export type DocStatus = 'processing' | 'ready' | 'failed'
export type IndexStatus = 'empty' | 'ready' | 'stale' | 'rebuilding'
export type JobStatus = 'pending' | 'running' | 'done' | 'failed'
export type JobStage = 'queued' | 'parse' | 'chunk' | 'embed' | 'index' | 'swap' | 'done'
export type JobKind = 'ingest_doc' | 'rebuild_index'
export type FileKind = 'pdf' | 'docx' | 'xlsx' | 'pptx' | 'txt' | 'md' | 'csv' | 'image'

// ---------- system ----------
export interface Health {
  status: string
  version: string
  time: string
}

export interface Branding {
  name: string
  logo_url?: string
}

// ---------- auth ----------
export interface User {
  id: number
  username: string
  role: UserRole
  is_active: boolean
  created_at: string
  last_login_at: string | null
}

export interface AuthResponse {
  access_token: string
  refresh_token: string
  token_type: 'bearer'
  expires_in?: number
  user: User
}

export interface RegisterRequest {
  username: string
  password: string
}

export interface LoginRequest {
  username: string
  password: string
}

export interface DeviceLoginRequest {
  username: string
  password: string
  device_id: string
  device_name: string
}

export interface RefreshRequest {
  refresh_token: string
}

export interface LogoutRequest {
  refresh_token: string
}

export interface ChangePasswordRequest {
  old_password: string
  new_password: string
}

export interface DeviceInfo {
  device_id: string
  device_name: string
  last_used_at: string | null
  created_at: string
}

// ---------- kb ----------
export interface KBCreate {
  name: string
  description?: string
  chunk_size?: number
  chunk_overlap?: number
}

export interface KBUpdate {
  name?: string
  description?: string
}

export interface KB {
  id: number
  name: string
  description?: string
  owner_id: number
  my_role: KbRole
  chunk_size: number
  chunk_overlap: number
  index_status: IndexStatus
  chunk_count: number
  created_at: string
  updated_at?: string
}

export interface KBMember {
  user_id: number
  username: string
  role: KbRole
  created_at?: string
}

export interface MembersUpdate {
  members: { user_id: number; role: 'editor' | 'viewer' }[]
}

// ---------- docs ----------
export interface Document {
  id: number
  kb_id: number
  original_name: string
  file_kind: FileKind
  mime_type: string
  file_size: number
  sha256: string
  status: DocStatus
  error_message?: string
  chunk_count?: number
  page_count?: number
  ocr_used?: boolean
  created_by: number
  created_at: string
  updated_at?: string
}

export interface Job {
  id: number
  kb_id: number | null
  kind: JobKind
  target: string
  status: JobStatus
  progress: number
  stage: JobStage
  error_message?: string
  created_at: string
  finished_at?: string | null
}

export interface UploadResponse {
  document: Document
  job: Job
}

export interface IndexStatusInfo {
  index_status: IndexStatus
  chunk_count: number
  last_job?: Job
}

// ---------- chat ----------
export interface Hit {
  chunk_id: number
  doc_id: number
  doc_name: string
  heading_path?: string[]
  page?: number
  content: string
  score: number
  sparse_score: number
  dense_score: number | null
}

export interface SourceItem {
  doc_id: number
  doc_name: string
  heading_path?: string[]
  page?: number
  snippet: string
}

export interface SearchRequest {
  query: string
  top_k?: number
  doc_ids?: number[]
  rerank?: boolean
}

export interface SearchResponse {
  hits: Hit[]
  no_hit: boolean
  sparse_stats?: { top_score: number; candidates: number }
  dense_stats?: { top_score: number; candidates: number } | null
}

export interface ChatRequest {
  question: string
  conversation_id?: number
  stream?: boolean
  top_k?: number
  rerank?: boolean
}

export interface ChatResponse {
  conversation_id: number
  message_id: number
  answer: string
  sources: SourceItem[]
  no_hit: boolean
}

export interface Conversation {
  id: number
  kb_id: number
  title: string
  message_count?: number
  created_at: string
  updated_at: string
}

export interface ConversationCreate {
  kb_id: number
  title?: string
}

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  sources?: SourceItem[]
  created_at: string
}

// ---------- admin ----------
export interface UserCreate {
  username: string
  password: string
  role: UserRole
}

export interface UserUpdate {
  role?: UserRole
  is_active?: boolean
}

export interface ResetPasswordRequest {
  new_password: string
}

export interface AdminStats {
  users_total: number
  users_active: number
  online_users: number
  kb_total: number
  docs_total: number
  chunks_total: number
  chats_total: number
  index_size_bytes: number
  jobs_pending: number
  server?: {
    rss_bytes: number
    uptime_seconds: number
    version: string
  }
}

export interface AuditLog {
  id: number
  user_id: number | null
  username?: string
  action: string
  resource_type?: string
  resource_id?: string
  ip?: string
  user_agent?: string
  detail_json?: string
  success: boolean
  created_at: string
}

export interface SystemSettings {
  llm_base_url?: string
  llm_model?: string
  llm_api_key_masked?: string
  embedding_base_url?: string
  embedding_model?: string
  embedding_api_key_masked?: string
  registration_open: boolean
  max_upload_mb: number
  audit_retention_days: number
  brand_name?: string
  updated_at?: string
}

export interface SettingsUpdate {
  llm_base_url?: string
  llm_model?: string
  llm_api_key?: string
  embedding_base_url?: string
  embedding_model?: string
  embedding_api_key?: string
  registration_open?: boolean
  max_upload_mb?: number
  audit_retention_days?: number
  brand_name?: string
}

// ---------- WS（docs/WS-PROTOCOL.md） ----------
export interface WsEnvelope<T = unknown> {
  type: string
  data: T
  ts: string
}

export interface WsJobProgress {
  job_id: number
  kb_id: number
  kind: JobKind
  target: string
  status: JobStatus
  progress: number
  stage: JobStage
  message?: string
}

export interface WsDocStatus {
  kb_id: number
  doc_id: number
  status: DocStatus
  chunk_count?: number
  error_message?: string
}

export interface WsKbIndex {
  kb_id: number
  index_status: IndexStatus
  chunk_count?: number
}

export interface WsNotification {
  level: 'info' | 'warning' | 'critical'
  code: string
  message: string
  resource_type?: string
  resource_id?: string
}

export interface WsPresence {
  user_id: number
  username: string
  online: boolean
}

export interface WsAuthOk {
  user_id: number
  role: UserRole
  server_time: string
}

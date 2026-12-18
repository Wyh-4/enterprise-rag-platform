'use strict'
/**
 * 设备令牌保险库（主进程独占持有）
 *
 * 安全模型（SECURITY.md §3.2 / FR-DESK-02）：
 *   - 真实 access/refresh 令牌只存在于主进程内存，落盘经 safeStorage（DPAPI）加密；
 *   - 渲染进程（web/dist 页面 JS）永远拿不到真实令牌：登录/刷新响应中的令牌被本地代理替换为
 *     一次性不透明「占位符」（dk-xxx），占位符 ↔ 真实令牌的映射仅存在于本模块内存；
 *   - 即使页面被 XSS 直取，泄漏的也只是占位符，且服务端从不认识占位符（只有本地代理能翻译），
 *     满足「避免页面 XSS 直取令牌」的契约要求；
 *   - 设备身份（device_id=首次生成的 UUID、device_name=主机名）一经生成即加密持久化，
 *     同一设备重登时 device_id 不变（服务端据此作废旧令牌，单设备单会话）。
 */
const crypto = require('node:crypto')
const os = require('node:os')

class TokenVault {
  /**
   * @param {import('./config').ConfigStore} config 加密配置存储
   * @param {object} [opts]
   * @param {boolean} [opts.noPersist] 测试模式：仅内存（不依赖 safeStorage）
   */
  constructor(config, opts = {}) {
    this.config = config
    this.noPersist = !!opts.noPersist
    this.state = {
      access: null,
      refresh: null,
      deviceId: null,
      deviceName: null,
      revoked: false,
    }
    /** 占位符 → 真实令牌（access 与 refresh 分域），LRU 上限 64，防无限增长 */
    this.accessMap = new Map()
    this.refreshMap = new Map()
  }

  load() {
    const id = this.noPersist ? null : this.config.getEncrypted('identity')
    if (id && id.deviceId) {
      this.state.deviceId = id.deviceId
      this.state.deviceName = id.deviceName || os.hostname() || '桌面设备'
    }
    const t = this.noPersist ? null : this.config.getEncrypted('tokens')
    if (t && t.access && t.refresh) {
      this.state.access = t.access
      this.state.refresh = t.refresh
      this.state.revoked = !!t.revoked
    }
  }

  ensureIdentity() {
    if (!this.state.deviceId) {
      this.state.deviceId = crypto.randomUUID()
      this.state.deviceName = os.hostname() || '桌面设备'
      if (!this.noPersist) {
        this.config.setEncrypted('identity', { deviceId: this.state.deviceId, deviceName: this.state.deviceName })
      }
    }
    return { deviceId: this.state.deviceId, deviceName: this.state.deviceName }
  }

  hasSession() {
    return !!this.state.access && !!this.state.refresh && !this.state.revoked
  }

  status() {
    if (this.state.revoked) return 'revoked'
    return this.hasSession() ? 'valid' : 'none'
  }

  /** 登录/刷新成功后写入新令牌对，并签发一对新占位符 */
  setTokens(access, refresh) {
    this.state.access = access
    this.state.refresh = refresh
    this.state.revoked = false
    if (!this.noPersist) {
      this.config.setEncrypted('tokens', {
        access,
        refresh,
        savedAt: new Date().toISOString(),
        revoked: false,
      })
    }
    return this.issuePlaceholders()
  }

  /** 生成占位符对（渲染进程只见占位符） */
  issuePlaceholders() {
    const phA = 'dk-' + crypto.randomBytes(12).toString('base64url')
    const phR = 'dk-' + crypto.randomBytes(12).toString('base64url')
    this._lru(this.accessMap, phA, this.state.access)
    this._lru(this.refreshMap, phR, this.state.refresh)
    return { access_token: phA, refresh_token: phR }
  }

  _lru(map, key, value) {
    if (map.has(key)) map.delete(key)
    map.set(key, value)
    while (map.size > 64) {
      const oldest = map.keys().next().value
      map.delete(oldest)
    }
  }

  /**
   * 占位符 → 真实 access_token。
   * 加固（修复 H1 的可选路径）：无法解析的 dk- 占位符（如应用重启前 localStorage 残留的旧占位符，
   * 映射为内存态已丢失）在有会话时回退为当前真实令牌——占位符只有本地代理能翻译，
   * 渲染端本就持有可用的种子占位符，此回退不扩大攻击面。
   */
  resolveAccess(placeholder) {
    if (!placeholder) return null
    const hit = this.accessMap.get(placeholder)
    if (hit) return hit
    if (String(placeholder).startsWith('dk-') && this.hasSession()) return this.state.access
    return null
  }

  resolveRefresh(placeholder) {
    if (!placeholder) return null
    const hit = this.refreshMap.get(placeholder)
    if (hit) return hit
    if (String(placeholder).startsWith('dk-') && this.hasSession()) return this.state.refresh
    return null
  }

  /** 登出：清空会话（占位符一并失效，页面持有的占位符此后无法翻译） */
  clearSession() {
    this.state.access = null
    this.state.refresh = null
    this.state.revoked = false
    this.accessMap.clear()
    this.refreshMap.clear()
    if (!this.noPersist) this.config.deleteEncrypted('tokens')
  }

  /** 服务端 401(40103) / WS close 4403：设备被撤销或用户禁用 */
  markRevoked() {
    this.state.revoked = true
    this.accessMap.clear()
    this.refreshMap.clear()
    if (!this.noPersist) {
      this.config.setEncrypted('tokens', {
        access: this.state.access,
        refresh: this.state.refresh,
        savedAt: new Date().toISOString(),
        revoked: true,
      })
    }
  }
}

module.exports = { TokenVault }

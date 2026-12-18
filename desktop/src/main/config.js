'use strict'
/**
 * 桌面端配置存储（主进程持有）
 *
 * 安全要求（SECURITY.md §3.2 / 验收：服务器地址与令牌不落明文）：
 *   - 服务器地址、设备身份、令牌、证书信任全部经 Electron safeStorage（Windows DPAPI）加密后落盘；
 *   - 配置文件（userData/config.json）中只有密文 base64，不出现任何明文敏感字段；
 *   - safeStorage 不可用（非 Windows 或系统禁用）时：敏感字段只存内存、不落盘，并在界面提示。
 *
 * 注意：safeStorage 必须在 app ready 之后使用，因此 store.load() 由 main.js 在 whenReady 后调用。
 */
const fs = require('node:fs')
const path = require('node:path')
const { safeStorage } = require('electron')

class ConfigStore {
  /**
   * @param {string} file 配置文件绝对路径（app.getPath('userData')/config.json）
   */
  constructor(file) {
    this.file = file
    this.data = { settings: {}, enc: {} }
    /** safeStorage 不可用时的内存兜底（绝不写盘） */
    this.memEnc = {}
    this.safeStorageAvailable = false
  }

  load() {
    this.safeStorageAvailable =
      typeof safeStorage.isEncryptionAvailable === 'function' && safeStorage.isEncryptionAvailable()
    try {
      if (fs.existsSync(this.file)) {
        this.data = JSON.parse(fs.readFileSync(this.file, 'utf8'))
        if (!this.data.settings) this.data.settings = {}
        if (!this.data.enc) this.data.enc = {}
      }
    } catch {
      // 配置损坏：按空配置处理（不影响启动）
      this.data = { settings: {}, enc: {} }
    }
    return this
  }

  // ---------- 普通设置（非敏感） ----------
  getSetting(key, def = undefined) {
    return this.data.settings[key] !== undefined ? this.data.settings[key] : def
  }

  setSetting(key, value) {
    this.data.settings[key] = value
    this._save()
  }

  // ---------- 敏感字段（加密落盘） ----------
  _encrypt(obj) {
    const json = JSON.stringify(obj)
    if (!this.safeStorageAvailable) return null
    try {
      return safeStorage.encryptString(json).toString('base64')
    } catch {
      return null
    }
  }

  _decrypt(b64) {
    if (!b64) return undefined
    if (!this.safeStorageAvailable) return undefined
    try {
      return JSON.parse(safeStorage.decryptString(Buffer.from(b64, 'base64')))
    } catch {
      return undefined
    }
  }

  getEncrypted(key) {
    if (!this.safeStorageAvailable) return this.memEnc[key]
    const v = this._decrypt(this.data.enc[key])
    if (v !== undefined) return v
    // DPAPI 解密失败（如换机拷贝配置）视为无值
    return this.memEnc[key]
  }

  setEncrypted(key, value) {
    if (this.safeStorageAvailable) {
      const enc = this._encrypt(value)
      if (enc) {
        this.data.enc[key] = enc
        this._save()
        return
      }
    }
    // 兜底：仅内存
    this.memEnc[key] = value
  }

  deleteEncrypted(key) {
    delete this.data.enc[key]
    delete this.memEnc[key]
    this._save()
  }

  // ---------- 常用封装 ----------
  getServerUrl() {
    return this.getEncrypted('serverUrl') || ''
  }

  setServerUrl(url) {
    this.setEncrypted('serverUrl', String(url || '').replace(/\/+$/, ''))
  }

  getMode() {
    // 'local'=内置界面（本地代理）+设备令牌；'remote'=直接加载远端服务器界面（浏览器体验）
    const m = this.getSetting('mode', 'local')
    return m === 'remote' ? 'remote' : 'local'
  }

  setMode(mode) {
    this.setSetting('mode', mode === 'remote' ? 'remote' : 'local')
  }

  _save() {
    try {
      fs.mkdirSync(path.dirname(this.file), { recursive: true })
      fs.writeFileSync(this.file, JSON.stringify(this.data, null, 2), 'utf8')
    } catch {
      // 写盘失败不影响运行（内存态继续）
    }
  }
}

module.exports = { ConfigStore }

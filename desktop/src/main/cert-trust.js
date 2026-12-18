'use strict'
/**
 * 证书信任管理（FR-DESK-05 / ARCHITECTURE.md §8）
 *
 * 策略：默认严格校验 HTTPS 证书（Node https 默认 rejectUnauthorized=true），自签名/不受信证书一律拒绝。
 * 用户只有在「信任确认页/对话框」中看到 SHA-256 指纹后显式确认，才对该指纹（而非整个 host）放行：
 *   - 本地模式：设置页「连接测试」失败时展示指纹 → 点「信任此服务器」→ 保存该证书 PEM 并 pin；
 *     此后对该 host 的上游请求仅以该 PEM 作为信任锚（ca pinning），换证书后需重新信任；
 *   - 远程模式：Chromium certificate-error 事件触发 → 默认拒绝 → 弹窗展示指纹 → 确认后对该指纹放行。
 * 不提供任何「全局关闭证书校验」的开关。
 */
class CertTrustStore {
  /**
   * @param {import('./config').ConfigStore} config 加密配置存储
   * @param {object} [opts] opts.noPersist：测试模式仅内存
   */
  constructor(config, opts = {}) {
    this.config = config
    this.noPersist = !!opts.noPersist
    this.list = []
  }

  load() {
    const t = this.noPersist ? null : this.config.getEncrypted('trusts')
    if (Array.isArray(t)) this.list = t.filter((e) => e && e.host && e.fingerprint)
  }

  _save() {
    if (!this.noPersist) this.config.setEncrypted('trusts', this.list)
  }

  /** 精确指纹匹配（指纹为证书 DER 的 SHA-256，十六进制大写、无冒号） */
  isTrusted(host, fingerprint) {
    const fp = String(fingerprint || '').replace(/:/g, '').toUpperCase()
    return this.list.some((e) => e.host === host && e.fingerprint.toUpperCase() === fp)
  }

  /** 返回该 host 已信任证书的全链 PEM 列表（作为上游请求 ca 锚；M1：覆盖叶子+中间+根场景） */
  getCaFor(host) {
    const out = []
    const seen = new Set()
    for (const e of this.list) {
      if (e.host !== host) continue
      const pems = Array.isArray(e.pemChain) && e.pemChain.length > 0 ? e.pemChain : e.pem ? [e.pem] : []
      for (const pem of pems) {
        if (!pem || seen.has(pem)) continue
        seen.add(pem)
        out.push(pem)
      }
    }
    return out
  }

  addTrust(entry) {
    const fp = String(entry.fingerprint || '').replace(/:/g, '').toUpperCase()
    // 全链 PEM（叶子→根，至少含叶子；M1：getCaFor 以全链作为 ca 锚）
    const pemChain = Array.isArray(entry.pemChain) && entry.pemChain.length > 0 ? entry.pemChain.slice() : entry.pem ? [entry.pem] : []
    this.list = this.list.filter((e) => !(e.host === entry.host && e.fingerprint.toUpperCase() === fp))
    this.list.push({
      host: entry.host,
      fingerprint: fp,
      pem: pemChain[0] || '',
      pemChain,
      subject: entry.subject || '',
      issuer: entry.issuer || '',
      validFrom: entry.validFrom || '',
      validTo: entry.validTo || '',
      addedAt: new Date().toISOString(),
    })
    // 每个 host 最多保留 4 张，防止历史证书无限累积
    const hostList = this.list.filter((e) => e.host === entry.host)
    while (hostList.length > 4) {
      const idx = this.list.indexOf(hostList.shift())
      if (idx >= 0) this.list.splice(idx, 1)
    }
    this._save()
  }

  removeTrust(host) {
    this.list = this.list.filter((e) => e.host !== host)
    this._save()
  }

  /** 对外展示（不含 PEM） */
  publicList() {
    return this.list.map((e) => ({ host: e.host, fingerprint: e.fingerprint, subject: e.subject, addedAt: e.addedAt }))
  }
}

module.exports = { CertTrustStore }

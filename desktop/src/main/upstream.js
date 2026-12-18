'use strict'
/**
 * 上游服务器访问（主进程 → 配置的 serverUrl）
 *
 * 证书策略（FR-DESK-05）：https 默认 rejectUnauthorized=true（拒绝自签名/不受信证书）；
 * 已「信任此服务器」的 host 以用户确认过的证书 PEM 作为唯一信任锚（ca pinning），
 * 换证书即失效、需重新信任 —— 不提供全局关闭校验。
 * http 仅允许本机回环地址（开发/联调用），公网一律强制 https（ARCHITECTURE.md §9.2 桌面端不直连 8000，本机调试除外）。
 */
const http = require('node:http')
const https = require('node:https')
const tls = require('node:tls')
const { URL } = require('node:url')

const LOOPBACK = new Set(['127.0.0.1', 'localhost', '::1', '[::1]'])

function parseUrl(serverUrl) {
  let u
  try {
    u = new URL(serverUrl)
  } catch {
    throw new Error('URL_INVALID')
  }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') {
    throw new Error('URL_SCHEME')
  }
  if (u.protocol === 'http:' && !LOOPBACK.has(u.hostname)) {
    throw new Error('URL_HTTP_NOT_ALLOWED')
  }
  return {
    protocol: u.protocol,
    hostname: u.hostname,
    port: u.port ? Number(u.port) : u.protocol === 'https:' ? 443 : 80,
    origin: u.origin,
    host: u.host,
  }
}

function errorMessage(err) {
  return err && err.message ? err.message : String(err)
}

function isCertError(err) {
  const s = String((err && (err.message || err.code)) || '')
  return (
    /certificate|self[- ]signed|unable to verify|hostname|altname|depth.?zero|expired/i.test(s) ||
    [
      'CERT_HAS_EXPIRED',
      'DEPTH_ZERO_SELF_SIGNED_CERT',
      'SELF_SIGNED_CERT_IN_CHAIN',
      'UNABLE_TO_VERIFY_LEAF_SIGNATURE',
      'ERR_TLS_CERT_ALTNAME_INVALID',
      'UNABLE_TO_GET_ISSUER_CERT',
      'UNABLE_TO_GET_ISSUER_CERT_LOCALLY',
    ].includes(err && err.code)
  )
}

/**
 * 发起上游请求（不做超时限制，SSE/长任务可长时间保持；调用方自行决定超时）。
 * @param {object} o
 * @param {boolean} [o.autoEnd=true] false 时调用方负责写入并结束（用于管道转发客户端请求体）
 * @returns {http.ClientRequest} 请求对象：调用方监听 'response' / 'error'，可 pipe 写入 body。
 */
function request({ serverUrl, method = 'GET', path = '/', headers = {}, body = null, ca = [], autoEnd = true }) {
  const t = parseUrl(serverUrl)
  const opts = {
    method,
    hostname: t.hostname,
    port: t.port,
    path,
    headers: { ...headers },
    rejectUnauthorized: true,
  }
  if (t.protocol === 'https:') {
    opts.servername = t.hostname
    if (Array.isArray(ca) && ca.length > 0) opts.ca = ca
  }
  const mod = t.protocol === 'https:' ? https : http
  const req = mod.request(opts)
  req.setNoDelay(true)
  if (body) req.write(body)
  if (autoEnd) req.end()
  return req
}

/**
 * 主动探测服务器 TLS 证书链（rejectUnauthorized=false 仅用于提取证书，不做信任判定）。
 * 修复 M1：用 getPeerCertificate(true) 取完整链（叶子→根），pin 时保存全链（至少含根），
 * 覆盖 Caddy 自签/内部 CA 签发场景（服务端通常下发叶子+中间/根）。
 * @returns {Promise<{ok:boolean, fingerprint?:string, subject?:string, issuer?:string, validFrom?:string, validTo?:string, pem?:string, pemChain?:string[], error?:string, message?:string}>}
 */
function probeCertificate(serverUrl, timeoutMs = 6000) {
  let t
  try {
    t = parseUrl(serverUrl)
  } catch (e) {
    return Promise.resolve({ ok: false, error: e.message })
  }
  if (t.protocol === 'http:') {
    return Promise.resolve({ ok: true, http: true, fingerprint: null })
  }
  return new Promise((resolve) => {
    let done = false
    const finish = (r) => {
      if (done) return
      done = true
      clearTimeout(timer)
      try {
        socket.destroy()
      } catch {
        /* 忽略 */
      }
      resolve(r)
    }
    let socket
    const timer = setTimeout(() => finish({ ok: false, error: 'CERT_TIMEOUT', message: '证书探测超时' }), timeoutMs + 1000)
    try {
      socket = tls.connect({ host: t.hostname, port: t.port, servername: t.hostname, rejectUnauthorized: false, timeout: timeoutMs })
    } catch (e) {
      finish({ ok: false, error: 'CERT_CONNECT_FAILED', message: errorMessage(e) })
      return
    }
    socket.once('secureConnect', () => {
      // 完整证书链（叶子→根）：getPeerCertificate(true) 返回叶子对象并以 issuerCertificate 递归链接
      // （Node 20+ 行为；不再返回数组），此处显式遍历收集。
      const leafCert = socket.getPeerCertificate(true) || {}
      const chain = []
      let cursor = leafCert && leafCert.raw ? leafCert : socket.getPeerCertificate()
      while (cursor && cursor.raw && chain.length < 16) {
        chain.push(cursor)
        cursor = cursor.issuerCertificate
      }
      const leaf = chain[0]
      if (!leaf || !leaf.raw) {
        finish({ ok: false, error: 'CERT_MISSING', message: '服务器未提供证书' })
        return
      }
      const pemChain = chain
        .filter((c) => c && c.raw)
        .map((c) => {
          const b64 = c.raw.toString('base64').match(/.{1,64}/g)
          return `-----BEGIN CERTIFICATE-----\n${b64 ? b64.join('\n') : ''}\n-----END CERTIFICATE-----\n`
        })
      finish({
        ok: true,
        fingerprint: (leaf.fingerprint256 || '').replace(/:/g, '').toUpperCase(),
        subject: formatDN(leaf.subject),
        issuer: formatDN(leaf.issuer),
        validFrom: leaf.valid_from || '',
        validTo: leaf.valid_to || '',
        pem: pemChain[0] || '',
        pemChain,
      })
    })
    socket.once('error', (err) => {
      finish({ ok: false, error: 'CERT_CONNECT_FAILED', message: errorMessage(err) })
    })
    socket.once('timeout', () => finish({ ok: false, error: 'CERT_TIMEOUT', message: '证书探测超时' }))
  })
}

function formatDN(dn) {
  if (!dn || typeof dn !== 'object') return ''
  return Object.entries(dn)
    .map(([k, v]) => `${k}=${v}`)
    .join(', ')
}

/**
 * 健康检查：GET /api/health（api.yaml Health：{status, version, time}），用于
 * 连接状态指示（窗口/托盘）与版本检查。
 * @returns {Promise<{ok:boolean, status?:string, version?:string, time?:string, error?:string, message?:string, statusCode?:number}>}
 */
function healthCheck(serverUrl, ca, timeoutMs = 5000) {
  return new Promise((resolve) => {
    let req
    try {
      req = request({ serverUrl, method: 'GET', path: '/api/health', headers: { accept: 'application/json' }, ca })
    } catch (e) {
      resolve({ ok: false, error: e.message })
      return
    }
    const timer = setTimeout(() => {
      try {
        req.destroy(new Error('HEALTH_TIMEOUT'))
      } catch {
        /* 忽略 */
      }
    }, timeoutMs)
    req.on('response', (res) => {
      let body = ''
      res.on('data', (c) => {
        if (body.length < 4096) body += c
      })
      res.on('end', () => {
        clearTimeout(timer)
        if (res.statusCode !== 200) {
          resolve({ ok: false, error: 'HEALTH_STATUS', message: `健康检查返回 ${res.statusCode}`, statusCode: res.statusCode })
          return
        }
        try {
          const j = JSON.parse(body)
          resolve({ ok: true, status: j.status, version: j.version, time: j.time })
        } catch {
          resolve({ ok: false, error: 'HEALTH_BAD_BODY', message: '健康检查响应格式异常' })
        }
      })
    })
    req.on('error', (err) => {
      clearTimeout(timer)
      const code = err.message === 'HEALTH_TIMEOUT' ? 'TIMEOUT' : isCertError(err) ? 'CERT_INVALID' : 'UNREACHABLE'
      resolve({ ok: false, error: code, message: errorMessage(err) })
    })
  })
}

/** 错误码 → 设置页可读中文提示 */
function friendlyError(result) {
  const map = {
    URL_INVALID: '服务器地址格式不正确',
    URL_SCHEME: '仅支持 HTTPS 地址（本机调试可用 http://127.0.0.1）',
    URL_HTTP_NOT_ALLOWED: '远程服务器必须使用 HTTPS（本机调试可用 http://127.0.0.1）',
    CERT_INVALID: '服务器证书校验失败（证书不受信或已过期）',
    CERT_TIMEOUT: '连接服务器超时',
    CERT_CONNECT_FAILED: '无法与服务器建立安全连接',
    CERT_MISSING: '服务器未提供证书',
    TIMEOUT: '连接服务器超时',
    UNREACHABLE: '无法连接到服务器（网络不可达或服务未启动）',
    HEALTH_STATUS: '服务器已响应但健康检查未通过',
    HEALTH_BAD_BODY: '服务器健康检查响应格式异常',
  }
  return map[result.error] || result.message || '未知错误'
}

module.exports = { parseUrl, request, probeCertificate, healthCheck, isCertError, friendlyError }

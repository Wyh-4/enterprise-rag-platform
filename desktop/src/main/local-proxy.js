'use strict'
/**
 * 本地代理（桌面端核心通道，仅监听 127.0.0.1 随机端口）
 *
 * 设计（ARCHITECTURE.md §8 + SECURITY.md §3.2 融合实现）：
 *   - 渲染进程加载 http://127.0.0.1:<port>/：web/dist（内嵌界面，离线可打开登录页）；
 *   - 同一 origin 下提供 /__desktop__/*（设置页 + 状态注入脚本 boot.js）；
 *   - /api/* 透明转发到配置的 serverUrl：
 *       · POST /api/auth/login 改写为 /api/auth/device-login 并注入 device_id/device_name（FR-DESK-02）；
 *       · POST /api/auth/register 成功后自动转设备登录（注册即设备绑定）；
 *       · 响应中的真实令牌替换为占位符，真实令牌只留在主进程（页面 XSS 拿不到令牌）；
 *       · 入站 Authorization / refresh_token 中的占位符翻译为真实令牌后转发；
 *       · 上游 401+40103（令牌/设备已撤销）→ 清空本地令牌库并标记 revoked，原样转发 401；
 *   - /api/ws WebSocket 升级管道：占位符换真实令牌、auth 消息改写、双向透传；
 *     上游 close 4403 → 本地同样 4403 关闭（渲染端按 WS-PROTOCOL.md 停止重连并登出）；
 *   - SSE（问答流）响应零缓冲透传，长连接不设超时（WS-PROTOCOL.md §5 SSE 通道）；
 *   - 静态服务带路径穿越防护 + SPA 回退（Vue history 路由）+ CSP；
 *   - 未配置服务器时：/ 302 到设置页，/api 返回 503 中文提示。
 *
 * 本模块不依赖 Electron API（上游访问经 upstream.js 的 Node https，证书 pinning 生效），
 * 便于以纯 Node 脚本做端到端管线自测（scripts/test-proxy.mjs）。
 */
const http = require('node:http')
const fs = require('node:fs')
const path = require('node:path')
const { WebSocketServer, WebSocket } = require('ws')
const upstream = require('./upstream')

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.txt': 'text/plain; charset=utf-8',
  '.webmanifest': 'application/manifest+json; charset=utf-8',
}

const HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'proxy-connection',
])

const CSP =
  "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; " +
  "img-src 'self' data: blob:; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; " +
  "font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"

class LocalProxy {
  /**
   * @param {object} opts
   * @param {object} opts.config  {getServerUrl, getMode}（ConfigStore 或测试桩）
   * @param {object} opts.tokens TokenVault（或测试桩，接口一致）
   * @param {object} opts.trusts CertTrustStore（getCaFor/isTrusted/addTrust）
   * @param {object} opts.state  共享状态对象（主进程健康循环写入，本代理只读/透出）
   * @param {string} opts.appVersion 客户端版本
   * @param {string} opts.distDir   内嵌界面目录（src/renderer）
   * @param {string} opts.assetsDir 桌面自有静态资源目录（src/assets）
   * @param {function} [opts.onRevoked] 检测到 40103/4403 时回调（主进程更新托盘/徽标）
   */
  constructor(opts) {
    this.config = opts.config
    this.tokens = opts.tokens
    this.trusts = opts.trusts
    this.state = opts.state
    this.appVersion = opts.appVersion
    this.distDir = opts.distDir
    this.assetsDir = opts.assetsDir
    this.onRevoked = opts.onRevoked || (() => {})
    this.server = null
    this.wss = null
    this.port = 0
  }

  start() {
    this.server = http.createServer((req, res) => this._handle(req, res))
    this.wss = new WebSocketServer({ noServer: true })
    // SSE/WS 长连接不设超时；headersTimeout 放宽
    this.server.requestTimeout = 0
    this.server.headersTimeout = 0
    this.server.keepAliveTimeout = 0
    this.server.on('upgrade', (req, socket, head) => this._handleUpgrade(req, socket, head))
    this.server.on('clientError', (err, socket) => {
      try {
        socket.end('HTTP/1.1 400 Bad Request\r\n\r\n')
      } catch {
        /* 忽略 */
      }
    })
    return new Promise((resolve, reject) => {
      this.server.once('error', reject)
      this.server.listen(0, '127.0.0.1', () => {
        this.port = this.server.address().port
        resolve(this.port)
      })
    })
  }

  stop() {
    try {
      this.wss?.close()
    } catch {
      /* 忽略 */
    }
    return new Promise((resolve) => {
      if (!this.server) return resolve()
      this.server.close(() => resolve())
      this.server = null
    })
  }

  get url() {
    return `http://127.0.0.1:${this.port}`
  }

  // ---------- 请求分发 ----------
  _handle(req, res) {
    const u = new URL(req.url, 'http://127.0.0.1')
    const p = u.pathname
    try {
      if (p === '/__desktop__/api/status') return this._serveStatus(req, res)
      if (p === '/__desktop__/api/session') return this._serveSession(req, res)
      if (p.startsWith('/__desktop__/')) return this._serveDesktopAsset(req, res, p)
      if (p.startsWith('/api/')) return this._proxyApi(req, res, p, u)
      return this._serveStatic(req, res, p)
    } catch (e) {
      this._fail(res, 500, 'DESKTOP_500', '桌面端内部错误', String((e && e.message) || e))
    }
  }

  // ---------- 静态服务（内嵌 web/dist） ----------
  _serveStatic(req, res, p) {
    if (!this.config.getServerUrl()) {
      res.writeHead(302, { location: '/__desktop__/setup' })
      res.end()
      return
    }
    const rel = p === '/' ? 'index.html' : p.replace(/^\/+/, '')
    const full = path.normalize(path.join(this.distDir, rel))
    if (!full.startsWith(path.normalize(this.distDir + path.sep))) {
      this._fail(res, 404, 'DESKTOP_404', '路径无效')
      return
    }
    let stat
    try {
      stat = fs.statSync(full)
    } catch {
      stat = null
    }
    const isHtml = rel === 'index.html' || rel.endsWith('.html')
    if (stat && stat.isFile()) {
      let content = fs.readFileSync(full)
      if (isHtml) {
        content = this._injectBoot(content)
        res.writeHead(200, {
          'content-type': MIME['.html'],
          'cache-control': 'no-store',
          'content-security-policy': CSP,
        })
        res.end(content)
        return
      }
      res.writeHead(200, {
        'content-type': MIME[path.extname(full).toLowerCase()] || 'application/octet-stream',
        'cache-control': full.includes(`${path.sep}assets${path.sep}`) ? 'public, max-age=31536000, immutable' : 'no-cache',
      })
      res.end(content)
      return
    }
    // SPA 回退（Vue history 路由）
    const index = path.join(this.distDir, 'index.html')
    if (fs.existsSync(index)) {
      const content = this._injectBoot(fs.readFileSync(index))
      res.writeHead(200, {
        'content-type': MIME['.html'],
        'cache-control': 'no-store',
        'content-security-policy': CSP,
      })
      res.end(content)
      return
    }
    this._fail(res, 404, 'DESKTOP_404', '页面不存在')
  }

  /** 向 index.html 注入桌面状态徽标脚本（连接状态指示，窗口内可见） */
  _injectBoot(htmlBuffer) {
    const html = htmlBuffer.toString('utf8')
    if (html.includes('/__desktop__/boot.js')) return htmlBuffer
    const tag = '<script src="/__desktop__/boot.js"></script>'
    return Buffer.from(html.replace('</head>', tag + '</head>'), 'utf8')
  }

  // ---------- 桌面自有静态资源（设置页/boot.js） ----------
  _serveDesktopAsset(req, res, p) {
    const map = {
      '/__desktop__/setup': 'pages/setup.html',
      '/__desktop__/setup.html': 'pages/setup.html',
      '/__desktop__/setup.js': 'pages/setup.js',
      '/__desktop__/boot.js': 'boot.js',
    }
    const rel = map[p]
    if (!rel) {
      this._fail(res, 404, 'DESKTOP_404', '页面不存在')
      return
    }
    const full = path.normalize(path.join(this.assetsDir, rel))
    if (!full.startsWith(path.normalize(this.assetsDir + path.sep))) {
      this._fail(res, 404, 'DESKTOP_404', '路径无效')
      return
    }
    if (!fs.existsSync(full)) {
      this._fail(res, 404, 'DESKTOP_404', '页面不存在')
      return
    }
    res.writeHead(200, {
      'content-type': rel.endsWith('.js') ? MIME['.js'] : MIME['.html'],
      'cache-control': 'no-store',
      'content-security-policy': CSP,
    })
    res.end(fs.readFileSync(full))
  }

  // ---------- 状态端点（boot.js 轮询） ----------
  _serveStatus(req, res) {
    res.writeHead(200, { 'content-type': MIME['.json'], 'cache-control': 'no-store' })
    res.end(
      JSON.stringify({
        configured: !!this.config.getServerUrl(),
        mode: this.config.getMode(),
        serverHost: this._serverHost(),
        appVersion: this.appVersion,
        serverVersion: this.state.serverVersion || null,
        online: !!this.state.online,
        updateAvailable: !!this.state.updateAvailable,
        tokenState: this.state.tokenState || this.tokens.status(),
        deviceName: this.state.deviceName || '',
        safeStorageAvailable: this.state.safeStorageAvailable !== false,
      }),
    )
  }

  /**
   * 会话恢复端点（修复 H1：桌面端重启后 DPAPI 令牌可恢复登录态）
   *   - 主进程重启后令牌保险库从加密存储 reload，但占位符映射是内存态 → 渲染端 localStorage 里
   *     的旧占位符无法翻译，导致 90 天设备令牌每次重启都要重新登录。
   *   - 本端点在有会话时签发一对新占位符（映射到当前真实令牌）；boot.js 以同步 XHR 在应用
   *     bundle（module 脚本为 deferred）执行前调用它并写入 localStorage（kb.auth.v1 结构，
   *     user 由随后 /auth/me 回填），应用因此无需重新登录。
   *   - 占位符本身无价值（只有本地代理能翻译），泄露不构成令牌泄露。
   */
  _serveSession(req, res) {
    const body = {
      configured: !!this.config.getServerUrl(),
      tokenState: this.tokens.status(),
      hasSession: this.tokens.hasSession(),
      session: null,
    }
    if (this.tokens.hasSession()) {
      const ph = this.tokens.issuePlaceholders()
      body.session = { access_token: ph.access_token, refresh_token: ph.refresh_token, expires_in: 1800 }
    }
    res.writeHead(200, { 'content-type': MIME['.json'], 'cache-control': 'no-store' })
    res.end(JSON.stringify(body))
  }

  _serverHost() {
    try {
      return upstream.parseUrl(this.config.getServerUrl()).host
    } catch {
      return ''
    }
  }

  // ---------- /api 代理 ----------
  _proxyApi(req, res, p, u) {
    const serverUrl = this.config.getServerUrl()
    if (!serverUrl) {
      this._fail(res, 503, 'DESKTOP_503', '尚未配置服务器地址，请先在设置页配置')
      return
    }
    const method = (req.method || 'GET').toUpperCase()
    const isLogin = method === 'POST' && p === '/api/auth/login'
    const isRegister = method === 'POST' && p === '/api/auth/register'
    const isRefresh = method === 'POST' && p === '/api/auth/refresh'
    const isLogout = method === 'POST' && p === '/api/auth/logout'

    if (isLogin) return void this._loginAsDevice(req, res)
    if (isRegister) return void this._registerThenDevice(req, res)
    if (isRefresh) return void this._refreshTokens(req, res)
    if (isLogout) return void this._logoutDevice(req, res)
    this._forward(req, res, p + u.search)
  }

  /** 登录改写：POST /api/auth/login → /api/auth/device-login + 设备身份（FR-DESK-02） */
  _loginAsDevice(req, res) {
    this._readBody(req, 64 * 1024)
      .then((body) => {
        let obj
        try {
          obj = JSON.parse(body.toString('utf8'))
        } catch {
          this._fail(res, 400, 'DESKTOP_400', '登录请求格式不正确')
          return
        }
        const { deviceId, deviceName } = this.tokens.ensureIdentity()
        obj.device_id = deviceId
        obj.device_name = deviceName
        this._upstreamJson('/api/auth/device-login', obj, (resp) => this._applyAuthResponse(resp, res))
      })
      .catch(() => this._fail(res, 400, 'DESKTOP_400', '登录请求读取失败'))
  }

  /** 注册即绑定设备：注册成功后用同一口令转设备登录（失败则回退为 web 令牌对） */
  _registerThenDevice(req, res) {
    this._readBody(req, 64 * 1024)
      .then((body) => {
        let obj
        try {
          obj = JSON.parse(body.toString('utf8'))
        } catch {
          this._fail(res, 400, 'DESKTOP_400', '注册请求格式不正确')
          return
        }
        this._upstreamJson('/api/auth/register', obj, (resp) => {
          if (resp.statusCode === 200 && resp.body && resp.body.access_token) {
            this.tokens.setTokens(resp.body.access_token, resp.body.refresh_token)
            // 转设备登录（FR-DESK-02：登录走 device-login）
            this._upstreamJsonRaw('/api/auth/device-login', this._deviceLoginBody(obj), (r2) => {
              if (r2.statusCode === 200 && r2.body && r2.body.access_token) {
                this.tokens.setTokens(r2.body.access_token, r2.body.refresh_token)
              }
              const merged =
                r2.body && r2.body.access_token
                  ? { ...resp.body, access_token: r2.body.access_token, refresh_token: r2.body.refresh_token, device_id: r2.body.device_id }
                  : resp.body
              this._applyAuthResponse({ ...resp, body: merged }, res)
            })
            return
          }
          this._forwardRawResponse(resp, res)
        })
      })
      .catch(() => this._fail(res, 400, 'DESKTOP_400', '注册请求读取失败'))
  }

  _deviceLoginBody(obj) {
    const { deviceId, deviceName } = this.tokens.ensureIdentity()
    return { username: obj.username, password: obj.password, device_id: deviceId, device_name: deviceName }
  }

  /** 刷新令牌：占位符 → 真实 refresh_token，成功后落新令牌对并换新占位符 */
  _refreshTokens(req, res) {
    this._readBody(req, 64 * 1024)
      .then((body) => {
        let obj
        try {
          obj = JSON.parse(body.toString('utf8'))
        } catch {
          this._fail(res, 400, 'DESKTOP_400', '刷新请求格式不正确')
          return
        }
        const real = this.tokens.resolveRefresh(obj.refresh_token)
        if (real) obj.refresh_token = real
        this._upstreamJson('/api/auth/refresh', obj, (resp) => this._applyAuthResponse(resp, res))
      })
      .catch(() => this._fail(res, 400, 'DESKTOP_400', '刷新请求读取失败'))
  }

  /** 登出：占位符 → 真实 refresh_token 转发；无论结果清空本地会话（用户登出意图） */
  _logoutDevice(req, res) {
    this._readBody(req, 64 * 1024)
      .then((body) => {
        let obj
        try {
          obj = JSON.parse(body.toString('utf8'))
        } catch {
          obj = {}
        }
        const real = this.tokens.resolveRefresh(obj.refresh_token)
        if (real) obj.refresh_token = real
        this._upstreamJson('/api/auth/logout', obj, (resp) => {
          this.tokens.clearSession()
          this._forwardRawResponse(resp, res)
        })
      })
      .catch(() => this._fail(res, 400, 'DESKTOP_400', '登出请求读取失败'))
  }

  /** 将上游 AuthResponse 的真实令牌替换为占位符后回给渲染端 */
  _applyAuthResponse(resp, res) {
    if (resp.statusCode === 200 && resp.body && resp.body.access_token) {
      const placeholders = this.tokens.setTokens(resp.body.access_token, resp.body.refresh_token)
      const body = { ...resp.body, access_token: placeholders.access_token, refresh_token: placeholders.refresh_token }
      this._json(res, 200, body)
      return
    }
    this._forwardRawResponse(resp, res)
  }

  /** 通用转发（流式，SSE/上传/下载零缓冲） */
  _forward(req, res, pathAndQuery) {
    const headers = {}
    for (const [k, v] of Object.entries(req.headers || {})) {
      if (HOP_HEADERS.has(k) || k === 'host') continue
      headers[k] = Array.isArray(v) ? v.join(', ') : v
    }
    // 占位符 → 真实 access_token
    if (headers.authorization) {
      const m = /^Bearer\s+(.+)$/i.exec(String(headers.authorization))
      if (m) {
        const real = this.tokens.resolveAccess(m[1])
        if (real) headers.authorization = `Bearer ${real}`
      }
    }
    const serverUrl = this.config.getServerUrl()
    let up
    try {
      up = upstream.request({
        serverUrl,
        method: req.method,
        path: pathAndQuery,
        headers,
        ca: this.trusts.getCaFor(this._hostOf(serverUrl)),
        autoEnd: false, // 请求体由客户端 req 管道写入（含结束）
      })
    } catch (e) {
      this._fail(res, 400, 'DESKTOP_400', upstream.friendlyError({ error: e.message }))
      return
    }
    up.on('response', (uRes) => {
      if (uRes.statusCode === 401) {
        // 401 体很小：缓冲解析错误码，识别 40103（令牌/设备已撤销 → 清本地令牌）
        this._collect(uRes, 64 * 1024).then((buf) => {
          let code = ''
          try {
            code = JSON.parse(buf.toString('utf8')).code || ''
          } catch {
            /* 非 JSON 401 */
          }
          if (code === '40103') {
            this.tokens.markRevoked()
            this.onRevoked()
          }
          res.writeHead(uRes.statusCode, this._filterHeaders(uRes.headers))
          res.end(buf)
        })
        return
      }
      res.writeHead(uRes.statusCode, this._filterHeaders(uRes.headers))
      uRes.pipe(res)
      uRes.on('error', () => {
        try {
          res.destroy()
        } catch {
          /* 忽略 */
        }
      })
    })
    up.on('error', (err) => {
      if (res.headersSent) {
        try {
          res.destroy()
        } catch {
          /* 忽略 */
        }
        return
      }
      const r = { error: upstream.isCertError(err) ? 'CERT_INVALID' : 'UNREACHABLE', message: err.message }
      this._fail(res, 502, 'DESKTOP_502', upstream.friendlyError(r))
    })
    req.on('error', () => {
      try {
        up.destroy()
      } catch {
        /* 忽略 */
      }
    })
    req.pipe(up) // pipe 默认 end:true：客户端请求体结束后结束上游请求
  }

  /** 上游 JSON 请求（小体请求/响应，需要改写时使用） */
  _upstreamJson(path, body, onDone) {
    this._upstreamJsonRaw(path, body, onDone)
  }

  _upstreamJsonRaw(path, body, onDone) {
    const serverUrl = this.config.getServerUrl()
    const headers = {
      'content-type': 'application/json',
      accept: 'application/json',
      'accept-encoding': 'identity',
      'user-agent': 'RAG-KB-Desktop',
    }
    let up
    try {
      up = upstream.request({
        serverUrl,
        method: 'POST',
        path,
        headers,
        body: Buffer.from(JSON.stringify(body), 'utf8'),
        ca: this.trusts.getCaFor(this._hostOf(serverUrl)),
      })
    } catch (e) {
      return onDone({
        statusCode: 0,
        error: { error: e.message },
        headers: {},
        body: null,
        rawBody: Buffer.alloc(0),
      })
    }
    up.on('response', (uRes) => {
      this._collect(uRes, 4 * 1024 * 1024).then((buf) => {
        let parsed = null
        try {
          parsed = JSON.parse(buf.toString('utf8'))
        } catch {
          /* 非 JSON */
        }
        const resp = { statusCode: uRes.statusCode, headers: uRes.headers, body: parsed, rawBody: buf }
        if (uRes.statusCode === 401 && parsed && parsed.code === '40103') {
          this.tokens.markRevoked()
          this.onRevoked()
        }
        onDone(resp)
      })
    })
    up.on('error', (err) => {
      const r = { error: upstream.isCertError(err) ? 'CERT_INVALID' : 'UNREACHABLE', message: err.message }
      onDone({ statusCode: 0, error: r, headers: {}, body: null, rawBody: Buffer.alloc(0) })
    })
  }

  _forwardRawResponse(resp, res) {
    if (resp.statusCode === 0) {
      this._fail(res, 502, 'DESKTOP_502', upstream.friendlyError(resp.error || {}))
      return
    }
    res.writeHead(resp.statusCode, this._filterHeaders(resp.headers || {}))
    if (resp.statusCode === 204) {
      res.end()
      return
    }
    if (resp.body !== null && typeof resp.body === 'object') {
      const buf = Buffer.from(JSON.stringify(resp.body), 'utf8')
      res.setHeader('content-length', String(buf.length))
      res.setHeader('content-type', 'application/json; charset=utf-8')
      res.end(buf)
      return
    }
    res.end(resp.rawBody || Buffer.alloc(0))
  }

  _json(res, status, body) {
    const buf = Buffer.from(JSON.stringify(body), 'utf8')
    res.writeHead(status, {
      'content-type': 'application/json; charset=utf-8',
      'content-length': String(buf.length),
      'cache-control': 'no-store',
    })
    res.end(buf)
  }

  _fail(res, status, code, message, detail) {
    if (!res || res.headersSent || res.destroyed) return
    const body = { code, message, ...(detail ? { detail } : {}) }
    this._json(res, status, body)
  }

  _filterHeaders(headers) {
    const out = {}
    for (const [k, v] of Object.entries(headers || {})) {
      if (HOP_HEADERS.has(k)) continue
      out[k] = v
    }
    return out
  }

  _readBody(req, maxBytes) {
    return new Promise((resolve, reject) => {
      const chunks = []
      let size = 0
      req.on('data', (c) => {
        size += c.length
        if (size > maxBytes) {
          reject(new Error('BODY_TOO_LARGE'))
          req.destroy()
          return
        }
        chunks.push(c)
      })
      req.on('end', () => resolve(Buffer.concat(chunks)))
      req.on('error', reject)
    })
  }

  _collect(res, maxBytes) {
    return new Promise((resolve) => {
      const chunks = []
      let size = 0
      res.on('data', (c) => {
        size += c.length
        if (size <= maxBytes) chunks.push(c)
      })
      res.on('end', () => resolve(Buffer.concat(chunks)))
      res.on('error', () => resolve(Buffer.concat(chunks)))
    })
  }

  _hostOf(serverUrl) {
    try {
      return upstream.parseUrl(serverUrl).hostname
    } catch {
      return ''
    }
  }

  // ---------- WebSocket 管道 ----------
  _handleUpgrade(req, socket, head) {
    let u
    try {
      u = new URL(req.url, 'http://127.0.0.1')
    } catch {
      socket.destroy()
      return
    }
    if (u.pathname !== '/api/ws') {
      socket.destroy()
      return
    }
    const serverUrl = this.config.getServerUrl()
    if (!serverUrl) {
      socket.destroy()
      return
    }
    const ph = u.searchParams.get('token') || ''
    const real = this.tokens.resolveAccess(ph)
    let t
    try {
      t = upstream.parseUrl(serverUrl)
    } catch {
      socket.destroy()
      return
    }
    const wsUrl = `${t.protocol === 'https:' ? 'wss' : 'ws'}://${t.host}/api/ws?token=${encodeURIComponent(real || '')}`
    let up
    try {
      up = new WebSocket(wsUrl, {
        ca: this.trusts.getCaFor(t.hostname),
        rejectUnauthorized: true,
        handshakeTimeout: 10000,
        headers: { 'user-agent': 'RAG-KB-Desktop' },
      })
    } catch {
      socket.destroy()
      return
    }
    up.once('open', () => {
      this.wss.handleUpgrade(req, socket, head, (client) => {
        client.on('message', (data, isBinary) => {
          if (up.readyState !== WebSocket.OPEN) return
          if (isBinary) {
            up.send(data, { binary: true })
            return
          }
          // 改写 auth 消息中的占位符（WS-PROTOCOL.md §1 鉴权消息）
          try {
            const m = JSON.parse(data.toString('utf8'))
            if (m && m.type === 'auth' && m.data && m.data.token) {
              const r = this.tokens.resolveAccess(String(m.data.token))
              if (r) m.data.token = r
            }
            up.send(JSON.stringify(m))
          } catch {
            up.send(data.toString('utf8'))
          }
        })
        up.on('message', (data, isBinary) => {
          try {
            client.send(data, { binary: !!isBinary })
          } catch {
            /* 已关闭 */
          }
        })
        up.on('close', (code) => {
          // 修复 L1：仅 4403（令牌/设备已撤销）标记 revoked；4401（未鉴权）仅透传关闭，
          // 渲染端按 WS-PROTOCOL.md 自行决定重连或登出（误标 revoked 会把有效设备令牌作废）。
          if (code === 4403) {
            this.tokens.markRevoked()
            this.onRevoked()
          }
          try {
            client.close(code || 1000)
          } catch {
            /* 已关闭 */
          }
        })
        up.on('error', () => {
          try {
            client.close(1006)
          } catch {
            /* 已关闭 */
          }
        })
        client.on('close', () => {
          try {
            if (up.readyState === WebSocket.OPEN) up.close(1000)
          } catch {
            /* 已关闭 */
          }
        })
        client.on('error', () => {
          try {
            if (up.readyState === WebSocket.OPEN) up.close(1000)
          } catch {
            /* 已关闭 */
          }
        })
      })
    })
    up.once('error', () => socket.destroy())
    up.once('unexpected-response', () => socket.destroy())
  }
}

module.exports = { LocalProxy }

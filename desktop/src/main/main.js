'use strict'
/**
 * 桌面端主进程入口
 *
 * 职责（ARCHITECTURE.md §8 / FR-DESK-01~05）：
 *   - 单实例锁；开机自启（--hidden 启动时仅驻留托盘）；
 *   - 本地代理（127.0.0.1 随机端口）：内嵌 web/dist + /api 透明转发（令牌注入/设备登录改写）；
 *   - 首次启动/未配置服务器 → 设置页（服务器地址、连接测试、证书指纹信任、加载方式）；
 *   - 设备令牌：safeStorage（Windows DPAPI）加密落盘（见 secure-tokens.js）；
 *   - 证书校验默认严格：远程模式 certificate-error 弹窗按指纹显式信任（本地模式在设置页完成信任）；
 *   - 健康检查循环（20s）：窗口标题/托盘图标/注入徽标三处可见连接状态；顺带版本比较；
 *   - 托盘菜单 + 开机自启开关 + 检查更新；
 *   - IPC 仅接受本地 origin（127.0.0.1:<代理端口> 或 file:// 的桌面自有页面），远程模式页面无权调用。
 */
const path = require('node:path')
const { app, BrowserWindow, ipcMain, dialog, Menu } = require('electron')
const { ConfigStore } = require('./config')
const { TokenVault } = require('./secure-tokens')
const { CertTrustStore } = require('./cert-trust')
const upstream = require('./upstream')
const { LocalProxy } = require('./local-proxy')
const { DesktopTray } = require('./tray')
const { compareVersions } = require('./version')

const HEALTH_INTERVAL_MS = 20000

/** 共享状态（健康循环写入；代理/托盘/设置页读取） */
const state = {
  configured: false,
  mode: 'local',
  serverUrl: '',
  serverHost: '',
  online: false,
  serverVersion: null,
  updateAvailable: false,
  tokenState: 'none',
  deviceName: '',
  autostart: false,
  safeStorageAvailable: false,
  lastHealthError: '',
}

const store = {
  config: null,
  tokens: null,
  trusts: null,
  proxy: null,
  win: null,
  tray: null,
  quitting: false,
  updateNotifiedKey: null,
}

// ---------- 单实例 ----------
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (store.win) {
      if (store.win.isMinimized()) store.win.restore()
      store.win.show()
      store.win.focus()
    }
  })
}

// ---------- 证书校验（远程模式）：默认拒绝，按指纹显式信任（FR-DESK-05） ----------
app.on('certificate-error', (event, webContents, url, error, certificate, callback) => {
  let host = ''
  try {
    host = new URL(url).hostname
  } catch {
    callback(false)
    return
  }
  const fp = String(certificate?.fingerprint256 || '').replace(/:/g, '').toUpperCase()
  if (store.trusts && store.trusts.isTrusted(host, fp)) {
    // 用户已对此指纹显式信任
    event.preventDefault()
    callback(true)
    return
  }
  // 默认拒绝；仅当用户在弹窗中看到指纹后主动选择「信任此服务器」才放行（仅该指纹，不提供全局关闭）
  const choice = dialog.showMessageBoxSync(store.win, {
    type: 'warning',
    title: '证书校验失败',
    message: `与 ${host} 建立安全连接失败：服务器证书不受信`,
    detail:
      `证书指纹（SHA-256）：\n${fp}\n\n` +
      `颁发者：${certificate?.issuerName || '未知'}\n` +
      `有效期：${certificate?.validStart || '未知'} 至 ${certificate?.validExpiry || '未知'}\n\n` +
      '默认已拒绝该连接。仅在确认服务器可信时选择「信任此服务器」；信任仅对该指纹生效，不提供全局关闭证书校验。',
    buttons: ['拒绝连接', '信任此服务器'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  })
  if (choice === 1) {
    store.trusts.addTrust({
      host,
      fingerprint: fp,
      pem: certificate?.data || '',
      subject: certificate?.subjectName || '',
      issuer: certificate?.issuerName || '',
      validFrom: certificate?.validStart || '',
      validTo: certificate?.validExpiry || '',
    })
    event.preventDefault()
    callback(true)
  } else {
    callback(false)
  }
})

// ---------- IPC 安全：仅接受本地 origin ----------
function isTrustedSender(event) {
  const url = event.senderFrame?.url || ''
  if (url.startsWith('file:')) return true
  const port = store.proxy ? store.proxy.port : 0
  return url.startsWith(`http://127.0.0.1:${port}`) || url.startsWith(`http://localhost:${port}`)
}

function registerIpc() {
  const guard = (fn) => (event, ...args) => {
    if (!isTrustedSender(event)) throw new Error('IPC 来源不受信')
    return fn(...args)
  }

  ipcMain.handle('desktop:get-state', guard(() => publicState()))

  ipcMain.handle('desktop:test-server', guard(async (url) => {
    try {
      upstream.parseUrl(url)
    } catch (e) {
      return { ok: false, error: e.message, message: upstream.friendlyError({ error: e.message }) }
    }
    const ca = store.trusts.getCaFor(hostOf(url))
    const r = await upstream.healthCheck(url, ca)
    if (r.ok) return { ok: true, version: r.version, status: r.status }
    const out = { ok: false, error: r.error, message: upstream.friendlyError(r) }
    if (r.error === 'CERT_INVALID') {
      const cert = await upstream.probeCertificate(url)
      out.cert = cert.ok
        ? { fingerprint: cert.fingerprint, subject: cert.subject, issuer: cert.issuer, validFrom: cert.validFrom, validTo: cert.validTo }
        : null
    }
    return out
  }))

  ipcMain.handle('desktop:trust-server', guard(async (url) => {
    const cert = await upstream.probeCertificate(url)
    if (!cert.ok || !cert.fingerprint) {
      return { ok: false, error: cert.error || 'CERT_MISSING', message: '无法获取服务器证书' }
    }
    const host = hostOf(url)
    // M1：保存探测到的完整证书链（叶子→根），getCaFor 以全链作为 ca 锚
    store.trusts.addTrust({
      host,
      fingerprint: cert.fingerprint,
      pemChain: cert.pemChain || (cert.pem ? [cert.pem] : []),
      subject: cert.subject,
      issuer: cert.issuer,
      validFrom: cert.validFrom,
      validTo: cert.validTo,
    })
    // 信任后立即用 pin 重测
    const r = await upstream.healthCheck(url, store.trusts.getCaFor(host))
    return {
      ok: true,
      trusted: true,
      fingerprint: cert.fingerprint,
      subject: cert.subject,
      health: { ok: r.ok, version: r.version, error: r.error, message: r.ok ? '' : upstream.friendlyError(r) },
    }
  }))

  ipcMain.handle('desktop:untrust-server', guard((host) => {
    store.trusts.removeTrust(String(host || ''))
    return publicState()
  }))

  ipcMain.handle('desktop:save-server', guard(async ({ url, mode } = {}) => {
    let clean = String(url || '').trim().replace(/\/+$/, '')
    if (!clean) return { ok: false, error: 'URL_INVALID', message: '请输入服务器地址' }
    if (!/^https?:\/\//i.test(clean)) clean = `https://${clean}`
    try {
      upstream.parseUrl(clean)
    } catch (e) {
      return { ok: false, error: e.message, message: upstream.friendlyError({ error: e.message }) }
    }
    const host = hostOf(clean)
    const r = await upstream.healthCheck(clean, store.trusts.getCaFor(host))
    if (!r.ok) {
      const out = { ok: false, error: r.error, message: upstream.friendlyError(r) }
      if (r.error === 'CERT_INVALID') {
        const cert = await upstream.probeCertificate(clean)
        if (cert.ok) {
          out.cert = { fingerprint: cert.fingerprint, subject: cert.subject, issuer: cert.issuer, validFrom: cert.validFrom, validTo: cert.validTo }
        }
        return out // 证书不受信必须显式信任（FR-DESK-05），不允许绕过
      }
      // 服务器暂时不可达（离线/未部署）也允许保存（FR-DESK-01：不联网也能切换服务器），
      // 连接状态在窗口/托盘持续显示「连接失败」，服务器上线后自动恢复。
      store.config.setServerUrl(clean)
      store.config.setMode(mode === 'remote' ? 'remote' : 'local')
      state.serverUrl = clean
      state.serverHost = host
      await refreshHealthNow()
      return { ok: true, warned: true, message: upstream.friendlyError(r) }
    }
    store.config.setServerUrl(clean)
    store.config.setMode(mode === 'remote' ? 'remote' : 'local')
    state.serverUrl = clean
    state.serverHost = host
    state.serverVersion = r.version || null
    await refreshHealthNow()
    return { ok: true, version: r.version }
  }))

  ipcMain.handle('desktop:switch-mode', guard(({ mode } = {}) => {
    const m = mode === 'remote' ? 'remote' : 'local'
    store.config.setMode(m)
    loadAppTarget()
    return publicState()
  }))

  ipcMain.handle('desktop:enter-app', guard(() => {
    loadAppTarget()
    return publicState()
  }))

  ipcMain.handle('desktop:open-setup', guard(() => {
    if (store.win) {
      store.win.loadURL(`${store.proxy.url}/__desktop__/setup`)
      if (store.win.isMinimized()) store.win.restore()
      store.win.show()
      store.win.focus()
    }
    return publicState()
  }))

  ipcMain.handle('desktop:set-autostart', guard((on) => {
    const enabled = !!on
    try {
      app.setLoginItemSettings({ openAtLogin: enabled, path: process.execPath, args: ['--hidden'] })
    } catch {
      return { ok: false, message: '设置开机自启失败（系统不支持）' }
    }
    store.config.setSetting('autostart', enabled)
    state.autostart = enabled
    store.tray?.refresh()
    return { ok: true, autostart: enabled }
  }))

  ipcMain.handle('desktop:check-update', guard(async () => {
    await refreshHealthNow()
    return versions()
  }))

  ipcMain.handle('desktop:clear-session', guard(() => {
    store.tokens.clearSession()
    state.tokenState = 'none'
    store.tray?.refresh()
    loadAppTarget()
    return publicState()
  }))
}

function hostOf(url) {
  try {
    return upstream.parseUrl(url).hostname
  } catch {
    return ''
  }
}

function versions() {
  return {
    appVersion: app.getVersion(),
    serverVersion: state.serverVersion,
    updateAvailable: state.updateAvailable,
    online: state.online,
  }
}

function publicState() {
  return {
    configured: state.configured,
    mode: state.mode,
    serverUrl: state.serverUrl,
    serverHost: state.serverHost,
    online: state.online,
    serverVersion: state.serverVersion,
    updateAvailable: state.updateAvailable,
    tokenState: state.tokenState,
    deviceName: state.deviceName,
    autostart: state.autostart,
    appVersion: app.getVersion(),
    safeStorageAvailable: state.safeStorageAvailable,
    trusted: store.trusts.publicList(),
    lastHealthError: state.lastHealthError,
  }
}

// ---------- 健康检查 / 连接状态 / 版本检查 ----------
async function refreshHealthNow() {
  const url = store.config.getServerUrl()
  state.configured = !!url
  state.serverUrl = url
  state.serverHost = hostOf(url)
  state.mode = store.config.getMode()
  state.tokenState = store.tokens.status()
  state.deviceName = store.tokens.ensureIdentity().deviceName
  if (!url) {
    state.online = false
    state.serverVersion = null
    state.updateAvailable = false
    state.lastHealthError = ''
  } else {
    const r = await upstream.healthCheck(url, store.trusts.getCaFor(state.serverHost))
    state.online = r.ok
    state.lastHealthError = r.ok ? '' : upstream.friendlyError(r)
    if (r.ok && r.version) {
      state.serverVersion = r.version
      const cmp = compareVersions(r.version, app.getVersion())
      state.updateAvailable = cmp > 0
      if (state.updateAvailable) {
        // 每个「服务器版本」只提示一次，避免反复打扰
        const key = `update:${r.version}`
        if (store.updateNotifiedKey !== key) {
          store.updateNotifiedKey = key
          store.tray?.notify('发现服务器版本更新', `服务器版本 ${r.version} 高于客户端 ${app.getVersion()}，请升级桌面客户端`)
        }
      }
    }
  }
  applyStatusToUi()
}

function applyStatusToUi() {
  store.tray?.refresh()
  if (store.win && !store.win.isDestroyed()) {
    store.win.webContents.send('desktop:status', {
      configured: state.configured,
      online: state.online,
      tokenState: state.tokenState,
      serverVersion: state.serverVersion,
      updateAvailable: state.updateAvailable,
    })
  }
}

function loadAppTarget() {
  if (!store.win) return
  const url = store.config.getServerUrl()
  const mode = store.config.getMode()
  if (mode === 'remote' && url) {
    store.win.loadURL(url)
    return
  }
  store.win.loadURL(url ? `${store.proxy.url}/` : `${store.proxy.url}/__desktop__/setup`)
}

// ---------- 窗口 ----------
function createWindow() {
  const iconFile = path.join(app.getAppPath(), 'build', 'icon.png')
  store.win = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 960,
    minHeight: 640,
    title: '企业知识库桌面端',
    icon: iconFile,
    autoHideMenuBar: true,
    backgroundColor: '#f7f8fa', // L2：与 t15 浅色主题背景一致，避免加载闪黑
    show: false,
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  Menu.setApplicationMenu(null)
  store.win.once('ready-to-show', () => {
    if (!process.argv.includes('--hidden')) store.win.show()
  })
  // 关闭窗口 → 最小化到托盘（退出走托盘菜单）
  store.win.on('close', (e) => {
    if (store.quitting) return
    e.preventDefault()
    store.win.hide()
  })
  loadAppTarget()
}

// ---------- 启动 ----------
app.whenReady().then(async () => {
  // 配置/令牌/信任：均经 safeStorage 加密落盘（config.js 说明）
  store.config = new ConfigStore(path.join(app.getPath('userData'), 'config.json')).load()
  store.tokens = new TokenVault(store.config)
  store.tokens.load()
  store.trusts = new CertTrustStore(store.config)
  store.trusts.load()

  state.safeStorageAvailable = store.config.safeStorageAvailable
  store.tokens.ensureIdentity()

  // 本地代理
  store.proxy = new LocalProxy({
    config: {
      getServerUrl: () => store.config.getServerUrl(),
      getMode: () => store.config.getMode(),
    },
    tokens: store.tokens,
    trusts: store.trusts,
    state,
    appVersion: app.getVersion(),
    distDir: path.join(app.getAppPath(), 'src', 'renderer'),
    assetsDir: path.join(app.getAppPath(), 'src', 'assets'),
    onRevoked: () => {
      state.tokenState = 'revoked'
      applyStatusToUi()
      store.tray?.notify('设备已撤销', '该设备令牌已被管理员撤销，请重新登录')
    },
  })
  await store.proxy.start()

  registerIpc()

  // 托盘（含自启开关）
  store.tray = new DesktopTray({
    state,
    actions: {
      showWindow: () => {
        if (store.win.isMinimized()) store.win.restore()
        store.win.show()
        store.win.focus()
      },
      openSetup: () => {
        store.win.loadURL(`${store.proxy.url}/__desktop__/setup`)
        store.win.show()
      },
      checkUpdate: async () => {
        await refreshHealthNow()
        const v = versions()
        const message = v.updateAvailable
          ? `发现服务器版本更新（${v.serverVersion}），请升级桌面客户端`
          : v.serverVersion
            ? `当前为最新（客户端 ${v.appVersion} / 服务器 ${v.serverVersion}）`
            : v.online
              ? `客户端 ${v.appVersion} / 服务器版本未知`
              : `无法连接服务器（客户端 ${v.appVersion}）`
        dialog.showMessageBox(store.win, { type: 'info', title: '检查更新', message, buttons: ['确定'] })
      },
      toggleAutostart: async (on) => {
        try {
          app.setLoginItemSettings({ openAtLogin: !!on, path: process.execPath, args: ['--hidden'] })
          store.config.setSetting('autostart', !!on)
          state.autostart = !!on
        } catch {
          /* 忽略 */
        }
        store.tray.refresh()
      },
      quit: () => {
        store.quitting = true
        app.quit()
      },
    },
  }).create()

  createWindow()

  // 健康循环：连接状态（窗口/托盘/徽标）+ 版本检查
  await refreshHealthNow()
  setInterval(() => void refreshHealthNow(), HEALTH_INTERVAL_MS)
})

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow()
})

app.on('window-all-closed', () => {
  // 常驻托盘：不随窗口关闭退出（托盘「退出」为唯一退出路径）
})

app.on('before-quit', () => {
  store.quitting = true
})

app.on('will-quit', () => {
  store.tray?.destroy()
})

/**
 * 桌面端启动脚本（由本地代理注入 index.html <head>，先于应用 bundle 执行）
 * 1) 会话恢复（修复 H1）：应用 bundle 为 module 脚本（deferred，文档解析后才执行），
 *    本脚本是 classic 脚本（解析期执行）→ 同步 XHR 拉取 /__desktop__/api/session，
 *    若主进程有会话则把新占位符对写入 localStorage（kb.auth.v1 结构，user 由随后 /auth/me 回填），
 *    桌面端重启后 90 天设备令牌无需重新登录。
 * 2) 连接状态徽标：每 5s 轮询 /__desktop__/api/status，窗口右下角显示服务器连接状态；
 *    点击徽标打开设置页；同时把连接状态写入窗口标题。
 * 浅色主题（与 t15 视觉改版一致）：徽标白底细边框深色文字，状态点绿/红/灰。
 */
;(function () {
  if (window.__RAG_DESKTOP_BOOT__) return
  window.__RAG_DESKTOP_BOOT__ = true

  var STORAGE_KEY = 'kb.auth.v1'

  /** 会话恢复：同步 XHR（本地代理，localhost 毫秒级），必须在应用 bundle 执行前完成 */
  function seedSession() {
    try {
      var xhr = new XMLHttpRequest()
      xhr.open('GET', '/__desktop__/api/session', false)
      xhr.send()
      if (xhr.status === 200) {
        var data = JSON.parse(xhr.responseText)
        if (data && data.hasSession && data.session) {
          var s = data.session
          var expiresIn = s.expires_in || 1800
          localStorage.setItem(
            STORAGE_KEY,
            JSON.stringify({
              access_token: s.access_token,
              refresh_token: s.refresh_token,
              expires_in: expiresIn,
              expires_at: Date.now() + expiresIn * 1000,
              user: null, // 由随后 /auth/me 回填
            }),
          )
        }
      }
    } catch (e) {
      // 无会话/未配置/网络异常：静默跳过，应用正常显示登录页
    }
  }
  seedSession()

  var BASE_TITLE = document.title || '企业知识库桌面端'
  var badge = document.createElement('div')
  badge.id = '__desktop_conn_badge'
  badge.style.cssText =
    'position:fixed;right:16px;bottom:16px;z-index:2147483000;display:flex;align-items:center;gap:8px;' +
    'padding:7px 12px;border-radius:8px;font-size:12px;font-family:"Segoe UI","Microsoft YaHei",sans-serif;' +
    'background:#ffffff;border:1px solid #e5e7eb;color:#111827;cursor:pointer;' +
    'box-shadow:0 1px 3px rgba(16,24,40,.08),0 4px 12px rgba(16,24,40,.06);user-select:none;'
  var dot = document.createElement('span')
  dot.style.cssText = 'width:8px;height:8px;border-radius:50%;background:#9ca3af;flex:none;'
  var label = document.createElement('span')
  label.textContent = '连接状态检测中…'
  badge.appendChild(dot)
  badge.appendChild(label)
  badge.onclick = function () {
    if (window.desktopAPI && window.desktopAPI.openSetup) {
      window.desktopAPI.openSetup()
    } else {
      window.location.reload()
    }
  }

  function apply(status) {
    if (!status) return
    var text
    var color
    var titleSuffix = ''
    if (!status.configured) {
      text = '未配置服务器，点击设置'
      color = '#9ca3af'
      titleSuffix = ' — 未配置服务器'
    } else if (status.tokenState === 'revoked') {
      text = '设备已撤销，请重新登录'
      color = '#ef4444'
      titleSuffix = ' — 设备已撤销'
    } else if (status.online) {
      text = '服务器已连接'
      if (status.updateAvailable) text += ' · 服务器版本更新'
      color = '#22c55e'
      titleSuffix = ' — 已连接'
    } else {
      text = '服务器连接失败，点击设置'
      color = '#ef4444'
      titleSuffix = ' — 连接失败'
    }
    dot.style.background = color
    label.textContent = text
    if (!document.__desktop_title_suffix || document.__desktop_title_suffix !== titleSuffix) {
      document.__desktop_title_suffix = titleSuffix
      document.title = BASE_TITLE + titleSuffix
    }
  }

  function poll() {
    fetch('/__desktop__/api/status', { cache: 'no-store' })
      .then(function (r) { return r.json() })
      .then(apply)
      .catch(function () {
        dot.style.background = '#ef4444'
        label.textContent = '桌面服务异常'
      })
  }

  function mount() {
    if (badge.parentNode) return
    ;(document.body || document.documentElement).appendChild(badge)
  }

  if (document.body) mount()
  else document.addEventListener('DOMContentLoaded', mount)
  poll()
  setInterval(poll, 5000)
})()

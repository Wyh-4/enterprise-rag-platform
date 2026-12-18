/**
 * 服务器配置页逻辑（由 local-proxy 以 /__desktop__/setup.js 提供，遵守 CSP script-src 'self'）
 * 流程：连接测试 →（证书不受信时展示 SHA-256 指纹并显式「信任此服务器」）→ 保存并进入。
 */
;(function () {
  const $ = (id) => document.getElementById(id)
  const api = window.desktopAPI
  let testedUrl = ''
  let testedOk = false

  function setStatus(kind, text) {
    const el = $('status')
    el.className = 'status show ' + kind
    $('statusText').textContent = text
  }
  function hideStatus() {
    $('status').className = 'status'
  }
  function showCert(cert) {
    if (!cert) return
    $('certFp').textContent = cert.fingerprint || ''
    // L3：subject 是证书主题（此前误标「颁发者」），主题与颁发者同时展示
    $('certMeta').textContent =
      '证书主题：' + (cert.subject || '未知') +
      ' ｜ 颁发者：' + (cert.issuer || '未知') +
      ' ｜ 有效期：' + (cert.validFrom || '?') + ' 至 ' + (cert.validTo || '?')
    $('certBox').className = 'cert-box show'
  }
  function hideCert() {
    $('certBox').className = 'cert-box'
  }

  function refreshConnBadge(state) {
    const dot = $('connDot')
    const txt = $('connText')
    if (!state.configured) {
      dot.className = 'dot gray'
      txt.textContent = '未配置'
    } else if (state.tokenState === 'revoked') {
      dot.className = 'dot red'
      txt.textContent = '设备已撤销'
    } else if (state.online) {
      dot.className = 'dot green'
      txt.textContent = '服务器已连接'
    } else {
      dot.className = 'dot red'
      txt.textContent = '连接失败'
    }
  }

  function renderState(state) {
    $('appVersion').textContent = state.appVersion || '-'
    $('deviceName').textContent = state.deviceName || '-'
    $('dpapiState').textContent = state.safeStorageAvailable ? '已启用' : '不可用（令牌仅存内存）'
    $('autostart').checked = !!state.autostart
    $('trustCount').textContent = (state.trusted || []).length
    const list = $('trustList')
    list.innerHTML = ''
    for (const t of state.trusted || []) {
      const li = document.createElement('li')
      const left = document.createElement('div')
      const host = document.createElement('div')
      host.textContent = t.host
      const fp = document.createElement('div')
      fp.className = 'fp'
      fp.textContent = t.fingerprint
      left.appendChild(host)
      left.appendChild(fp)
      const btn = document.createElement('button')
      btn.className = 'ghost'
      btn.textContent = '移除'
      btn.onclick = async () => {
        await api.untrustServer(t.host)
        renderState(await api.getState())
      }
      li.appendChild(left)
      li.appendChild(btn)
      list.appendChild(li)
    }
    if (state.serverUrl) $('serverUrl').value = state.serverUrl
    $('radioLocal').querySelector('input').checked = state.mode !== 'remote'
    $('radioRemote').querySelector('input').checked = state.mode === 'remote'
    $('radioLocal').className = 'radio' + (state.mode !== 'remote' ? ' selected' : '')
    $('radioRemote').className = 'radio' + (state.mode === 'remote' ? ' selected' : '')
    refreshConnBadge(state)
    if (state.tokenState === 'valid' || state.tokenState === 'revoked') $('clearSessionBtn').style.display = ''
  }

  async function doTest() {
    const url = $('serverUrl').value.trim()
    if (!url) {
      setStatus('err', '请输入服务器地址')
      return
    }
    testedUrl = url
    testedOk = false
    hideCert()
    setStatus('info', '正在测试连接…')
    const r = await api.testServer(url)
    if (r.ok) {
      testedOk = true
      setStatus('ok', '连接成功：服务器正常（版本 ' + (r.version || '未知') + '）')
      $('saveBtn').disabled = false
    } else if (r.error === 'CERT_INVALID') {
      testedOk = false
      setStatus('err', r.message || '证书校验失败')
      showCert(r.cert)
      $('saveBtn').disabled = true
    } else {
      testedOk = false
      setStatus('err', r.message || '无法连接到服务器')
      $('saveBtn').disabled = true
    }
  }

  async function doTrust() {
    setStatus('info', '正在信任并重试…')
    const r = await api.trustServer(testedUrl)
    if (r.ok && r.health && r.health.ok) {
      testedOk = true
      hideCert()
      setStatus('ok', '已信任此服务器（指纹已记录），连接成功（版本 ' + (r.health.version || '未知') + '）')
      $('saveBtn').disabled = false
      renderState(await api.getState())
    } else if (r.ok) {
      hideCert()
      setStatus('err', '已记录信任，但连接仍失败：' + (r.health && r.health.message ? r.health.message : '未知原因'))
    } else {
      setStatus('err', r.message || '信任失败')
    }
  }

  async function doSave() {
    const url = $('serverUrl').value.trim()
    if (!url) {
      setStatus('err', '请输入服务器地址')
      return
    }
    const mode = document.querySelector('input[name="mode"]:checked').value
    $('saveBtn').disabled = true
    hideCert()
    setStatus('info', '正在保存配置…')
    const r = await api.saveServer({ url, mode })
    if (r.ok) {
      if (r.warned) setStatus('err', r.message || '服务器暂不可达（配置已保存，服务器上线后自动连接）')
      await api.enterApp()
    } else {
      $('saveBtn').disabled = false
      setStatus('err', r.message || '保存失败')
      if (r.error === 'CERT_INVALID') {
        testedUrl = url
        showCert(r.cert)
      }
    }
  }

  $('testBtn').onclick = doTest
  $('trustBtn').onclick = doTrust
  $('cancelTrustBtn').onclick = () => hideCert()
  $('saveBtn').onclick = doSave
  $('clearSessionBtn').onclick = async () => {
    await api.clearSession()
    renderState(await api.getState())
  }
  $('autostart').onchange = async (e) => {
    await api.setAutostart(e.target.checked)
  }
  $('serverUrl').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') doTest()
  })
  for (const r of document.querySelectorAll('input[name="mode"]')) {
    r.onchange = () => {
      $('radioLocal').className = 'radio' + (r.value === 'local' ? ' selected' : '')
      $('radioRemote').className = 'radio' + (r.value === 'remote' ? ' selected' : '')
    }
  }

  // 初始化 + 状态订阅
  api.getState().then(renderState).catch(() => {})
  if (api.onStatus) api.onStatus(renderState)
})()

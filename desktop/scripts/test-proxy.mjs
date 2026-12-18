/**
 * 桌面端代理管线端到端自测（纯 Node 24，不依赖 Electron 运行时）
 * 覆盖验收关键链路：
 *   1. 静态服务：index.html 注入 boot.js、CSP、SPA 回退、未配置时 302 设置页、503 中文提示
 *   2. 登录改写：/api/auth/login → /api/auth/device-login + device_id/device_name；响应令牌为占位符；
 *      真实令牌仅存主进程内存（验收：令牌不落明文——渲染端只见占位符）
 *   3. Authorization/refresh_token 占位符 ↔ 真实令牌双向翻译
 *   4. SSE 流式问答零缓冲透传（meta/delta/sources/done）
 *   5. WS 管道：查询参数与 auth 消息令牌改写、auth_ok/ping→pong 透传
 *   6. 撤销：REST 401(40103) 与 WS close 4403 两条路径均清空本地令牌并标记 revoked
 *   7. 登出清空会话；注册自动转设备登录
 *   8. 证书策略：自签名默认拒绝（CERT_INVALID）→ 探测指纹 → pin 后放行；代理链路同规则；
 *      公网 http 地址被拒绝（强制 HTTPS）
 * 运行：node scripts/test-proxy.mjs（需先 npm install，依赖 ws/selfsigned）
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { LocalProxy } from '../src/main/local-proxy.js'
import { TokenVault } from '../src/main/secure-tokens.js'
import { CertTrustStore } from '../src/main/cert-trust.js'
import upstream from '../src/main/upstream.js'
import { compareVersions } from '../src/main/version.js'
import { startFakeServer, hits, setRevokeToken } from './dev-e2e-server.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ASSETS_DIR = path.join(__dirname, '..', 'src', 'assets')

/**
 * 内存配置桩（模拟 ConfigStore 的加密持久化语义：跨实例存活，修复 H1 的重启用例用）
 * 真实实现经 safeStorage（DPAPI）加密；测试只验证「重启后令牌可恢复」的语义。
 */
class MemConfig {
  constructor() {
    this.store = new Map()
    this.url = ''
  }
  getEncrypted(key) {
    return this.store.get(key)
  }
  setEncrypted(key, value) {
    this.store.set(key, value)
  }
  deleteEncrypted(key) {
    this.store.delete(key)
  }
  getSetting(key, def) {
    return def
  }
  setSetting() {}
  getServerUrl() {
    return this.url
  }
  setServerUrl(u) {
    this.url = u
  }
  getMode() {
    return 'local'
  }
  setMode() {}
}

const failures = []
let passed = 0
function assert(cond, name, extra) {
  if (cond) {
    passed += 1
    console.log('  ✓ ' + name)
  } else {
    failures.push(name + (extra ? '  [' + extra + ']' : ''))
    console.error('  ✗ ' + name + (extra ? '  [' + extra + ']' : ''))
  }
}

function makeDist() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rag-desktop-dist-'))
  fs.writeFileSync(
    path.join(dir, 'index.html'),
    '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"/><title>企业知识库平台</title></head><body><div id="app"></div></body></html>',
  )
  fs.mkdirSync(path.join(dir, 'assets'))
  fs.writeFileSync(path.join(dir, 'assets', 'app.js'), 'window.__app=1;')
  return dir
}

function newProxy({ serverUrl, distDir, onRevoked, vault: vaultOverride } = {}) {
  const vault = vaultOverride || new TokenVault(null, { noPersist: true })
  const trusts = new CertTrustStore(null, { noPersist: true })
  const proxy = new LocalProxy({
    config: { getServerUrl: () => serverUrl || '', getMode: () => 'local' },
    tokens: vault,
    trusts,
    state: {},
    appVersion: '1.0.0',
    distDir,
    assetsDir: ASSETS_DIR,
    onRevoked: onRevoked || (() => {}),
  })
  return { proxy, vault, trusts }
}

function wsOpen(url, ms) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url)
    // 消息统一入队 + 等待者分发，避免 open 与首条消息（auth_ok）之间的竞态
    ws.__queue = []
    ws.__waiters = []
    ws.onmessage = (ev) => {
      ws.__queue.push(ev.data)
      ws.__waiters = ws.__waiters.filter((w) => !w.tryResolve())
    }
    const timer = setTimeout(() => {
      try {
        ws.close()
      } catch {
        /* 忽略 */
      }
      reject(new Error('WS 连接超时'))
    }, ms)
    ws.onopen = () => {
      clearTimeout(timer)
      resolve(ws)
    }
    ws.onerror = () => {
      clearTimeout(timer)
      reject(new Error('WS 连接失败'))
    }
  })
}

function nextMessage(ws, type, ms) {
  return new Promise((resolve, reject) => {
    let settled = false
    const waiter = {
      tryResolve: () => {
        for (let i = 0; i < ws.__queue.length; i++) {
          let m = null
          try {
            m = JSON.parse(ws.__queue[i])
          } catch {
            continue
          }
          if (m && m.type === type) {
            ws.__queue.splice(i, 1)
            if (!settled) {
              settled = true
              clearTimeout(timer)
              resolve(m)
            }
            return true
          }
        }
        return false
      },
    }
    const timer = setTimeout(() => {
      ws.__waiters = ws.__waiters.filter((w) => w !== waiter)
      if (!settled) {
        settled = true
        try {
          ws.close()
        } catch {
          /* 忽略 */
        }
        reject(new Error(`等待消息 ${type} 超时`))
      }
    }, ms)
    ws.__waiters.push(waiter)
    waiter.tryResolve()
  })
}

function nextClose(ws, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('等待 WS 关闭超时')), ms)
    ws.onclose = (ev) => {
      clearTimeout(timer)
      resolve(ev)
    }
  })
}

async function main() {
  const fake = await startFakeServer()
  const dist = makeDist()
  const before = () => hits.length

  console.log('\n[A] 未配置服务器行为')
  {
    const { proxy } = newProxy({ distDir: dist })
    await proxy.start()
    const r1 = await fetch(proxy.url + '/', { redirect: 'manual' })
    assert(r1.status === 302 && r1.headers.get('location') === '/__desktop__/setup', '未配置时 / 302 到设置页', `status=${r1.status}`)
    const r2 = await fetch(proxy.url + '/api/health')
    assert(r2.status === 503 && (await r2.json()).code === 'DESKTOP_503', '/api 未配置返回 503 中文提示')
    const r3 = await fetch(proxy.url + '/__desktop__/setup')
    assert(r3.status === 200 && (await r3.text()).includes('服务器地址'), '设置页可访问')
    const r3b = await fetch(proxy.url + '/__desktop__/setup.js')
    assert(r3b.status === 200 && (await r3b.text()).includes('doTrust'), '设置页脚本可访问（CSP 外部脚本）')
    const r4 = await fetch(proxy.url + '/__desktop__/boot.js')
    assert(r4.status === 200, 'boot.js 可访问')
    const r5 = await fetch(proxy.url + '/__desktop__/api/status')
    const st = await r5.json()
    assert(r5.status === 200 && st.configured === false && st.tokenState === 'none', '状态端点返回未配置')
    await proxy.stop()
  }

  console.log('\n[B] 静态服务与注入（已配置）')
  const httpUrl = `http://127.0.0.1:${fake.ports.http}`
  let revokedCb = 0
  const mainCtx = newProxy({ serverUrl: httpUrl, distDir: dist, onRevoked: () => revokedCb++ })
  const { proxy, vault } = mainCtx
  await proxy.start()
  const base = proxy.url
  {
    const r = await fetch(base + '/')
    const html = await r.text()
    assert(r.status === 200 && html.includes('/__desktop__/boot.js'), 'index.html 已注入 boot.js 脚本')
    assert(!!r.headers.get('content-security-policy'), 'CSP 头存在')
    const r2 = await fetch(base + '/kb')
    assert(r2.status === 200 && (await r2.text()).includes('/__desktop__/boot.js'), 'SPA 回退（history 路由）')
    const r3 = await fetch(base + '/assets/app.js')
    assert(r3.status === 200, '静态资源可用')
  }

  console.log('\n[C] 设备登录改写与占位令牌')
  let mark = before()
  const loginRes = await fetch(base + '/api/auth/login', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ username: 'alice', password: 'pw-123' }),
  })
  const auth = await loginRes.json()
  assert(loginRes.status === 200 && auth.access_token && auth.refresh_token, '登录 200 且返回令牌对')
  assert(auth.access_token.startsWith('dk-') && auth.refresh_token.startsWith('dk-'), '响应令牌为占位符（dk- 前缀）')
  assert(!JSON.stringify(auth).includes('S.AT.'), '响应体中不含真实令牌（页面拿不到）')
  const dl = hits.slice(mark).find((h) => h.path === '/api/auth/device-login')
  assert(!!dl, '上游收到 device-login（登录已改写）')
  assert(dl && dl.body && dl.body.username === 'alice' && !!dl.body.device_id && !!dl.body.device_name, 'device-login 携带设备身份')
  assert(!hits.slice(mark).some((h) => h.path === '/api/auth/login'), '未调用普通 login 端点')
  assert(vault.hasSession() && vault.state.access === 'S.AT.1', '真实令牌仅存主进程内存')
  assert(vault.ensureIdentity().deviceId === dl.body.device_id, 'device_id 持久稳定')

  console.log('\n[D] Authorization 翻译 / SSE / WS')
  {
    const me = await fetch(base + '/api/auth/me', { headers: { authorization: 'Bearer ' + auth.access_token } })
    assert(me.status === 200 && (await me.json()).username === 'alice', '占位符 Authorization 翻译后 /auth/me 成功')
    const meHit = hits.slice(mark).filter((h) => h.path === '/api/auth/me').pop()
    assert(meHit && meHit.auth === 'S.AT.1', '上游收到真实 access_token')

    const chat = await fetch(base + '/api/kb/1/chat', {
      method: 'POST',
      headers: { 'content-type': 'application/json', authorization: 'Bearer ' + auth.access_token },
      body: JSON.stringify({ question: '你好', stream: true }),
    })
    const sse = await chat.text()
    assert(
      chat.status === 200 &&
        sse.includes('event: meta') &&
        sse.includes('"你好"') &&
        sse.includes('"流式回答。"') &&
        sse.includes('event: sources') &&
        sse.includes('event: done'),
      'SSE 流式问答透传完整（meta/delta/sources/done）',
      `status=${chat.status} len=${sse.length}`,
    )

    const ws = await wsOpen(base.replace('http', 'ws') + '/api/ws?token=' + auth.access_token, 4000)
    const okMsg = nextMessage(ws, 'auth_ok', 4000)
    ws.send(JSON.stringify({ type: 'auth', data: { token: auth.access_token } }))
    ws.send(JSON.stringify({ type: 'ping', data: {} }))
    const pong = await nextMessage(ws, 'pong', 4000)
    assert(!!(await okMsg) && !!pong, 'WS：auth_ok + 心跳 pong 透传')
    const wsUp = hits.slice(mark).filter((h) => h.path === '/api/ws' && h.method === 'UPGRADE').pop()
    assert(wsUp && wsUp.auth === 'S.AT.1', '上游 WS 查询参数已换真实令牌')
    const wsAuthMsg = hits.slice(mark).filter((h) => h.path === '/api/ws' && h.method === 'MSG' && h.body && h.body.type === 'auth').pop()
    assert(wsAuthMsg && wsAuthMsg.body.data.token === 'S.AT.1', 'WS auth 消息中占位符已改写')
    ws.close(1000)

    const ref = await fetch(base + '/api/auth/refresh', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ refresh_token: auth.refresh_token }),
    })
    const auth2 = await ref.json()
    assert(ref.status === 200 && auth2.access_token.startsWith('dk-'), '刷新返回新占位符')
    assert(vault.state.access === 'S.AT.2' && vault.state.refresh === 'S.RT.device.2', '刷新后主进程持有新真实令牌对')
    assert(vault.resolveAccess(auth.access_token) === 'S.AT.1', '旧占位符仍映射旧令牌（宽限）')
  }

  console.log('\n[E] 撤销与登出（40103 / 4403）')
  {
    // REST 路径：服务端撤销 → 下一次任意请求 401(40103)
    const loginRes2 = await fetch(base + '/api/auth/login', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ username: 'alice', password: 'pw-123' }),
    })
    const auth3 = await loginRes2.json()
    assert(vault.state.access === 'S.AT.3', '重新登录获得新令牌对')
    setRevokeToken('S.AT.3')
    const me = await fetch(base + '/api/auth/me', { headers: { authorization: 'Bearer ' + auth3.access_token } })
    const env = await me.json()
    assert(me.status === 401 && env.code === '40103', '撤销后 REST 返回 401(40103)')
    assert(vault.status() === 'revoked' && revokedCb === 1, '本地令牌库标记 revoked 并回调主进程')
    setRevokeToken(null)

    // WS 路径：重登后服务端撤销 → 上游 close 4403 → 本地 4403 + revoked
    const loginRes3 = await fetch(base + '/api/auth/login', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ username: 'alice', password: 'pw-123' }),
    })
    const auth4 = await loginRes3.json()
    assert(vault.status() === 'valid' && vault.state.access === 'S.AT.4', '重登恢复会话')
    setRevokeToken('S.AT.4')
    const ws2 = await wsOpen(base.replace('http', 'ws') + '/api/ws?token=' + auth4.access_token, 4000)
    const closeEv = await nextClose(ws2, 4000)
    assert(closeEv.code === 4403, '撤销后 WS 以 4403 关闭（渲染端据此登出）', `code=${closeEv.code}`)
    assert(vault.status() === 'revoked', 'WS 4403 同样标记 revoked')
    setRevokeToken(null)

    // L1 修复：4401（未鉴权）仅透传关闭，不得误标 revoked —— 无会话令牌的独立代理实例
    let cb4401 = 0
    const ctx4401 = newProxy({ serverUrl: httpUrl, distDir: dist, onRevoked: () => cb4401++ })
    await ctx4401.proxy.start()
    const ws3 = await wsOpen(ctx4401.proxy.url.replace('http', 'ws') + '/api/ws?token=dk-unmapped-4401', 4000)
    const closeEv3 = await nextClose(ws3, 4000)
    assert(closeEv3.code === 4401, '未鉴权 WS 以 4401 关闭（透传）', `code=${closeEv3.code}`)
    assert(ctx4401.vault.status() === 'none' && cb4401 === 0, '4401 不标记 revoked（仅 4403/40103 标记）')
    await ctx4401.proxy.stop()

    // 登出
    const loginRes4 = await fetch(base + '/api/auth/login', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ username: 'alice', password: 'pw-123' }),
    })
    const auth5 = await loginRes4.json()
    const out = await fetch(base + '/api/auth/logout', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ refresh_token: auth5.refresh_token }),
    })
    assert(out.status === 204, '登出 204')
    assert(!vault.hasSession() && vault.status() === 'none', '登出后本地会话清空')
    const outHit = hits.filter((h) => h.path === '/api/auth/logout').pop()
    assert(outHit && outHit.body.refresh_token.startsWith('S.RT.'), '登出时上游收到真实 refresh_token')
  }

  console.log('\n[F] 注册即设备绑定')
  {
    mark = before()
    const reg = await fetch(base + '/api/auth/register', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ username: 'bob', password: 'pw-456-789' }),
    })
    const regAuth = await reg.json()
    assert(reg.status === 200 && regAuth.access_token.startsWith('dk-'), '注册成功且令牌为占位符')
    assert(hits.slice(mark).some((h) => h.path === '/api/auth/register'), '上游收到注册请求')
    assert(hits.slice(mark).some((h) => h.path === '/api/auth/device-login'), '注册后自动转设备登录')
    assert(vault.hasSession(), '注册后会话就绪')
  }

  await proxy.stop()

  console.log('\n[I] 重启恢复（H1）：DPAPI 令牌跨重启可用')
  {
    const cfg = new MemConfig()
    // 第一次「运行」：登录 → 令牌持久化（模拟 DPAPI 加密落盘）
    const vault1 = new TokenVault(cfg)
    vault1.load()
    const ctx1 = newProxy({ serverUrl: httpUrl, distDir: dist, vault: vault1 })
    await ctx1.proxy.start()
    const loginA = await fetch(ctx1.proxy.url + '/api/auth/login', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ username: 'alice', password: 'pw-123' }),
    })
    const authA = await loginA.json()
    assert(vault1.hasSession() && cfg.store.has('tokens'), '登录后令牌已持久化（模拟 DPAPI 落盘）')
    const realA = vault1.state.access
    await ctx1.proxy.stop()

    // 模拟重启：全新 TokenVault + LocalProxy，从持久化配置 load()
    const vault2 = new TokenVault(cfg)
    vault2.load()
    assert(vault2.hasSession() && vault2.state.access === realA, '重启后 load() 恢复会话（真实令牌未丢）')
    const ctx2 = newProxy({ serverUrl: httpUrl, distDir: dist, vault: vault2 })
    await ctx2.proxy.start()

    // 新端点：预发占位符对（boot.js 用它写入 localStorage）
    const s = await fetch(ctx2.proxy.url + '/__desktop__/api/session')
    const sess = await s.json()
    assert(
      s.status === 200 && sess.hasSession === true && sess.session && sess.session.access_token.startsWith('dk-'),
      'session 端点签发新占位符对',
    )
    const meSeeded = await fetch(ctx2.proxy.url + '/api/auth/me', {
      headers: { authorization: 'Bearer ' + sess.session.access_token },
    })
    assert(meSeeded.status === 200 && (await meSeeded.json()).username === 'alice', '种子占位符可直接鉴权（/auth/me）')

    // 旧占位符（重启前签发，内存映射已丢失）经回退仍可翻译
    const meOld = await fetch(ctx2.proxy.url + '/api/auth/me', {
      headers: { authorization: 'Bearer ' + authA.access_token },
    })
    assert(meOld.status === 200, '重启前旧占位符经回退仍可翻译（H1 可选加固）')

    // 从未签发的 dk- 占位符：有会话时回退为当前真实令牌
    const meStale = await fetch(ctx2.proxy.url + '/api/auth/me', {
      headers: { authorization: 'Bearer dk-stale-never-issued' },
    })
    assert(meStale.status === 200, '无法解析的 dk- 占位符回退为当前会话令牌')
    await ctx2.proxy.stop()

    // 无会话时不回退（安全边界）
    const vault3 = new TokenVault(null, { noPersist: true })
    const ctx3 = newProxy({ serverUrl: httpUrl, distDir: dist, vault: vault3 })
    await ctx3.proxy.start()
    const meEmpty = await fetch(ctx3.proxy.url + '/api/auth/me', {
      headers: { authorization: 'Bearer dk-stale-never-issued' },
    })
    assert(meEmpty.status === 401, '无会话时未知占位符不回退（安全边界）')
    const s2 = await fetch(ctx3.proxy.url + '/__desktop__/api/session')
    const sess2 = await s2.json()
    assert(sess2.hasSession === false && sess2.session === null, '无会话时 session 端点返回空')
    await ctx3.proxy.stop()
  }

  console.log('\n[G] 证书策略：默认拒绝自签名 → 指纹 pin 后放行')
  {
    const httpsUrl = `https://127.0.0.1:${fake.ports.https}`
    const h1 = await upstream.healthCheck(httpsUrl, [])
    assert(!h1.ok && h1.error === 'CERT_INVALID', '自签名 HTTPS 默认拒绝（CERT_INVALID）', `error=${h1.error}`)
    const cert = await upstream.probeCertificate(httpsUrl)
    assert(cert.ok && !!cert.fingerprint && !!cert.pem, '证书探测返回 SHA-256 指纹与 PEM')
    const h2 = await upstream.healthCheck(httpsUrl, [cert.pem])
    assert(h2.ok && h2.status === 'ok', '按指纹 pin 后健康检查成功')

    // 代理链路：有 pin → 转发成功；无 pin → 502 拒绝
    const ctxOk = newProxy({ serverUrl: httpsUrl, distDir: dist })
    ctxOk.trusts.addTrust({ host: '127.0.0.1', fingerprint: cert.fingerprint, pem: cert.pem, subject: cert.subject })
    await ctxOk.proxy.start()
    const r1 = await fetch(ctxOk.proxy.url + '/api/health')
    assert(r1.status === 200 && (await r1.json()).status === 'ok', 'HTTPS 上游（pin 信任）代理转发成功')
    await ctxOk.proxy.stop()

    const ctxBad = newProxy({ serverUrl: httpsUrl, distDir: dist })
    await ctxBad.proxy.start()
    const r2 = await fetch(ctxBad.proxy.url + '/api/health')
    const env2 = await r2.json()
    assert(r2.status === 502 && env2.code === 'DESKTOP_502', '无 pin 的自签名上游经代理被拒绝（502）', `code=${env2.code}`)
    await ctxBad.proxy.stop()

    // M1：CA 根签发叶子链（覆盖 Caddy 自签/内部 CA 场景）
    const chainUrl = `https://127.0.0.1:${fake.ports.httpsChain}`
    const h3 = await upstream.healthCheck(chainUrl, [])
    assert(!h3.ok && h3.error === 'CERT_INVALID', '链式证书（非公共 CA）默认拒绝', `error=${h3.error}`)
    const probe = await upstream.probeCertificate(chainUrl)
    assert(
      probe.ok && !!probe.fingerprint && Array.isArray(probe.pemChain) && probe.pemChain.length >= 2,
      '证书探测返回完整链（叶子+根）',
      `chainLen=${probe.pemChain && probe.pemChain.length}`,
    )
    const rootPem = probe.pemChain[probe.pemChain.length - 1]
    const h4 = await upstream.healthCheck(chainUrl, [rootPem])
    assert(h4.ok && h4.status === 'ok', '仅根证书 pin 即可通过校验（M1：至少含根）')
    const h5 = await upstream.healthCheck(chainUrl, probe.pemChain)
    assert(h5.ok, '全链 pin 通过校验')
    const ctxChain = newProxy({ serverUrl: chainUrl, distDir: dist })
    ctxChain.trusts.addTrust({ host: '127.0.0.1', fingerprint: probe.fingerprint, pemChain: probe.pemChain, subject: probe.subject })
    await ctxChain.proxy.start()
    const r3 = await fetch(ctxChain.proxy.url + '/api/health')
    assert(r3.status === 200 && (await r3.json()).status === 'ok', 'HTTPS 链式上游（全链 pin 信任）代理转发成功')
    assert(ctxChain.trusts.getCaFor('127.0.0.1').length >= 2, 'getCaFor 返回全链作为 ca 锚')
    await ctxChain.proxy.stop()
  }

  console.log('\n[H] URL 策略与版本比较')
  {
    let threw = false
    try {
      upstream.parseUrl('http://192.168.1.10:8000')
    } catch {
      threw = true
    }
    assert(threw, '公网 http 地址被拒绝（强制 HTTPS）')
    threw = false
    try {
      upstream.parseUrl('https://example.com')
    } catch {
      threw = true
    }
    assert(!threw, 'https 地址合法')
    assert(
      compareVersions('1.1.0', '1.0.0') === 1 && compareVersions('1.0.0', '1.0.0') === 0 && compareVersions('0.9.9', '1.0.0') === -1,
      '版本比较语义正确',
    )
  }

  fake.httpServer.close()
  fake.httpsServer.close()
  fake.httpsChainServer.close()
  fs.rmSync(dist, { recursive: true, force: true })

  console.log(`\n结果：${passed} 通过，${failures.length} 失败`)
  if (failures.length > 0) {
    console.error('失败项：')
    for (const f of failures) console.error('  - ' + f)
    process.exit(1)
  }
}

main().catch((e) => {
  console.error('测试异常：', e)
  process.exit(1)
})

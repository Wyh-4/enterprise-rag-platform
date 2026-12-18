/**
 * 本地联调/自测用仿真服务端（仅开发用，不随应用打包）
 * 按 api.yaml 形态实现最小端点集，供 scripts/test-proxy.mjs 做桌面端代理管线端到端验证：
 *   - HTTP  : 127.0.0.1:18080（普通）
 *   - HTTPS : 127.0.0.1:18443（自签名证书，验证「默认拒绝自签名 + 指纹信任后放行」链路）
 *   - HTTPS : 127.0.0.1:18444（CA 根签发叶子证书链，验证 M1 全链 pin：默认拒绝 → 仅根 pin → 全链 pin）
 * 记录每次请求（路径/方法/请求体/Authorization），供断言。
 */
import http from 'node:http'
import https from 'node:https'
import forge from 'node-forge'
import selfsigned from 'selfsigned'
import { WebSocketServer, WebSocket } from 'ws'

const HTTP_PORT = 18080
const HTTPS_PORT = 18443
const HTTPS_CHAIN_PORT = 18444

export const hits = [] // {path, method, body, auth}
export let revokeToken = null // 命中该令牌的请求返回 401(40103)
export function setRevokeToken(t) {
  revokeToken = t
}

let tokenSeq = 0
const makeTokens = (kind) => {
  tokenSeq += 1
  return { access_token: `S.AT.${tokenSeq}`, refresh_token: `S.RT.${kind}.${tokenSeq}` }
}

const user = {
  id: 1,
  username: 'alice',
  role: 'admin',
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  last_login_at: null,
}

function json(res, status, body) {
  const buf = Buffer.from(JSON.stringify(body), 'utf8')
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'content-length': String(buf.length) })
  res.end(buf)
}

function readBody(req) {
  return new Promise((resolve) => {
    const chunks = []
    req.on('data', (c) => chunks.push(c))
    req.on('end', () => resolve(Buffer.concat(chunks)))
  })
}

function authHeader(req) {
  const h = String(req.headers.authorization || '')
  const m = /^Bearer\s+(.+)$/i.exec(h)
  return m ? m[1] : null
}

async function handle(req, res, proto) {
  const u = new URL(req.url, `http://x`)
  const method = (req.method || 'GET').toUpperCase()
  const body = method === 'GET' ? null : JSON.parse((await readBody(req)).toString('utf8') || 'null')
  hits.push({ path: u.pathname, method, body, auth: authHeader(req), proto })

  if (u.pathname === '/api/health' && method === 'GET') {
    return json(res, 200, { status: 'ok', version: '1.0.0', time: new Date().toISOString() })
  }
  if (u.pathname === '/api/auth/device-login' && method === 'POST') {
    const t = makeTokens('device')
    return json(res, 200, { ...t, token_type: 'bearer', expires_in: 1800, user, device_id: body?.device_id || null })
  }
  if (u.pathname === '/api/auth/login' && method === 'POST') {
    const t = makeTokens('web')
    return json(res, 200, { ...t, token_type: 'bearer', expires_in: 1800, user })
  }
  if (u.pathname === '/api/auth/register' && method === 'POST') {
    const t = makeTokens('web')
    return json(res, 200, { ...t, token_type: 'bearer', expires_in: 1800, user })
  }
  if (u.pathname === '/api/auth/refresh' && method === 'POST') {
    return json(res, 200, { ...makeTokens('device'), token_type: 'bearer', expires_in: 1800, user })
  }
  if (u.pathname === '/api/auth/logout' && method === 'POST') {
    res.writeHead(204)
    return res.end()
  }
  if (u.pathname === '/api/auth/me' && method === 'GET') {
    const tok = authHeader(req)
    if (tok && revokeToken && tok === revokeToken) {
      return json(res, 401, { code: '40103', message: '令牌或设备已撤销' })
    }
    if (!tok || !/^S\.AT\./.test(tok)) return json(res, 401, { code: '40101', message: '未提供令牌' })
    return json(res, 200, user)
  }
  if (u.pathname === '/api/kb' && method === 'GET') {
    return json(res, 200, { items: [], total: 0 })
  }
  if (u.pathname === '/api/kb/1/chat' && method === 'POST') {
    res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8', 'cache-control': 'no-cache' })
    const send = (event, data) => res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    send('meta', { conversation_id: 1, kb_id: 1 })
    send('delta', { text: '你好' })
    await new Promise((r) => setTimeout(r, 30))
    send('delta', { text: '，这是' })
    await new Promise((r) => setTimeout(r, 30))
    send('delta', { text: '流式回答。' })
    send('sources', { sources: [{ chunk_id: 1, doc_id: 1, doc_title: '产品手册.pdf', score: 0.91, snippet: '…' }] })
    send('done', { message_id: 11, no_hit: false })
    return res.end()
  }
  json(res, 404, { code: '40401', message: '资源不存在' })
}

function attachWs(server, proto) {
  const wss = new WebSocketServer({ server, path: '/api/ws' })
  wss.on('connection', (ws, req) => {
    const u = new URL(req.url, 'http://x')
    const tok = u.searchParams.get('token') || ''
    hits.push({ path: '/api/ws', method: 'UPGRADE', body: { token: tok }, auth: tok, proto })
    if (revokeToken && tok === revokeToken) {
      ws.close(4403, 'revoked')
      return
    }
    if (!tok) {
      ws.send(JSON.stringify({ type: 'auth_fail', data: { reason: 'no token' }, ts: new Date().toISOString() }))
      ws.close(4401)
      return
    }
    ws.send(JSON.stringify({ type: 'auth_ok', data: { user_id: 1, role: 'admin', server_time: new Date().toISOString() }, ts: new Date().toISOString() }))
    ws.on('message', (data) => {
      try {
        const m = JSON.parse(data.toString('utf8'))
        hits.push({ path: '/api/ws', method: 'MSG', body: m, proto })
        if (m && m.type === 'ping') {
          ws.send(JSON.stringify({ type: 'pong', data: { server_time: new Date().toISOString() }, ts: new Date().toISOString() }))
        }
      } catch {
        /* 忽略 */
      }
    })
  })
}

/** 用 node-forge 生成「测试根 CA + 其签发的 localhost 叶子」证书链（M1 用例夹具） */
function generateCaSignedChain() {
  const pki = forge.pki
  const now = Date.now()

  // 根 CA（自签）
  const caKeys = pki.rsa.generateKeyPair(2048)
  const caCert = pki.createCertificate()
  caCert.publicKey = caKeys.publicKey
  caCert.serialNumber = '01'
  caCert.validity.notBefore = new Date(now - 86400000)
  caCert.validity.notAfter = new Date(now + 365 * 86400000)
  caCert.setSubject([{ name: 'commonName', value: 'Test Root CA' }])
  caCert.setIssuer([{ name: 'commonName', value: 'Test Root CA' }])
  caCert.setExtensions([
    { name: 'basicConstraints', cA: true, critical: true },
    { name: 'keyUsage', keyCertSign: true, cRLSign: true, digitalSignature: true, critical: true },
  ])
  caCert.sign(caKeys.privateKey, forge.md.sha256.create())
  const caPem = pki.certificateToPem(caCert)

  // 叶子（由根 CA 签发，SAN 覆盖 localhost 与 127.0.0.1）
  const leafKeys = pki.rsa.generateKeyPair(2048)
  const leaf = pki.createCertificate()
  leaf.publicKey = leafKeys.publicKey
  leaf.serialNumber = '02'
  leaf.validity.notBefore = new Date(now - 86400000)
  leaf.validity.notAfter = new Date(now + 365 * 86400000)
  leaf.setSubject([{ name: 'commonName', value: 'localhost' }])
  leaf.setIssuer(caCert.subject.attributes)
  leaf.setExtensions([
    { name: 'basicConstraints', cA: false, critical: true },
    { name: 'keyUsage', digitalSignature: true, keyEncipherment: true, critical: true },
    { name: 'extKeyUsage', serverAuth: true },
    {
      name: 'subjectAltName',
      altNames: [
        { type: 2, value: 'localhost' },
        { type: 7, ip: '127.0.0.1' },
      ],
    },
  ])
  leaf.sign(caKeys.privateKey, forge.md.sha256.create())
  const leafPem = pki.certificateToPem(leaf)

  return {
    key: pki.privateKeyToPem(leafKeys.privateKey),
    cert: leafPem,
    ca: caPem,
    caPem,
    leafPem,
  }
}

export async function startFakeServer() {
  const httpServer = http.createServer((req, res) => void handle(req, res, 'http'))
  attachWs(httpServer, 'http')

  const pems = selfsigned.generate([{ name: 'commonName', value: 'localhost' }], {
    days: 365,
    keySize: 2048,
    algorithm: 'sha256',
    extensions: [
      {
        name: 'subjectAltName',
        altNames: [
          { type: 2, value: 'localhost' },
          { type: 7, ip: '127.0.0.1' },
        ],
      },
    ],
  })
  const httpsServer = https.createServer({ key: pems.private, cert: pems.cert }, (req, res) => void handle(req, res, 'https'))
  attachWs(httpsServer, 'https')

  // 链式证书服务器：下发叶子 + 根（M1）。注意：tls.createServer 的 ca 选项是「验证客户端证书」用，
  // 服务端要下发中间/根链必须把它们拼接进 cert 字段（叶子在前）。
  const chain = generateCaSignedChain()
  const httpsChainServer = https.createServer({ key: chain.key, cert: chain.cert + chain.ca }, (req, res) =>
    void handle(req, res, 'https-chain'),
  )
  attachWs(httpsChainServer, 'https-chain')

  await new Promise((r) => httpServer.listen(HTTP_PORT, '127.0.0.1', r))
  await new Promise((r) => httpsServer.listen(HTTPS_PORT, '127.0.0.1', r))
  await new Promise((r) => httpsChainServer.listen(HTTPS_CHAIN_PORT, '127.0.0.1', r))
  return {
    httpServer,
    httpsServer,
    httpsChainServer,
    pem: pems.cert,
    chain,
    ports: { http: HTTP_PORT, https: HTTPS_PORT, httpsChain: HTTPS_CHAIN_PORT },
  }
}

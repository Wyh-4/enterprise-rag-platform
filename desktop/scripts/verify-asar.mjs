// 临时验证：打包 asar 内是否包含 t18 修复标记
import asar from '@electron/asar'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { createRequire: _unused } = { createRequire: null }
const a = asar.default ?? asar

const archive = 'release/win-unpacked/resources/app.asar'
const files = a.listPackage(archive)
function findFile(suffix) {
  const hit = files.find((f) => f.replace(/\\/g, '/').endsWith(suffix))
  if (!hit) throw new Error('not found: ' + suffix)
  return hit
}
function read(suffix) {
  // Windows 下 @electron/asar 的 getFile 使用 path.sep（反斜杠）拆分路径；
  // listPackage 返回的路径即该形态，去掉前导分隔符即可。
  let hit = findFile(suffix)
  if (hit.startsWith('/') || hit.startsWith('\\')) hit = hit.slice(1)
  return a.extractFile(archive, hit).toString('utf8')
}

const checks = [
  ['main.js 浅色背景 #f7f8fa', read('src/main/main.js').includes('#f7f8fa')],
  ['local-proxy session 端点', read('src/main/local-proxy.js').includes('/__desktop__/api/session')],
  ['local-proxy 仅 4403 标 revoked', read('src/main/local-proxy.js').includes('仅 4403')],
  ['upstream 证书链遍历', read('src/main/upstream.js').includes('issuerCertificate')],
  ['cert-trust 全链 pemChain', read('src/main/cert-trust.js').includes('pemChain')],
  ['secure-tokens dk- 回退', read('src/main/secure-tokens.js').includes('dk-')],
  ['boot.js seedSession', read('src/assets/boot.js').includes('seedSession')],
  ['setup.js 证书主题标签', read('src/assets/pages/setup.js').includes('证书主题')],
  ['setup.html 浏览器模式说明', read('src/assets/pages/setup.html').includes('浏览器模式')],
]
let fail = 0
for (const [name, ok] of checks) {
  console.log((ok ? '  ✓ ' : '  ✗ ') + name)
  if (!ok) fail++
}
process.exit(fail ? 1 : 0)

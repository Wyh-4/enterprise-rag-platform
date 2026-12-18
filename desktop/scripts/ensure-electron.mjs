/**
 * Electron 二进制可用性检查与自动重装（国内镜像回退记录）
 *
 * 【国内镜像回退记录（2026-12-17）】
 *   Electron 的 npm postinstall 从 GitHub 下载 Electron 二进制；网络受限时下载失败会导致
 *   `node_modules/electron/dist/electron.exe` 缺失（npm install 报 Electron failed to install 或安装不完整）。
 *   本脚本在构建前检查该二进制：
 *     1) 缺失时先按官方源重跑 `npm install`（Electron 官方下载通道）；
 *     2) 仍失败则切换到国内镜像重试：
 *        ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
 *        npm 包本体如也超时，追加 --registry=https://registry.npmmirror.com
 *   切换镜像的行为会打印在构建日志中，便于审计。
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.join(__dirname, '..')
const ELECTRON_BIN = path.join(ROOT, 'node_modules', 'electron', 'dist', 'electron.exe')

function runInstall(extraEnv) {
  console.log(`[ensure-electron] 执行 npm install（${JSON.stringify(extraEnv)}）…`)
  const r = spawnSync(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['install', '--no-audit', '--no-fund'], {
    cwd: ROOT,
    env: { ...process.env, ...extraEnv },
    stdio: 'inherit',
  })
  return r.status === 0
}

export function ensureElectronBinary() {
  if (fs.existsSync(ELECTRON_BIN)) {
    console.log('[ensure-electron] electron.exe 已就绪，跳过下载')
    return true
  }
  // 【镜像/提取回退记录（2026-12-17）】本机曾出现：官方 GitHub 下载 TLS 失败 +
  // 镜像下载后 electron postinstall 静默解压不完整（dist/ 缺 electron.exe 但 exit 0）。
  // 因此：1) 下载失败切 npmmirror；2) 即使 npm 成功，若二进制缺失且本地缓存存在完整 zip，
  // 手工用系统 tar 解压并写 path.txt 兜底（Windows 10+ 自带 bsdtar，支持 zip）。
  const manual = manualExtractFromCache()
  if (manual) return true
  console.warn('[ensure-electron] 未找到 electron.exe，尝试重新下载（官方源）…')
  if (runInstall({})) return fs.existsSync(ELECTRON_BIN)
  // ---- 国内镜像回退（见文件头记录）----
  console.warn('[ensure-electron] 官方源下载失败 → 切换国内镜像 npmmirror 重试（ELECTRON_MIRROR）…')
  const ok = runInstall({
    ELECTRON_MIRROR: 'https://npmmirror.com/mirrors/electron/',
    npm_config_registry: 'https://registry.npmmirror.com',
  })
  if (!ok || !fs.existsSync(ELECTRON_BIN)) {
    console.error('[ensure-electron] 国内镜像重试后 electron.exe 仍缺失，构建中止')
    return false
  }
  console.log('[ensure-electron] 国内镜像回退成功：electron.exe 已就绪')
  return true
}

/** 从 @electron/get 缓存 zip 手工解压兜底（见上注释） */
function manualExtractFromCache() {
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'node_modules', 'electron', 'package.json'), 'utf8'))
    const version = pkg.version
    if (!version) return false
    const cache = path.join(process.env.LOCALAPPDATA || '', 'electron', 'Cache')
    const zip = path.join(cache, `electron-v${version}-win32-x64.zip`)
    if (!fs.existsSync(zip)) return false
    const dist = path.join(ROOT, 'node_modules', 'electron', 'dist')
    console.warn(`[ensure-electron] postinstall 解压不完整 → 手工解压缓存 zip：${zip}`)
    const r = spawnSync('tar', ['-xf', zip, '-C', dist], { stdio: 'inherit' })
    if (r.status !== 0 || !fs.existsSync(ELECTRON_BIN)) return false
    fs.writeFileSync(path.join(ROOT, 'node_modules', 'electron', 'path.txt'), 'electron.exe')
    console.log('[ensure-electron] 手工解压兜底成功：electron.exe 已就绪')
    return true
  } catch {
    return false
  }
}

// 直接执行时仅检查（供排查）
import.meta.url === `file:///${process.argv[1]?.replace(/\\/g, '/')}` && process.exit(ensureElectronBinary() ? 0 : 1)

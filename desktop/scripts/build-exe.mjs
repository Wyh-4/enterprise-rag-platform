/**
 * 桌面端构建/打包入口（AGENTS.md 自检命令：node scripts/build-exe.mjs --dir）
 *
 * 流程：
 *   1) 拷贝 web/dist → src/renderer（内嵌界面）
 *   2) 生成图标（缺省时）
 *   3) 校验 Electron 二进制（缺失自动重装，失败切换国内镜像 —— 见 ensure-electron.mjs 头注释）
 *   4) 读取 build.config.json（产品名/版本/appId/图标唯一来源，ARCHITECTURE.md §8）合并进 electron-builder
 *   5) 执行 electron-builder：
 *        --dir     → release/win-unpacked/（可执行目录冒烟）
 *        （默认）  → release/ 下 NSIS 安装包 + portable 便携版 EXE
 *   6) 首次失败自动切换国内镜像重试（见文件头【国内镜像回退记录】）
 *   7) 校验产物存在，失败即非零退出
 *
 * 【国内镜像回退记录（2026-12-17）】
 *   electron-builder 打包时需从 GitHub 下载附属二进制（winCodeSign、NSIS 等）。
 *   首次失败后自动注入：
 *     ELECTRON_BUILDER_BINARIES_MIRROR=https://npmmirror.com/mirrors/electron-builder-binaries/
 *   （npm 包本体失败时 npm_config_registry=https://registry.npmmirror.com）
 *   重试一次；切换行为打印在构建日志中，便于审计。
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { ensureElectronBinary } from './ensure-electron.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.join(__dirname, '..')
const dirMode = process.argv.includes('--dir')

function step(name) {
  console.log(`\n[build-exe] === ${name} ===`)
}

/** 递归深合并（数组与标量整体替换，对象递归） */
function deepMerge(base, patch) {
  const out = { ...base }
  for (const [k, v] of Object.entries(patch || {})) {
    if (v && typeof v === 'object' && !Array.isArray(v) && base && typeof base[k] === 'object' && !Array.isArray(base[k])) {
      out[k] = deepMerge(base[k], v)
    } else {
      out[k] = v
    }
  }
  return out
}

async function main() {
  // 1) 拷贝 Web 产物
  step('1/6 拷贝 web/dist → src/renderer')
  const copy = spawnSync(process.execPath, [path.join(__dirname, 'copy-dist.mjs')], { cwd: ROOT, stdio: 'inherit' })
  if (copy.status !== 0) process.exit(copy.status ?? 1)

  // 2) 图标
  step('2/6 图标生成')
  const iconPng = path.join(ROOT, 'build', 'icon.png')
  if (!fs.existsSync(iconPng)) {
    const icons = spawnSync(process.execPath, [path.join(__dirname, 'gen-icons.mjs')], { cwd: ROOT, stdio: 'inherit' })
    if (icons.status !== 0) process.exit(icons.status ?? 1)
  } else {
    console.log('[build-exe] 图标已存在，跳过生成')
  }

  // 3) Electron 二进制校验（含国内镜像回退）
  step('3/6 Electron 二进制校验')
  if (!ensureElectronBinary()) process.exit(1)

  // 4) build.config.json → electron-builder 覆盖配置
  step('4/6 读取 build.config.json')
  const cfgFile = path.join(ROOT, 'build.config.json')
  if (!fs.existsSync(cfgFile)) {
    console.error('[build-exe] 缺少 desktop/build.config.json')
    process.exit(1)
  }
  const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'))
  const overrides = {
    appId: cfg.appId,
    productName: cfg.productName,
    extraMetadata: { version: cfg.version },
    win: { ...(cfg.win || {}), icon: cfg.win?.icon || 'build/icon.ico' },
  }
  // build.config.json 的 win.target 映射到 electron-builder 的 win.target（schema 校验）
  if (Array.isArray(cfg.win?.target)) overrides.win.target = cfg.win.target
  // --config 文件会整体替换 package.json 的 build 块，因此在此做深合并（files/nsis/portable/directories 来自 package.json）
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'))
  const merged = deepMerge(pkg.build || {}, overrides)
  const overrideFile = path.join(ROOT, 'scripts', '.builder-overrides.json')
  fs.writeFileSync(overrideFile, JSON.stringify(merged, null, 2))
  console.log(`[build-exe] 产品名=${overrides.productName} 版本=${cfg.version} appId=${cfg.appId} 图标=${overrides.win.icon}`)

  // 5) electron-builder
  step(`5/6 electron-builder${dirMode ? ' --dir（可执行目录冒烟）' : '（NSIS + portable → release/）'}`)
  // NSIS 卸载器生成补丁（受限环境回退：二进制提取代替执行中间安装器，见 patch-nsis-exec.mjs 头注释）
  await import('./patch-nsis-exec.mjs').then((m) => m.patchNsisExec())
  // 用 node 直跑 electron-builder 的 JS 入口（避免 Windows .cmd 垫片在非 ASCII 路径下的 EINVAL）
  const builderArgs = ['--config', overrideFile, '--win', ...(dirMode ? ['--dir'] : [])]
  const builderCli = path.join(ROOT, 'node_modules', 'electron-builder', 'out', 'cli', 'cli.js')
  const runBuilder = (extraEnv) => {
    const r = spawnSync(process.execPath, [builderCli, ...builderArgs], {
      cwd: ROOT,
      env: { ...process.env, ...extraEnv },
      stdio: 'inherit',
    })
    if (r.error) {
      console.error('[build-exe] electron-builder 进程启动失败：', r.error)
      return false
    }
    return r.status === 0
  }
  let ok = runBuilder({})
  if (!ok) {
    // ---- 国内镜像回退（见文件头记录）----
    console.warn('\n[build-exe] 首次打包失败 → 切换国内镜像重试（ELECTRON_BUILDER_BINARIES_MIRROR）…')
    ok = runBuilder({
      ELECTRON_BUILDER_BINARIES_MIRROR: 'https://npmmirror.com/mirrors/electron-builder-binaries/',
      npm_config_registry: 'https://registry.npmmirror.com',
    })
  }
  if (!ok && !dirMode) {
    // 本机观察到的瞬态失败：杀软扫描刚生成的可执行文件导致 EBUSY/EPERM —— 等待后重试一次
    console.warn('[build-exe] 打包仍未成功 → 等待 20s（杀软扫描窗口）后重试一次…')
    await new Promise((r) => setTimeout(r, 20000))
    try {
      fs.rmSync(path.join(ROOT, 'release', 'win-unpacked'), { recursive: true, force: true })
    } catch {
      /* 忽略 */
    }
    ok = runBuilder({})
  }
  if (!ok) {
    console.error('[build-exe] 打包失败（官方源与国内镜像均未成功），构建中止')
    process.exit(1)
  }

  // 6) 产物校验
  step('6/6 产物校验')
  const releaseDir = path.join(ROOT, 'release')
  const expected =
    dirMode
      ? path.join(releaseDir, 'win-unpacked', `${cfg.productName}.exe`)
      : path.join(releaseDir, `rag-kb-desktop-setup-${cfg.version}.exe`)
  const portable = path.join(releaseDir, `rag-kb-desktop-${cfg.version}-portable.exe`)
  const missing = []
  if (!fs.existsSync(expected)) missing.push(expected)
  if (!dirMode && !fs.existsSync(portable)) missing.push(portable)
  if (missing.length > 0) {
    console.error('[build-exe] 产物缺失：')
    for (const m of missing) console.error('  - ' + m)
    process.exit(1)
  }
  if (dirMode) {
    console.log(`[build-exe] 完成：${expected}`)
  } else {
    console.log(`[build-exe] 完成：\n  - ${expected}\n  - ${portable}`)
  }
}

main().catch((e) => {
  console.error('[build-exe] 异常：', e)
  process.exit(1)
})

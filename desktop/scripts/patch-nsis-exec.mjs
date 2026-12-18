/**
 * NSIS 卸载器生成方式补丁（幂等，构建前自动执行）
 *
 * 【受限环境构建回退记录（2026-12-17）】
 * electron-builder 在 Windows 上构建 NSIS 安装包时，会「执行」中间安装器
 * （BUILD_UNINSTALLER 变体）来生成卸载器文件（NsisTarget.js 的 execWine 分支）。
 * 在本机受控环境（DSH 沙箱/安全策略）中，该 GUI 子进程的 %LOCALAPPDATA%/%TEMP% 写入被拒，
 * 安装器以退出码 2 中止，导致 NSIS 打包失败。
 * 修复：改用 electron-builder 官方在 macOS Catalina 上使用的同一条路径——
 * `UninstallerReader.exec`（纯二进制解析，从安装器中提取内嵌卸载器块，不执行安装器），
 * 并在其失败时回退到原 execWine 行为。该补丁对所有环境等价（产物相同），仅少一次进程执行。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const TARGET = path.join(__dirname, '..', 'node_modules', 'app-builder-lib', 'out', 'targets', 'nsis', 'NsisTarget.js')

const MARKER = 'desktop-patch: uninstaller-via-reader'

export function patchNsisExec() {
  if (!fs.existsSync(TARGET)) {
    console.warn('[patch-nsis-exec] 未找到 NsisTarget.js，跳过（可能 electron-builder 结构变化）')
    return false
  }
  let src = fs.readFileSync(TARGET, 'utf8')
  if (src.includes(MARKER)) {
    console.log('[patch-nsis-exec] 已打过补丁，跳过')
    return true
  }
  const oldBlock = `        else {
            await (0, wine_1.execWine)(installerPath, null, [], { env: { __COMPAT_LAYER: "RunAsInvoker" } });
        }`
  const newBlock = `        else {
            // ${MARKER}（受限环境回退记录见 desktop/scripts/patch-nsis-exec.mjs）：
            // 优先用二进制提取生成卸载器（与 electron-builder 在 macOS Catalina 的官方路径一致，
            // 不执行中间安装器，兼容沙箱/受限环境）；失败时回退为执行安装器。
            try {
                await nsisUtil_1.UninstallerReader.exec(installerPath, uninstallerPath);
            }
            catch (error) {
                builder_util_1.log.warn({ reason: error == null ? void 0 : error.message }, "UninstallerReader failed, fallback to execute installer");
                await (0, wine_1.execWine)(installerPath, null, [], { env: { __COMPAT_LAYER: "RunAsInvoker" } });
            }
        }`
  if (!src.includes(oldBlock)) {
    console.warn('[patch-nsis-exec] 未匹配到目标代码块（electron-builder 版本差异），保持原样')
    return false
  }
  src = src.replace(oldBlock, newBlock)
  fs.writeFileSync(TARGET, src, 'utf8')
  console.log('[patch-nsis-exec] 补丁已应用：NSIS 卸载器改为二进制提取（执行安装器作为回退）')
  return true
}

// 直接执行时应用补丁
import.meta.url === `file:///${process.argv[1]?.replace(/\\/g, '/')}` && process.exit(patchNsisExec() ? 0 : 1)

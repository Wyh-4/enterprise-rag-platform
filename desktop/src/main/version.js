'use strict'
/**
 * 版本号工具：客户端版本（package.json）与服务器版本（/api/health.version）比较。
 * 版本检查策略（FR-DESK 附：版本检查）：
 *   - 主进程每 20s 健康检查顺带取服务器版本；
 *   - 服务器版本 > 客户端版本 → 托盘气泡提示「服务器版本更新，请升级桌面客户端」（每个版本对只提示一次）；
 *   - 托盘「检查更新」手动触发一次立即比较并弹窗展示双方版本。
 */
function parseVersion(v) {
  const s = String(v || '')
    .trim()
    .replace(/^v/i, '')
    .split('-')[0]
    .split('+')[0]
  const parts = s.split('.').map((n) => {
    const m = /^\d+/.exec(n)
    return m ? parseInt(m[0], 10) : 0
  })
  while (parts.length < 3) parts.push(0)
  return parts.slice(0, 4)
}

/** 返回 -1（a<b）/ 0 / 1（a>b） */
function compareVersions(a, b) {
  const pa = parseVersion(a)
  const pb = parseVersion(b)
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] ?? 0
    const y = pb[i] ?? 0
    if (x !== y) return x < y ? -1 : 1
  }
  return 0
}

module.exports = { parseVersion, compareVersions }

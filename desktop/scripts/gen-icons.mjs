/**
 * 图标生成器（零依赖，纯 Node 内置模块）
 * 产物：
 *   - build/icon.png         256×256 应用图标（窗口图标）
 *   - build/icon.ico         多尺寸 ICO（256/48/32/16，PNG 内嵌，Windows 打包用）
 *   - build/tray-ok.png      32/16 托盘图标（在线·绿）
 *   - build/tray-off.png     32/16 托盘图标（离线/未配置·灰）
 *   - build/tray-alert.png   32/16 托盘图标（异常/撤销·红）
 * 设计：深蓝渐变圆角底 + 三层文档（知识库）+ 放大镜（检索），呼应 RAG 平台语义。
 * 实现：手写 PNG 编码（IHDR/IDAT/IEND + CRC32，zlib.deflateSync）+ ICO 容器。
 */
import zlib from 'node:zlib'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const BUILD_DIR = path.join(__dirname, '..', 'build')

// ---------- PNG 编码 ----------
const CRC_TABLE = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()

function crc32(buf) {
  let c = 0xffffffff
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

function pngChunk(type, data) {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const t = Buffer.from(type, 'ascii')
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(Buffer.concat([t, data])))
  return Buffer.concat([len, t, data, crc])
}

function encodePng(size, rgba) {
  const sig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(size, 0)
  ihdr.writeUInt32BE(size, 4)
  ihdr.writeUInt8(8, 8) // 位深
  ihdr.writeUInt8(6, 9) // RGBA
  // 扫描行：每行前置 filter 字节 0
  const raw = Buffer.alloc((size * 4 + 1) * size)
  for (let y = 0; y < size; y++) {
    raw[y * (size * 4 + 1)] = 0
    rgba.copy(raw, y * (size * 4 + 1) + 1, y * size * 4, (y + 1) * size * 4)
  }
  const idat = zlib.deflateSync(raw, { level: 9 })
  return Buffer.concat([sig, pngChunk('IHDR', ihdr), pngChunk('IDAT', idat), pngChunk('IEND', Buffer.alloc(0))])
}

// ---------- ICO 容器（PNG 内嵌，Vista+ 支持） ----------
function writeIco(entries) {
  const header = Buffer.alloc(6)
  header.writeUInt16LE(0, 0)
  header.writeUInt16LE(1, 2)
  header.writeUInt16LE(entries.length, 4)
  let offset = 6 + 16 * entries.length
  const dirs = []
  const datas = []
  for (const e of entries) {
    const d = Buffer.alloc(16)
    d.writeUInt8(e.size >= 256 ? 0 : e.size, 0)
    d.writeUInt8(e.size >= 256 ? 0 : e.size, 1)
    d.writeUInt8(0, 2)
    d.writeUInt8(0, 3)
    d.writeUInt16LE(1, 4)
    d.writeUInt16LE(32, 6)
    d.writeUInt32LE(e.png.length, 8)
    d.writeUInt32LE(offset, 12)
    offset += e.png.length
    dirs.push(d)
    datas.push(e.png)
  }
  return Buffer.concat([header, ...dirs, ...datas])
}

// ---------- 绘制工具 ----------
function clamp01(v) {
  return v < 0 ? 0 : v > 1 ? 1 : v
}

function lerpColor(c1, c2, t) {
  const k = clamp01(t)
  return [Math.round(c1[0] + (c2[0] - c1[0]) * k), Math.round(c1[1] + (c2[1] - c1[1]) * k), Math.round(c1[2] + (c2[2] - c1[2]) * k)]
}

/** 圆角矩形有向距离场（负值=内部） */
function roundedRectSdf(px, py, cx, cy, hw, hh, r) {
  const qx = Math.abs(px - cx) - (hw - r)
  const qy = Math.abs(py - cy) - (hh - r)
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r
}

/** 点到线段距离 */
function segDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1
  const dy = y2 - y1
  const len2 = dx * dx + dy * dy
  let t = len2 === 0 ? 0 : ((px - x1) * dx + (py - y1) * dy) / len2
  t = clamp01(t)
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
}

/** 应用图标场景：返回 [r,g,b,a]（0-255） */
function appIconScene(u, v) {
  const BG1 = [37, 99, 235] // 亮蓝
  const BG2 = [10, 18, 44] // 深蓝黑
  const d = roundedRectSdf(u, v, 0.5, 0.5, 0.5, 0.5, 0.24)
  if (d > 0) return [0, 0, 0, 0]
  let r, g, b
  const t = clamp01((u + v) / 2)
  const bg = lerpColor(BG1, BG2, t * 1.15)
  r = bg[0]
  g = bg[1]
  b = bg[2]
  // 三层文档（知识库语义）
  const sheets = [
    { cy: 0.3, alpha: 0.55 },
    { cy: 0.42, alpha: 0.8 },
    { cy: 0.54, alpha: 1 },
  ]
  for (const s of sheets) {
    if (roundedRectSdf(u, v, 0.4, s.cy, 0.2, 0.075, 0.028) <= 0) {
      const c = lerpColor([255, 255, 255], [r, g, b], 1 - s.alpha)
      r = c[0]
      g = c[1]
      b = c[2]
    }
  }
  // 放大镜（检索语义）：圆环 + 手柄
  const mx = 0.7
  const my = 0.52
  const R = 0.145
  const sw = 0.042
  const dist = Math.hypot(u - mx, v - my)
  if (Math.abs(dist - R) <= sw / 2 || segDist(u, v, 0.8, 0.62, 0.895, 0.715) <= sw / 2) {
    r = 255
    g = 255
    b = 255
  } else if (dist < R - sw / 2) {
    // 镜片玻璃微亮
    const c = lerpColor([r, g, b], [147, 197, 253], 0.35)
    r = c[0]
    g = c[1]
    b = c[2]
  }
  return [r, g, b, 255]
}

/** 托盘图标场景：深色圆角底 + 彩色状态圆点 */
function trayIconScene(u, v, dotColor) {
  const d = roundedRectSdf(u, v, 0.5, 0.5, 0.5, 0.5, 0.22)
  if (d > 0) return [0, 0, 0, 0]
  const bg = lerpColor([30, 41, 59], [15, 23, 42], u + v)
  let r = bg[0]
  let g = bg[1]
  let b = bg[2]
  // 中心状态圆点（外圈彩色 + 内芯）
  const dist = Math.hypot(u - 0.5, v - 0.5)
  if (dist <= 0.17) {
    r = dotColor[0]
    g = dotColor[1]
    b = dotColor[2]
  }
  if (dist <= 0.085) {
    const c = lerpColor([255, 255, 255], dotColor, 0.35)
    r = c[0]
    g = c[1]
    b = c[2]
  }
  return [r, g, b, 255]
}

/** 4×4 超采样渲染 */
function render(size, scene) {
  const rgba = Buffer.alloc(size * size * 4)
  const ss = 4
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      let r = 0
      let g = 0
      let b = 0
      let a = 0
      for (let sy = 0; sy < ss; sy++) {
        for (let sx = 0; sx < ss; sx++) {
          const u = (x + (sx + 0.5) / ss) / size
          const v = (y + (sy + 0.5) / ss) / size
          const [cr, cg, cb, ca] = scene(u, v)
          r += cr * ca
          g += cg * ca
          b += cb * ca
          a += ca
        }
      }
      const n = ss * ss
      const o = (y * size + x) * 4
      if (a === 0) {
        rgba[o + 3] = 0
      } else {
        rgba[o] = Math.round(r / a)
        rgba[o + 1] = Math.round(g / a)
        rgba[o + 2] = Math.round(b / a)
        rgba[o + 3] = Math.round(a / n)
      }
    }
  }
  return rgba
}

// ---------- 生成 ----------
function main() {
  fs.mkdirSync(BUILD_DIR, { recursive: true })

  // 应用图标
  const sizes = [256, 48, 32, 16]
  const icoEntries = sizes.map((s) => ({ size: s, png: encodePng(s, render(s, appIconScene)) }))
  fs.writeFileSync(path.join(BUILD_DIR, 'icon.png'), icoEntries[0].png)
  fs.writeFileSync(path.join(BUILD_DIR, 'icon.ico'), writeIco(icoEntries))

  // 托盘图标（32 与 16 两档，Windows 托盘按 DPI 缩放）
  const trayVariants = [
    ['ok', [34, 197, 94]],
    ['off', [107, 114, 128]],
    ['alert', [239, 68, 68]],
  ]
  for (const [name, color] of trayVariants) {
    for (const s of [32, 16]) {
      const png = encodePng(s, render(s, (u, v) => trayIconScene(u, v, color)))
      fs.writeFileSync(path.join(BUILD_DIR, `tray-${name}-${s}.png`), png)
    }
  }
  console.log('图标生成完成: build/icon.ico, build/icon.png, build/tray-{ok,off,alert}-{32,16}.png')
}

main()

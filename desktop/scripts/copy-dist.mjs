/**
 * 拷贝 Web 构建产物 web/dist → desktop/src/renderer（桌面端内嵌界面，离线可用）
 * 契约（ARCHITECTURE.md §8 / FR-DESK-01）：web/dist 由 t4 产出，t5 构建时拷入。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(__dirname, '..', '..')
const SRC = path.join(ROOT, 'web', 'dist')
const DEST = path.join(__dirname, '..', 'src', 'renderer')

function main() {
  if (!fs.existsSync(path.join(SRC, 'index.html'))) {
    console.error(`[copy-dist] 未找到 web 构建产物：${SRC}/index.html（请先在 web/ 执行 npm run build）`)
    process.exit(1)
  }
  fs.rmSync(DEST, { recursive: true, force: true })
  fs.mkdirSync(DEST, { recursive: true })
  fs.cpSync(SRC, DEST, { recursive: true })
  const indexHtml = path.join(DEST, 'index.html')
  if (!fs.existsSync(indexHtml)) {
    console.error('[copy-dist] 拷贝后校验失败：index.html 缺失')
    process.exit(1)
  }
  const count = (dir) => fs.readdirSync(dir).length
  const assets = path.join(DEST, 'assets')
  console.log(
    `[copy-dist] web/dist → src/renderer 完成（index.html + assets/${fs.existsSync(assets) ? count(assets) : 0} 个文件）`,
  )
}

main()

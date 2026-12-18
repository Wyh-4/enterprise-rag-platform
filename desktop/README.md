# 企业知识库平台 · Windows 桌面端（desktop/）

Electron 桌面壳（契约：`docs/ARCHITECTURE.md` §8、需求 `FR-DESK-01~05`、安全 `docs/SECURITY.md` §3.2、协议 `docs/WS-PROTOCOL.md`）。

## 功能

- **两种加载模式**：内置界面（web/dist 拷入，离线可打开登录页，默认）/ 远程服务器界面（直接加载服务器网页）。注意：远程服务器界面为**浏览器模式——无设备令牌，该设备不会出现在服务端「设备管理」列表中，登录令牌由网页自身管理**；如需设备令牌请使用内置界面模式。
- **设备令牌**：登录自动改写为 `POST /api/auth/device-login`（device_id=首次生成 UUID，device_name=主机名）；真实令牌仅存主进程内存、经 `safeStorage`（Windows DPAPI）加密落盘；页面脚本只见一次性占位符（XSS 拿不到令牌）。**重启自动恢复会话**：启动时 boot.js 经 `/__desktop__/api/session` 预发新占位符对写入 localStorage（90 天设备令牌无需重新登录）；旧占位符经主进程回退仍可翻译。
- **证书策略**：默认严格校验 HTTPS；自签名/内部 CA 场景展示 SHA-256 指纹，用户显式「信任此服务器」后按指纹 pin **完整证书链**（叶子+中间+根，覆盖 Caddy 自签场景），换证书即失效；不提供全局关闭。
- **托盘**：在线/离线/撤销三态图标、悬停连接状态、开机自启开关、检查更新、切换服务器、退出。
- **连接状态**：窗口标题、窗口内右下角徽标、托盘三处可见；WS 心跳/断线重连由内嵌 Web 端实现（ws.ts），本地代理零缓冲透传 SSE/WS。
- **版本检查**：主进程 20s 健康检查顺带比较服务器版本（/api/health.version），服务器更新时托盘气泡提示。

## 架构

```
渲染进程（web/dist，http://127.0.0.1:<随机端口>）
   │ fetch /api/*（Bearer dk-占位符）   ▲ 响应令牌替换为占位符
   ▼                                   │
本地代理 local-proxy.js（仅 127.0.0.1）─┤ 登录→device-login 改写、Authorization 注入
   │ https://服务器（ca=已 pin 证书，默认严格校验）
   ▼
FastAPI 服务端
```

真实令牌：主进程内存 ⇄ DPAPI 加密 config.json（userData 目录）；磁盘上无任何明文令牌/服务器地址。

## 开发与构建

```bash
cd desktop
npm install          # Electron 下载失败时自动/手动切换国内镜像，见 scripts/ensure-electron.mjs 头注释
npm run build        # 拷 web/dist + 生成图标 + electron-builder --dir（release/win-unpacked 冒烟）
npm run package      # 产出 release/：NSIS 安装包 + portable 便携 EXE
npm run test:proxy   # 本地代理管线端到端自测（登录改写/占位令牌/SSE/WS/40103/4403/证书 pin）
```

- 图标/产品名/版本唯一来源：`build.config.json`（ARCHITECTURE.md §8）。
- 图标与托盘图标由 `scripts/gen-icons.mjs` 零依赖生成（缺失时构建脚本自动生成）。

## 目录

```
src/main/        主进程（main/config/secure-tokens/cert-trust/upstream/local-proxy/tray/version）
src/preload/     contextBridge 最小面 desktopAPI（不暴露令牌）
src/assets/      setup.html 设置页 + boot.js 状态徽标（注入 index.html）
src/renderer/    构建时从 web/dist 拷入（gitignore）
scripts/         构建/图标/自测脚本（含国内镜像回退）
release/         electron-builder 产物（gitignore）
```

## 验收自检

- `npm run test:proxy` 全绿（64 项断言级覆盖：登录改写/占位令牌/SSE/WS/40103/4401 与 4403 区分/重启恢复/证书全链 pin）；
- `npm run package` 产出 `release/rag-kb-desktop-setup-<版本>.exe` 与 `rag-kb-desktop-<版本>-portable.exe`；
- 安装包安装后：设置页配置服务器 → 登录 → 聊天/上传/管理与 Web 端一致（E2E 由 t7/t8 复核）；
- 服务端「设备管理」可见本设备；管理员撤销后桌面端立即 40103/4403 回登录页（演示点 D7）。

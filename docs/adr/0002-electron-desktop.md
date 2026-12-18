# 0002 — 桌面端用 Electron（而非 Tauri）

Windows 桌面端采用 Electron（Node 24）+ 内嵌 `web/dist`，打包为 EXE（electron-builder）。选择理由是：可用工具链中只有 Node 24（无 Rust 工具链，Tauri 的构建/交叉编译不可行）；Electron 直接复用 Web 端产物，桌面端实现缩小为「壳 + 设备令牌 + safeStorage + 证书信任」，同一团队同一心智模型；企业内网桌面场景对包体积不敏感，Electron 的体积劣势可接受。桌面端因此与 Web 端共享全部页面、SSE 与 WebSocket 实现（FR-DESK-04 的等价性由架构保证而非额外开发）。

**Considered Options**：① Tauri——否决：需要 Rust 工具链，超出约定工具链（NFR-COMPAT-01）；② 纯浏览器 PWA——否决：无法满足「Windows EXE 安装包」的交付形态与设备级令牌存储；③ Electron——选中。

**Consequences**：EXE 体积约 80~120MB（可接受）；桌面端安全边界依赖 safeStorage（DPAPI）与证书白名单（SECURITY.md §3.2、FR-DESK-05）。

'use strict'
/**
 * 预加载桥（contextIsolation + sandbox 开启）：
 * 只暴露最小面 desktopAPI（配置/状态/事件），不暴露令牌（真实令牌只存在于主进程，
 * 渲染进程经本地代理注入 Authorization，见 secure-tokens.js 与 local-proxy.js）。
 */
const { contextBridge, ipcRenderer } = require('electron')

const on = (channel) => (cb) => {
  const listener = (_event, payload) => cb(payload)
  ipcRenderer.on(channel, listener)
  return () => ipcRenderer.removeListener(channel, listener)
}

contextBridge.exposeInMainWorld('desktopAPI', {
  /** 应用状态（服务器配置/连接状态/版本/设备名/信任列表） */
  getState: () => ipcRenderer.invoke('desktop:get-state'),
  /** 连接测试：成功返回 {ok, version}；证书不受信返回 {ok:false, error:'CERT_INVALID', cert:{指纹…}} */
  testServer: (url) => ipcRenderer.invoke('desktop:test-server', String(url || '')),
  /** 显式信任：展示指纹后用户确认 → 仅该指纹 pin（FR-DESK-05） */
  trustServer: (url) => ipcRenderer.invoke('desktop:trust-server', String(url || '')),
  /** 移除某 host 的全部信任 */
  untrustServer: (host) => ipcRenderer.invoke('desktop:untrust-server', String(host || '')),
  /** 保存服务器地址与加载方式（加密落盘） */
  saveServer: ({ url, mode }) => ipcRenderer.invoke('desktop:save-server', { url, mode }),
  /** 加载方式切换：local=内置界面 / remote=远端服务器界面 */
  switchMode: (mode) => ipcRenderer.invoke('desktop:switch-mode', { mode }),
  /** 进入应用界面（保存配置后调用） */
  enterApp: () => ipcRenderer.invoke('desktop:enter-app'),
  /** 打开设置页（切换服务器） */
  openSetup: () => ipcRenderer.invoke('desktop:open-setup'),
  /** 开机自启开关 */
  setAutostart: (on) => ipcRenderer.invoke('desktop:set-autostart', !!on),
  /** 清空本地会话（令牌加密存储一并清除） */
  clearSession: () => ipcRenderer.invoke('desktop:clear-session'),
  /** 手动检查更新（客户端 vs 服务器版本） */
  checkUpdate: () => ipcRenderer.invoke('desktop:check-update'),
  /** 连接状态变化事件（主进程健康循环推送） */
  onStatus: on('desktop:status'),
})

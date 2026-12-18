'use strict'
/**
 * 系统托盘：连接状态图标（绿=在线 / 灰=离线或未配置 / 红=异常或设备被撤销）、
 * 悬停提示（含服务器连接状态）、菜单（显示主窗口/检查更新/开机自启/切换服务器/退出）。
 * 验收要求：窗口与托盘均可见服务器连接状态。
 */
const path = require('node:path')
const { Tray, Menu, nativeImage, app } = require('electron')

function iconPath(name) {
  return path.join(app.getAppPath(), 'build', name)
}

class DesktopTray {
  /**
   * @param {object} opts
   * @param {object} opts.state 共享状态
   * @param {object} opts.actions {showWindow, openSetup, checkUpdate, toggleAutostart, quit}
   */
  constructor(opts) {
    this.state = opts.state
    this.actions = opts.actions
    this.tray = null
  }

  _image(status) {
    const file = status === 'online' ? 'tray-ok-32.png' : status === 'alert' ? 'tray-alert-32.png' : 'tray-off-32.png'
    const img = nativeImage.createFromPath(iconPath(file))
    return img.isEmpty() ? nativeImage.createEmpty() : img
  }

  _status() {
    if (!this.state.configured) return 'off'
    if (this.state.tokenState === 'revoked') return 'alert'
    return this.state.online ? 'online' : 'off'
  }

  create() {
    this.tray = new Tray(this._image('off'))
    this.refresh()
    this.tray.on('click', () => this.actions.showWindow())
    return this
  }

  refresh() {
    if (!this.tray) return
    const status = this._status()
    this.tray.setImage(this._image(status))
    const host = this.state.serverHost || ''
    const label =
      status === 'online'
        ? `服务器已连接${host ? `（${host}）` : ''}`
        : status === 'alert'
          ? '设备已撤销，请重新登录'
          : this.state.configured
            ? '服务器连接失败'
            : '尚未配置服务器'
    this.tray.setToolTip(`企业知识库桌面端 — ${label}`)

    const menu = Menu.buildFromTemplate([
      { label: '显示主窗口', click: () => this.actions.showWindow() },
      { type: 'separator' },
      {
        label: `服务器状态：${label}`,
        enabled: false,
      },
      {
        label: '检查更新',
        click: () => this.actions.checkUpdate(),
      },
      {
        label: '开机自启',
        type: 'checkbox',
        checked: !!this.state.autostart,
        click: (item) => this.actions.toggleAutostart(item.checked),
      },
      { type: 'separator' },
      {
        label: '切换服务器 / 设置',
        click: () => this.actions.openSetup(),
      },
      {
        label: '退出',
        click: () => this.actions.quit(),
      },
    ])
    this.tray.setContextMenu(menu)
  }

  /** 托盘气泡通知（Windows 通知中心） */
  notify(title, body) {
    if (!this.tray) return
    try {
      this.tray.displayBalloon({ title, content: body, iconType: 'info' })
    } catch {
      /* 通知不可用时忽略 */
    }
  }

  destroy() {
    try {
      this.tray?.destroy()
    } catch {
      /* 忽略 */
    }
    this.tray = null
  }
}

module.exports = { DesktopTray }

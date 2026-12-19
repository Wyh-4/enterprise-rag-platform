/**
 * 品牌化（Pinia）：logo、产品名、主色、favicon 从 GET /system/branding 读取，
 * 替换后全局生效（页面标题、favicon、CSS 品牌色变量、侧栏与登录页 logo）。
 *
 * 契约说明：api.yaml Branding 契约字段为 name / logo_url；
 * theme_color 与 favicon_url 为防御性读取（服务端未下发时使用内置默认，
 * 不发明接口语义）。若后续契约扩展这两个字段，本 store 无需改动即自动生效。
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { apiBranding } from '@/api/endpoints'

const DEFAULT_BRAND = '#34495e' // 深灰蓝（UI-STYLE.md 默认品牌主色，备选 #2c3e50）
const HEX_RE = /^#[0-9a-fA-F]{6}$/

function hexToRgb(hex: string): { r: number; g: number; b: number } | null {
  const m = HEX_RE.exec(hex)
  if (!m) return null
  const v = parseInt(hex.slice(1), 16)
  return { r: (v >> 16) & 0xff, g: (v >> 8) & 0xff, b: v & 0xff }
}

function setCssVar(name: string, value: string) {
  document.documentElement.style.setProperty(name, value)
}

export const useBrandingStore = defineStore('branding', () => {
  const name = ref('企业知识库')
  const logoUrl = ref<string | null>('/logo.svg')
  const themeColor = ref<string | null>(null)
  const faviconUrl = ref<string | null>(null)
  const loaded = ref(false)

  const displayName = computed(() => name.value || '企业知识库')

  /** 将品牌配置应用到全局（标题 / favicon / CSS 变量） */
  function apply() {
    document.title = displayName.value

    // 主色：仅接受合法十六进制，防注入
    const color = themeColor.value && hexToRgb(themeColor.value) ? themeColor.value : DEFAULT_BRAND
    const rgb = hexToRgb(color)
    const strong = rgb
      ? `#${Math.max(0, Math.round(rgb.r * 0.72)).toString(16).padStart(2, '0')}${Math.max(0, Math.round(rgb.g * 0.72)).toString(16).padStart(2, '0')}${Math.max(0, Math.round(rgb.b * 0.72)).toString(16).padStart(2, '0')}`
      : color
    setCssVar('--brand', color)
    setCssVar('--brand-strong', strong)
    setCssVar('--brand-soft', `rgba(${rgb?.r ?? 15}, ${rgb?.g ?? 98}, ${rgb?.b ?? 254}, 0.08)`)
    setCssVar('--brand-line', `rgba(${rgb?.r ?? 15}, ${rgb?.g ?? 98}, ${rgb?.b ?? 254}, 0.35)`)
    setCssVar('--info', color)
    setCssVar('--info-soft', `rgba(${rgb?.r ?? 15}, ${rgb?.g ?? 98}, ${rgb?.b ?? 254}, 0.08)`)

    // favicon：服务端下发则替换，否则保留内置中性 logo
    if (faviconUrl.value) {
      let link = document.querySelector<HTMLLinkElement>("link[rel='icon']")
      if (!link) {
        link = document.createElement('link')
        link.rel = 'icon'
        document.head.appendChild(link)
      }
      link.href = faviconUrl.value
    }
  }

  async function boot() {
    try {
      const b = await apiBranding()
      if (b) {
        if (b.name) name.value = b.name
        if (b.logo_url) logoUrl.value = b.logo_url
        // 契约外可选字段：服务端提供才生效
        const extra = b as unknown as { theme_color?: string; favicon_url?: string }
        if (extra.theme_color) themeColor.value = extra.theme_color
        if (extra.favicon_url) faviconUrl.value = extra.favicon_url
      }
    } catch {
      // 品牌接口不可用则用内置默认
    }
    apply()
    loaded.value = true
  }

  return { name, logoUrl, themeColor, faviconUrl, loaded, displayName, boot, apply }
})

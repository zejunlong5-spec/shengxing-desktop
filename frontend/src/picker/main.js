// 选屏器窗口脚本：由主进程的 pickCaptureSource() 打开，列出屏幕与窗口缩略图。
// 通过 preload 暴露的 pickerListSources / pickerSelect / pickerCancel 与主进程通信，
// 选中或取消后主进程会关闭本窗口并 resolve 对应的 Promise。
const api = window.electron
const grid = document.getElementById('grid')
const titleEl = document.getElementById('title')
const hintEl = document.getElementById('hint')
const cancelBtn = document.getElementById('cancel')
let picked = false

function finish(select) {
  if (picked) return
  picked = true
  if (select && select.id) {
    try { Promise.resolve(api.pickerSelect(select.id)).catch(() => {}) } catch (_) {}
  } else {
    try { api.pickerCancel() } catch (_) {}
  }
}

function el(tag, cls, text) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  if (text !== undefined) node.textContent = text
  return node
}

function renderSources(sources) {
  grid.textContent = ''
  if (!sources || !sources.length) {
    const empty = el('div', 'empty', '没有找到可选的屏幕或窗口。请确认屏幕没有被锁定，然后重试。')
    grid.appendChild(empty)
    return
  }
  for (const src of sources) {
    const card = el('div', 'card' + (src.primary ? ' primary' : ''))
    card.tabIndex = 0
    card.setAttribute('role', 'button')
    card.setAttribute('aria-label', (src.kind === 'screen' ? '屏幕：' : '窗口：') + src.name)
    card.dataset.id = src.id
    card.dataset.kind = src.kind

    const wrap = el('div', 'thumb-wrap')
    if (src.thumbnail) {
      const img = document.createElement('img')
      img.src = src.thumbnail
      img.alt = src.name
      img.draggable = false
      wrap.appendChild(img)
    } else {
      wrap.appendChild(el('span', 'no-thumb', src.kind === 'screen' ? '屏幕预览' : '窗口预览'))
    }
    wrap.appendChild(el('span', 'badge', src.primary ? '主屏幕 · 整个屏幕' : (src.kind === 'screen' ? '屏幕' : '窗口')))
    card.appendChild(wrap)

    const meta = el('div', 'meta')
    if (src.icon) {
      const icon = document.createElement('img')
      icon.className = 'icon'
      icon.src = src.icon
      icon.alt = ''
      icon.draggable = false
      meta.appendChild(icon)
    }
    meta.appendChild(el('span', 'name', src.name))
    card.appendChild(meta)

    const choose = () => finish(src)
    card.addEventListener('click', choose)
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose() }
    })
    grid.appendChild(card)
  }
}

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { e.preventDefault(); finish(null) }
})
cancelBtn.addEventListener('click', () => finish(null))

async function init() {
  if (!api || !api.pickerListSources) {
    grid.textContent = ''
    grid.appendChild(el('div', 'empty', '选屏功能不可用：请重启声行后再试。'))
    return
  }
  try {
    const res = await api.pickerListSources()
    if (res && res.purpose) {
      titleEl.textContent = `请选择要${res.purpose}的屏幕或窗口`
      hintEl.textContent = `正在选择：${res.purpose}。点选“整个屏幕”处理所有可见内容，点选某个窗口只处理该窗口。`
    }
    renderSources(res && res.sources)
  } catch (e) {
    grid.textContent = ''
    grid.appendChild(el('div', 'empty', '读取屏幕和窗口列表失败：' + (e && e.message ? e.message : e)))
  }
}

init()
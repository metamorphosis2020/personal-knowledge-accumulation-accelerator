import ForceGraph from 'force-graph'
import { escape, icon, kindLabel, noteHref } from './main.js'

const colors = { daily: '#9d6b49', article: '#6269a1', knowledge: '#318471' }

export function mountGraph(container, data, own, family, scopedHref) {
  const suggested = own || family ? (data.suggested || []) : []
  container.innerHTML = `<section class="page graph-page">
    <header class="page-heading"><div><h1>${family ? '全家知识图谱' : '知识图谱'}</h1></div>
      <a class="button" href="${family ? escape(scopedHref) : '/graph?family=1'}" data-nav>${family ? '返回个人图谱' : '查看全家图谱'}</a></header>
    <div class="panel graph-panel">
      <div class="graph-bar">
        <label>类型 <select id="graph-kind"><option value="">全部笔记</option>
          <option value="daily">Journal</option><option value="note">笔记</option></select></label>
        <label class="check"><input type="checkbox" id="graph-connected"> 仅显示有链接的笔记</label>
        ${suggested.length ? `<label class="check"><input type="checkbox" id="graph-proposals" ${data.links.length ? '' : 'checked'}> 显示待审核关联</label>
          <a class="button compact" href="/review?kind=link" data-nav>审核关联</a>` : ''}
        <span id="graph-count" class="muted" role="status"></span>
        <button class="button compact" id="graph-list-toggle" type="button" aria-controls="graph-nodelist"
          aria-expanded="true">收起节点列表</button>
      </div>
      <div class="graph-grid">
        <div class="graph-viewport">
          <div class="graph-canvas" tabindex="0" role="region" aria-label="知识图谱画布"></div>
          <div class="graph-empty empty" hidden>${icon('network')}<p>这里还没有符合条件的笔记。</p></div>
          <div class="graph-controls">
            <button class="icon-button" id="graph-plus" aria-label="放大">${icon('zoom-in')}</button>
            <button class="icon-button" id="graph-minus" aria-label="缩小">${icon('zoom-out')}</button>
            <button class="icon-button" id="graph-fit" aria-label="适应画布">${icon('rotate-ccw')}</button>
          </div>
        </div>
        <aside class="graph-nodelist" id="graph-nodelist">
          <label class="graph-search">${icon('search')}<input type="search" id="graph-text" aria-label="节点名称" placeholder="查找节点"></label>
          <div id="graph-nodes"></div>
        </aside>
      </div>
      ${data.truncated ? '<p class="graph-limit">当前显示近期 2,000 篇有效笔记及最多 15,000 条链接。</p>' : ''}
    </div></section>`
  const canvas = container.querySelector('.graph-canvas')
  const viewport = container.querySelector('.graph-viewport')
  const input = container.querySelector('#graph-text')
  const kind = container.querySelector('#graph-kind')
  const connected = container.querySelector('#graph-connected')
  const proposals = container.querySelector('#graph-proposals')
  const list = container.querySelector('#graph-nodes')
  const noteCount = container.querySelector('#graph-count')
  const color = getComputedStyle(document.documentElement)
  const textColor = color.getPropertyValue('--text').trim()
  const linkColor = color.getPropertyValue('--graph-link').trim()
  const accent = color.getPropertyValue('--accent').trim()
  const duration = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 260
  let hovered = null
  let selected = null
  let resetView = true
  let settling = true
  let centerAfterLayout = false
  let visible = []
  const graph = new ForceGraph(canvas, { antialias: true })
    .backgroundColor('transparent')
    .nodeLabel(node => escape(`${node.title} · ${node.owner_name}`))
    .nodeCanvasObject((node, context, scale) => {
      const active = node.id === selected
      const radius = active || node.id === hovered ? 6 : 4.3
      if (active) {
        context.beginPath()
        context.arc(node.x, node.y, radius + 4 / scale, 0, Math.PI * 2)
        context.strokeStyle = accent
        context.lineWidth = 2 / scale
        context.stroke()
      }
      context.beginPath()
      context.arc(node.x, node.y, radius, 0, Math.PI * 2)
      context.fillStyle = colors[node.kind]
      context.fill()
      if (active || visible.length < 48 || scale > 2.1 || node.id === hovered) {
        context.font = `${Math.max(3.5, 11 / scale)}px system-ui`
        context.textAlign = 'center'
        context.textBaseline = 'top'
        context.fillStyle = textColor
        context.fillText(node.title.length > 18 ? node.title.slice(0, 18) + '…' : node.title, node.x, node.y + radius + 3)
      }
    })
    .nodePointerAreaPaint((node, paint, context) => {
      context.fillStyle = paint
      context.beginPath()
      context.arc(node.x, node.y, 7, 0, Math.PI * 2)
      context.fill()
    })
    .linkColor(link => link.suggestion ? accent : linkColor)
    .linkLineDash(link => link.suggestion ? [4, 3] : null)
    .linkWidth(1.1)
    .onNodeHover(node => { hovered = node?.id })
    .onNodeClick(node => openNote(node.id))
    .cooldownTicks(115)
    .onEngineStop(() => {
      settling = false
      if (centerAfterLayout) centerSelection()
      else if (resetView) fit()
      centerAfterLayout = false
      resetView = false
    })
  graph.d3Force('link').distance(66)
  const graphPage = viewport.closest('.graph-page')
  function resizeCanvas() {
    if (window.innerWidth > 680) {
      const top = viewport.getBoundingClientRect().top + window.scrollY
      graphPage.style.setProperty('--graph-height', `${Math.max(405, Math.floor(window.innerHeight - top - 15))}px`)
    } else {
      graphPage.style.removeProperty('--graph-height')
    }
    graph.width(viewport.clientWidth).height(viewport.clientHeight)
  }
  const resize = new ResizeObserver(resizeCanvas)
  resize.observe(viewport)
  resize.observe(container.querySelector('.graph-bar'))
  window.addEventListener('resize', resizeCanvas)
  resizeCanvas()

  function showList() {
    const query = input.value.trim().toLocaleLowerCase()
    const matches = visible.filter(note => !query || note.title.toLocaleLowerCase().includes(query))
    list.innerHTML = matches.length ? matches.slice(0, 70).map(note => `
      <button type="button" class="node-row" data-node="${escape(note.id)}" aria-pressed="${note.id === selected}">
      <span class="node-dot" style="background:${colors[note.kind]}"></span>
      <span><strong>${escape(note.title)}</strong><small>${escape(kindLabel(note.kind))} · ${escape(note.owner_name)}</small></span></button>`).join('')
      + (matches.length > 70 ? '<p class="muted list-hint">输入节点名称查看更多</p>' : '')
      : '<p class="muted list-hint">没有找到节点</p>'
  }

  function openNote(id) {
    window.open(noteHref(id), '_blank', 'noopener,noreferrer')
  }

  function centerSelection() {
    const node = graph.graphData().nodes.find(item => item.id === selected)
    if (!node || !Number.isFinite(node.x) || !Number.isFinite(node.y)) return
    graph.centerAt(node.x, node.y, duration).zoom(Math.max(graph.zoom(), 1.8), duration)
  }

  list.onclick = event => {
    const button = event.target.closest('[data-node]')
    if (!button) return
    selected = button.dataset.node
    resetView = false
    centerAfterLayout = settling
    for (const row of list.querySelectorAll('[data-node]')) {
      row.setAttribute('aria-pressed', String(row === button))
    }
    const title = button.querySelector('strong').textContent
    canvas.setAttribute('aria-label', `知识图谱画布，已定位「${title}」。按回车在新标签页打开。`)
    centerSelection()
    const bounds = viewport.getBoundingClientRect()
    if (bounds.top < 0 || bounds.bottom > window.innerHeight) {
      viewport.scrollIntoView({ block: 'nearest', behavior: duration ? 'smooth' : 'instant' })
    }
    if (event.detail === 0) canvas.focus({ preventScroll: true })
  }

  canvas.onkeydown = event => {
    if (event.key === 'Enter' && selected) {
      event.preventDefault()
      openNote(selected)
    }
  }
  canvas.onpointerdown = () => { centerAfterLayout = false }

  function applyFilters() {
    const nodes = data.nodes.filter(node => !kind.value || (kind.value === 'note' ? node.kind !== 'daily' : node.kind === 'daily'))
    const ids = new Set(nodes.map(node => node.id))
    const published = data.links.filter(link => ids.has(link.source) && ids.has(link.target))
    const pending = proposals?.checked ? suggested.filter(link => ids.has(link.source) && ids.has(link.target)) : []
    const links = [...published, ...pending]
    const linked = new Set(links.flatMap(link => [link.source, link.target]))
    visible = connected.checked ? nodes.filter(node => linked.has(node.id)) : nodes
    if (selected && !visible.some(node => node.id === selected)) {
      selected = null
      canvas.setAttribute('aria-label', '知识图谱画布')
    }
    noteCount.textContent = `${visible.length} 个节点 · ${published.length} 条链接${pending.length ? ` · ${pending.length} 条待审` : ''}`
    container.querySelector('.graph-empty').hidden = visible.length > 0
    resetView = true
    settling = true
    centerAfterLayout = false
    graph.graphData({ nodes: visible.map(node => ({ ...node })), links: links.map(link => ({ ...link })) })
    showList()
  }

  const fit = () => {
    centerAfterLayout = false
    graph.zoomToFit(duration, viewport.clientWidth < 500 ? 24 : 38)
  }
  const side = container.querySelector('#graph-nodelist')
  const toggle = container.querySelector('#graph-list-toggle')
  toggle.onclick = () => {
    side.hidden = !side.hidden
    viewport.closest('.graph-grid').classList.toggle('canvas-only', side.hidden)
    toggle.textContent = side.hidden ? '显示节点列表' : '收起节点列表'
    toggle.setAttribute('aria-expanded', String(!side.hidden))
    requestAnimationFrame(() => {
      if (!container.contains(viewport)) return
      resizeCanvas()
      fit()
    })
  }
  container.querySelector('#graph-plus').onclick = () => graph.zoom(graph.zoom() * 1.35, duration)
  container.querySelector('#graph-minus').onclick = () => graph.zoom(graph.zoom() / 1.35, duration)
  container.querySelector('#graph-fit').onclick = fit
  input.oninput = showList
  kind.onchange = applyFilters
  connected.onchange = applyFilters
  if (proposals) proposals.onchange = applyFilters
  applyFilters()
  return {
    destroy() {
      resize.disconnect()
      window.removeEventListener('resize', resizeCanvas)
      graph._destructor()
    }
  }
}

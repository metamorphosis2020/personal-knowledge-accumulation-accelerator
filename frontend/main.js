import { icons } from './icons.js'
import { libraryHref, showLibrary } from './library.js'

const root = document.querySelector('#root')
const dialog = document.querySelector('#dialog')
const main = () => document.querySelector('#content')
const state = { user: null, members: [], csrf: '', note: null, graph: null, auxiliary: null, navigation: 0, searchTimer: null }
const kinds = { daily: '每日记录', article: '笔记', knowledge: '笔记' }
const titles = { '': '工作台', journal: 'Journal', knowledge: '笔记', graph: '知识图谱', family: '家庭空间',
  materials: '资料', review: '审核', study: '学习', settings: '设置', trash: '回收站' }
const navigation = [['', 'house'], ['journal', 'calendar-days'], ['knowledge', 'book-open'], ['graph', 'network'],
  ['family', 'users'], ['materials', 'folder-open'], ['review', 'list-checks'], ['study', 'circle-help']]
const formatter = (options) => new Intl.DateTimeFormat('zh-CN', { timeZone: state.user?.timezone || 'UTC', ...options })
let noticeTimer

export function escape(value = '') {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character])
}

export function icon(name) {
  return icons[name]?.replace('<svg', '<svg aria-hidden="true" focusable="false"') || ''
}

export function date(value, options = { month: 'numeric', day: 'numeric' }) {
  return value ? formatter(options).format(new Date(value)) : ''
}

function today() {
  return date(new Date(), { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })
}

export function randomId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

export async function api(path, method = 'GET', data, signal) {
  const headers = { 'X-CSRF-Token': state.csrf }
  const form = data instanceof FormData
  if (!form) headers['Content-Type'] = 'application/json'
  const response = await fetch(`/api${path}`, {
    method, signal, headers, body: form ? data : JSON.stringify(data),
  })
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(result.error || '连接失败，请重试')
    error.status = response.status
    throw error
  }
  return result
}

export function notify(message) {
  const notice = document.querySelector('#notice')
  notice.textContent = message
  notice.hidden = false
  clearTimeout(noticeTimer)
  noticeTimer = setTimeout(() => { notice.hidden = true }, 4500)
}

export function showDialog(title, content, onClose) {
  if (dialog.open) closeDialog()
  dialog.innerHTML = `<header class="dialog-header"><h2 id="dialog-title">${escape(title)}</h2>
    <button type="button" class="icon-button" aria-label="关闭" data-action="close-dialog">${icon('x')}</button></header>${content}`
  if (onClose) dialog.addEventListener('close', onClose, { once: true })
  dialog.showModal()
  return dialog
}

function clearClosedDialog() {
  if (!dialog.open) dialog.replaceChildren()
}

dialog.addEventListener('close', clearClosedDialog)

export function closeDialog() {
  if (dialog.open) dialog.close()
  clearClosedDialog()
}

export function noteHref(id) { return `/notes/${id}` }
export function kindLabel(kind) { return kinds[kind] || '' }
export function scoped(path, owner = currentOwner()) {
  if (!owner || owner === state.user?.id) return path
  const separator = path.includes('?') ? '&' : '?'
  return `${path}${separator}owner=${encodeURIComponent(owner)}`
}

function currentOwner() {
  const owner = new URLSearchParams(location.search).get('owner')
  return state.members.some(member => member.id === owner) ? owner : state.user?.id
}

function memberName(id) {
  return state.members.find(member => member.id === id)?.username || state.user?.username || ''
}

function navLink(page, name, symbol, active, owner) {
  const href = scoped(`/${page}`, owner)
  return `<a class="nav-link${page === active ? ' selected' : ''}" href="${href}" data-nav
    ${page === active ? 'aria-current="page"' : ''}>${icon(symbol)}<span>${name}</span></a>`
}

function renderShell(page, owner = currentOwner()) {
  const viewingFamily = owner !== state.user.id
  const scope = viewingFamily ? `${memberName(owner)} 的空间` : '我的知识库'
  const user = state.user
  document.documentElement.dataset.theme = user.theme
  root.innerHTML = `<div class="app">
    <aside class="sidebar" id="sidebar" aria-label="导航">
      <a class="brand" href="/" data-nav><span class="brand-mark">${icon('book-open')}</span><strong>个人知识库</strong></a>
      <div class="scope-box${viewingFamily ? ' family-scope' : ''}">
        ${icon(viewingFamily ? 'users' : 'folder')}
        <div><strong>${escape(scope)}</strong><small>${viewingFamily ? '家庭空间' : escape(user.username)}</small></div>
        ${viewingFamily ? '<a href="/" data-nav aria-label="回到我的知识库">返回</a>' : ''}
      </div>
      <nav class="nav-group" aria-label="主导航">
        ${navigation.map(([key, symbol]) => navLink(key, titles[key], symbol, page, ['journal','knowledge','graph','materials'].includes(key) ? owner : user.id)).join('')}
      </nav>
      <nav class="nav-group nav-secondary" aria-label="账号和回收站">
        ${navLink('trash', titles.trash, 'trash-2', page, user.id)}
        ${navLink('settings', titles.settings, 'settings', page, user.id)}
      </nav>
      <div class="sidebar-account"><span class="avatar">${escape(user.username.slice(0, 1).toUpperCase())}</span>
        <span>${escape(user.username)}</span><button class="icon-button" data-action="logout" title="退出登录" aria-label="退出登录">${icon('log-out')}</button>
      </div>
    </aside>
    <button class="nav-backdrop" hidden data-action="menu" aria-label="关闭导航"></button>
    <div class="app-body">
      <header class="topbar">
        <button class="icon-button menu-toggle" aria-expanded="false" aria-controls="sidebar" data-action="menu" aria-label="打开导航">${icon('menu')}</button>
        <div class="breadcrumb">${escape(scope)}<span aria-hidden="true">/</span><strong>${escape(titles[page] || '笔记')}</strong></div>
        <button class="search-button" data-action="search" aria-label="搜索笔记">${icon('search')}<span>搜索笔记</span><kbd>⌘ K</kbd></button>
      </header>
      <main id="content" class="content"><p class="loading" role="status">正在加载…</p></main>
    </div></div>`
}

function loginPage() {
  document.documentElement.dataset.theme = 'light'
  root.innerHTML = `<div class="login-layout"><main class="login-card">
    <span class="brand-mark">${icon('book-open')}</span>
    <h1>个人知识库</h1><p>登录你的家庭账号</p>
    <form id="login-form" class="form-grid">
      <label>用户名<input name="username" autocomplete="username" required autofocus></label>
      <label>密码<input name="password" type="password" autocomplete="current-password" required></label>
      <p class="form-error" role="alert" hidden></p>
      <button class="button primary" type="submit">登录 ${icon('arrow-right')}</button>
    </form>
  </main></div>`
  root.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault()
    const form = event.currentTarget
    const button = form.querySelector('button')
    button.disabled = true
    try {
      const data = await api('/login', 'POST', Object.fromEntries(new FormData(form)))
      await enter(data)
    } catch (error) {
      showFormError(form, error.message)
    } finally {
      button.disabled = false
    }
  })
}

export function showFormError(form, message) {
  const target = form.querySelector('.form-error')
  if (target) {
    target.textContent = message
    target.hidden = !message
  }
}

async function enter(info) {
  state.csrf = info.csrf
  state.user = info.user
  if (!state.user) {
    state.note?.destroy()
    state.graph?.destroy()
    state.auxiliary?.destroy()
    state.note = null
    state.graph = null
    state.auxiliary = null
    state.navigation += 1
    loginPage()
    return
  }
  state.members = (await api('/members')).members
  await render()
}

export async function navigate(path) {
  if (state.note?.dirty() && !window.confirm('还有未保存的修改。确定离开这篇笔记？')) return
  if (path !== location.pathname + location.search) history.pushState({}, '', path)
  await render()
}

async function render() {
  state.note?.destroy()
  state.graph?.destroy()
  state.auxiliary?.destroy()
  state.note = null
  state.graph = null
  state.auxiliary = null
  const token = ++state.navigation
  if (!state.user) { loginPage(); return }
  const page = location.pathname.split('/')[1]
  const id = location.pathname.split('/')[2]
  let owner = currentOwner()
  renderShell(page, owner)
  window.scrollTo(0, 0)
  const active = () => token === state.navigation
  try {
    if (page === 'notes') {
      const [{ showNote }, data] = await Promise.all([import('./note.js'), api(`/notes/${id}`)])
      if (!active()) return
      owner = data.note.owner
      renderShell(data.note.kind === 'daily' ? 'journal' : 'knowledge', owner)
      state.note = showNote(main(), data, () => openSearch(owner), note => note.kind === 'daily' ?
        scoped('/journal', owner) : libraryHref(owner, { folder: note.folder, status: note.status }))
    } else if (page === '') {
      await workbench(active)
    } else if (page === 'knowledge') {
      await showLibrary(main(), owner, owner === state.user.id, active)
    } else if (page === 'journal' || page === 'trash') {
      await journalList(active, page, owner)
    } else if (page === 'graph') {
      const all = new URLSearchParams(location.search).get('family') === '1'
      const [{ mountGraph }, data] = await Promise.all([
        import('./graph.js'), api(scoped(all ? '/graph?family=1' : '/graph', owner)),
      ])
      if (active()) state.graph = mountGraph(main(), data, owner === state.user.id, all, scoped('/graph', owner))
    } else if (page === 'materials') {
      const { showMaterials } = await import('./materials.js')
      if (active()) await showMaterials(main(), owner, owner === state.user.id, active)
    } else if (page === 'family') {
      family()
    } else if (page === 'study' || page === 'review') {
      const { showReview, showStudy } = await import('./ai.js')
      if (!active()) return
      const noteId = new URLSearchParams(location.search).get('note')
      if (page === 'review') await showReview(main(), noteId, active)
      else state.auxiliary = await showStudy(main(), noteId, active)
    } else if (page === 'settings') {
      settings()
    } else {
      upcoming(page)
    }
  } catch (error) {
    if (!active()) return
    main().innerHTML = `<section class="page"><h1>${escape(titles[page] || '笔记')}</h1>
      ${empty(error.message, 'circle-alert', '<button class="button" data-action="retry">重试</button>')}` + '</section>'
  }
}

function empty(message, symbol = 'file-text', action = '') {
  return `<div class="empty">${icon(symbol)}<p>${escape(message)}</p>${action}</div>`
}

export function noteRows(notes, match = '') {
  if (!notes.length) return empty('这里还没有笔记')
  return `<div class="note-list">${notes.map(note => `
    <a class="note-row" href="${noteHref(note.id)}${match ? `?${new URLSearchParams({ match })}` : ''}" data-nav>
      <span class="file-symbol ${note.kind}">${icon(note.kind === 'daily' ? 'calendar-days' : note.kind === 'article' ? 'file-text' : 'book-open')}</span>
      <span class="row-body"><strong>${escape(note.title)}</strong>
        <small>${escape(kindLabel(note.kind))}${note.folder ? ` · ${escape(note.folder)}` : ''}</small>
        ${note.snippet ? `<span class="snippet">${escape(note.snippet)}</span>` : ''}</span>
      ${note.favorite ? '<span class="favorite" aria-label="已收藏">★</span>' : ''}
      <time datetime="${note.updated_at}">${date(note.updated_at)}</time>
    </a>`).join('')}</div>`
}

export function newButton(kind, label, primary = false, symbol = 'plus', folder = '') {
  return `<button class="button ${primary ? 'primary' : ''}" data-action="new" data-kind="${kind}" data-folder="${escape(folder)}">${icon(symbol)}${label}</button>`
}

async function workbench(active) {
  const [{ notes }, counts, ai] = await Promise.all([api('/notes?sort=recent&limit=7'), api('/graph?summary=1'), api('/ai/status')])
  if (!active()) return
  const recent = notes.find(note => note.accessed_at)
  main().innerHTML = `<section class="page dashboard">
    <header class="page-heading"><div><p class="eyeline">${today()}</p><h1>工作台</h1></div>
      <div class="actions">${newButton('daily', '写今日记录', true, 'square-pen')}${newButton('knowledge', '新建笔记')}<a class="button" href="/knowledge" data-nav>${icon('book-open')}查看笔记</a></div>
    </header>
    <div class="dash-grid">
      <div class="panel">
        <div class="panel-heading"><h2>继续阅读或写作</h2></div>
        ${recent ? noteRows([recent]) : empty('最近打开的笔记会出现在这里', 'book-open')}
      </div>
      <a class="panel graph-card" href="/graph" data-nav>
        <span class="file-symbol knowledge">${icon('network')}</span>
        <strong>知识图谱</strong><small>${counts.notes} 篇笔记 · ${counts.links} 条链接</small><span>${icon('arrow-right')}</span>
      </a>
    </div>
    ${ai.provider || ai.review_count ? `<a class="panel workbench-ai" href="/review" data-nav>
      <span class="file-symbol knowledge">${icon('sparkles')}</span><strong>待审核建议</strong>
      <span>${ai.review_count} 条${icon('arrow-right')}</span></a>` : ''}
    ${ai.household_review_count ? `<a class="panel workbench-ai" href="/review?tab=received" data-nav>
      <span class="file-symbol knowledge">${icon('users')}</span><strong>待处理的家庭请求</strong>
      <span>${ai.household_review_count} 条${icon('arrow-right')}</span></a>` : ''}
    <section class="panel"><div class="panel-heading"><h2>近期笔记</h2>
      <label class="sort-control"><span class="visually-hidden">近期笔记排序</span><select id="recent-sort"><option value="recent">最近访问</option><option value="updated">最近修改</option></select></label>
    </div><div id="recent-list">${notes.length ? noteRows(notes) : empty('写下第一篇笔记，或创建一个知识条目。', 'file-text', newButton('knowledge', '新建笔记'))}</div></section>
  </section>`
  main().querySelector('#recent-sort').addEventListener('change', async event => {
    try {
      const response = await api(`/notes?sort=${event.target.value}&limit=7`)
      if (active()) main().querySelector('#recent-list').innerHTML = noteRows(response.notes)
    } catch (error) { notify(error.message) }
  })
}

async function journalList(active, page, owner) {
  const own = owner === state.user.id
  const journal = page === 'journal'
  let status = journal ? 'active' : 'trash'
  let offset = 0
  let requestId = 0
  main().innerHTML = `<section class="page"><header class="page-heading"><div><h1>${titles[page]}</h1>
    ${!own ? `<p>${escape(memberName(owner))} 的${journal ? ' Journal' : '回收站'}</p>` : ''}</div>
    <div class="actions">${journal && own ? newButton('daily', '写今日记录', true) : ''}</div></header>
    <section class="panel"><div class="panel-heading filter-row">${journal ?
      '<label>状态 <select id="filter-status"><option value="active">有效</option><option value="archived">归档</option></select></label>' : '<h2>已删除笔记</h2>'}
    </div><div id="library-list"></div><div id="library-pages" class="page-steps"></div></section></section>`
  const list = main().querySelector('#library-list')
  const pages = main().querySelector('#library-pages')
  async function load() {
    const token = ++requestId
    const params = new URLSearchParams({ status, kind: journal ? 'daily' : '',
      sort: journal ? 'date' : 'updated', limit: 25, offset })
    list.innerHTML = '<p class="loading" role="status">正在加载…</p>'
    try {
      const data = await api(scoped(`/notes?${params}`, owner))
      if (!active() || token !== requestId) return
      list.innerHTML = data.notes.length ? noteRows(data.notes) :
        empty(journal ? '还没有 Journal 记录' : '回收站是空的')
      pages.innerHTML = `${offset ? '<button class="button" data-step="-25">上一页</button>' : ''}
        ${data.more ? '<button class="button" data-step="25">下一页</button>' : ''}`
    } catch (error) {
      if (active() && token === requestId) list.innerHTML = empty(error.message, 'circle-alert')
    }
  }
  main().querySelector('#filter-status')?.addEventListener('change', event => {
    status = event.target.value
    offset = 0
    load()
  })
  pages.onclick = event => {
    const control = event.target.closest('[data-step]')
    if (control) { offset += Number(control.dataset.step); load() }
  }
  await load()
}

function family() {
  const members = state.members.filter(member => member.id !== state.user.id)
  main().innerHTML = `<section class="page">
    <header class="page-heading"><div><h1>家庭空间</h1><p>选择家庭成员，浏览他们的 Journal、笔记、资料和图谱。</p></div></header>
    ${members.length ? `<div class="member-grid">${members.map(member => `
      <section class="panel member-card"><div class="member-title"><span class="avatar">${escape(member.username[0].toUpperCase())}</span>
      <div><h2>${escape(member.username)}</h2></div></div>
      <div class="actions">
        <a class="button" href="${scoped('/journal', member.id)}" data-nav>${icon('calendar-days')}Journal</a>
        <a class="button" href="${scoped('/knowledge', member.id)}" data-nav>${icon('book-open')}笔记</a>
        <a class="button" href="${scoped('/materials', member.id)}" data-nav>${icon('folder-open')}资料</a>
        <a class="button" href="${scoped('/graph', member.id)}" data-nav>${icon('network')}图谱</a>
        ${state.user.is_admin ? `<a class="button" href="${scoped('/trash', member.id)}" data-nav>${icon('trash-2')}回收站</a>` : ''}
      </div></section>`).join('')}</div>`
    : `<div class="panel">${empty('暂时还没有其他家庭成员', 'users', state.user.is_admin ? '<a class="button" href="/settings" data-nav>添加家庭成员</a>' : '')}</div>`}
  </section>`
}

function settings() {
  const user = state.user
  main().innerHTML = `<section class="page"><header class="page-heading"><h1>设置</h1></header>
    <div class="settings-grid">
      <section class="panel settings-panel"><h2>显示与时区</h2><form class="form-grid" id="appearance">
        <label>主题<select name="theme"><option value="light" ${user.theme === 'light' ? 'selected' : ''}>浅色</option>
          <option value="dark" ${user.theme === 'dark' ? 'selected' : ''}>深色</option></select></label>
        <label>时区<input name="timezone" value="${escape(user.timezone)}" required></label>
        <p class="form-error" role="alert" hidden></p><button class="button primary">保存设置</button>
      </form></section>
      <section class="panel settings-panel"><h2>AI 自动分析</h2><form class="form-grid" id="automatic">
        <label class="ai-auto-check"><input name="ai_auto" type="checkbox" ${user.ai_auto ? 'checked' : ''}> 使用 Codex 时，保存后自动分析</label>
        <label class="ai-auto-check"><input name="ai_openai_auto" type="checkbox" ${user.ai_openai_auto ? 'checked' : ''}> 使用 OpenAI 兼容 API 时，保存后自动分析</label>
        <p class="muted">开关应用到自己拥有的笔记。分析会将当前笔记和全家知识库中匹配的片段发给所选提供者，API 调用可能按服务商的账户计费。</p>
        <p class="form-error" role="alert" hidden></p><button class="button primary">保存分析设置</button>
      </form></section>
      ${user.is_admin ? '<section class="panel settings-panel" id="ai-provider-panel"><h2>AI 提供者</h2><p class="muted">正在读取配置…</p></section>' : ''}
      <section class="panel settings-panel"><h2>更改密码</h2><form class="form-grid" id="password">
        <label>当前密码<input name="old_password" type="password" autocomplete="current-password" required></label>
        <label>新密码<input name="new_password" type="password" minlength="10" autocomplete="new-password" required></label>
        <p class="form-error" role="alert" hidden></p><button class="button primary">更新密码</button>
      </form></section>
      ${user.is_admin ? `<section class="panel settings-panel"><h2>用户管理</h2><form class="form-grid" id="create-user">
        <label>用户名<input name="username" autocomplete="off" minlength="2" maxlength="48" required></label>
        <label>初始密码<input name="password" type="password" minlength="10" autocomplete="new-password" required></label>
        <p class="form-error" role="alert" hidden></p><button class="button primary">创建账号</button>
      </form><form class="form-grid" id="reset-member-password">
        <h3>重置成员密码</h3>
        <label>家庭账号<select name="member" required></select></label>
        <label>新密码<input name="password" type="password" minlength="10" maxlength="512" autocomplete="new-password" required></label>
        <p class="form-error" role="alert" hidden></p><button class="button">重置密码</button>
      </form></section>` : ''}
    </div></section>`
  function refreshMemberChoices() {
    const list = main().querySelector('#reset-member-password select')
    if (list) list.innerHTML = '<option value="">请选择</option>' + state.members.map(member =>
      `<option value="${member.id}">${escape(member.username)}${member.id === user.id ? '（当前账号）' : ''}</option>`).join('')
  }
  refreshMemberChoices()
  for (const [id, path, method, success] of [
    ['appearance', '/settings', 'PATCH', '设置已保存'],
    ['automatic', '/settings', 'PATCH', '分析设置已保存'],
    ['password', '/password', 'POST', '密码已更新，其他会话已退出'],
    ['create-user', '/members', 'POST', '已创建家庭成员'],
    ['reset-member-password', '/members', 'POST', '密码已重置，原有会话已退出'],
  ]) {
    main().querySelector(`#${id}`)?.addEventListener('submit', async event => {
      event.preventDefault()
      const form = event.currentTarget
      const button = form.querySelector('button')
      button.disabled = true
      showFormError(form, '')
      try {
        const values = id === 'automatic'
          ? { ai_auto: form.elements.ai_auto.checked, ai_openai_auto: form.elements.ai_openai_auto.checked }
          : Object.fromEntries(new FormData(form))
        let url = path
        if (id === 'reset-member-password') {
          const name = form.elements.member.selectedOptions[0].textContent
          if (!window.confirm(`重置 ${name} 的密码并退出其其他会话？`)) return
          url = `/members/${values.member}/password`
          delete values.member
        }
        const result = await api(url, method, values)
        if (result.user) {
          state.user = result.user
          state.csrf = result.csrf
          document.documentElement.dataset.theme = state.user.theme
        }
        if (result.members) {
          state.members = result.members
          refreshMemberChoices()
        }
        if (!['appearance', 'automatic'].includes(id)) form.reset()
        notify(success)
      } catch (error) { showFormError(form, error.message) }
      finally { button.disabled = false }
    })
  }
  if (user.is_admin) loadAIProvider(main().querySelector('#ai-provider-panel'))
}

async function loadAIProvider(panel) {
  let current
  try { current = await api('/ai/providers') }
  catch (error) {
    panel.querySelector('p').textContent = error.message
    return
  }
  if (!panel.isConnected) return
  panel.innerHTML = `<h2>AI 提供者</h2><form class="form-grid" id="ai-provider">
    <label>当前提供者<select name="provider"><option value="codex">Codex</option><option value="openai">OpenAI 兼容 API</option></select></label>
    <p id="ai-provider-status" class="muted"></p>
    <div id="codex-provider-details" class="form-grid">
      <label>模型 ID<input id="codex-model" aria-label="Codex 模型 ID" readonly></label>
      <label>推理强度<input id="codex-effort" aria-label="Codex 推理强度" readonly></label>
    </div>
    <details id="compatible-provider" class="provider-options">
      <summary>OpenAI 兼容 API 配置</summary>
      <fieldset class="form-grid">
        <label>API Base URL<input name="base_url" type="url" required maxlength="380" spellcheck="false"
          placeholder="https://api.openai.com/v1"></label>
        <label>接口格式<select name="protocol"><option value="responses">Responses</option>
          <option value="chat">Chat Completions</option></select></label>
        <label>模型 ID<input name="model" required maxlength="200" spellcheck="false"></label>
        <label>API Key<input name="api_key" type="password" maxlength="512" autocomplete="new-password" spellcheck="false"></label>
        <label class="ai-auto-check" id="ai-web-search"><input name="web_search" type="checkbox"> 服务商支持 Responses 联网搜索</label>
        <label class="ai-auto-check" id="ai-json-mode"><input name="json_mode" type="checkbox"> 使用服务商的 JSON 模式</label>
        <label class="ai-auto-check" id="ai-clear-key"><input name="clear_key" type="checkbox"> 清除已保存的 API Key</label>
      </fieldset>
    </details>
    <p class="muted">提供者对全家生效，自动分析由各成员单独设置。</p>
    <p class="form-error" role="alert" hidden></p><button class="button primary">保存提供者</button>
  </form>`
  const form = panel.querySelector('form')
  const { provider, base_url: base, protocol, model, api_key: key, clear_key: clearKey,
    web_search: webSearch, json_mode: jsonMode } = form.elements
  const status = form.querySelector('#ai-provider-status')
  const codexDetails = form.querySelector('#codex-provider-details')
  const codexModel = form.querySelector('#codex-model')
  const codexEffort = form.querySelector('#codex-effort')
  const compatible = form.querySelector('#compatible-provider')
  const fields = compatible.querySelector('fieldset')
  const clearLabel = form.querySelector('#ai-clear-key')
  let codex = current.codex

  function renderStatus() {
    const states = {ready: 'Codex 已连接', auth: '服务器上的 Codex 账号需要重新登录', unavailable: 'Codex 后台暂未就绪'}
    status.textContent = current.provider === 'codex'
      ? (current.codex_configured ? states[codex?.state] || states.unavailable : '服务器尚未配置 Codex')
      : '当前使用 OpenAI 兼容 API · ' + (current.has_key ? 'API Key 已保存' : 'API Key 未保存')
    codexModel.value = codex?.model || '暂未取得'
    codexEffort.value = codex?.reasoning_effort || '暂未取得'
  }

  function renderOptions() {
    const chosenCodex = provider.value === 'codex'
    codexDetails.hidden = !chosenCodex
    fields.disabled = chosenCodex && !compatible.open
    const sameAddress = base.value.trim().replace(/\/+$/, '') === current.base_url
    const canKeepKey = current.has_key && sameAddress
    const local = base.value.trim().startsWith('http://')
    key.placeholder = canKeepKey ? '留空保留同一地址的 Key' : local ? '内网服务无需认证时可留空' : '输入此服务商的 API Key'
    key.required = !chosenCodex && !canKeepKey && !local
    clearLabel.hidden = !canKeepKey || (!chosenCodex && !local)
    clearKey.disabled = clearLabel.hidden
    if (clearKey.disabled) clearKey.checked = false
    form.querySelector('#ai-web-search').hidden = protocol.value !== 'responses'
    form.querySelector('#ai-json-mode').hidden = protocol.value !== 'chat'
  }
  function selectProvider() {
    const chosenCodex = provider.value === 'codex'
    compatible.open = !chosenCodex
    compatible.querySelector('summary').hidden = !chosenCodex
    renderOptions()
  }
  function applyConfig() {
    provider.value = current.provider
    model.value = current.model
    base.value = current.base_url
    protocol.value = current.protocol
    webSearch.checked = current.web_search
    jsonMode.checked = current.json_mode
    key.value = ''
    clearKey.checked = false
    codex = current.codex
    selectProvider()
    renderStatus()
  }
  applyConfig()
  provider.onchange = selectProvider
  compatible.ontoggle = protocol.onchange = base.oninput = renderOptions

  async function refreshCodex() {
    if (!panel.isConnected) return
    if (provider.value === 'codex') {
      try { ({ codex } = await api('/ai/providers')) }
      catch { codex = null }
      renderStatus()
    }
    if (panel.isConnected) setTimeout(refreshCodex, 10000)
  }
  setTimeout(refreshCodex, 10000)

  form.onsubmit = async event => {
    event.preventDefault()
    const button = form.querySelector('button')
    button.disabled = true
    showFormError(form, '')
    try {
      const values = fields.disabled ? { provider: provider.value } : {
        provider: provider.value, base_url: base.value.trim(), protocol: protocol.value, model: model.value.trim(),
        api_key: key.value.trim(), clear_key: clearKey.checked, web_search: webSearch.checked, json_mode: jsonMode.checked,
      }
      current = await api('/ai/providers', 'PATCH', values)
      applyConfig()
      notify('AI 提供者已保存')
    } catch (error) { showFormError(form, error.message) }
    finally { button.disabled = false }
  }
}

function upcoming(page) {
  const description = {
  }
  main().innerHTML = `<section class="page"><header class="page-heading"><h1>${escape(titles[page] || '页面')}</h1></header>
    <div class="panel">${empty(description[page] || '此页面暂不可用', 'folder-open')}</div></section>`
}

function openSearch(owner = currentOwner()) {
  const title = owner === state.user.id ? '搜索我的知识库' : `搜索 ${memberName(owner)} 的空间`
  const modal = showDialog(title, `<div class="dialog-body">
    <label class="search-field">${icon('search')}<input id="search-text" type="search" placeholder="关键词" autocomplete="off" autofocus aria-label="关键词"></label>
    <label class="search-type">笔记类型 <select id="search-type"><option value="">全部</option>
      <option value="daily">Journal</option><option value="note">笔记</option></select></label>
    <div id="search-results" aria-live="polite"></div></div>`)
  const text = modal.querySelector('#search-text')
  const kind = modal.querySelector('#search-type')
  const results = modal.querySelector('#search-results')
  let sequence = 0
  function run() {
    const id = ++sequence
    clearTimeout(state.searchTimer)
    results.innerHTML = ''
    if (!text.value.trim()) return
    state.searchTimer = setTimeout(async () => {
      const params = new URLSearchParams({ q: text.value.trim() })
      if (kind.value) params.set('kind', kind.value)
      try {
        const response = await api(scoped(`/search?${params}`, owner))
        if (id === sequence && modal.open) results.innerHTML = response.notes.length ? noteRows(response.notes, text.value.trim()) : empty('没有找到符合条件的笔记', 'search')
      } catch (error) {
        if (id === sequence && modal.open) results.innerHTML = empty(error.message, 'circle-alert')
      }
    }, 180)
  }
  text.addEventListener('input', run)
  kind.addEventListener('change', run)
}

async function create(kind, button) {
  button.disabled = true
  button.dataset.requestId ||= randomId()
  try {
    const data = await api('/notes', 'POST', { id: button.dataset.requestId, kind, folder: button.dataset.folder || '' })
    delete button.dataset.requestId
    await navigate(noteHref(data.id))
  } catch (error) { notify(error.message) }
  finally { button.disabled = false }
}

document.addEventListener('click', async event => {
  const link = event.target.closest('a[data-nav]')
  if (link && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && event.button === 0) {
    event.preventDefault()
    closeDialog()
    await navigate(link.getAttribute('href'))
    return
  }
  const button = event.target.closest('button[data-action]')
  if (!button) return
  switch (button.dataset.action) {
    case 'menu': {
      const open = root.querySelector('.app')?.classList.toggle('nav-open')
      root.querySelector('.nav-backdrop').hidden = !open
      root.querySelector('.menu-toggle').setAttribute('aria-expanded', String(Boolean(open)))
      break
    }
    case 'new': await create(button.dataset.kind, button); break
    case 'search': openSearch(state.note?.owner || currentOwner()); break
    case 'close-dialog': closeDialog(); break
    case 'retry': await render(); break
    case 'logout':
      if (state.note?.dirty() && !window.confirm('还有未保存的修改。确定退出？')) return
      try {
        await api('/logout', 'POST', {})
        history.replaceState({}, '', '/')
        await enter(await api('/session'))
      } catch (error) { notify(error.message) }
      break
    default: break
  }
})

document.addEventListener('keydown', event => {
  if (state.user && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (!dialog.open) openSearch(state.note?.owner || currentOwner())
  }
})
window.addEventListener('beforeunload', event => {
  if (state.note?.dirty()) {
    event.preventDefault()
    event.returnValue = ''
  }
})
window.addEventListener('popstate', () => {
  if (state.note?.dirty() && !window.confirm('还有未保存的修改。确定离开这篇笔记？')) {
    history.pushState({}, '', noteHref(state.note.id))
  } else {
    render()
  }
})

api('/session').then(enter).catch(error => {
  root.innerHTML = `<main class="login-layout"><div class="login-card"><h1>连接失败</h1><p>${escape(error.message)}</p><a href="/" class="button primary">重新连接</a></div></main>`
})

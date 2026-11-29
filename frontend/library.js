import { api, closeDialog, escape, icon, navigate, newButton, noteRows, scoped, showDialog, showFormError } from './main.js'

export function libraryHref(owner, { folder = null, all = false, status = 'active' } = {}) {
  const params = new URLSearchParams()
  if (folder !== null) params.set('folder', folder)
  if (all) params.set('view', 'all')
  if (status === 'archived') params.set('status', status)
  return scoped(params.size ? `/knowledge?${params}` : '/knowledge', owner)
}

function folderName(path) {
  return path ? path.split('/').at(-1) : '未归类'
}

function categoryCard(url, symbol, title, amount, highlighted = false) {
  return `<a class="category-card${highlighted ? ' category-summary' : ''}" href="${escape(url)}" data-nav>
    <span class="category-icon">${icon(symbol)}</span><span class="category-title">${escape(title)}</span>
    <span class="category-count">${amount} 篇笔记</span><span class="category-arrow">${icon('arrow-right')}</span></a>`
}

function folderCards(rows, parent, owner, status) {
  const prefix = parent ? `${parent}/` : ''
  return rows.filter(row => row.folder && row.folder.startsWith(prefix) && !row.folder.slice(prefix.length).includes('/'))
    .map(row => categoryCard(libraryHref(owner, { folder: row.folder, status }), 'folder', folderName(row.folder),
      rows.reduce((count, candidate) => count + (candidate.folder === row.folder ||
        candidate.folder.startsWith(`${row.folder}/`) ? candidate[status] : 0), 0))).join('')
}

function breadcrumbs(folder, all, owner, status) {
  if (folder === null && !all) return ''
  const root = `<a href="${escape(libraryHref(owner, { status }))}" data-nav>笔记</a>`
  const parts = folder ? folder.split('/') : [all ? '全部笔记' : '未归类']
  const nav = parts.map((part, i) => {
    if (i === parts.length - 1) return `<span aria-current="page">${escape(part)}</span>`
    const path = parts.slice(0, i + 1).join('/')
    return `<a href="${escape(libraryHref(owner, { folder: path, status }))}" data-nav>${escape(part)}</a>`
  })
  return `<nav class="library-breadcrumb" aria-label="文件夹路径">${[root, ...nav].join('<span aria-hidden="true">/</span>')}</nav>`
}

function openFolderCreation(parent, owner, status) {
  const modal = showDialog(parent ? '新建子文件夹' : '新建文件夹', `<form class="dialog-body form-grid">
    ${parent ? `<p class="muted">上级文件夹 · ${escape(parent)}</p>` : ''}
    <label>文件夹名称<input name="name" required maxlength="200" autofocus autocomplete="off"></label>
    <p class="form-error" role="alert" hidden></p>
    <button type="submit" class="button primary">创建文件夹</button></form>`)
  modal.querySelector('form').onsubmit = async event => {
    event.preventDefault()
    const form = event.currentTarget
    const button = form.querySelector('button')
    button.disabled = true
    try {
      const { path } = await api('/folders', 'POST', { name: form.elements.name.value, parent })
      closeDialog()
      await navigate(libraryHref(owner, { folder: path, status }))
    } catch (error) {
      showFormError(form, error.message)
    } finally {
      button.disabled = false
    }
  }
}

export async function showLibrary(container, owner, own, active) {
  const params = new URLSearchParams(location.search)
  const folder = params.get('folder')
  const all = params.get('view') === 'all' && folder === null
  const status = params.get('status') === 'archived' ? 'archived' : 'active'
  const overview = folder === null && !all
  const { folders } = await api(scoped('/folders', owner))
  if (!active()) return
  const cards = all || folder === '' ? '' : folderCards(folders, folder || '', owner, status)
  const total = folders.reduce((count, row) => count + row[status], 0)
  const rootNotes = folders.find(row => row.folder === '')?.[status] || 0
  const heading = overview ? '笔记' : all ? '全部笔记' : folderName(folder)
  const noteFolder = folder || ''
  const archive = status === 'active' ? 'archived' : 'active'
  const archiveUrl = libraryHref(owner, { folder, all, status: archive })
  container.innerHTML = `<section class="page library-page">
    ${breadcrumbs(folder, all, owner, status)}
    <header class="page-heading">
      <div><h1>${escape(heading)}</h1>${status === 'archived' || !own ?
        `<p>${[status === 'archived' ? '已归档' : '', !own ? '家庭成员的笔记' : ''].filter(Boolean).join(' · ')}</p>` : ''}</div>
      <div class="actions">
        <a class="button" href="${escape(archiveUrl)}" data-nav>${icon('archive')}${status === 'active' ? '查看归档' : '查看有效笔记'}</a>
        ${own && status === 'active' ? `<button id="new-folder" class="button">${icon('folder')} ${noteFolder ? '新建子文件夹' : '新建文件夹'}</button>
          ${newButton('knowledge', '新建笔记', true, 'plus', noteFolder)}` : ''}
      </div>
    </header>
    ${overview ? `<div class="category-grid library-shortcuts">
      ${categoryCard(libraryHref(owner, { all: true, status }), 'book-open', '全部笔记', total, true)}
      ${categoryCard(libraryHref(owner, { folder: '', status }), 'file-text', '未归类', rootNotes)}</div>` : ''}
    ${cards ? `<section class="categories"><h2>${overview ? '文件夹' : '子文件夹'}</h2><div class="category-grid">${cards}</div></section>` : ''}
    ${overview ? '' : '<section class="panel folder-notes"><div id="library-list"></div><div id="library-pages" class="page-steps"></div></section>'}
  </section>`
  container.querySelector('#new-folder')?.addEventListener('click', () => openFolderCreation(noteFolder, owner, status))
  if (overview) return
  const list = container.querySelector('#library-list')
  const pages = container.querySelector('#library-pages')
  let offset = 0
  let requestId = 0
  async function load() {
    const token = ++requestId
    const query = new URLSearchParams({ kind: 'note', status, sort: 'updated', limit: 25, offset })
    if (!all) query.set('folder', folder)
    list.innerHTML = '<p class="loading" role="status">正在加载笔记…</p>'
    try {
      const data = await api(scoped(`/notes?${query}`, owner))
      if (!active() || token !== requestId) return
      list.innerHTML = noteRows(data.notes)
      pages.innerHTML = `${offset ? '<button class="button" data-step="-25">上一页</button>' : ''}
        ${data.more ? '<button class="button" data-step="25">下一页</button>' : ''}`
    } catch (error) {
      if (active() && token === requestId) list.innerHTML = `<p class="empty">${escape(error.message)}</p>`
    }
  }
  pages.onclick = event => {
    const control = event.target.closest('[data-step]')
    if (control) { offset += Number(control.dataset.step); load() }
  }
  await load()
}

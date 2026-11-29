import { Editor } from '@tiptap/core'
import StarterKit from '@tiptap/starter-kit'
import { Markdown } from '@tiptap/markdown'
import { Image } from '@tiptap/extension-image'
import { TaskItem, TaskList } from '@tiptap/extension-list'
import { TableKit } from '@tiptap/extension-table'
import { annotations, openStudyPanel } from './ai.js'
import { materialRows } from './materials.js'
import { showImagePicker, storeImage, transferredImages } from './note-images.js'
import { proposeHouseholdLink, showNoteAccess } from './note-access.js'

import { api, closeDialog, date, escape, icon, kindLabel, navigate, noteHref, notify, scoped, showDialog, showFormError } from './main.js'

const toolbar = [
  ['h1', '一级标题', 'H1'], ['h2', '二级标题', 'H2'], ['h3', '三级标题', 'H3'],
  ['bold', '粗体', '<b>B</b>'], ['italic', '斜体', '<i>I</i>'], ['strike', '删除线', '<s>S</s>'],
  ['bullet', '无序列表', icon('list')], ['ordered', '有序列表', icon('list-ordered')],
  ['tasks', '任务列表', icon('list-checks')], ['quote', '引用', icon('quote')],
  ['code', '行内代码', icon('code')], ['code-block', '代码块', '<span>{ }</span>'],
  ['table', '插入表格', icon('table')], ['rule', '分隔线', '—'],
  ['note-link', '插入笔记链接', icon('link-2')], ['external-link', '插入网页链接', icon('link')],
  ['image', '插入图片', icon('image') + '<span>图片</span>'], ['undo', '撤销', icon('rotate-ccw')], ['redo', '重做', '↪'],
]

function linkedNotes(title, notes) {
  return `<section class="related-section"><h2>${title}</h2>${notes.length ? `
    <ul class="related-list">${notes.map(note => `<li><a href="${noteHref(note.id)}" data-nav>${icon('file-text')}
    ${escape(note.title)} <small>${escape(note.owner_name)}${note.status === 'trash' ? ' · 已移入回收站' : ''}</small></a></li>`).join('')}</ul>`
  : '<p class="muted">暂无</p>'}</section>`
}

export function showNote(container, data, openSearch, backHref) {
  let note = data.note
  let originalBody = data.body
  const editable = data.editable && note.status !== 'trash'
  const kind = kindLabel(note.kind)
  const statusLabel = { active: '有效', archived: '已归档', trash: '回收站' }[note.status]
  container.innerHTML = `<section class="note-page">
    <header class="note-top">
      <a class="back" href="${note.status === 'trash' ? '/trash' : escape(backHref(note))}" data-nav>${icon('arrow-left')} 返回</a>
      <div class="note-tools">
        <span id="save-state" class="save-state" role="status">${data.git_pending ? '正文已保存，版本记录待完成' : editable ? '已保存' : statusLabel}</span>
        ${data.can_manage && note.status === 'active' ? `<button id="open-ai" class="button compact${note.kind === 'daily' ? ' primary' : ''}">${icon('sparkles')} ${note.kind === 'daily' ? 'AI 整理成笔记' : 'AI 学习'}</button>` : ''}
        ${editable ? '<button id="save" class="button compact">保存</button>' : ''}
        <details class="overflow"><summary class="icon-button" aria-label="笔记操作">${icon('more-horizontal')}</summary>
          <div class="overflow-menu">
            ${data.imported ? `<a href="/api/notes/${note.id}/original">${icon('file-text')} 下载迁移原件</a>` : ''}
            <button id="history">${icon('rotate-ccw')} 历史版本</button>
            <button id="find">${icon('search')} 搜索此空间</button>
            ${data.can_manage && note.status === 'active' ? `<button id="propose-link">${icon('link-2')} 提议跨成员双链</button>` : ''}
            ${data.can_manage && editable ? `<button id="note-access">${icon('users')} ${note.kind === 'daily' ? '协作编辑' : '协作与所有权'}</button>` : ''}
            ${data.can_manage && editable ? `<button id="favorite">${icon('star')} ${note.favorite ? '取消收藏' : '收藏'}</button>
              <button id="archive">${icon('archive')} ${note.status === 'archived' ? '取消归档' : '归档'}</button>
              <button id="trash">${icon('trash-2')} 移入回收站</button>` : ''}
            ${data.can_manage && note.status === 'trash' ? `<button id="restore">${icon('rotate-ccw')} 恢复笔记</button>` : ''}
          </div>
        </details>
      </div>
    </header>
    <article class="document">
      <div class="document-meta">
        <span class="kind-pill ${note.kind}">${escape(kind)}</span>
        <span>${note.journal_date || note.source_date || date(note.updated_at, { year: 'numeric', month: 'long', day: 'numeric' })}</span>
        ${data.owned ? '' : `<span class="readonly-pill">所有者 ${escape(note.owner_name)} · ${data.can_manage ? '管理员' : editable ? '协作编辑' : '只读'}</span>`}
      </div>
      ${editable ? `<input id="note-title" class="note-title-input" maxlength="200" aria-label="标题" value="${escape(note.title)}">`
      : `<h1 class="note-title">${escape(note.title)}</h1>`}
      ${editable && note.kind !== 'daily' ? `<div class="editor-meta">
        <label>${icon('folder')} <input id="note-folder" maxlength="200" aria-label="文件夹" placeholder="未归类"
          list="note-folders" value="${escape(note.folder)}"></label><datalist id="note-folders"></datalist>
        <label><span>#</span> <input id="note-tags" aria-label="标签，用逗号分隔" placeholder="添加标签，用逗号分隔" value="${escape(note.tags.join('，'))}"></label>
      </div>` : `${note.tags.length || note.folder ? `<p class="muted">${escape([note.folder, ...note.tags.map(tag => '#' + tag)].filter(Boolean).join(' · '))}</p>` : ''}`}
      ${editable ? `<div class="toolbar" role="group" aria-label="格式工具栏">
        ${toolbar.map(([action, label, content]) => `<button type="button" data-format="${action}" class="icon-button" title="${label}" aria-label="${label}">${content}</button>`).join('')}
      </div><p class="image-upload-state muted" role="status" hidden></p>` : ''}
      <div id="editor" class="editor${editable ? ' editable' : ''}"></div>
      ${annotations(data.annotations)}
      ${data.materials?.length ? `<section class="note-materials"><h2>随附资料</h2>${materialRows(data.materials, true)}</section>` : ''}
      <div id="relationships" class="relationships"></div>
    </article></section>`
  const output = container.querySelector('#save-state')
  const saveButton = container.querySelector('#save')
  const titleInput = container.querySelector('#note-title')
  const folderInput = container.querySelector('#note-folder')
  const tagsInput = container.querySelector('#note-tags')
  const imageStatus = container.querySelector('.image-upload-state')
  let timer
  let editCount = 0
  let savedCount = 0
  let bodyChanges = 0
  let savedBodyChanges = 0
  let positionTimer
  let saving
  let destroyed = false
  let imageUploads = 0
  const extensions = [
    StarterKit.configure({
      heading: { levels: [1, 2, 3] },
      underline: false,
      link: {
        openOnClick: false,
        autolink: false,
        HTMLAttributes: { target: '_blank', rel: 'noopener noreferrer' },
        isAllowedUri: url => /^https?:\/\//i.test(url) || /^\/notes\/[0-9a-f-]{36}$/i.test(url),
      },
    }),
    Markdown, Image.configure({ inline: true, allowBase64: false }), TaskList, TaskItem.configure({ nested: true }), TableKit,
  ]
  const editor = new Editor({
    element: container.querySelector('#editor'),
    extensions,
    content: originalBody,
    contentType: 'markdown',
    editable,
    editorProps: {
      attributes: { 'aria-label': '正文', 'aria-multiline': 'true', role: 'textbox' },
      handlePaste(view, event) {
        return acceptImages(event, event.clipboardData, view.state.selection.to)
      },
      handleDrop(view, event, _slice, moved) {
        if (moved) return false
        const position = view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos
        return acceptImages(event, event.dataTransfer, position)
      },
    },
    onUpdate() {
      bodyChanges += 1
      schedule()
    },
  })
  function acceptImages(event, transfer, position) {
    if (!editable) return false
    const files = transferredImages(transfer)
    if (!files.length) return false
    event.preventDefault()
    uploadImages(files, position).then(({ error }) => { if (error && !destroyed) notify(error) })
    return true
  }

  async function uploadImages(files, position = editor.state.selection.to, alt = '') {
    // Keep the original insertion point while the user continues editing.
    let anchor = position
    const mapAnchor = ({ transaction }) => { anchor = transaction.mapping.map(anchor, -1) }
    editor.on('transaction', mapAnchor)
    imageUploads += 1
    imageStatus.hidden = false
    imageStatus.textContent = '正在上传图片…'
    const images = []
    const failures = []
    try {
      for (const file of files) {
        if (destroyed) break
        try { images.push(await storeImage(note.id, file, files.length === 1 ? alt : '')) }
        catch (error) { failures.push(`${file.name || '图片'} · ${error.message}`) }
      }
      if (destroyed) return { inserted: 0, error: '' }
      let inserted = 0
      if (images.length) {
        const { doc, selection } = editor.state
        const updateSelection = selection.empty && selection.to === anchor
        try {
          if (editor.commands.insertContentAt(anchor, images, { updateSelection }) && !doc.eq(editor.state.doc)) {
            inserted = images.length
          }
        } catch {
          // A code block or another restricted position may reject an image node.
        }
        if (!inserted) failures.push('无法在此处插入图片，请把光标移到普通段落后重试。')
      }
      return { inserted, error: failures.join('；') }
    } finally {
      editor.off('transaction', mapAnchor)
      imageUploads -= 1
      imageStatus.hidden = imageUploads === 0
    }
  }

  function updateLinks(links) {
    container.querySelector('#relationships').innerHTML =
      linkedNotes('出链', links.outgoing) + linkedNotes('反向链接', links.incoming)
  }
  updateLinks(data)
  const folderChoices = container.querySelector('#note-folders')
  if (folderChoices) {
    api(scoped('/folders', note.owner)).then(({ folders }) => {
      if (!destroyed) folderChoices.innerHTML = folders.filter(row => row.folder)
        .map(row => `<option value="${escape(row.folder)}"></option>`).join('')
    }).catch(() => {})
  }

  function updateStatus(text, failed = false) {
    output.textContent = text
    output.classList.toggle('failed', failed)
  }

  function schedule() {
    if (!editable || destroyed) return
    editCount += 1
    clearTimeout(timer)
    updateStatus('有未保存修改')
    timer = setTimeout(save, 2000)
  }

  async function save(extra = null) {
    clearTimeout(timer)
    if (saving) {
      const success = await saving
      if (!success) return false
    }
    if (editCount === savedCount && !extra) return true
    const snapshot = editCount
    const bodySnapshot = bodyChanges
    const payload = { version: note.version }
    let markdown
    if (editCount !== savedCount) {
      if (bodySnapshot !== savedBodyChanges) {
        markdown = editor.getMarkdown()
        payload.body = markdown
      }
      payload.title = titleInput.value
      if (folderInput) payload.folder = folderInput.value
      if (tagsInput) payload.tags = tagsInput.value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean)
    }
    Object.assign(payload, extra)
    updateStatus('保存中…')
    saving = (async () => {
      try {
        const updated = await api(`/notes/${note.id}`, 'PATCH', payload)
        note = updated.note
        if (markdown !== undefined) originalBody = markdown
        savedCount = snapshot
        savedBodyChanges = bodySnapshot
        if (destroyed) return true
        updateLinks(updated)
        if (note.status !== 'trash') container.querySelector('.back').setAttribute('href', backHref(note))
        if (savedCount === editCount) {
          updateStatus(updated.git_pending ? '正文已保存，版本记录待完成' : '已保存')
          if (titleInput) titleInput.value = note.title
        } else {
          updateStatus('有未保存修改')
        }
        return true
      } catch (error) {
        if (!destroyed) {
          updateStatus(error.status === 409 ? '版本冲突，修改仍在编辑器中' : '保存失败，修改仍在编辑器中', true)
          notify(error.message)
        }
        return false
      } finally { saving = null }
    })()
    return saving
  }

  saveButton?.addEventListener('click', () => save())
  container.querySelector('#open-ai')?.addEventListener('click', () => openStudyPanel(note, () => save()))
  container.querySelector('#note-access')?.addEventListener('click', async () => {
    container.querySelector('.overflow').open = false
    if (await save()) await showNoteAccess(note).catch(error => notify(error.message))
  })
  container.querySelector('#propose-link')?.addEventListener('click', async () => {
    container.querySelector('.overflow').open = false
    if (await save()) proposeHouseholdLink(note)
  })
  for (const input of [titleInput, folderInput, tagsInput]) input?.addEventListener('input', schedule)
  const noteKeys = event => {
    if (editable && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      save()
    }
  }
  document.addEventListener('keydown', noteKeys)

  for (const [selector, change] of [
    ['#favorite', () => ({ favorite: !note.favorite })],
    ['#archive', () => ({ status: note.status === 'archived' ? 'active' : 'archived' })],
    ['#trash', () => ({ status: 'trash' })], ['#restore', () => ({ status: 'active' })],
  ]) {
    container.querySelector(selector)?.addEventListener('click', async () => {
      if (await save(change())) {
        if (selector === '#trash') await navigate('/trash')
        else await navigate(noteHref(note.id))
      }
    })
  }
  container.querySelector('#find').onclick = () => openSearch()
  container.querySelector('#history').onclick = async () => {
    try { await showHistory(note, originalBody, editable, save) }
    catch (error) { notify(error.message) }
  }
  container.querySelector('#editor').addEventListener('click', event => {
    const link = event.target.closest('a[href]')
    if (!link) return
    const href = link.getAttribute('href')
    if (editable && !event.metaKey && !event.ctrlKey) {
      event.preventDefault()
    } else if (/^\/notes\/[0-9a-f-]{36}$/i.test(href)) {
      event.preventDefault()
      navigate(href)
    }
  })

  const tools = container.querySelector('.toolbar')
  if (tools) {
    tools.addEventListener('mousedown', event => event.preventDefault())
    tools.addEventListener('click', event => {
      const action = event.target.closest('[data-format]')?.dataset.format
      if (action === 'image') showImagePicker(editor, uploadImages)
      else if (action) applyFormat(editor, action, note)
    })
  }
  const match = new URLSearchParams(location.search).get('match')?.trim().toLowerCase()
  const searchScroll = () => {
    if (!match) return false
    const candidates = [titleInput || container.querySelector('.note-title'),
      ...editor.view.dom.querySelectorAll('p, h1, h2, h3, pre, li')]
    const target = candidates.find(element => (element.value || element.textContent).toLowerCase().includes(match))
    if (!target) return false
    if (target === titleInput) {
      titleInput.classList.add('search-hit')
    } else if (globalThis.Highlight && globalThis.CSS?.highlights) {
      const range = document.createRange()
      range.selectNodeContents(target)
      CSS.highlights.set('note-search', new Highlight(range))
    }
    target.scrollIntoView({ block: 'center' })
    return true
  }
  if (data.owned) {
    const recordPosition = () => api(`/notes/${note.id}/position`, 'POST', { position: Math.max(0, Math.round(window.scrollY)) }).catch(() => {})
    const onScroll = () => {
      clearTimeout(positionTimer)
      positionTimer = setTimeout(recordPosition, 360)
    }
    requestAnimationFrame(() => {
      if (destroyed) return
      if (!searchScroll()) window.scrollTo(0, note.read_position || 0)
      window.addEventListener('scroll', onScroll)
      recordPosition()
    })
    data.removeScrollListener = () => window.removeEventListener('scroll', onScroll)
  } else {
    requestAnimationFrame(() => { if (!destroyed) searchScroll() })
  }
  return { owner: note.owner, id: note.id, dirty: () => imageUploads > 0 || editCount !== savedCount,
    destroy() {
      destroyed = true
      clearTimeout(timer)
      clearTimeout(positionTimer)
      data.removeScrollListener?.()
      document.removeEventListener('keydown', noteKeys)
      globalThis.CSS?.highlights?.delete('note-search')
      editor.destroy()
    },
  }
}

function applyFormat(editor, action, note) {
  const command = editor.chain().focus()
  switch (action) {
    case 'h1': case 'h2': case 'h3': command.toggleHeading({ level: Number(action[1]) }).run(); break
    case 'bold': command.toggleBold().run(); break
    case 'italic': command.toggleItalic().run(); break
    case 'strike': command.toggleStrike().run(); break
    case 'bullet': command.toggleBulletList().run(); break
    case 'ordered': command.toggleOrderedList().run(); break
    case 'tasks': command.toggleTaskList().run(); break
    case 'quote': command.toggleBlockquote().run(); break
    case 'code': command.toggleCode().run(); break
    case 'code-block': command.toggleCodeBlock().run(); break
    case 'table': command.insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run(); break
    case 'rule': command.setHorizontalRule().run(); break
    case 'undo': command.undo().run(); break
    case 'redo': command.redo().run(); break
    case 'note-link': insertNoteLink(editor, note).catch(error => notify(error.message)); break
    case 'external-link': urlForm(editor); break
  }
}

function insertLink(editor, href, label) {
  const selection = editor.state.selection
  if (!selection.empty) {
    editor.chain().focus().setLink({ href }).run()
  } else {
    editor.chain().focus().insertContent({ type: 'text', text: label, marks: [{ type: 'link', attrs: { href } }] }).run()
  }
}

function urlForm(editor) {
  const modal = showDialog('插入网页链接', `<form class="dialog-body form-grid">
    <label>网址<input name="url" type="url" required autofocus placeholder="https://"></label>
    <label>显示文字<input name="label" maxlength="200"></label>
    <p class="form-error" role="alert" hidden></p><button class="button primary">插入</button></form>`)
  modal.querySelector('form').onsubmit = event => {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    const href = values.get('url').trim()
    if (!/^https?:\/\//i.test(href)) { showFormError(form, '请填写 HTTP 或 HTTPS 地址'); return }
    const label = values.get('label').trim() || href
    closeDialog()
    insertLink(editor, href, label)
  }
}

async function insertNoteLink(editor, source) {
  const modal = showDialog('插入笔记链接', `<div class="dialog-body form-grid">
    <label>搜索同一所有者的笔记<input type="search" autofocus></label><div class="picker-results" aria-live="polite"></div></div>`)
  const search = modal.querySelector('input')
  const results = modal.querySelector('.picker-results')
  let generation = 0
  let timer
  async function load() {
    const token = ++generation
    const value = search.value.trim()
    try {
      const { notes } = await api(scoped(value ? `/search?${new URLSearchParams({ q: value })}` :
        '/notes?limit=12&sort=recent', source.owner))
      if (token !== generation || !modal.open || !modal.contains(search)) return
      const matches = notes.filter(note => note.id !== source.id)
      results.innerHTML = matches.length ? matches.map(note => `<button class="picker-row" data-id="${note.id}">
        ${icon('file-text')}${escape(note.title)}<small>${escape(kindLabel(note.kind))}</small></button>`).join('') : '<p class="muted">没有可链接的笔记</p>'
      results.onclick = event => {
        const choice = matches.find(note => note.id === event.target.closest('[data-id]')?.dataset.id)
        if (!choice) return
        closeDialog()
        insertLink(editor, noteHref(choice.id), choice.title)
      }
    } catch (error) { if (modal.contains(results)) results.textContent = error.message }
  }
  search.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 140) }
  await load()
}

async function showHistory(note, latest, editable, save) {
  const { versions } = await api(`/notes/${note.id}/versions`)
  const choices = versions.map(version => `<option value="${version.version}" ${version.available ? '' : 'disabled'}>
    版本 ${version.version} · ${date(version.created_at, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}${version.editor ? ' · ' + escape(version.editor) : ''}${version.available ? '' : ' · 待记录'}</option>`).join('')
  const modal = showDialog('历史版本', `<div class="dialog-body form-grid"><label>版本<select id="revision">${choices}</select></label>
    <div id="comparison" class="comparison"></div>${editable ? '<button class="button" id="restore-version">恢复所选版本</button>' : ''}</div>`)
  const select = modal.querySelector('#revision')
  const comparison = modal.querySelector('#comparison')
  const restore = modal.querySelector('#restore-version')
  let sequence = 0
  async function load() {
    const token = ++sequence
    if (restore) restore.disabled = true
    if (!select.value) { comparison.textContent = '所选版本待记录'; return }
    try {
      const version = await api(`/notes/${note.id}/versions/${select.value}`)
      if (token !== sequence || !modal.contains(select) || !modal.open) return
      comparison.innerHTML = `<section><h3>所选版本</h3><pre>${escape(version.title)}\n\n${escape(version.body)}</pre></section>
        <section><h3>当前版本</h3><pre>${escape(note.title)}\n\n${escape(latest)}</pre></section>`
      if (restore) restore.disabled = version.version === note.version
    } catch (error) { if (token === sequence) comparison.textContent = error.message }
  }
  if (restore) restore.onclick = async () => {
    if (!window.confirm('将历史正文保存为新版本？')) return
    if (!await save()) return
    if (await save({ restore_version: Number(select.value) })) {
      closeDialog()
      await navigate(noteHref(note.id))
    }
  }
  select.onchange = load
  await load()
}

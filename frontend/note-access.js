import { api, closeDialog, escape, notify, showDialog, showFormError } from './main.js'

export async function showNoteAccess(note) {
  const path = `/notes/${note.id}`
  const [{ members }, { editors }] = await Promise.all([api('/members'), api(`${path}/editors`)])
  const options = members.filter(member => member.id !== note.owner)
    .map(member => `<option value="${member.id}">${escape(member.username)}</option>`).join('')
  const daily = note.kind === 'daily'
  const modal = showDialog(daily ? '协作编辑' : '协作与所有权', `<div class="dialog-body form-grid">
    <p>当前所有者：${escape(note.owner_name)}</p>
    <p class="muted">${daily ? '协作者可编辑内容和恢复历史版本。Journal 的归属绑定原账号和日期。'
      : '协作者可编辑内容、移动文件夹和恢复历史版本。接收人同意移交后，已有的协作者保留。'}</p>
    <div id="note-editors"></div>
    ${options ? `<form class="form-grid">
      <label>家庭成员<select name="member" required><option value="">请选择</option>${options}</select></label>
      <div class="actions"><button class="button primary" value="grant">授权编辑</button>
        ${daily ? '' : '<button class="button" value="transfer">请求移交所有权</button>'}</div>
    </form>` : '<p class="muted">添加家庭成员后可授权编辑。</p>'}
    <p class="form-error" role="alert" hidden></p></div>`)
  const list = modal.querySelector('#note-editors')
  const form = modal.querySelector('form')
  const errorBox = modal.querySelector('.dialog-body')
  function render(items) {
    list.innerHTML = items.length ? items.map(member => `<div class="actions">
      <span>${escape(member.username)} · 可编辑</span>
      <button type="button" class="button compact" data-revoke="${member.id}">撤销授权</button></div>`).join('')
      : '<p class="muted">当前无协作者</p>'
  }
  render(editors)
  list.onclick = async event => {
    const button = event.target.closest('[data-revoke]')
    if (!button) return
    button.disabled = true
    try {
      const next = await api(`${path}/editors/${button.dataset.revoke}`, 'DELETE', {})
      render(next.editors)
      showFormError(errorBox, '')
    } catch (error) { showFormError(errorBox, error.message) }
    finally { button.disabled = false }
  }
  if (form) form.onsubmit = async event => {
    event.preventDefault()
    const button = event.submitter
    const member = form.elements.member.value
    if (!button || !member) return
    button.disabled = true
    try {
      if (button.value === 'transfer') {
        const name = form.elements.member.selectedOptions[0].textContent
        if (!window.confirm(`请求把这篇笔记移交给 ${name}？`)) return
        await api(`${path}/household-requests`, 'POST', { kind: 'transfer', member })
        closeDialog()
        notify('移交请求已发送，等候对方同意')
      } else {
        const next = await api(`${path}/editors/${member}`, 'PUT', {})
        render(next.editors)
        showFormError(errorBox, '')
      }
    } catch (error) { showFormError(errorBox, error.message) }
    finally { button.disabled = false }
  }
}

export function proposeHouseholdLink(note) {
  const modal = showDialog('提议跨成员双链', `<form class="dialog-body form-grid">
    <p class="muted">目标笔记的所有者同意后，双链会显示在笔记和图谱中。</p>
    <label>搜索其他成员的笔记<input type="search" name="query" autofocus></label>
    <div class="picker-results" aria-live="polite"></div>
    <label>关联理由<textarea name="reason" maxlength="600" rows="3"></textarea></label>
    <p class="form-error" role="alert" hidden></p>
    <button class="button primary" type="submit" disabled>发送审核</button></form>`)
  const form = modal.querySelector('form')
  const results = form.querySelector('.picker-results')
  const send = form.querySelector('[type=submit]')
  let timer
  let sequence = 0
  form.elements.query.oninput = () => {
    clearTimeout(timer)
    const token = ++sequence
    const query = form.elements.query.value.trim()
    results.replaceChildren()
    send.disabled = true
    if (!query) return
    timer = setTimeout(async () => {
      try {
        const { notes } = await api(`/search?${new URLSearchParams({ family: '1', q: query, others_of: note.owner })}`)
        if (token !== sequence || !modal.open || !modal.contains(form)) return
        results.innerHTML = notes.length ? notes.map(item => `<label class="picker-row">
          <input type="radio" name="target" value="${item.id}">${escape(item.title)}<small>${escape(item.owner_name)}</small>
        </label>`).join('') : '<p class="muted">未找到其他成员的相关笔记。</p>'
      } catch (error) { if (token === sequence) showFormError(form, error.message) }
    }, 160)
  }
  results.onchange = () => { send.disabled = !form.elements.target?.value }
  form.onsubmit = async event => {
    event.preventDefault()
    const target = form.elements.target?.value
    if (!target) return
    send.disabled = true
    try {
      const result = await api(`/notes/${note.id}/household-requests`, 'POST',
        { kind: 'link', target, reason: form.elements.reason.value })
      closeDialog()
      notify(result.status === 'approved' ? '这两篇笔记已有双链' : '双链建议已提交对方审核')
    } catch (error) { showFormError(form, error.message); send.disabled = false }
  }
}

import { api, escape, noteHref, notify } from './main.js'

const label = { pending: '待审核', approved: '已同意', rejected: '已拒绝', withdrawn: '已撤回' }

export function reviewTabs(tab = 'ai') {
  return `<div class="actions review-tabs" aria-label="审核类型">
    ${[['ai', 'AI 建议'], ['received', '收到的请求'], ['sent', '发出的请求']].map(([key, title]) =>
      `<a class="button${tab === key ? ' primary' : ''}" href="/review${key === 'ai' ? '' : '?tab=' + key}" data-nav
        ${tab === key ? 'aria-current="page"' : ''}>${title}</a>`).join('')}
  </div>`
}

export async function showHouseholdReview(container, direction, active) {
  container.innerHTML = `<section class="page review-page">
    <header class="page-heading"><div><h1>审核</h1><p>处理跨成员双链和笔记移交请求。</p></div></header>
    ${reviewTabs(direction)}
    <div class="panel filter-row"><label>状态<select id="household-status">
      <option value="pending">待审核</option><option value="history">已处理</option>
    </select></label></div>
    <div class="ai-review-list" id="household-list"></div></section>`
  const status = container.querySelector('#household-status')
  const list = container.querySelector('#household-list')
  const received = direction === 'received'
  let sequence = 0
  async function load() {
    const token = ++sequence
    const pending = status.value === 'pending'
    try {
      const { requests } = await api(`/household-requests?${new URLSearchParams({ direction, status: status.value })}`)
      if (!active() || token !== sequence) return
      list.innerHTML = requests.length ? requests.map(item => `<article class="panel review-card" data-request="${item.id}">
        <header class="review-card-header"><span class="kind-pill knowledge">${item.kind === 'link' ? '跨成员双链' : '移交所有权'}</span>
          <h2><a href="${noteHref(item.source)}" data-nav>${escape(item.source_title)}</a>
          ${item.target ? ` → <a href="${noteHref(item.target)}" data-nav>${escape(item.target_title)}</a>` : ''}</h2></header>
        <p class="muted">${escape(item.source_owner)} → ${escape(item.recipient)} · ${label[item.status]}</p>
        ${item.reason ? `<p>${escape(item.reason)}</p>` : ''}
        ${pending ? `<div class="actions">${received ?
          `<button class="button primary" data-decision="approve">${item.kind === 'transfer' ? '接受移交' : '同意双链'}</button>
            <button class="button" data-decision="reject">拒绝</button>` :
          '<button class="button" data-decision="withdraw">撤回请求</button>'}</div>` : ''}</article>`).join('') :
        '<div class="panel empty">当前没有符合条件的请求。</div>'
    } catch (error) { if (active() && token === sequence) list.textContent = error.message }
  }
  list.onclick = async event => {
    const button = event.target.closest('[data-decision]')
    if (!button) return
    const id = button.closest('[data-request]').dataset.request
    button.disabled = true
    try {
      const result = await api(`/household-requests/${id}`, 'POST', { action: button.dataset.decision })
      notify(label[result.status])
      await load()
    } catch (error) { notify(error.message) }
    finally { button.disabled = false }
  }
  status.onchange = load
  await load()
}

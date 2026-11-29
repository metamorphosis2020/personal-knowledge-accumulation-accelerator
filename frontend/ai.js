import { api, closeDialog, date, escape, icon, navigate, noteHref, notify, showDialog, showFormError } from './main.js'
import { reviewTabs, showHouseholdReview } from './household-review.js'

const jobStates = { queued: '排队中', running: '处理中', completed: '已完成', failed: '失败',
  stale: '来源已变更', cancelled: '已取消' }
const suggestionLabels = { knowledge: '笔记草稿', revision: '笔记改稿', correction: '事实校验', folder: '文件夹分类', link: '双链建议', reference_check: '书目待确认' }

function validHref(value) {
  try { return new URL(value).protocol === 'https:' ? value : '' }
  catch { return '' }
}

function evidence(items) {
  if (!items?.length) return ''
  return `<div class="ai-evidence"><h3>已核对的来源</h3><ul>${items.map(source => {
    const href = validHref(source.url)
    if (!href) return ''
    return `<li><a href="${escape(href)}" target="_blank" rel="noopener noreferrer">${escape(source.title || href)}</a>
      <blockquote>${escape(source.excerpt)}</blockquote>
      <small>已核对网页正文 · ${date(source.checked_at)}</small></li>`
  }).join('')}</ul></div>`
}

export function annotations(items) {
  if (!items?.length) return ''
  return `<section class="ai-annotations"><h2>事实校验旁注</h2>${items.map(({ payload, stale }) => `
    <div class="annotation"><small>${stale ? '原文已变化 · 保留历史证据' : `原文第 ${payload.line} 行`}</small>
      <blockquote>${escape(payload.original)}</blockquote><p>${escape(payload.correction)}</p>
      ${payload.citation_gap ? '<small>出处未全部通过自动核对 · 作者保留为旁注</small>' : ''}
      ${evidence(payload.evidence)}</div>`).join('')}</section>`
}

function humanState(data) {
  if (!data.provider) return 'AI 暂未配置'
  if (data.provider === 'openai') return data.state === 'ready' ? 'OpenAI 兼容 API 已启用' : 'OpenAI 兼容 API 后台暂未就绪'
  if (data.state === 'auth') return '服务器上的 Codex 账号需要重新登录'
  if (data.state !== 'ready') return 'Codex 后台暂未就绪'
  return 'Codex 已连接'
}

export function statusBox(data) {
  return `<p class="ai-provider"><strong>${humanState(data)}</strong> · 本月调用 ${data.monthly.calls} 次</p>`
}

function organizationResult(result) {
  const organization = result?.organization
  if (!organization) return ''
  const folder = {
    journal: 'Journal 按日期管理',
    move: `建议文件夹 · ${organization.folder}`,
    keep: `建议保留文件夹 · ${organization.folder}`,
    choose: '文件夹待选择',
  }[organization.folder_mode]
  const links = organization.links ? `${organization.links} 条双链待审核`
    : organization.existing_links ? '已有双链，未提出新增关联' : '未发现合适的已有笔记'
  return `<div class="ai-meta">
    <p>${escape(folder)} · ${links}</p>
    <p class="muted">已检查 ${organization.candidates} 篇候选笔记${organization.link_summary ? ` · ${escape(organization.link_summary)}` : ''}</p>
  </div>`
}

function jobCard(job, compact, noteId) {
  const result = job.result
  const outdated = job.note_version !== job.current_version
  const label = { question: '追问', analysis: '整理与分析', revise: '修改本篇', graph: '图谱重分析' }[job.kind]
  const hasDrafts = Boolean(result?.note_drafts)
  const reviewUrl = `/review?note=${job.note_id}`
  const opened = result?.opened ?? result?.sources?.length ?? 0
  const web = [result?.searched ? `检索 ${result.searched} 次` : '', opened ? `发现 ${opened} 个来源` : ''].filter(Boolean)
  const steps = !result ? '' : job.kind === 'graph'
    ? `分析 ${result.graph_focus ?? result.graph_notes} 篇 · ${result.graph_links} 条新增待审建议`
    : web.length ? '联网记录 · ' + web.join(' · ') : '本次未联网'
  return `<article class="panel ai-job">
    <div class="ai-job-heading"><strong>${label}</strong><span class="ai-state ${job.status}">${jobStates[job.status]}</span>
      <small>${job.provider === 'openai' ? 'OpenAI 兼容 API' : 'Codex'} · ${date(job.created_at, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</small></div>
    ${!compact && !noteId ? `<p class="ai-note-link"><a data-nav href="/study?note=${job.note_id}">${escape(job.title)}</a></p>` : ''}
    ${job.question || job.instruction ? `<p class="ai-question"><strong>${escape(job.question || job.instruction)}</strong></p>` : ''}
    ${outdated ? '<p class="muted">来源已有新版本</p>' : ''}
    ${job.error ? `<p class="form-error">${escape(job.error)}</p>` : ''}
    ${result ? `<div class="ai-answer">${escape(result.summary)}</div>
      ${result.revision_warning ? `<p class="muted">${escape(result.revision_warning)}</p>` : ''}
      <p class="muted ai-meta">${steps}${result.excerpt_only ? ' · 仅分析正文前 12,000 字' : ''}</p>
      ${evidence(result.sources)}
      ${organizationResult(result)}
      ${job.kind === 'graph' && job.status === 'completed' ? '<a class="button" data-nav href="/review?kind=link">审核图谱关联</a>' : ''}
      ${job.status === 'completed' && result.organization ?
        `<a class="button primary" data-nav href="${reviewUrl}&job=${job.id}">查看本次审核</a>` : ''}
      ${!result.organization && !outdated && job.status === 'completed' && (result.revision_pending || job.kind === 'analysis') ? `<div class="actions">
        ${result.revision_pending ? `<a class="button primary" data-nav href="${reviewUrl}&kind=revision">查看待审核改稿</a>` : ''}
        ${job.kind === 'analysis' ? `<a class="button" data-nav href="${reviewUrl}${hasDrafts ? '&kind=knowledge' : ''}">${hasDrafts ? `查看 ${result.note_drafts} 篇待审核笔记` : '查看分析建议'}</a>` : ''}
        ${result.fact_checks && !result.revision_pending && hasDrafts
          ? `<a class="button" data-nav href="${reviewUrl}&kind=correction">处理事实校验</a>` : ''}
      </div>` : ''}
      ${noteId && result.questions?.length ? `<div class="ai-followups">${result.questions.map(question => `<button class="button" type="button" data-question="${escape(question)}">${escape(question)}</button>`).join('')}</div>` : ''}` : ''}
    ${job.status === 'queued' ? `<button class="button" type="button" data-cancel="${job.id}">取消排队</button>` : ''}
  </article>`
}

function mountStudy(container, { noteId, compact = false, beforeAsk = null, journal = false }) {
  let disposed = false
  let timer
  let generation = 0
  let pending = false
  container.innerHTML = `<div class="study-stack">
    <div class="study-status" aria-live="polite"><p class="muted">正在读取 AI 状态…</p></div>
    ${noteId ? `<form id="study-analysis" class="form-grid">
      ${journal ? '' : `<label>处理方式<select name="mode"><option value="analysis">分析并整理</option>
        <option value="revise">修改本篇笔记</option></select></label>`}
      <label>分析提示词<textarea name="instruction" rows="4" maxlength="4000"
        placeholder="例如：联网查资料，补全背景、核心概念和示例，并注明来源。"></textarea></label>
      <label class="ai-auto-check"><input name="research" type="checkbox" checked> <span class="research-label">联网查证公开资料</span></label>
      <p class="muted analysis-hint">分类、双链和草稿会一起进入本次审核。</p>
      <p class="form-error" role="alert" hidden></p><div class="actions">
      <button id="run-analysis" type="submit" class="button primary" disabled>${icon('sparkles')}${journal ? '整理成笔记' : '开始分析'}</button>
      ${compact ? `<a class="button" data-nav href="/study?note=${noteId}">展开学习页</a>` :
        `<a class="button" data-nav href="${noteHref(noteId)}">打开原笔记</a>`}</div></form>
      <form id="study-question" class="form-grid"><label>向 AI 追问
        <textarea name="question" rows="2" maxlength="1400" placeholder="请 AI 解释、查证或举例"></textarea></label>
      <p class="form-error" role="alert" hidden></p><button class="button" type="submit" disabled>发送追问</button></form>` :
      '<p class="muted">在自己的笔记里点击「AI 学习」，可以开始分析或追问。</p>'}
    <section class="ai-job-list" aria-label="AI 任务"></section>
  </div>`
  const status = container.querySelector('.study-status')
  const list = container.querySelector('.ai-job-list')
  const analysis = container.querySelector('#study-analysis')
  const form = container.querySelector('#study-question')
  const analysisButton = analysis?.querySelector('#run-analysis')
  const questionButton = form?.querySelector('button')
  let runnable = false
  function updateButtons() {
    for (const button of [analysisButton, questionButton]) if (button) button.disabled = pending || !runnable
  }
  const params = noteId ? `?note=${encodeURIComponent(noteId)}` : ''
  let last = ''
  async function refresh() {
    const token = ++generation
    clearTimeout(timer)
    try {
      const [health, output] = await Promise.all([api('/ai/status'), api('/ai/jobs' + params)])
      if (disposed || token !== generation) return
      status.innerHTML = statusBox(health)
      runnable = Boolean(health.provider)
      if (analysis) {
        const research = analysis.elements.research
        const unavailable = !health.research
        research.disabled = unavailable
        if (unavailable) research.checked = false
        analysis.querySelector('.research-label').textContent = unavailable ? '当前 AI 接口未启用联网查证' : '联网查证公开资料'
      }
      updateButtons()
      const serialized = JSON.stringify(output.jobs)
      if (serialized !== last) {
        list.innerHTML = output.jobs.length ? output.jobs.map(job => jobCard(job, compact, noteId)).join('') :
          '<p class="muted study-empty">这里会显示 AI 的分析和追问记录。</p>'
        last = serialized
      }
      timer = setTimeout(refresh, output.jobs.some(job => ['queued', 'running'].includes(job.status)) ? 2800 : 7000)
    } catch (error) {
      if (!disposed && token === generation) {
        status.textContent = error.message
        timer = setTimeout(refresh, 5500)
      }
    }
  }

  async function ask(source, payload, confirmation) {
    if (pending || disposed) return
    pending = true
    updateButtons()
    showFormError(source, '')
    try {
      if (beforeAsk && !await beforeAsk()) throw new Error('请先保存当前修改。')
      await api(`/ai/notes/${noteId}/jobs`, 'POST', payload)
      if (payload.question) source.reset()
      notify(confirmation)
    } catch (error) {
      showFormError(source, error.message)
    } finally {
      pending = false
      if (!disposed) { updateButtons(); refresh() }
    }
  }
  if (analysis) {
    const { mode, instruction, research } = analysis.elements
    if (mode) mode.onchange = () => {
      const revise = mode.value === 'revise'
      instruction.required = revise
      research.checked = !revise && !research.disabled
      analysisButton.innerHTML = icon('sparkles') + (revise ? '生成审核改稿' : '开始分析')
      analysis.querySelector('.analysis-hint').textContent = revise
        ? '改稿、分类和双链会进入本次审核。需要公开资料时可勾选联网查证。'
        : '分类、双链和草稿会一起进入本次审核。'
    }
    analysis.onsubmit = event => {
      event.preventDefault()
      ask(analysis, { mode: mode?.value || 'analysis', instruction: instruction.value.trim(), research: research.checked, retry: true },
        mode?.value === 'revise' ? '改稿任务已加入队列' : '分析任务已加入队列')
    }
  }
  if (form) form.onsubmit = event => {
    event.preventDefault()
    const question = form.elements.question.value.trim()
    if (question) ask(form, { question }, '追问已加入队列')
  }
  list.onclick = async event => {
    const question = event.target.closest('[data-question]')?.dataset.question
    if (question && form) {
      form.elements.question.value = question
      form.elements.question.focus()
    }
    const cancel = event.target.closest('[data-cancel]')?.dataset.cancel
    if (cancel) {
      try { await api(`/ai/jobs/${cancel}/cancel`, 'POST', {}); refresh() }
      catch (error) { notify(error.message) }
    }
  }
  refresh()
  return { destroy() { disposed = true; clearTimeout(timer) } }
}

export function openStudyPanel(note, beforeAsk) {
  let mounted
  const modal = showDialog(note.kind === 'daily' ? '整理 Journal' : 'AI 学习', '<div class="dialog-body ai-dialog-body"></div>', () => {
    mounted?.destroy()
    modal.classList.remove('study-overlay')
  })
  modal.classList.add('study-overlay')
  mounted = mountStudy(modal.querySelector('.ai-dialog-body'), { noteId: note.id, compact: true, beforeAsk, journal: note.kind === 'daily' })
  return mounted
}

export async function showStudy(container, noteId, active) {
  let title = ''
  let journal = false
  if (noteId) {
    const data = await api(`/notes/${noteId}`)
    if (!data.editable) throw new Error('AI 学习可用于自己的笔记。')
    noteId = data.note.id
    title = data.note.title
    journal = data.note.kind === 'daily'
  }
  if (!active()) return null
  container.innerHTML = `<section class="page study-page"><header class="page-heading">
    <div><h1>学习</h1>${title ? `<p>${escape(title)}</p>` : ''}</div></header><div id="study-area"></div></section>`
  return mountStudy(container.querySelector('#study-area'), { noteId, journal })
}

function suggestionFolder(item) {
  return item.payload.folder ?? (item.source_kind === 'daily' ? 'Journal 整理' : 'AI 整理')
}

function suggestionCard(item) {
  const data = item.payload
  const title = item.kind === 'correction' ? suggestionLabels.correction : data.title
  const label = data.legacy_targets ? '旧链接待核对' : suggestionLabels[item.kind]
  const revise = item.kind === 'revision'
  const correction = item.kind === 'correction'
  const draft = revise || item.kind === 'knowledge'
  const classification = item.kind === 'folder'
  const approved = item.status === 'approved'
  const noteReview = `/review?note=${item.source}`
  return `<article class="panel review-card" data-suggestion="${item.id}">
    <header class="review-card-header"><span class="kind-pill knowledge">${label}</span><h2>${escape(title)}</h2></header>
    <p class="muted">来源 <a href="${noteHref(item.source)}" data-nav>${escape(item.source_title)}</a> · 版本 ${item.source_version}</p>
    ${item.cross_user ? `<p class="muted">${({ pending: '已发给对方审核', approved: '对方已同意', rejected: '对方已拒绝', withdrawn: '请求已撤回' })[item.household_status] ||
      (approved ? '审核记录可在「发出的请求」查看' : '发送后须由目标笔记的所有者同意')} · ${escape(item.target_owner_name)}</p>` : ''}
    ${item.stale && item.status !== 'approved' ? '<p class="form-error">来源已变化，需要重新分析</p>' : ''}
    ${data.citation_gap ? `<div class="ai-evidence">
      <h3>出处未全部通过自动核对</h3>
      <p class="muted">${approved ? '已由笔记作者审核。' : correction ? '可以让 AI 拟定改稿，或打开笔记直接编辑。' :
        '你可以核对出处或编辑草稿，再决定是否通过。'}</p>
      ${data.unchecked_urls?.length ? `<ul aria-label="待人工核对的出处">${data.unchecked_urls.map(url => `<li>${escape(url)}</li>`).join('')}</ul>` : ''}
    </div>` : ''}
    ${correction ? `<blockquote>${escape(data.original)}</blockquote><p>${escape(data.correction)}</p>` : ''}
    ${item.kind === 'reference_check' ? `${data.original ? `<blockquote>${escape(data.original)}</blockquote>` : ''}
      ${data.legacy_targets?.length ? `<details><summary>查看旧链接目标</summary>
        <ul>${data.legacy_targets.map(target => `<li>${escape(target)}</li>`).join('')}</ul></details>` : ''}
      ${data.references?.length ? `<ul>${data.references.map(source => validHref(source.url) ? `
        <li><a href="${escape(source.url)}" target="_blank" rel="noopener noreferrer">${escape(source.title)}</a></li>` : '').join('')}</ul>` : ''}` : ''}
    ${item.kind === 'knowledge' ? `<p class="draft-folder">${icon('folder')} 文件夹 · ${escape(suggestionFolder(item) || '未归类')}</p>` : ''}
    ${classification ? `<p class="draft-folder">${icon('folder')} ${item.status === 'approved' ? '已确认' : '建议'}文件夹 · ${escape(data.folder || '未归类')}</p>
      <p class="muted">分析时的文件夹 · ${escape(data.from_folder || '未归类')}</p>` : ''}
    ${data.body && item.kind !== 'revision' ? `<div class="review-draft">${escape(data.body)}</div>` : ''}
    ${data.reason ? `<p>${escape(data.reason)}</p>` : ''}
    ${item.kind === 'link' ? `<p><a data-nav href="${noteHref(data.target_id)}">查看关联目标</a></p>` : ''}
    ${data.source_excerpt ? `<div class="ai-evidence"><h3>关联依据</h3>
      <p>来源笔记</p><blockquote>${escape(data.source_excerpt)}</blockquote>
      <p>目标笔记</p><blockquote>${escape(data.target_excerpt)}</blockquote></div>` : ''}
    ${evidence(data.evidence)}
    <div class="actions">
      ${item.kind === 'revision' ? '<button type="button" class="button" data-review="compare">查看改稿对照</button>' : ''}
      ${item.status === 'pending' ? `
        ${correction && !item.stale ? item.has_fact_revision
          ? `<a class="button primary" data-nav href="${noteReview}&kind=revision">查看待审核改稿</a>`
          : `<button type="button" class="button primary" data-review="generate">${item.source_kind === 'daily' ? '让 AI 整理修订稿' : '让 AI 生成修订稿'}</button>` : ''}
        <button type="button" class="button${correction ? '' : ' primary'}" data-review="approve" ${item.stale ? 'disabled' : ''}>${item.cross_user ? '发给对方审核' : item.kind === 'reference_check' ? '标为已核对' : revise ? '通过并保存本篇' : correction ? '保留为旁注' : classification ? '确认分类' : '通过'}</button>
        ${draft || classification ? `<button type="button" class="button" data-review="edit">${classification ? '更改文件夹' : '编辑草稿'}</button>` : ''}
        ${correction && item.source_kind !== 'daily' ? `<a class="button" data-nav href="${noteHref(item.source)}">编辑原笔记</a>` : ''}
        <button type="button" class="button" data-review="defer">暂缓</button>
        <button type="button" class="button" data-review="ignore">拒绝</button>` : ''}
      ${['deferred', 'ignored'].includes(item.status) ? '<button type="button" class="button" data-review="reopen">移回待审核</button>' : ''}
      ${item.status === 'approved' && (item.kind === 'revision' || classification)
        ? `<a class="button" data-nav href="${noteHref(item.source)}">打开更新后的笔记</a>` : ''}
      ${item.status === 'approved' && item.kind === 'knowledge' ? `<a class="button" data-nav href="${noteHref(item.id)}">打开已发布笔记</a>` : ''}
    </div></article>`
}

export async function showReview(container, noteId, active) {
  const tab = new URLSearchParams(location.search).get('tab')
  if (tab === 'received' || tab === 'sent') return showHouseholdReview(container, tab, active)
  container.innerHTML = `<section class="page review-page">
    <header class="page-heading"><div><h1>审核</h1><p>在这里确认文件夹分类、双链、笔记草稿和改稿。</p></div>
    ${noteId ? '<a class="button" href="/review" data-nav>查看全部建议</a>' : ''}</header>
    ${reviewTabs()}
    <div class="panel-heading panel filter-row review-filters">
      <label>状态 <select id="review-status"><option value="pending">待审核</option><option value="approved">已通过</option>
        <option value="deferred">已暂缓</option><option value="ignored">已拒绝</option></select></label>
      <label>类型 <select id="review-kind"><option value="">全部</option>
        <option value="folder">文件夹分类</option><option value="link">双链建议</option><option value="knowledge">笔记草稿</option><option value="revision">笔记改稿</option><option value="correction">事实校验</option><option value="reference_check">书目与旧链接</option></select></label>
    </div><div id="review-list" class="ai-review-list"></div><div id="review-pages" class="page-steps"></div></section>`
  const results = container.querySelector('#review-list')
  const pages = container.querySelector('#review-pages')
  const status = container.querySelector('#review-status')
  const kind = container.querySelector('#review-kind')
  const filters = new URLSearchParams(location.search)
  const requestedKind = filters.get('kind')
  const jobId = filters.get('job')
  if (requestedKind && Object.hasOwn(suggestionLabels, requestedKind)) kind.value = requestedKind
  let items = new Map()
  let requestId = 0
  let offset = 0

  async function load() {
    const token = ++requestId
    const params = new URLSearchParams({ status: status.value, kind: kind.value, offset })
    if (noteId) params.set('note', noteId)
    if (jobId) params.set('job', jobId)
    try {
      const response = await api(`/ai/review?${params}`)
      if (!active() || token !== requestId) return
      if (offset && !response.suggestions.length) {
        offset -= 60
        await load()
        return
      }
      items = new Map(response.suggestions.map(item => [item.id, item]))
      pages.innerHTML = `${offset ? '<button class="button" data-step="-60">上一页</button>' : ''}
        ${response.more ? '<button class="button" data-step="60">下一页</button>' : ''}`
      results.innerHTML = items.size ? Array.from(items.values(), suggestionCard).join('') : '<div class="panel empty">当前没有符合条件的建议。</div>'
    } catch (error) {
      if (active() && token === requestId) results.innerHTML = `<p class="form-error">${escape(error.message)}</p>`
    }
  }
  function reset() { offset = 0; load() }
  status.onchange = reset
  kind.onchange = reset
  pages.onclick = event => {
    const control = event.target.closest('[data-step]')
    if (control) { offset += Number(control.dataset.step); load() }
  }
  results.onclick = async event => {
    const button = event.target.closest('[data-review]')
    const item = items.get(button?.closest('[data-suggestion]')?.dataset.suggestion)
    if (!item) return
    const action = button.dataset.review
    if (action === 'generate') {
      button.disabled = true
      try {
        await api(`/ai/review/${item.id}/revise`, 'POST', {})
        notify('修订任务已加入队列')
        await navigate(`/study?note=${item.source}`)
      } catch (error) { notify(error.message) }
      finally { button.disabled = false }
      return
    }
    if (action === 'compare') {
      const modal = showDialog('改稿对照', `<div class="dialog-body comparison">
        <section><h3>原版本 ${item.source_version}</h3><pre id="revision-source">正在读取原文…</pre></section>
        <section><h3>建议改稿</h3><pre>${escape(item.payload.title)}\n\n${escape(item.payload.body)}</pre></section>
      </div>`)
      const original = modal.querySelector('#revision-source')
      try {
        const version = await api(`/notes/${item.source}/versions/${item.source_version}`)
        original.textContent = `${version.title}\n\n${version.body}`
      } catch (error) { original.textContent = error.message }
      return
    }
    if (action === 'edit') {
      const revise = item.kind === 'revision'
      const classification = item.kind === 'folder'
      const modal = showDialog(classification ? '更改建议文件夹' : revise ? '编辑笔记改稿' : '编辑笔记草稿', `<form class="dialog-body form-grid">
        ${classification ? '' : `<label>标题<input name="title" maxlength="${revise ? 200 : 160}" required value="${escape(item.payload.title)}"></label>`}
        ${revise ? '' : `<label>文件夹<input name="folder" value="${escape(suggestionFolder(item))}" list="draft-folders"
          placeholder="未归类" maxlength="200"></label><datalist id="draft-folders"></datalist>`}
        ${classification ? '' : `<label>正文<textarea name="body" aria-label="正文" rows="11" maxlength="${revise ? 1000000 : 8000}" required>${escape(item.payload.body)}</textarea></label>`}
        <p class="form-error" role="alert" hidden></p><button class="button primary" type="submit">${classification ? '保存分类建议' : '保存草稿'}</button></form>`)
      const choices = modal.querySelector('#draft-folders')
      if (choices) api('/folders').then(({ folders }) => {
        if (modal.contains(choices)) choices.innerHTML = folders.filter(row => row.folder)
          .map(row => `<option value="${escape(row.folder)}"></option>`).join('')
      }).catch(() => {})
      modal.querySelector('form').onsubmit = async submit => {
        submit.preventDefault()
        const form = submit.currentTarget
        const confirm = form.querySelector('button')
        confirm.disabled = true
        try {
          await api(`/ai/review/${item.id}`, 'POST', { ...Object.fromEntries(new FormData(form)), action, revision: item.revision })
          await load()
          closeDialog()
        } catch (error) { showFormError(form, error.message) }
        finally { confirm.disabled = false }
      }
      return
    }
    button.disabled = true
    try {
      const outcome = await api(`/ai/review/${item.id}`, 'POST', { action, revision: item.revision })
      if (action === 'approve') notify(outcome.household_status === 'pending' || outcome.household_status === 'already_sent'
        ? '双链建议等待对方同意' : item.kind === 'revision' ? '改稿已保存到本篇笔记' : item.kind === 'folder' ? '笔记分类已确认' :
        outcome.note_id ? '笔记已发布到所选文件夹' :
        item.kind === 'link' ? '关联已加入图谱' : item.kind === 'reference_check' ? '已标为核对' : '校验旁注已发布')
      await load()
    } catch (error) { notify(error.message) }
    finally { button.disabled = false }
  }
  await load()
}

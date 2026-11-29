import { api, escape, icon, scoped } from './main.js'

function mediaType(material) {
  if (material.mime.startsWith('image/')) return '图片'
  if (material.mime === 'application/pdf') return 'PDF'
  if (material.mime.startsWith('video/')) return '视频'
  return '文件'
}

function mediaSize(bytes) {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` :
    bytes >= 1024 ? `${Math.ceil(bytes / 1024)} KB` : `${bytes} B`
}

export function materialRows(materials, preview = false) {
  return `<div class="material-list">${materials.map(item => {
    const path = item.source_path.split('/')
    const name = path.pop()
    const folder = path.join('/')
    const href = `/api/materials/${item.id}/file`
    return `<article class="material-row"><span class="file-symbol knowledge">${icon(item.mime.startsWith('image/') ? 'image' : 'file-text')}</span>
      <div class="material-label"><a href="${href}" target="_blank" rel="noopener noreferrer"><strong>${escape(name)}</strong></a>
      <small>${escape([folder, mediaType(item), mediaSize(item.size_bytes)].filter(Boolean).join(' · '))}</small></div>
      <a class="button compact" href="${href}?download=1" download>下载</a>
      ${preview && item.mime.startsWith('image/') ? `<a class="material-preview" href="${href}" target="_blank" rel="noopener noreferrer">
        <img src="${href}" alt="${escape(name)}" loading="lazy"></a>` : ''}
    </article>`
  }).join('')}</div>`
}

export async function showMaterials(container, owner, own, active) {
  const { materials } = await api(scoped('/materials', owner))
  if (!active()) return
  container.innerHTML = `<section class="page">
    <header class="page-heading"><div><h1>资料</h1>
      <p>${own ? '已迁入的原始文件' : '家庭成员的资料 · 只读'}</p></div></header>
    ${materials.length ? `<section class="panel">${materialRows(materials)}</section>` :
      '<section class="panel empty">这里还没有资料文件。</section>'}</section>`
}

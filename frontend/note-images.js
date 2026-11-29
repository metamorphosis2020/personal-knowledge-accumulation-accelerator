import { api, closeDialog, notify, showDialog, showFormError } from './main.js'

const imageExtensions = /\.(avif|gif|jpe?g|png|webp)$/i
const maxSize = 16 * 1024 * 1024

export function transferredImages(transfer) {
  const files = Array.from(transfer?.files || [])
  const candidates = files.length ? files : Array.from(transfer?.items || [], item => item.getAsFile())
  return candidates.filter(file => file && (file.type.startsWith('image/') || imageExtensions.test(file.name)))
}

export async function storeImage(noteId, file, alt) {
  if (file.size > maxSize) throw new Error('图片大小不能超过 16 MB')
  const form = new FormData()
  form.append('image', file)
  const { url } = await api(`/notes/${noteId}/images`, 'POST', form)
  return imageNode(url, alt || file.name.replace(imageExtensions, '').slice(0, 200))
}

function imageNode(src, alt) {
  return { type: 'image', attrs: { src, alt } }
}

export function showImagePicker(editor, upload) {
  const position = editor.state.selection.to
  const modal = showDialog('插入图片', `<div class="dialog-body form-grid">
    <form class="form-grid" id="image-upload">
      <label>选择本地图片<input type="file" name="files" multiple required
        accept="image/avif,image/gif,image/jpeg,image/png,image/webp,.avif,.gif,.jpg,.jpeg,.png,.webp"></label>
      <label>图片说明（选填）<input name="alt" maxlength="200"></label>
      <p class="muted">也可以把图片粘贴或拖到正文里。单张图片最大 16 MB。</p>
      <p class="form-error" role="alert" hidden></p>
      <button class="button primary" type="submit">上传并插入正文</button>
    </form>
    <details><summary>从网址插入图片</summary>
      <form class="form-grid" id="image-link">
        <label>图片网址<input type="url" name="url" required placeholder="https://"></label>
        <label>图片说明（选填）<input name="alt" maxlength="200"></label>
        <p class="form-error" role="alert" hidden></p>
        <button class="button" type="submit">插入图片链接</button>
      </form>
    </details>
  </div>`)
  const form = modal.querySelector('#image-upload')
  form.onsubmit = async event => {
    event.preventDefault()
    const files = Array.from(form.elements.files.files)
    const button = form.querySelector('button')
    button.disabled = true
    button.textContent = '正在上传…'
    showFormError(form, '')
    const { inserted, error } = await upload(files, position, form.elements.alt.value.trim())
    if (modal.open && modal.contains(form)) {
      button.disabled = false
      button.textContent = '上传并插入正文'
      if (inserted) closeDialog()
      else showFormError(form, error)
    }
    if (inserted && error) notify(error)
  }

  const link = modal.querySelector('#image-link')
  link.onsubmit = event => {
    event.preventDefault()
    const href = link.elements.url.value.trim()
    try {
      if (new URL(href).protocol !== 'https:') throw new Error()
    } catch { showFormError(link, '请填写 HTTPS 图片地址'); return }
    closeDialog()
    editor.chain().focus().insertContentAt(position, imageNode(href, link.elements.alt.value.trim())).run()
  }
}

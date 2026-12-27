// Định dạng chữ trong ô soạn thảo bằng dấu đánh dấu (PDF đổi thành kiểu chữ ở backend/infra/text_utils.py):
// **đậm**, *nghiêng*, ++gạch chân++. Ô soạn thảo hiện HTML; file này đổi qua lại giữa HTML và chuỗi có dấu.

// Cùng quy tắc với BOLD_RE / ITALIC_RE / UNDERLINE_RE phía server: dấu phải sát chữ, "C++" và "5*" không phải dấu
const BOLD_RE = /\*\*(.+?)\*\*(?!\*)/gu
const UNDERLINE_RE = /(?<![\p{L}\p{N}_+])\+\+(?=\S)(.+?)(?<=\S)\+\+(?![\p{L}\p{N}_+])/gu
const ITALIC_RE = /(?<![\p{L}\p{N}_*])\*(?=\S)(.+?)(?<=\S)\*(?![\p{L}\p{N}_*])/gu

// Escape ký tự HTML đặc biệt trước khi đổi dấu đánh dấu sang thẻ HTML
function escapeHtml(text) {
  return String(text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

// Đổi chuỗi có dấu **đậm**, *nghiêng*, ++gạch chân++ thành HTML để hiển thị trực tiếp trong ô soạn thảo
export function marksToHtml(text) {
  const raw = String(text || '')
  if (!raw) return ''
  let html = escapeHtml(raw)
  html = html.replace(BOLD_RE, '<strong>$1</strong>')
  html = html.replace(UNDERLINE_RE, '<u>$1</u>')
  html = html.replace(ITALIC_RE, '<em>$1</em>')
  return html.replace(/\n/g, '<br>')
}

// Bọc dấu đánh dấu quanh phần lõi chữ của TỪNG dòng (đưa khoảng trắng hai đầu ra ngoài dấu): dấu không vắt qua
// xuống dòng, vì mỗi dòng là một ý riêng và regex dấu phía server không khớp qua xuống dòng
function wrapMark(text, mark) {
  if (!text) return ''
  return text
    .split('\n')
    .map((line) => {
      const lead = line.match(/^\s*/)[0]
      const trail = line.slice(lead.length).match(/\s*$/)[0]
      const core = line.slice(lead.length, line.length - trail.length)
      return core ? `${lead}${mark}${core}${mark}${trail}` : line
    })
    .join('\n')
}

// Đọc một node DOM thành chuỗi dấu đánh dấu (**đậm**, *nghiêng*, ++gạch chân++)
function nodeToMarks(node, active = { bold: false, italic: false, underline: false }) {
  if (node.nodeType === 3) {
    return node.nodeValue || ''
  }
  if (node.nodeType !== 1) return ''
  const tag = node.tagName.toUpperCase()
  if (tag === 'BR') return '\n'

  const style = node.style || {}
  const fw = style.fontWeight
  const isBold = tag === 'STRONG' || tag === 'B' || fw === 'bold' || Number(fw) >= 600
  const isItalic = tag === 'EM' || tag === 'I' || style.fontStyle === 'italic'
  const td = `${style.textDecoration || ''} ${style.textDecorationLine || ''}`
  const isUnderline = tag === 'U' || td.includes('underline')

  const next = {
    bold: active.bold || isBold,
    italic: active.italic || isItalic,
    underline: active.underline || isUnderline,
  }

  let inner = ''
  const children = Array.from(node.childNodes)
  const isBlock = tag === 'DIV' || tag === 'P' || tag === 'LI'
  for (let i = 0; i < children.length; i++) {
    const child = children[i]
    const childText = nodeToMarks(child, next)
    const childBlock = child.nodeType === 1 && /^(DIV|P|LI)$/i.test(child.tagName)
    if (childBlock && inner && !inner.endsWith('\n')) inner += '\n'
    inner += childText
  }

  // Áp dấu từ trong ra ngoài cho các kiểu mới bật ở node hiện tại
  if (isUnderline && !active.underline) inner = wrapMark(inner, '++')
  if (isItalic && !active.italic) inner = wrapMark(inner, '*')
  if (isBold && !active.bold) inner = wrapMark(inner, '**')
  if (isBlock && inner === '\n') return '\n'
  return inner
}

// Chuyển nội dung HTML trong ô contentEditable về chuỗi dấu đánh dấu chuẩn của backend
export function htmlToMarks(root) {
  if (!root) return ''
  let out = ''
  const children = Array.from(root.childNodes)
  for (let i = 0; i < children.length; i++) {
    const child = children[i]
    const isBlock = child.nodeType === 1 && /^(DIV|P|LI)$/i.test(child.tagName)
    if (isBlock && out && !out.endsWith('\n')) out += '\n'
    out += nodeToMarks(child)
  }
  return out.replace(/\u00a0/g, ' ').replace(/\n+$/, (m) => (root.innerHTML.endsWith('<br>') ? m.slice(1) : m))
}

// Định dạng chữ trong ô soạn thảo bằng dấu đánh dấu (PDF đổi thành kiểu chữ ở system/infra/text_utils.py):
// **đậm**, *nghiêng*, ++gạch chân++. Mọi hàm là hàm thuần: nhận chữ + vùng chọn, trả chữ mới + vùng chọn mới.

export const MARKS = { bold: '**', italic: '*', underline: '++' }

// Cùng quy tắc với BOLD_RE / ITALIC_RE / UNDERLINE_RE phía server: dấu phải sát chữ, "C++" và "5*" không phải dấu
const BOLD_RE = /\*\*(.+?)\*\*(?!\*)/gu
const UNDERLINE_RE = /(?<![\p{L}\p{N}_+])\+\+(?=\S)(.+?)(?<=\S)\+\+(?![\p{L}\p{N}_+])/gu
const ITALIC_RE = /(?<![\p{L}\p{N}_*])\*(?=\S)(.+?)(?<=\S)\*(?![\p{L}\p{N}_*])/gu

// Bỏ mọi dấu định dạng trong một đoạn chữ, giữ nguyên chữ
export function stripMarks(text) {
  return String(text || '')
    .replace(BOLD_RE, '$1')
    .replace(UNDERLINE_RE, '$1')
    .replace(ITALIC_RE, '$1')
}

// Số ký tự `ch` liền nhau bắt đầu từ vị trí `from`, đi theo hướng `step` (-1: sang trái, 1: sang phải)
function runOf(text, from, step, ch) {
  let n = 0
  for (let i = from; i >= 0 && i < text.length && text[i] === ch; i += step) n++
  return n
}

// Có dấu `kind` khi bên trái có `left` dấu "*" liền nhau và bên phải có `right` dấu: đậm cần >= 2,
// nghiêng cần số lẻ ("***chữ***" vừa đậm vừa nghiêng; "**chữ**" chỉ đậm)
function starMark(left, right, kind) {
  return kind === 'bold' ? left >= 2 && right >= 2 : left % 2 === 1 && right % 2 === 1
}

// Dấu nằm ngay NGOÀI vùng chọn: cuối `before` và đầu `after`
function markedOutside(before, after, kind) {
  if (kind === 'underline') return before.endsWith('++') && after.startsWith('++')
  return starMark(runOf(before, before.length - 1, -1, '*'), runOf(after, 0, 1, '*'), kind)
}

// Dấu nằm ngay TRONG hai mép của `core`
function markedInside(core, kind) {
  if (kind === 'underline') return core.length > 4 && core.startsWith('++') && core.endsWith('++')
  const left = runOf(core, 0, 1, '*')
  const right = runOf(core, core.length - 1, -1, '*')
  return left + right < core.length && starMark(left, right, kind)
}

// Bọc / gỡ dấu cho phần lõi của một dòng (bỏ khoảng trắng hai đầu ra ngoài dấu để dấu luôn sát chữ)
function toggleLine(line, kind) {
  const m = MARKS[kind]
  const lead = line.match(/^\s*/)[0]
  const trail = line.slice(lead.length).match(/\s*$/)[0]
  const core = line.slice(lead.length, line.length - trail.length)
  if (!core) return line
  return lead + (markedInside(core, kind) ? core.slice(m.length, core.length - m.length) : m + core + m) + trail
}

// Bật/tắt một kiểu chữ cho vùng chọn [start, end); vùng chọn nhiều dòng thì xử lý từng dòng (mỗi dòng là một ý)
export function toggleMark(value, start, end, kind) {
  const m = MARKS[kind]
  const before = value.slice(0, start)
  const selected = value.slice(start, end)
  const after = value.slice(end)
  // Dấu nằm ngay NGOÀI vùng chọn ("**|chữ|**") -> gỡ
  if (!selected.includes('\n') && selected.trim() && markedOutside(before, after, kind)) {
    const next = before.slice(0, -m.length) + selected + after.slice(m.length)
    return { value: next, start: start - m.length, end: end - m.length }
  }
  const changed = selected.split('\n').map((line) => toggleLine(line, kind)).join('\n')
  return { value: before + changed + after, start, end: start + changed.length }
}

// Bỏ mọi kiểu chữ trong vùng chọn (kể cả dấu dính sát hai mép vùng chọn)
export function clearMarks(value, start, end) {
  let s = start
  let e = end
  while (s > 0 && '*+'.includes(value[s - 1])) s--
  while (e < value.length && '*+'.includes(value[e])) e++
  const cleaned = stripMarks(value.slice(s, e))          // dấu lẻ không có cặp (vd "C++") được giữ nguyên
  return { value: value.slice(0, s) + cleaned + value.slice(e), start: s, end: s + cleaned.length }
}

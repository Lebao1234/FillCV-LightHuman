// Các thành phần dùng chung của form chỉnh sửa hồ sơ: nút biểu tượng, ô văn bản tự giãn, bảng dòng (dựa trên shadcn UI)
import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { focusAddedBlock } from './focusHelper.js'
import { clearMarks, toggleMark } from './richText.js'

const ICON_PATHS = {
  up: <path d="M12 19V5M6 11l6-6 6 6" />,
  down: <path d="M12 5v14M6 13l6 6 6-6" />,
  remove: <path d="M4 7h16M10 11v6M14 11v6M6 7l1 12h10l1-12M9 7V4h6v3" />,
  open: <path d="M6 9l6 6 6-6" />,
  closed: <path d="M9 6l6 6-6 6" />,
}

// Biểu tượng nét mảnh 16px (lên, xuống, xoá, mở, đóng)
export function Icon({ name }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {ICON_PATHS[name]}
    </svg>
  )
}

// Nút chỉ có biểu tượng: luôn kèm tên đọc được (title + aria-label); `danger` cho nút xoá
export function IconButton({ icon, label, onClick, disabled = false, danger = false, className = '', ...rest }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      className={`icon-btn${danger ? ' danger' : ''} ${className}`.trim()}
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      {...rest}
    >
      <Icon name={icon} />
    </Button>
  )
}

// Nút "thêm" dạng viền nét đứt rõ ràng, đặt ngay dưới danh sách — chỗ dòng mới sẽ hiện ra
export function AddButton({ children, onClick, className = '' }) {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className={`mt-1 border-dashed border-line-strong text-navy hover:bg-navy-50 hover:border-navy ${className}`.trim()}
      onClick={onClick}
    >
      + {children}
    </Button>
  )
}

// Số dòng cần hiển thị để thấy hết nội dung (ước lượng cả dòng dài bị xuống hàng)
function rowsFor(value, minRows) {
  const wrapped = String(value || '')
    .split('\n')
    .reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 72)), 0)
  return Math.min(30, Math.max(minRows, wrapped))
}

const FORMAT_BUTTONS = [
  { kind: 'bold', label: 'In đậm (Ctrl+B)', text: 'B', className: 'font-bold' },
  { kind: 'italic', label: 'In nghiêng (Ctrl+I)', text: 'I', className: 'italic font-serif' },
  { kind: 'underline', label: 'Gạch chân (Ctrl+U)', text: 'U', className: 'underline underline-offset-2' },
]
const SHORTCUTS = { b: 'bold', i: 'italic', u: 'underline' }

// Thanh định dạng nổi phía trên chỗ vừa bôi đen: đậm, nghiêng, gạch chân, bỏ định dạng.
// onMouseDown chặn mặc định để bấm nút không làm ô soạn thảo mất vùng chọn.
function FormatToolbar({ pos, onFormat, onClear }) {
  return (
    <div
      className="format-toolbar"
      role="toolbar"
      aria-label="Định dạng chữ"
      style={pos ? { left: pos.x, top: pos.y, right: 'auto' } : undefined}
      onMouseDown={(e) => e.preventDefault()}
    >
      {FORMAT_BUTTONS.map((b) => (
        <button key={b.kind} type="button" title={b.label} aria-label={b.label} onClick={() => onFormat(b.kind)}>
          <span className={b.className}>{b.text}</span>
        </button>
      ))}
      <span className="format-toolbar-sep" aria-hidden="true" />
      <button type="button" title="Bỏ định dạng" aria-label="Bỏ định dạng" onClick={onClear}>
        <span className="line-through">T</span>
      </button>
    </div>
  )
}

// Ô văn bản nhiều dòng tự giãn theo nội dung dùng shadcn Textarea; bôi đen chữ thì hiện thanh định dạng
// (**đậm**, *nghiêng*, ++gạch chân++ — PDF đổi các dấu này thành kiểu chữ), có phím tắt Ctrl+B / I / U
export function AutoTextarea({ value, minRows = 2, className = '', onChange, onKeyDown, ...rest }) {
  const wrapRef = useRef(null)
  const areaRef = useRef(null)
  const [toolbar, setToolbar] = useState(null)          // null = ẩn; { pos } = hiện (pos null -> góc phải trên)

  // Hiện/ẩn thanh định dạng theo vùng chọn hiện tại; `point` = chỗ thả chuột để đặt thanh ngay trên đó
  const syncToolbar = (point) => {
    const el = areaRef.current
    if (!el || el.selectionStart === el.selectionEnd || document.activeElement !== el) {
      setToolbar(null)
      return
    }
    if (!point) {
      setToolbar((cur) => cur || { pos: null })
      return
    }
    const box = wrapRef.current.getBoundingClientRect()
    const x = Math.min(Math.max(point.x - box.left - 70, 0), Math.max(box.width - 150, 0))
    setToolbar({ pos: { x, y: Math.max(point.y - box.top - 44, -36) } })
  }

  // Áp một thay đổi định dạng: báo giá trị mới lên như sự kiện gõ phím, rồi chọn lại đúng đoạn vừa định dạng
  const apply = (fn) => {
    const el = areaRef.current
    if (!el || !onChange) return
    const res = fn(el.value, el.selectionStart, el.selectionEnd)
    if (res.value === el.value) return
    onChange({ target: { value: res.value } })
    requestAnimationFrame(() => {
      el.focus()
      el.setSelectionRange(res.start, res.end)
    })
  }

  const handleKeyDown = (e) => {
    const kind = (e.ctrlKey || e.metaKey) && !e.altKey && SHORTCUTS[e.key.toLowerCase()]
    if (kind && e.target.selectionStart !== e.target.selectionEnd) {
      e.preventDefault()
      apply((v, s, end) => toggleMark(v, s, end, kind))
    }
    onKeyDown?.(e)
  }

  return (
    <div ref={wrapRef} className="format-field">
      <Textarea
        ref={areaRef}
        className={`bg-white leading-relaxed resize-none ${className}`.trim()}
        rows={rowsFor(value, minRows)}
        value={value}
        onChange={onChange}
        onKeyDown={handleKeyDown}
        onMouseUp={(e) => syncToolbar({ x: e.clientX, y: e.clientY })}
        onKeyUp={(e) => e.key.startsWith('Arrow') || e.key === 'Shift' ? syncToolbar(null) : undefined}
        onSelect={() => syncToolbar(null)}
        onBlur={() => setToolbar(null)}
        {...rest}
      />
      {toolbar && (
        <FormatToolbar
          pos={toolbar.pos}
          onFormat={(kind) => apply((v, s, end) => toggleMark(v, s, end, kind))}
          onClear={() => apply(clearMarks)}
        />
      )}
    </div>
  )
}

// Bảng dòng: tiêu đề cột ghi MỘT lần, mỗi dòng là một hàng ô nhập shadcn Input, nút xoá cuối dòng, nút thêm ở dưới.
// `layout` chọn tỉ lệ cột đã định sẵn trong profile.css (.row-list-<layout>): pair | stat | edu | triple | path
export function RowList({ layout, columns, rows, onChangeCell, onRemove, onAdd, addLabel, removeLabel = 'Xoá dòng', rowExtra, rowNote }) {
  const listRef = useRef(null)

  const handleAdd = () => {
    onAdd?.()
    focusAddedBlock(listRef.current)
  }

  return (
    <div ref={listRef} className={`row-list row-list-${layout}`}>
      {rows.length > 0 && (
        <div className="row-list-head" aria-hidden="true">
          {columns.map((c) => (
            <span key={c.key}>{c.label}</span>
          ))}
          {rowExtra && <span />}
          <span />
        </div>
      )}
      {rows.map((row, idx) => (
        <div key={idx} className="row-list-item">
          <div className="row-list-row">
            {columns.map((c) => (
              <Input
                key={c.key}
                type="text"
                className="bg-white"
                placeholder={c.placeholder || c.label}
                aria-label={c.label}
                value={row[c.key] || ''}
                onChange={(e) => onChangeCell(idx, c.key, e.target.value)}
              />
            ))}
            {rowExtra && rowExtra(row, idx)}
            <IconButton icon="remove" label={removeLabel} danger onClick={() => onRemove(idx)} />
          </div>
          {rowNote && rowNote(row, idx)}
        </div>
      ))}
      {onAdd && <AddButton onClick={handleAdd}>{addLabel}</AddButton>}
    </div>
  )
}

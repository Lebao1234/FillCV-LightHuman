// Các thành phần dùng chung của form chỉnh sửa hồ sơ: nút biểu tượng, ô văn bản tự giãn, bảng dòng (dựa trên shadcn UI)
import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { focusAddedBlock } from './focusHelper.js'
import { htmlToMarks, marksToHtml } from './richText.js'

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

// Ô văn bản nhiều dòng tự giãn theo nội dung, hiển thị trực tiếp chữ **đậm**, *nghiêng*, ++gạch chân++
// (không hiện ký hiệu ** ra ngoài); có thanh định dạng nổi khi bôi đen và phím tắt Ctrl+B / I / U
export function AutoTextarea({ value = '', minRows = 2, className = '', placeholder = '', onChange, onKeyDown, ...rest }) {
  const wrapRef = useRef(null)
  const areaRef = useRef(null)
  const lastEmittedRef = useRef(null)
  const draggingRef = useRef(false)                     // đang kéo chữ bắt đầu từ chính ô này
  const [toolbar, setToolbar] = useState(null)          // null = ẩn; { pos } = hiện (pos null -> góc phải trên)

  // Đồng bộ khi value thay đổi từ bên ngoài (nạp CV, hoàn tác, dịch, AI sửa)
  useEffect(() => {
    const el = areaRef.current
    if (!el) return
    const strVal = String(value || '')
    if (lastEmittedRef.current === strVal) return
    lastEmittedRef.current = strVal
    el.innerHTML = marksToHtml(strVal)
    el.toggleAttribute('data-empty', !strVal)
  }, [value])

  // Đọc DOM hiện tại thành chuỗi đánh dấu và báo lên parent
  const emitChange = () => {
    const el = areaRef.current
    if (!el || !onChange) return
    const next = htmlToMarks(el)
    el.toggleAttribute('data-empty', !next)             // xoá hết chữ, trình duyệt để lại <br> nên :empty không khớp
    if (next === lastEmittedRef.current) return
    lastEmittedRef.current = next
    onChange({ target: { value: next } })
  }

  // Hiện/ẩn thanh định dạng theo vùng chọn hiện tại; `point` = chỗ thả chuột để đặt thanh ngay trên đó
  const syncToolbar = (point) => {
    const el = areaRef.current
    const sel = window.getSelection?.()
    if (!el || !sel || sel.isCollapsed || !sel.rangeCount || !el.contains(sel.anchorNode) || document.activeElement !== el) {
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

  // Áp định dạng trực tiếp lên vùng chọn (bôi đậm/nghiêng/gạch chân hoặc xoá định dạng)
  const applyCommand = (cmd) => {
    const el = areaRef.current
    if (!el) return
    el.focus()
    document.execCommand(cmd, false, null)
    emitChange()
    syncToolbar(null)
  }

  const handleKeyDown = (e) => {
    const kind = (e.ctrlKey || e.metaKey) && !e.altKey && SHORTCUTS[e.key.toLowerCase()]
    const sel = window.getSelection?.()
    if (kind && sel && !sel.isCollapsed) {
      e.preventDefault()
      applyCommand(kind)
    }
    onKeyDown?.(e)
  }

  // Dán chỉ lấy chữ thuần để không kéo theo font/màu từ Word hoặc trang web khác
  const handlePaste = (e) => {
    const text = e.clipboardData?.getData('text/plain')
    if (text == null) return
    e.preventDefault()
    document.execCommand('insertText', false, text)
    emitChange()
  }

  // Thả từ ngoài vào cũng chỉ lấy chữ thuần, đúng chỗ thả; ảnh/file bị bỏ. Kéo chữ trong cùng ô thì để trình duyệt lo
  const handleDrop = (e) => {
    if (draggingRef.current) return
    e.preventDefault()
    const text = e.dataTransfer?.getData('text/plain')
    if (!text) return
    areaRef.current.focus()
    const range = document.caretRangeFromPoint?.(e.clientX, e.clientY)
    if (range && areaRef.current.contains(range.startContainer)) {
      const sel = window.getSelection()
      sel.removeAllRanges()
      sel.addRange(range)
    }
    document.execCommand('insertText', false, text)
    emitChange()
  }

  const minHeightClass = minRows >= 4 ? 'min-h-28' : minRows === 3 ? 'min-h-22' : 'min-h-16'

  return (
    <div ref={wrapRef} className="format-field">
      <div
        ref={areaRef}
        contentEditable
        suppressContentEditableWarning
        role="textbox"
        aria-multiline="true"
        data-slot="textarea"
        data-placeholder={placeholder}
        className={`rich-editor ${minHeightClass} w-full rounded-md border border-input bg-white px-3 py-2 text-base md:text-sm leading-relaxed shadow-xs transition-[color,box-shadow] outline-none ${className}`.trim()}
        onInput={emitChange}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        onDragStart={() => { draggingRef.current = true }}
        onDragEnd={() => { draggingRef.current = false }}
        onDrop={handleDrop}
        onMouseUp={(e) => syncToolbar({ x: e.clientX, y: e.clientY })}
        onKeyUp={(e) => (e.key.startsWith('Arrow') || e.key === 'Shift' ? syncToolbar(null) : undefined)}
        onBlur={() => setToolbar(null)}
        {...rest}
      />
      {toolbar && (
        <FormatToolbar
          pos={toolbar.pos}
          onFormat={(kind) => applyCommand(kind)}
          onClear={() => applyCommand('removeFormat')}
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

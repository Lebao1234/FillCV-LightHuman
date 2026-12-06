// Các thành phần dùng chung của form chỉnh sửa hồ sơ: nút biểu tượng, ô văn bản tự giãn, bảng dòng (dựa trên shadcn UI)
import { useRef } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { focusAddedBlock } from './focusHelper.js'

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

// Ô văn bản nhiều dòng tự giãn theo nội dung dùng shadcn Textarea
export function AutoTextarea({ value, minRows = 2, className = '', ...rest }) {
  return (
    <Textarea
      className={`bg-white leading-relaxed resize-none ${className}`.trim()}
      rows={rowsFor(value, minRows)}
      value={value}
      {...rest}
    />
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

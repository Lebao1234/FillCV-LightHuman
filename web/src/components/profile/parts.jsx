// Các thành phần dùng chung của form chỉnh sửa hồ sơ: nút biểu tượng, ô văn bản tự giãn, bảng dòng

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
export function IconButton({ icon, label, onClick, disabled = false, danger = false, ...rest }) {
  return (
    <button
      type="button"
      className={`btn btn-tertiary icon-btn${danger ? ' danger' : ''}`}
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      {...rest}
    >
      <Icon name={icon} />
    </button>
  )
}

// Nút "thêm" dạng chữ, đặt ngay dưới danh sách — chỗ dòng mới sẽ hiện ra
export function AddButton({ children, onClick }) {
  return (
    <button type="button" className="btn btn-tertiary add-btn" onClick={onClick}>
      + {children}
    </button>
  )
}

// Số dòng cần hiển thị để thấy hết nội dung (ước lượng cả dòng dài bị xuống hàng)
function rowsFor(value, minRows) {
  const wrapped = String(value || '')
    .split('\n')
    .reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 80)), 0)
  return Math.min(30, Math.max(minRows, wrapped))
}

// Ô văn bản nhiều dòng tự giãn theo nội dung: không còn thanh cuộn con bên trong form
export function AutoTextarea({ value, minRows = 2, className = '', ...rest }) {
  return (
    <textarea
      className={`form-textarea auto-grow ${className}`.trim()}
      rows={rowsFor(value, minRows)}
      value={value}
      {...rest}
    />
  )
}

// Bảng dòng: tiêu đề cột ghi MỘT lần, mỗi dòng là một hàng ô nhập, nút xoá cuối dòng, nút thêm ở dưới.
// `layout` chọn tỉ lệ cột đã định sẵn trong styles.css (.row-list-<layout>): pair | stat | edu | triple | path
export function RowList({ layout, columns, rows, onChangeCell, onRemove, onAdd, addLabel, removeLabel = 'Xoá dòng', rowExtra, rowNote }) {
  return (
    <div className={`row-list row-list-${layout}`}>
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
              <input
                key={c.key}
                type="text"
                className="form-input"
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
      {onAdd && <AddButton onClick={onAdd}>{addLabel}</AddButton>}
    </div>
  )
}

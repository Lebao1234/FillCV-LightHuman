import { cloneElement, useId } from 'react'

// Nhãn + ô nhập: tự sinh id để nhãn gắn đúng với ô (trình đọc màn hình đọc được tên ô). Ô soạn thảo định dạng là
// <div contentEditable> (không nhận `label for`): gắn thêm aria-labelledby và bấm nhãn thì đưa con trỏ vào ô
export default function Field({ label, small = false, className = '', children }) {
  const id = useId()
  const labelId = `${id}-label`
  return (
    <div className={`form-group ${className}`.trim()}>
      <label
        id={labelId}
        htmlFor={id}
        className={`form-label${small ? ' form-label-sm' : ''}`}
        onClick={() => document.getElementById(id)?.focus()}
      >
        {label}
      </label>
      {cloneElement(children, { id, 'aria-labelledby': children.props['aria-labelledby'] ?? labelId })}
    </div>
  )
}

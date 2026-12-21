import { describe, expect, it } from 'vitest'
import { clearMarks, stripMarks, toggleMark } from './richText.js'

// Vùng chọn [đầu, cuối) của `word` trong `value`
const sel = (value, word) => [value.indexOf(word), value.indexOf(word) + word.length]

describe('richText: thanh định dạng ô soạn thảo', () => {
  it('bật/tắt in đậm khi chọn chữ bên trong hoặc chọn cả dấu', () => {
    expect(toggleMark('Làm việc nhóm tốt', ...sel('Làm việc nhóm tốt', 'nhóm'), 'bold').value).toBe('Làm việc **nhóm** tốt')
    const bold = 'Làm việc **nhóm** tốt'
    expect(toggleMark(bold, ...sel(bold, 'nhóm'), 'bold').value).toBe('Làm việc nhóm tốt')
    expect(toggleMark(bold, ...sel(bold, '**nhóm**'), 'bold').value).toBe('Làm việc nhóm tốt')
  })

  it('đậm và nghiêng chồng nhau, gỡ từng kiểu không ảnh hưởng kiểu kia', () => {
    const bold = 'Làm việc **nhóm** tốt'
    expect(toggleMark(bold, ...sel(bold, 'nhóm'), 'italic').value).toBe('Làm việc ***nhóm*** tốt')
    const both = 'Làm việc ***nhóm*** tốt'
    expect(toggleMark(both, ...sel(both, 'nhóm'), 'italic').value).toBe('Làm việc **nhóm** tốt')
    expect(toggleMark(both, ...sel(both, 'nhóm'), 'bold').value).toBe('Làm việc *nhóm* tốt')
  })

  it('vùng chọn nhiều dòng định dạng từng dòng, dấu luôn sát chữ', () => {
    const lines = 'Dòng một\nDòng hai\n\nDòng bốn '
    expect(toggleMark(lines, 0, lines.length, 'underline').value).toBe('++Dòng một++\n++Dòng hai++\n\n++Dòng bốn++ ')
    const spaced = 'chọn  có khoảng trắng '
    expect(toggleMark(spaced, 5, spaced.length, 'bold').value).toBe('chọn  **có khoảng trắng** ')
  })

  it('bỏ định dạng gỡ mọi dấu nhưng giữ "C++", "5*"', () => {
    const text = 'Biết **C++** và *Java* ++Go++'
    expect(clearMarks(text, 0, text.length).value).toBe('Biết C++ và Java Go')
    expect(clearMarks('Lập trình C++ và C#', 0, 19).value).toBe('Lập trình C++ và C#')
    expect(stripMarks('***a*** ++b++ khách sạn 5* C++')).toBe('a b khách sạn 5* C++')
  })
})

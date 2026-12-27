// Kiểm thử thanh lưu và cảnh báo trong form chỉnh sửa hồ sơ ProfileForm
import { render, screen, fireEvent } from '@testing-library/react'
import { afterEach, describe, it, expect, vi } from 'vitest'
import ProfileForm from '../components/profile/ProfileForm'
import Field from '../components/Field'
import { AutoTextarea } from '../components/profile/parts'

// Hồ sơ tối thiểu đủ để form hiển thị
const CV = { full_name: 'Trần Văn B', target_title: 'Kế toán', facts: [], stats: [], sections: [] }

// Dựng form với các giá trị mặc định, cho phép ghi đè từng prop
function setup(props = {}) {
  const handlers = { onChangeCv: vi.fn(), onChangeProject: vi.fn(), onChangePosition: vi.fn(), onChangePhoto: vi.fn() }
  render(<ProfileForm cv={CV} project="" position="" runId="r1" photoUrl={null} {...handlers} {...props} />)
  return handlers
}

describe('ProfileForm — thanh lưu', () => {
  // Chưa sửa gì thì nút Lưu bị khoá
  it('khoá nút Lưu khi chưa có thay đổi', () => {
    setup({ onSave: vi.fn() })
    expect(screen.getByRole('button', { name: /Lưu & cập nhật PDF/i })).toBeDisabled()
    expect(screen.getByText(/Chưa có thay đổi/i)).toBeInTheDocument()
  })

  // Có thay đổi thì báo chưa lưu và bấm Lưu gọi onSave
  it('báo "Có thay đổi chưa lưu" và gọi onSave khi bấm Lưu', () => {
    const onSave = vi.fn()
    setup({ isDirty: true, onSave })
    expect(screen.getByText(/Có thay đổi chưa lưu/i)).toBeInTheDocument()
    const btn = screen.getByRole('button', { name: /Lưu & cập nhật PDF/i })
    expect(btn).toBeEnabled()
    fireEvent.click(btn)
    expect(onSave).toHaveBeenCalledTimes(1)
  })

  // Hồ sơ sai cấu trúc: hiện lỗi ngay tại tab và khoá nút Lưu
  it('hiện lỗi cấu trúc và khoá nút Lưu', () => {
    setup({ isDirty: true, structureErrors: ['full_name: Họ tên ứng viên đang trống'], onSave: vi.fn() })
    expect(screen.getByText(/Họ tên ứng viên đang trống/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Lưu & cập nhật PDF/i })).toBeDisabled()
  })

  // Sau khi lưu: hiện giờ lưu và nút Xem bản PDF
  it('hiện "Đã lưu" và nút Xem bản PDF sau khi lưu xong', () => {
    const onViewPdf = vi.fn()
    setup({ savedAt: new Date(2026, 10, 23, 9, 5), onSave: vi.fn(), onViewPdf })
    expect(screen.getByText(/Đã lưu lúc/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Xem bản PDF/i }))
    expect(onViewPdf).toHaveBeenCalledTimes(1)
  })

  // Nút hoàn tác gọi onRevert
  it('gọi onRevert khi bấm "Khôi phục bản ban đầu"', () => {
    const onRevert = vi.fn()
    setup({ onSave: vi.fn(), onRevert })
    fireEvent.click(screen.getByRole('button', { name: /Khôi phục bản ban đầu/i }))
    expect(onRevert).toHaveBeenCalledTimes(1)
  })

  // Lỗi lưu từ máy chủ được hiển thị trong form
  it('hiển thị lỗi lưu từ máy chủ', () => {
    setup({ saveError: 'Dựng PDF thất bại.', onSave: vi.fn() })
    expect(screen.getByText(/Dựng PDF thất bại/i)).toBeInTheDocument()
  })

  // Chuyển định dạng mục từ cards sang tags giữ nguyên nội dung và bỏ dấu in đậm
  it('cho phép chuyển định dạng mục từ cards sang tags', () => {
    const onChangeCv = vi.fn()
    const cvWithSkills = {
      ...CV,
      sections: [
        {
          type: 'cards',
          title: 'Kỹ năng',
          paragraphs: [],
          bullets: [],
          tags: [],
          cards: [{ title: 'Tin học', items: ['**Word**', 'Excel'] }],
          career_path: [],
          education: [],
          references: [],
          jobs: [],
        },
      ],
    }
    setup({ cv: cvWithSkills, onChangeCv })
    fireEvent.click(screen.getByLabelText('Định dạng mục'))
    fireEvent.click(screen.getByRole('option', { name: 'Từ khóa ngắn (tag)' }))
    expect(onChangeCv).toHaveBeenCalledWith({
      ...cvWithSkills,
      sections: [
        {
          ...cvWithSkills.sections[0],
          type: 'tags',
          cards: [],
          tags: ['Tin học', 'Word', 'Excel'],
        },
      ],
    })
  })

  // Thu gọn / mở rộng mục bằng Collapsible cập nhật aria-expanded và ẩn/hiện nội dung
  it('thu gọn và mở rộng mục bằng nút chevron', () => {
    const cvWithSection = {
      ...CV,
      sections: [
        {
          type: 'text',
          title: 'Giới thiệu',
          paragraphs: ['Kinh nghiệm 5 năm'],
          bullets: [],
          tags: [],
          cards: [],
          career_path: [],
          education: [],
          references: [],
          jobs: [],
        },
      ],
    }
    setup({ cv: cvWithSection })
    const toggleBtn = screen.getByRole('button', { name: /Thu gọn mục/i })
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(toggleBtn)
    expect(screen.getByRole('button', { name: /Mở mục/i })).toHaveAttribute('aria-expanded', 'false')
  })

  // Di chuyển mục lên giữ nguyên trạng thái đóng/mở theo đúng mục
  it('di chuyển mục lên giữ đúng trạng thái đóng/mở của mục', () => {
    const onChangeCv = vi.fn()
    const cvTwoSections = {
      ...CV,
      sections: [
        { type: 'text', title: 'Mục A', paragraphs: [], bullets: [], tags: [], cards: [], career_path: [], education: [], references: [], jobs: [] },
        { type: 'text', title: 'Mục B', paragraphs: [], bullets: [], tags: [], cards: [], career_path: [], education: [], references: [], jobs: [] },
      ],
    }
    setup({ cv: cvTwoSections, onChangeCv })
    const toggleButtons = screen.getAllByRole('button', { name: /Thu gọn mục/i })
    fireEvent.click(toggleButtons[1])
    expect(screen.getByRole('button', { name: /Mở mục/i })).toHaveAttribute('aria-expanded', 'false')
    const moveUpButtons = screen.getAllByRole('button', { name: /Di chuyển lên/i })
    fireEvent.click(moveUpButtons[1])
    expect(onChangeCv).toHaveBeenCalledWith({
      ...cvTwoSections,
      sections: [cvTwoSections.sections[1], cvTwoSections.sections[0]],
    })
    const updatedToggles = screen.getAllByRole('button', { name: /Thu gọn mục|Mở mục/i })
    expect(updatedToggles[0]).toHaveAttribute('aria-expanded', 'false')
    expect(updatedToggles[1]).toHaveAttribute('aria-expanded', 'true')
  })
})

describe('Field — nhãn của ô soạn thảo định dạng', () => {
  // Ô contentEditable vẫn có tên đọc được và bấm nhãn thì con trỏ vào ô
  it('gắn tên nhãn cho ô soạn thảo và bấm nhãn thì focus ô', () => {
    render(
      <Field label="Các ý gạch đầu dòng">
        <AutoTextarea value="Ý một" onChange={vi.fn()} />
      </Field>,
    )
    const box = screen.getByRole('textbox', { name: 'Các ý gạch đầu dòng' })
    fireEvent.click(screen.getByText('Các ý gạch đầu dòng'))
    expect(document.activeElement).toBe(box)
  })
})

describe('AutoTextarea — ô soạn thảo', () => {
  afterEach(() => {
    delete document.execCommand
  })

  // Dựng ô với giá trị cho trước, trả ô và hàm onChange giả
  function editor(value) {
    const onChange = vi.fn()
    const view = render(<AutoTextarea aria-label="Ô thử" placeholder="Nhập ý" value={value} onChange={onChange} />)
    return { box: screen.getByRole('textbox', { name: 'Ô thử' }), onChange, ...view }
  }

  // jsdom không có execCommand: giả lệnh insertText bằng cách nối chữ vào ô
  function fakeInsert(box) {
    document.execCommand = vi.fn((_cmd, _ui, text) => box.append(text))
  }

  it('gõ chữ báo lên chuỗi có dấu định dạng; giá trị đổi từ ngoài thì ô cập nhật', () => {
    const { box, onChange, rerender } = editor('Lập **báo cáo**')
    expect(box.innerHTML).toBe('Lập <strong>báo cáo</strong>')
    box.append(' thuế')
    fireEvent.input(box)
    expect(onChange).toHaveBeenLastCalledWith({ target: { value: 'Lập **báo cáo** thuế' } })
    rerender(<AutoTextarea aria-label="Ô thử" value="Bản *dịch*" onChange={onChange} />)
    expect(box.innerHTML).toBe('Bản <em>dịch</em>')
  })

  it('xoá hết chữ (còn <br>) thì gợi ý hiện lại và giá trị là rỗng', () => {
    const { box, onChange } = editor('Chữ')
    expect(box).not.toHaveAttribute('data-empty')
    box.innerHTML = '<br>'
    fireEvent.input(box)
    expect(onChange).toHaveBeenLastCalledWith({ target: { value: '' } })
    expect(box).toHaveAttribute('data-empty')
  })

  it('dán và thả từ ngoài chỉ lấy chữ thuần; thả ảnh/file bị bỏ', () => {
    const { box, onChange } = editor('A')
    fakeInsert(box)
    // Dữ liệu kéo/dán giả có cả chữ thuần và HTML
    const data = { getData: (type) => (type === 'text/plain' ? ' B' : '<b> B</b>') }
    fireEvent.paste(box, { clipboardData: data })
    expect(onChange).toHaveBeenLastCalledWith({ target: { value: 'A B' } })
    expect(fireEvent.drop(box, { dataTransfer: data })).toBe(false)
    expect(onChange).toHaveBeenLastCalledWith({ target: { value: 'A B B' } })
    expect(fireEvent.drop(box, { dataTransfer: { getData: () => '' } })).toBe(false)
    expect(document.execCommand).toHaveBeenCalledTimes(2)
  })

  it('kéo chữ trong cùng một ô thì để trình duyệt tự chuyển', () => {
    const { box } = editor('A B')
    fakeInsert(box)
    fireEvent.dragStart(box)
    expect(fireEvent.drop(box, { dataTransfer: { getData: () => 'A' } })).toBe(true)
    expect(document.execCommand).not.toHaveBeenCalled()
  })
})

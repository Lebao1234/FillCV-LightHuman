// Kiểm thử thanh lưu và cảnh báo trong form chỉnh sửa hồ sơ ProfileForm
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import ProfileForm from '../components/profile/ProfileForm'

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

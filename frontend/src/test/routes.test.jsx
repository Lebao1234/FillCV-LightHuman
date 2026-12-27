// Kiểm thử định tuyến và tab "Chỉnh sửa nội dung" trên trang chính
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route, Outlet } from 'react-router-dom'
import { describe, it, expect, vi } from 'vitest'

// Chỉ giả lập getConfig để App không gọi mạng thật khi khởi động
vi.mock('../api/client.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getConfig: vi.fn().mockResolvedValue({}),
}))

import App from '../App'
import HomePage from '../pages/HomePage'
import StageScreen from '../components/StageScreen'

// Hồ sơ tối thiểu để form chỉnh sửa hiển thị
const CV = { full_name: 'Trần Văn B', target_title: 'Kế toán', facts: [], stats: [], sections: [] }

// Dựng trang chính với session giả (có hồ sơ, đang ở tab cho trước)
function renderHome(sessionOverrides = {}) {
  const session = {
    cvData: CV, handleCvChange: vi.fn(), project: '', setProject: vi.fn(), position: '', setPosition: vi.fn(),
    runId: 'r1', photoUrl: null, setPhotoUrl: vi.fn(), review: null, isDirty: false, isBuildingPdf: false,
    savedAt: null, error: null, structureErrors: [], violations: [], handleSaveEdits: vi.fn(),
    handleRevert: vi.fn(), setActiveTab: vi.fn(), activeTab: 'pdf', handleTabKeyDown: vi.fn(),
    originalName: 'cv.pdf', stageLabels: [], isBusy: false, ...sessionOverrides,
  }
  render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route element={<Outlet context={session} />}>
          <Route index element={<HomePage />} />
        </Route>
      </Routes>
    </MemoryRouter>
  )
  return session
}

describe('Định tuyến và tab chỉnh sửa', () => {
  // Không còn trang /edit riêng: đường dẫn này về trang chính
  it('/edit -> trang chính', async () => {
    render(
      <MemoryRouter initialEntries={['/edit']}>
        <App />
      </MemoryRouter>
    )
    expect(await screen.findByText('Đọc CV ứng viên')).toBeInTheDocument()
  })

  // Đường dẫn lạ cũng về trang chính
  it('đường dẫn không tồn tại -> trang chính', async () => {
    render(
      <MemoryRouter initialEntries={['/khong-co']}>
        <App />
      </MemoryRouter>
    )
    expect(await screen.findByText('Đọc CV ứng viên')).toBeInTheDocument()
  })

  // Thanh tab chỉ còn 2 mục: form chỉnh sửa nằm ở cột trái, không còn là tab
  it('thanh tab chỉ có Bản PDF và CV gốc', () => {
    renderHome()
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent)
    expect(tabs).toEqual(['Bản PDF', 'CV gốc'])
  })

  // Đọc xong: form chỉnh sửa hiện ngay ở cột trái dù đang xem tab nào
  it('form chỉnh sửa hiện ở cột trái với nội dung hồ sơ', () => {
    renderHome({ activeTab: 'pdf' })
    expect(screen.getByDisplayValue('Trần Văn B')).toBeInTheDocument()
  })

  // Bấm Lưu gọi handleSaveEdits
  it('bấm Lưu & cập nhật PDF gọi handleSaveEdits', () => {
    const session = renderHome({ isDirty: true })
    fireEvent.click(screen.getByRole('button', { name: /Lưu & cập nhật PDF/i }))
    expect(session.handleSaveEdits).toHaveBeenCalledTimes(1)
  })

  // Bấm tab CV gốc đổi tab đang chọn
  it('bấm tab CV gốc gọi setActiveTab("original")', () => {
    const session = renderHome({ activeTab: 'pdf', pdfData: null })
    fireEvent.click(screen.getByRole('tab', { name: 'CV gốc' }))
    expect(session.setActiveTab).toHaveBeenCalledWith('original')
  })

  // Màn hình loading trong khung Hồ sơ PDF khi đang bóc CV
  it('StageScreen hiện vòng loading và bước hiện tại khi busy=true', () => {
    render(<StageScreen busy={true} step={1} labels={['Đọc CV', 'Dựng PDF']} />)
    expect(screen.getByRole('status', { name: /Đang xử lý hồ sơ/i })).toBeInTheDocument()
    expect(screen.getByText('Dựng PDF')).toBeInTheDocument()
    expect(screen.getByText('Bước 2 / 2')).toBeInTheDocument()
  })
})

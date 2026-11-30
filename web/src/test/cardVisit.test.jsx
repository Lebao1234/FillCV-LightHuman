import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, it, expect, vi, beforeEach } from 'vitest'

vi.mock('../api/client.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getConfig: vi.fn().mockResolvedValue({}),
}))

vi.mock('qrcode', () => ({
  default: {
    toDataURL: vi.fn().mockResolvedValue('data:image/png;base64,FAKEQR'),
  },
}))

import App from '../App'
import CardVisitPage from '../pages/CardVisitPage'

describe('Tính năng Card Visit 90x50 mm', () => {
  beforeEach(() => {
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: false })
  })

  it('điều hướng tới /card hiển thị trang tạo Card Visit', async () => {
    render(
      <MemoryRouter initialEntries={['/card']}>
        <App />
      </MemoryRouter>
    )
    expect(await screen.findByText('Thông tin Card Visit')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Card visit Light Human/i })).toBeInTheDocument()
  })

  it('cập nhật nội dung SVG 90x50mm ngay khi người dùng nhập thông tin', async () => {
    render(
      <MemoryRouter>
        <CardVisitPage />
      </MemoryRouter>
    )

    fireEvent.change(screen.getByLabelText(/Họ và tên/i), {
      target: { value: 'Trần Minh Anh' },
    })
    fireEvent.change(screen.getByLabelText(/Chức vụ/i), {
      target: { value: 'Talent Acquisition Lead' },
    })
    fireEvent.change(screen.getByLabelText(/Số điện thoại/i), {
      target: { value: '0901 234 567' },
    })
    fireEvent.change(screen.getByLabelText(/Email/i), {
      target: { value: 'anh.tran@lighthuman.vn' },
    })

    const svg = screen.getByRole('img', { name: /Card visit Light Human - TRẦN MINH ANH/i })
    expect(svg).toHaveAttribute('width', '90mm')
    expect(svg).toHaveAttribute('height', '50mm')
    expect(svg).toHaveAttribute('viewBox', '0 0 900 500')
    expect(screen.getByText('TRẦN MINH ANH')).toBeInTheDocument()
    expect(screen.getByText('Talent Acquisition Lead')).toBeInTheDocument()
    expect(screen.getByText('0901 234 567')).toBeInTheDocument()
    expect(screen.getByText('anh.tran@lighthuman.vn')).toBeInTheDocument()
  })

  it('chuyển đổi chế độ QR giữa vCard, Liên kết và Tải ảnh', () => {
    render(
      <MemoryRouter>
        <CardVisitPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByLabelText('Liên kết / Văn bản'))
    expect(screen.getByLabelText('Liên kết hoặc văn bản cho mã QR')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Tải ảnh QR riêng'))
    expect(screen.getByLabelText('Tải ảnh mã QR')).toBeInTheDocument()
  })
})


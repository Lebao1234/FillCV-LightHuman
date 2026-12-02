// Kiểm thử hộp thoại cắt chỉnh kích thước và xoá ảnh chân dung trong PortraitEditor
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import PortraitEditor from '../components/profile/PortraitEditor'
import { applyCropDrag, computeInitialCrop } from '../components/profile/portraitCropMath'
import * as client from '../api/client.js'

vi.mock('../api/client.js', () => ({
  cropPhoto: vi.fn(),
  deletePhoto: vi.fn(),
}))

describe('PortraitEditor & PortraitCropModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    if (!URL.createObjectURL) {
      URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    } else {
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-url')
    }
    if (!URL.revokeObjectURL) {
      URL.revokeObjectURL = vi.fn()
    }
  })

  // Chọn ảnh mới mở hộp thoại cắt ảnh; bấm Hoàn tất mới gửi cropPhoto kèm manualCrop và cập nhật photoUrl
  it('mở hộp thoại cắt ảnh khi chọn file mới và lưu khi bấm Hoàn tất', async () => {
    client.cropPhoto.mockResolvedValue({
      photo_b64: 'data:image/jpeg;base64,/9j/NEW',
      photo_id: 'photo_abc',
      saved: true,
    })
    const onPhotoChange = vi.fn()
    const { container } = render(
      <PortraitEditor runId="run_1" photoUrl="/api/photo/preview/run_1" onPhotoChange={onPhotoChange} />
    )

    const input = container.querySelector('input[type="file"]')
    const file = new File(['img'], 'new-face.jpg', { type: 'image/jpeg' })
    fireEvent.change(input, { target: { files: [file] } })

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Cập nhật ảnh đại diện')).toBeInTheDocument()
    expect(client.cropPhoto).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Hoàn tất' }))

    await waitFor(() =>
      expect(client.cropPhoto).toHaveBeenCalledWith(file, 'run_1', { manualCrop: true })
    )
    await waitFor(() => expect(onPhotoChange).toHaveBeenCalledWith('data:image/jpeg;base64,/9j/NEW'))
  })

  // Nhấn trực tiếp vào ảnh hiện có để mở hộp thoại chỉnh kích thước / cắt ảnh, bấm Đóng lại sẽ huỷ thay đổi
  it('nhấn vào ảnh mở hộp thoại và bấm Đóng lại không gọi API', async () => {
    const onPhotoChange = vi.fn()
    render(<PortraitEditor runId="run_1" photoUrl="/api/photo/preview/run_1" onPhotoChange={onPhotoChange} />)

    fireEvent.click(screen.getByTitle(/Nhấn để điều chỉnh kích thước/i))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Xóa ảnh' }))
    fireEvent.click(screen.getByRole('button', { name: 'Đóng lại' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(client.deletePhoto).not.toHaveBeenCalled()
    expect(onPhotoChange).not.toHaveBeenCalled()
  })

  // Nếu phiên hết hạn trên server (saved === false), giữ hộp thoại mở và báo lỗi
  it('báo lỗi khi server trả saved=false vì phiên hết hạn', async () => {
    client.cropPhoto.mockResolvedValue({
      photo_b64: 'data:image/jpeg;base64,/9j/NEW',
      photo_id: 'photo_abc',
      saved: false,
    })
    const onPhotoChange = vi.fn()
    const { container } = render(
      <PortraitEditor runId="run_expired" photoUrl={null} onPhotoChange={onPhotoChange} />
    )

    const input = container.querySelector('input[type="file"]')
    const file = new File(['img'], 'new-face.jpg', { type: 'image/jpeg' })
    fireEvent.change(input, { target: { files: [file] } })

    fireEvent.click(await screen.findByRole('button', { name: 'Hoàn tất' }))

    expect(await screen.findByText(/Phiên xử lý trên máy chủ đã hết hạn/i)).toBeInTheDocument()
    expect(onPhotoChange).not.toHaveBeenCalled()
  })

  // Bấm Bỏ ảnh ngoài form gọi deletePhoto(runId) và truyền null về onPhotoChange
  it('gọi deletePhoto và onPhotoChange(null) khi bấm Bỏ ảnh', async () => {
    client.deletePhoto.mockResolvedValue({ ok: true })
    const onPhotoChange = vi.fn()
    render(<PortraitEditor runId="run_1" photoUrl="/api/photo/preview/run_1" onPhotoChange={onPhotoChange} />)

    fireEvent.click(screen.getByRole('button', { name: 'Bỏ ảnh' }))
    await waitFor(() => expect(client.deletePhoto).toHaveBeenCalledWith('run_1'))
    await waitFor(() => expect(onPhotoChange).toHaveBeenCalledWith(null))
  })

  // Kiểm tra hàm tính khung cắt ban đầu và kéo chỉnh kích thước giữ đúng giới hạn ảnh
  it('computeInitialCrop và applyCropDrag giữ vùng cắt đúng tỉ lệ và không vượt biên ảnh', () => {
    const init = computeInitialCrop(800, 600, true)
    expect(init.h).toBe(600)
    expect(Math.abs(init.w / init.h - 29 / 38)).toBeLessThan(0.01)

    const moved = applyCropDrag(init, 'move', -500, 100, 800, 600, true)
    expect(moved.x).toBe(0)
    expect(moved.y).toBe(0)

    const shrunk = applyCropDrag(init, 'se', -120, -150, 800, 600, true)
    expect(shrunk.w).toBeLessThan(init.w)
    expect(Math.abs(shrunk.w / shrunk.h - 29 / 38)).toBeLessThan(0.02)

    const free = applyCropDrag({ x: 100, y: 100, w: 200, h: 200 }, 'e', 80, 0, 800, 600, false)
    expect(free).toEqual({ x: 100, y: 100, w: 280, h: 200 })
  })
})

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

  // Ảnh chọn bằng nút Đổi ảnh TRONG hộp thoại: sau khi lưu, mở lại hộp thoại vẫn phải còn ảnh gốc (blob URL chưa bị thu hồi)
  it('giữ blob URL của ảnh chọn trong hộp thoại để mở lại cắt tiếp, chỉ thu hồi khi gỡ component', async () => {
    client.cropPhoto.mockResolvedValue({ photo_b64: 'data:image/jpeg;base64,/9j/NEW', photo_id: 'p1', saved: true })
    URL.createObjectURL.mockReturnValue('blob:in-modal')
    const revoke = vi.spyOn(URL, 'revokeObjectURL')
    const { unmount } = render(
      <PortraitEditor runId="run_1" photoUrl="/api/photo/preview/run_1" onPhotoChange={vi.fn()} />
    )

    fireEvent.click(screen.getByTitle(/Nhấn để điều chỉnh kích thước/i))
    const dialog = await screen.findByRole('dialog')
    const file = new File(['img'], 'other-face.jpg', { type: 'image/jpeg' })
    fireEvent.change(dialog.querySelector('input[type="file"]'), { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Hoàn tất' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(client.cropPhoto).toHaveBeenCalledWith(file, 'run_1', { manualCrop: true })
    expect(revoke).not.toHaveBeenCalledWith('blob:in-modal')

    fireEvent.click(screen.getByTitle(/Nhấn để điều chỉnh kích thước/i))
    await screen.findByRole('dialog')
    expect(screen.getByAltText('Ảnh gốc để cắt')).toHaveAttribute('src', 'blob:in-modal')
    expect(revoke).not.toHaveBeenCalledWith('blob:in-modal')

    unmount()
    expect(revoke).toHaveBeenCalledWith('blob:in-modal')
  })

  // Lưu thất bại thì hộp thoại vẫn giữ quyền thu hồi blob URL do nó tạo ra (không rò rỉ khi đóng)
  it('thu hồi blob URL tạo trong hộp thoại nếu lưu thất bại rồi đóng lại', async () => {
    client.cropPhoto.mockRejectedValue(new Error('Lỗi mạng giả lập'))
    URL.createObjectURL.mockReturnValue('blob:in-modal-fail')
    const revoke = vi.spyOn(URL, 'revokeObjectURL')
    render(<PortraitEditor runId="run_1" photoUrl="/api/photo/preview/run_1" onPhotoChange={vi.fn()} />)

    fireEvent.click(screen.getByTitle(/Nhấn để điều chỉnh kích thước/i))
    const dialog = await screen.findByRole('dialog')
    const file = new File(['img'], 'other-face.jpg', { type: 'image/jpeg' })
    fireEvent.change(dialog.querySelector('input[type="file"]'), { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Hoàn tất' }))

    expect(await screen.findByText('Lỗi mạng giả lập')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Đóng lại' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(revoke).toHaveBeenCalledWith('blob:in-modal-fail')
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

    const fullInit = computeInitialCrop(800, 600, false)
    expect(fullInit).toEqual({ x: 0, y: 0, w: 800, h: 600 })
  })

  // Khi có rawPhotoUrl từ CV, mở hộp thoại cắt phải nạp ảnh gốc đầy đủ và mặc định cho cắt tự do
  it('ưu tiên rawPhotoUrl khi mở hộp thoại và mặc định tắt khoá tỉ lệ 29:38', async () => {
    render(
      <PortraitEditor
        runId="run_1"
        photoUrl="/api/photo/preview/run_1"
        rawPhotoUrl="/api/photo/raw/run_1"
        onPhotoChange={vi.fn()}
      />
    )

    fireEvent.click(screen.getByTitle(/Nhấn để điều chỉnh kích thước/i))
    await screen.findByRole('dialog')

    expect(screen.getByAltText('Ảnh gốc để cắt')).toHaveAttribute('src', '/api/photo/raw/run_1')
    const ratioCheckbox = screen.getByLabelText(/Giữ đúng tỉ lệ khung CV/i)
    expect(ratioCheckbox).not.toBeChecked()
  })
})

import { useEffect, useRef, useState } from 'react'
import { cropPhoto, deletePhoto } from '../../api/client.js'
import PortraitCropModal from './PortraitCropModal.jsx'

// Thành phần xem, cắt chỉnh kích thước, thay thế hoặc xoá ảnh chân dung ứng viên
export default function PortraitEditor({ runId, photoUrl, rawPhotoUrl = null, onPhotoChange, maxUploadMb = 20 }) {
  const [loading, setLoading] = useState(false)
  const [errorMsg, setErrorMsg] = useState(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [modalState, setModalState] = useState({ key: 0, src: null, file: null })

  const fileInputRef = useRef(null)
  const rawSourceUrlRef = useRef(null)
  const rawUrlsToRevokeRef = useRef([])

  // Dọn các blob URL tạm khi component unmount
  useEffect(() => {
    return () => {
      rawUrlsToRevokeRef.current.forEach((u) => URL.revokeObjectURL(u))
      rawUrlsToRevokeRef.current = []
    }
  }, [])

  // Khi người dùng đổi sang ảnh/CV khác từ ngoài, bỏ cache ảnh gốc cũ nếu bị xoá
  useEffect(() => {
    if (!photoUrl) {
      rawSourceUrlRef.current = null
    }
  }, [photoUrl])

  // Mở hộp thoại cắt/chỉnh ảnh với ảnh gốc chưa cắt (hoặc ảnh hiện có) hoặc hộp chọn file nếu chưa có ảnh
  const handleOpenCropper = () => {
    if (loading) return
    const existing = rawSourceUrlRef.current || rawPhotoUrl || photoUrl
    if (!existing) {
      fileInputRef.current?.click()
      return
    }
    setErrorMsg(null)
    setModalState((prev) => ({ key: prev.key + 1, src: existing, file: null }))
    setModalOpen(true)
  }

  // Nhận file ảnh mới -> mở hộp thoại cho người dùng tự kéo khung cắt trước khi lưu
  const handlePickNewFile = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    e.target.value = ''
    setErrorMsg(null)
    if (file.size > maxUploadMb * 1024 * 1024) {
      setErrorMsg(`Ảnh nặng vượt giới hạn ${maxUploadMb} MB. Vui lòng chọn ảnh nhẹ hơn.`)
      return
    }
    const url = URL.createObjectURL(file)
    rawUrlsToRevokeRef.current.push(url)
    setModalState((prev) => ({ key: prev.key + 1, src: url, file }))
    setModalOpen(true)
  }

  // Áp dụng kết quả từ hộp thoại cắt ảnh (lưu vùng cắt lên server hoặc xoá ảnh)
  const handleConfirmModal = async (result) => {
    if (result.action === 'delete') {
      if (runId) {
        await deletePhoto(runId)
      }
      rawSourceUrlRef.current = null
      onPhotoChange(null)
      setModalOpen(false)
      return
    }

    const res = await cropPhoto(result.file, runId, { manualCrop: true })
    if (runId && res.saved === false) {
      throw new Error('Phiên xử lý trên máy chủ đã hết hạn. Vui lòng tải lại CV gốc rồi thay ảnh.')
    }
    if (result.sourceUrl) {
      rawSourceUrlRef.current = result.sourceUrl
      // Ảnh chọn ngay trong hộp thoại: nhận luôn việc thu hồi blob URL để lần mở lại vẫn còn ảnh gốc
      if (result.sourceUrl.startsWith('blob:') && !rawUrlsToRevokeRef.current.includes(result.sourceUrl)) {
        rawUrlsToRevokeRef.current.push(result.sourceUrl)
      }
    }
    onPhotoChange(res.photo_b64)
    setModalOpen(false)
  }

  // Xoá nhanh ảnh chân dung khỏi phiên
  const handleDelete = async () => {
    if (!runId && !photoUrl) return
    setLoading(true)
    setErrorMsg(null)

    try {
      if (runId) {
        await deletePhoto(runId)
      }
      rawSourceUrlRef.current = null
      onPhotoChange(null)
    } catch (err) {
      setErrorMsg(err.message || 'Không xoá được ảnh.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="form-block">
      <h3>Ảnh chân dung</h3>
      {errorMsg && <div className="lh-alert err my-2 mx-0">{errorMsg}</div>}
      <div className="flex gap-4 items-center">
        <button
          type="button"
          onClick={handleOpenCropper}
          disabled={loading}
          title={photoUrl ? 'Nhấn để điều chỉnh kích thước, vùng cắt ảnh' : 'Nhấn để chọn ảnh đại diện'}
          className="group relative w-[96px] h-[126px] border border-line rounded-sm bg-white flex items-center justify-center overflow-hidden cursor-pointer hover:border-navy transition-colors p-0"
        >
          {photoUrl ? (
            <>
              <img src={photoUrl} alt="Chân dung" className="w-full h-[100%] object-cover" />
              <span className="absolute inset-x-0 bottom-0 bg-black/55 text-white text-[11px] py-0.5 text-center opacity-0 group-hover:opacity-100 transition-opacity">
                Cắt / chỉnh ảnh
              </span>
            </>
          ) : (
            <span className="text-xs text-faint px-2 text-center">Nhấn chọn ảnh</span>
          )}
        </button>
        <div className="flex flex-col gap-2">
          {photoUrl && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={handleOpenCropper}
              disabled={loading}
            >
              Chỉnh kích thước / cắt ảnh
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => fileInputRef.current && fileInputRef.current.click()}
            disabled={loading}
          >
            {loading ? 'Đang xử lý...' : 'Chọn ảnh khác'}
          </button>
          <input
            type="file"
            ref={fileInputRef}
            onChange={handlePickNewFile}
            className="hidden"
            accept=".png,.jpg,.jpeg"
          />
          {photoUrl && (
            <button
              type="button"
              className="btn btn-tertiary self-start"
              onClick={handleDelete}
              disabled={loading}
            >
              Bỏ ảnh
            </button>
          )}
        </div>
      </div>

      {modalOpen && (
        <PortraitCropModal
          key={modalState.key}
          initialSrc={modalState.src}
          initialFile={modalState.file}
          maxUploadMb={maxUploadMb}
          onClose={() => setModalOpen(false)}
          onConfirm={handleConfirmModal}
        />
      )}
    </section>
  )
}

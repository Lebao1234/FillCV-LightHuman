import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { applyCropDrag, computeInitialCrop, CV_PORTRAIT_ASPECT } from './portraitCropMath.js'

const STAGE_MAX_W = 440
const STAGE_MAX_H = 310
const PREVIEW_W = 232
const PREVIEW_H = 304

// Hộp thoại cắt và điều chỉnh kích thước ảnh đại diện trước khi áp dụng lên CV
export default function PortraitCropModal({
  initialSrc,
  initialFile = null,
  maxUploadMb = 20,
  onClose,
  onConfirm,
}) {
  const [src, setSrc] = useState(initialSrc || null)
  const [pickedFile, setPickedFile] = useState(initialFile)
  const [natSize, setNatSize] = useState({ w: 0, h: 0 })
  const [crop, setCrop] = useState({ x: 0, y: 0, w: 0, h: 0 })
  const [keepRatio, setKeepRatio] = useState(false)
  const [saving, setSaving] = useState(false)
  const [localError, setLocalError] = useState(null)

  const maskId = useId()
  const imgRef = useRef(null)
  const previewCanvasRef = useRef(null)
  const fileInputRef = useRef(null)
  const dragRef = useRef(null)
  const ownedUrlsRef = useRef([])
  // Blob URL đã giao cho PortraitEditor giữ làm ảnh gốc để cắt lại lần sau: hộp thoại không được thu hồi
  const handedOffUrlRef = useRef(null)

  // Giải phóng blob URL tạm được tạo bên trong hộp thoại khi đóng hẳn (trừ URL đã giao cho PortraitEditor)
  useEffect(() => {
    return () => {
      ownedUrlsRef.current.forEach((u) => {
        if (u !== handedOffUrlRef.current) URL.revokeObjectURL(u)
      })
      ownedUrlsRef.current = []
    }
  }, [])

  // Đóng hộp thoại bằng phím ESC khi không đang gửi dữ liệu
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !saving) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [saving, onClose])

  // Tỉ lệ hiển thị ảnh gốc vừa gọn trong khung STAGE_MAX_W × STAGE_MAX_H
  const displayScale = useMemo(() => {
    if (!natSize.w || !natSize.h) return 1
    return Math.min(STAGE_MAX_W / natSize.w, STAGE_MAX_H / natSize.h)
  }, [natSize])

  const dispW = natSize.w ? Math.max(1, Math.round(natSize.w * displayScale)) : 360
  const dispH = natSize.h ? Math.max(1, Math.round(natSize.h * displayScale)) : 260

  // Khởi tạo khung cắt khi ảnh gốc tải xong kích thước thật
  const handleImageLoad = (e) => {
    const nw = e.currentTarget.naturalWidth || 400
    const nh = e.currentTarget.naturalHeight || 300
    setNatSize({ w: nw, h: nh })
    setCrop(computeInitialCrop(nw, nh, keepRatio))
  }

  // Vẽ ảnh xem trước "Ảnh hiển thị trên CV" theo vùng cắt hiện tại (đặt trên nền trắng như PDF)
  useEffect(() => {
    const canvas = previewCanvasRef.current
    const img = imgRef.current
    if (!canvas || !img || !src || !natSize.w || !crop.w || !crop.h) return
    const ctx = canvas.getContext?.('2d')
    if (!ctx) return

    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, PREVIEW_W, PREVIEW_H)

    // Mô phỏng object-fit: cover của khung .identity .photo (29mm × 38mm) trong PDF
    const cropAspect = crop.w / crop.h
    let sx = crop.x
    let sy = crop.y
    let sw = crop.w
    let sh = crop.h
    if (cropAspect > CV_PORTRAIT_ASPECT) {
      sw = crop.h * CV_PORTRAIT_ASPECT
      sx = crop.x + (crop.w - sw) / 2
    } else if (cropAspect < CV_PORTRAIT_ASPECT) {
      sh = crop.w / CV_PORTRAIT_ASPECT
      sy = crop.y + (crop.h - sh) / 2
    }
    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, PREVIEW_W, PREVIEW_H)
  }, [src, natSize, crop])

  // Bắt đầu kéo di chuyển khung hoặc kéo điểm neo chỉnh kích thước
  const startDrag = useCallback(
    (e, handle) => {
      if (!natSize.w || !natSize.h) return
      e.preventDefault()
      e.stopPropagation()
      dragRef.current = {
        handle,
        startX: e.clientX,
        startY: e.clientY,
        startCrop: { ...crop },
      }
    },
    [crop, natSize]
  )

  // Lắng nghe di chuyển con trỏ toàn cửa sổ để kéo mượt ngay cả khi chuột ra ngoài khung
  useEffect(() => {
    const onMove = (e) => {
      const d = dragRef.current
      if (!d || !natSize.w || !natSize.h) return
      const dxNat = (e.clientX - d.startX) / displayScale
      const dyNat = (e.clientY - d.startY) / displayScale
      setCrop(applyCropDrag(d.startCrop, d.handle, dxNat, dyNat, natSize.w, natSize.h, keepRatio))
    }
    const onUp = () => {
      dragRef.current = null
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [natSize, displayScale, keepRatio])

  // Bật/tắt giữ tỉ lệ 29:38 và căn lại khung nếu chuyển về khoá tỉ lệ
  const handleToggleRatio = (checked) => {
    setKeepRatio(checked)
    if (checked && natSize.w && natSize.h) {
      setCrop(computeInitialCrop(natSize.w, natSize.h, true))
    }
  }

  // Nạp file ảnh mới ngay trong hộp thoại
  const handlePickFile = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    e.target.value = ''
    setLocalError(null)
    if (file.size > maxUploadMb * 1024 * 1024) {
      setLocalError(`Ảnh nặng vượt giới hạn ${maxUploadMb} MB. Vui lòng chọn ảnh nhẹ hơn.`)
      return
    }
    const url = URL.createObjectURL(file)
    ownedUrlsRef.current.push(url)
    setPickedFile(file)
    setNatSize({ w: 0, h: 0 })
    setSrc(url)
  }

  // Xoá ảnh tạm thời trong hộp thoại (chỉ áp dụng thật khi bấm Hoàn tất)
  const handleClearInModal = () => {
    setSrc(null)
    setPickedFile(null)
    setNatSize({ w: 0, h: 0 })
    setCrop({ x: 0, y: 0, w: 0, h: 0 })
    setLocalError(null)
  }

  // Xuất vùng đã cắt thành File JPEG nền trắng để gửi lên server
  const exportCroppedFile = async () => {
    const img = imgRef.current
    const canvas = document.createElement('canvas')
    const outW = Math.min(1200, Math.max(1, Math.round(crop.w || natSize.w || 300)))
    const outH = crop.w && crop.h ? Math.max(1, Math.round((outW * crop.h) / crop.w)) : 393
    canvas.width = outW
    canvas.height = outH
    const ctx = canvas.getContext?.('2d')
    if (ctx && img && crop.w > 0 && crop.h > 0) {
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, outW, outH)
      ctx.drawImage(img, crop.x, crop.y, crop.w, crop.h, 0, 0, outW, outH)
      const blob = await new Promise((resolve) => canvas.toBlob?.(resolve, 'image/jpeg', 0.92))
      if (blob) {
        return new File([blob], 'portrait.jpg', { type: 'image/jpeg' })
      }
    }
    if (pickedFile) return pickedFile
    throw new Error('Không xuất được vùng ảnh đã cắt trên trình duyệt.')
  }

  // Xác nhận lưu vùng cắt hoặc xoá ảnh
  const handleConfirm = async () => {
    setSaving(true)
    setLocalError(null)
    try {
      if (!src) {
        await onConfirm({ action: 'delete' })
      } else {
        const file = await exportCroppedFile()
        // Đánh dấu trước khi gọi: lưu thành công thì hộp thoại bị đóng ngay, không còn dịp cập nhật
        handedOffUrlRef.current = src
        await onConfirm({ action: 'save', file, sourceUrl: src })
      }
    } catch (err) {
      handedOffUrlRef.current = null
      setLocalError(err?.message || 'Không lưu được ảnh đại diện, vui lòng thử lại.')
    } finally {
      setSaving(false)
    }
  }

  const boxLeft = Math.round(crop.x * displayScale)
  const boxTop = Math.round(crop.y * displayScale)
  const boxW = Math.max(12, Math.round(crop.w * displayScale))
  const boxH = Math.max(12, Math.round(crop.h * displayScale))
  const dimLabel = `${Math.round(crop.w)} × ${Math.round(crop.h)}`
  const badgeW = Math.max(66, dimLabel.length * 7 + 12)

  const handlePoints = [
    { id: 'nw', cx: boxLeft, cy: boxTop, cursor: 'cursor-nwse-resize' },
    { id: 'n', cx: boxLeft + boxW / 2, cy: boxTop, cursor: 'cursor-ns-resize' },
    { id: 'ne', cx: boxLeft + boxW, cy: boxTop, cursor: 'cursor-nesw-resize' },
    { id: 'e', cx: boxLeft + boxW, cy: boxTop + boxH / 2, cursor: 'cursor-ew-resize' },
    { id: 'se', cx: boxLeft + boxW, cy: boxTop + boxH, cursor: 'cursor-nwse-resize' },
    { id: 's', cx: boxLeft + boxW / 2, cy: boxTop + boxH, cursor: 'cursor-ns-resize' },
    { id: 'sw', cx: boxLeft, cy: boxTop + boxH, cursor: 'cursor-nesw-resize' },
    { id: 'w', cx: boxLeft, cy: boxTop + boxH / 2, cursor: 'cursor-ew-resize' },
  ]

  return (
    <div
      className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="portrait-crop-title"
      onClick={() => !saving && onClose()}
    >
      <div
        className="bg-white rounded-md shadow-xl border border-line w-full max-w-[780px] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-6 py-4 border-b border-line">
          <h2 id="portrait-crop-title" className="text-[18px] font-semibold text-ink m-0">
            Cập nhật ảnh đại diện
          </h2>
          <button
            type="button"
            className="text-muted hover:text-ink text-xl leading-none px-1.5 py-0.5 cursor-pointer"
            aria-label="Đóng hộp thoại"
            onClick={onClose}
            disabled={saving}
          >
            ×
          </button>
        </div>

        <div className="px-6 py-5">
          {localError && <div className="lh-alert err mb-4">{localError}</div>}

          <div className="grid grid-cols-1 md:grid-cols-[1fr_210px] gap-6 items-start">
            {/* Cột trái: ảnh gốc và khung cắt tương tác SVG */}
            <div className="flex flex-col items-center">
              <div className="text-sm font-medium text-ink mb-2">Ảnh gốc</div>
              <div className="relative overflow-hidden rounded-sm border border-line select-none flex items-center justify-center crop-checkerboard w-full max-w-[440px] min-h-[260px] max-h-[320px]">
                {src ? (
                  <div className="relative inline-block">
                    <img
                      ref={imgRef}
                      src={src}
                      alt="Ảnh gốc để cắt"
                      width={dispW}
                      height={dispH}
                      onLoad={handleImageLoad}
                      draggable={false}
                      className="block max-w-none pointer-events-none select-none"
                    />
                    {natSize.w > 0 && (
                      <svg
                        width={dispW}
                        height={dispH}
                        viewBox={`0 0 ${dispW} ${dispH}`}
                        className="absolute inset-0 w-full h-full touch-none overflow-visible"
                      >
                        <defs>
                          <mask id={maskId}>
                            <rect x="0" y="0" width={dispW} height={dispH} fill="white" />
                            <rect x={boxLeft} y={boxTop} width={boxW} height={boxH} fill="black" />
                          </mask>
                        </defs>
                        <rect
                          x="0"
                          y="0"
                          width={dispW}
                          height={dispH}
                          fill="#111827"
                          fillOpacity="0.48"
                          mask={`url(#${maskId})`}
                          className="pointer-events-none"
                        />
                        <rect
                          data-testid="crop-box"
                          x={boxLeft}
                          y={boxTop}
                          width={boxW}
                          height={boxH}
                          fill="transparent"
                          stroke="#3b82f6"
                          strokeWidth="2"
                          className="cursor-move"
                          onPointerDown={(e) => startDrag(e, 'move')}
                        />
                        <rect
                          x={boxLeft}
                          y={boxTop}
                          width={badgeW}
                          height="18"
                          fill="#111827"
                          fillOpacity="0.82"
                          className="pointer-events-none"
                        />
                        <text
                          x={boxLeft + 6}
                          y={boxTop + 13}
                          fill="#ffffff"
                          fontSize="11"
                          className="pointer-events-none tabular-nums"
                        >
                          {dimLabel}
                        </text>
                        {handlePoints.map((h) => (
                          <circle
                            key={h.id}
                            data-testid={`crop-handle-${h.id}`}
                            cx={h.cx}
                            cy={h.cy}
                            r="5"
                            fill="#3b82f6"
                            stroke="#ffffff"
                            strokeWidth="1.5"
                            className={h.cursor}
                            onPointerDown={(e) => startDrag(e, h.id)}
                          />
                        ))}
                      </svg>
                    )}
                  </div>
                ) : (
                  <div className="text-xs text-muted px-4 text-center">
                    Chưa có ảnh — bấm &ldquo;Đổi ảnh&rdquo; để chọn ảnh mới.
                  </div>
                )}
              </div>

              <p className="text-xs text-muted text-center mt-2.5 mb-1.5">
                Hỗ trợ PNG, JPG, JPEG (tối đa {maxUploadMb} MB). Kéo khung xanh hoặc các chấm tròn để cắt ghép ảnh.
              </p>

              <label className="inline-flex items-center gap-2 text-xs text-ink cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={keepRatio}
                  onChange={(e) => handleToggleRatio(e.target.checked)}
                />
                <span>Giữ đúng tỉ lệ khung CV (29:38)</span>
              </label>
            </div>

            {/* Cột phải: ảnh hiển thị trên CV và nút Đổi ảnh / Xóa ảnh */}
            <div className="flex flex-col items-center">
              <div className="text-sm font-medium text-ink mb-2">Ảnh hiển thị trên CV</div>
              <div className="w-[116px] h-[152px] border border-line rounded-sm bg-white p-1 flex items-center justify-center overflow-hidden">
                {src ? (
                  <canvas
                    ref={previewCanvasRef}
                    width={PREVIEW_W}
                    height={PREVIEW_H}
                    aria-label="Ảnh xem trước trên CV"
                    className="w-full h-full object-cover"
                  />
                ) : (
                  <span className="text-xs text-faint">Không có ảnh</span>
                )}
              </div>

              <div className="mt-4 flex flex-col gap-2 w-[124px]">
                <button
                  type="button"
                  className="btn btn-secondary text-xs py-1.5"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={saving}
                >
                  Đổi ảnh
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".png,.jpg,.jpeg"
                  className="hidden"
                  onChange={handlePickFile}
                />
                {src && (
                  <button
                    type="button"
                    className="btn text-xs py-1.5 border border-[#fecaca] bg-[#fef2f2] text-[#dc2626] hover:bg-[#fee2e2]"
                    onClick={handleClearInModal}
                    disabled={saving}
                  >
                    Xóa ảnh
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-center gap-3 px-6 py-4 border-t border-line bg-[#fafafa]">
          <button
            type="button"
            className="btn btn-secondary min-w-[110px]"
            onClick={onClose}
            disabled={saving}
          >
            Đóng lại
          </button>
          <button
            type="button"
            className="btn btn-primary min-w-[110px]"
            onClick={handleConfirm}
            disabled={saving}
          >
            {saving ? 'Đang lưu...' : 'Hoàn tất'}
          </button>
        </div>
      </div>
    </div>
  )
}

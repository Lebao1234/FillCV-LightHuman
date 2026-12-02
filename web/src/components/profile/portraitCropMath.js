// Các hàm tính toán khung cắt và thao tác kéo/chỉnh kích thước ảnh chân dung

// Tỉ lệ khung ảnh chân dung chuẩn trong mẫu CV PDF (29mm × 38mm)
export const CV_PORTRAIT_ASPECT = 29 / 38
const MIN_CROP_PX = 40

// Tính khung cắt mặc định nằm chính giữa ảnh theo tỉ lệ 29:38
export function computeInitialCrop(natW, natH, keepRatio = true) {
  if (!natW || !natH) return { x: 0, y: 0, w: 100, h: 131 }
  if (!keepRatio) {
    return { x: 0, y: 0, w: natW, h: natH }
  }
  let w
  let h
  if (natW / natH > CV_PORTRAIT_ASPECT) {
    h = natH
    w = Math.round(h * CV_PORTRAIT_ASPECT)
  } else {
    w = natW
    h = Math.round(w / CV_PORTRAIT_ASPECT)
  }
  w = Math.max(1, Math.min(natW, w))
  h = Math.max(1, Math.min(natH, h))
  return {
    x: Math.round((natW - w) / 2),
    y: Math.round((natH - h) / 2),
    w,
    h,
  }
}

// Tính khung cắt mới khi người dùng kéo khung hoặc 8 điểm neo chỉnh kích thước
export function applyCropDrag(start, handle, dx, dy, natW, natH, keepRatio) {
  const minW = Math.min(MIN_CROP_PX, natW)
  const minH = keepRatio ? Math.min(Math.round(minW / CV_PORTRAIT_ASPECT), natH) : Math.min(MIN_CROP_PX, natH)

  if (handle === 'move') {
    const x = Math.max(0, Math.min(natW - start.w, Math.round(start.x + dx)))
    const y = Math.max(0, Math.min(natH - start.h, Math.round(start.y + dy)))
    return { ...start, x, y }
  }

  let left = start.x
  let top = start.y
  let right = start.x + start.w
  let bottom = start.y + start.h

  if (!keepRatio) {
    if (handle.includes('w')) left = Math.max(0, Math.min(right - minW, Math.round(start.x + dx)))
    if (handle.includes('e')) right = Math.min(natW, Math.max(left + minW, Math.round(start.x + start.w + dx)))
    if (handle.includes('n')) top = Math.max(0, Math.min(bottom - minH, Math.round(start.y + dy)))
    if (handle.includes('s')) bottom = Math.min(natH, Math.max(top + minH, Math.round(start.y + start.h + dy)))
    return { x: left, y: top, w: right - left, h: bottom - top }
  }

  // Khi khoá tỉ lệ 29:38: kéo 4 góc neo góc đối diện; kéo 4 cạnh giữ tâm trục còn lại
  if (handle === 'n' || handle === 's') {
    const rawH = handle === 's' ? start.h + dy : start.h - dy
    const maxHByWidth = Math.floor(natW / CV_PORTRAIT_ASPECT)
    const maxHBound = handle === 's' ? natH - start.y : start.y + start.h
    const maxH = Math.min(maxHByWidth, maxHBound)
    const h = Math.max(minH, Math.min(maxH, Math.round(rawH)))
    const w = Math.max(1, Math.min(natW, Math.round(h * CV_PORTRAIT_ASPECT)))
    const y = handle === 's' ? start.y : start.y + start.h - h
    const cx = start.x + start.w / 2
    const x = Math.max(0, Math.min(natW - w, Math.round(cx - w / 2)))
    return { x, y, w, h }
  }

  if (handle === 'e' || handle === 'w') {
    const rawW = handle === 'e' ? start.w + dx : start.w - dx
    const maxWByHeight = Math.floor(natH * CV_PORTRAIT_ASPECT)
    const maxWBound = handle === 'e' ? natW - start.x : start.x + start.w
    const maxW = Math.min(maxWByHeight, maxWBound)
    const w = Math.max(minW, Math.min(maxW, Math.round(rawW)))
    const h = Math.max(1, Math.min(natH, Math.round(w / CV_PORTRAIT_ASPECT)))
    const x = handle === 'e' ? start.x : start.x + start.w - w
    const cy = start.y + start.h / 2
    const y = Math.max(0, Math.min(natH - h, Math.round(cy - h / 2)))
    return { x, y, w, h }
  }

  const anchorX = handle.includes('w') ? start.x + start.w : start.x
  const anchorY = handle.includes('n') ? start.y + start.h : start.y
  const rawW = handle.includes('w') ? start.w - dx : start.w + dx
  const rawH = handle.includes('n') ? start.h - dy : start.h + dy
  const maxW = handle.includes('w') ? anchorX : natW - anchorX
  const maxH = handle.includes('n') ? anchorY : natH - anchorY
  const cappedW = Math.min(maxW, Math.floor(maxH * CV_PORTRAIT_ASPECT))
  const wFromX = Math.max(minW, Math.min(cappedW, Math.round(rawW)))
  const wFromY = Math.max(minW, Math.min(cappedW, Math.round(rawH * CV_PORTRAIT_ASPECT)))
  const w = Math.abs(dx) >= Math.abs(dy * CV_PORTRAIT_ASPECT) ? wFromX : wFromY
  const h = Math.max(1, Math.min(maxH, Math.round(w / CV_PORTRAIT_ASPECT)))
  const x = handle.includes('w') ? anchorX - w : anchorX
  const y = handle.includes('n') ? anchorY - h : anchorY
  return { x, y, w, h }
}


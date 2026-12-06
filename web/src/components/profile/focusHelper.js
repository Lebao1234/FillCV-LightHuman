// Tập trung vào ô nhập đầu tiên của phần tử mới thêm và cuộn nhẹ tới nơi (tránh nhảy lên đầu trang)
export function focusAddedBlock(container, selector = '.row-list-item:last-of-type input, .row-list-item:last-of-type textarea') {
  if (!container || typeof requestAnimationFrame !== 'function') return
  requestAnimationFrame(() => {
    const target = container.querySelector(selector)
    if (!target) return
    target.focus({ preventScroll: true })
    if (typeof target.scrollIntoView === 'function') {
      target.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    }
  })
}

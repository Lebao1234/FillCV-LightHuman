// Tập trung vào ô nhập đầu tiên của phần tử mới thêm và cuộn nhẹ tới nơi (tránh nhảy lên đầu trang)
export function focusAddedBlock(container, selector = '.row-list-item:last-of-type input, .row-list-item:last-of-type textarea, .row-list-item:last-of-type [contenteditable="true"]') {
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

// Tạo chuyển động trượt mượt (FLIP) khi hoán đổi vị trí hai phần tử trong danh sách
export function animateReorder(container, selector, fromIdx, toIdx) {
  if (!container || typeof requestAnimationFrame !== 'function') return
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  const beforeEls = container.querySelectorAll(selector)
  const fromEl = beforeEls[fromIdx]
  const toEl = beforeEls[toIdx]
  if (!fromEl || !toEl) return
  const fromTop = fromEl.getBoundingClientRect().top
  const toTop = toEl.getBoundingClientRect().top
  requestAnimationFrame(() => {
    const afterEls = container.querySelectorAll(selector)
    const movedEl = afterEls[toIdx]
    const displacedEl = afterEls[fromIdx]
    const animateFrom = (el, prevTop) => {
      if (!el || typeof el.animate !== 'function') return
      const deltaY = prevTop - el.getBoundingClientRect().top
      if (Math.abs(deltaY) < 1) return
      el.animate([{ transform: `translateY(${deltaY}px)` }, { transform: 'translateY(0)' }], {
        duration: 220,
        easing: 'cubic-bezier(0.16, 1, 0.3, 1)',
      })
    }
    animateFrom(movedEl, fromTop)
    animateFrom(displacedEl, toTop)
  })
}

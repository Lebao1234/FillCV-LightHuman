// Thiết lập môi trường kiểm thử cho Vitest và Testing Library
import '@testing-library/jest-dom/vitest'

if (typeof Element !== 'undefined') {
  Element.prototype.scrollIntoView ??= () => {}
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.releasePointerCapture ??= () => {}
}

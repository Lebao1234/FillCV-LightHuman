import { describe, expect, it } from 'vitest'
import { htmlToMarks, marksToHtml } from './richText.js'

describe('richText: thanh định dạng ô soạn thảo', () => {
  it('"C++", "5*" không phải dấu định dạng', () => {
    expect(marksToHtml('Lập trình C++ và C#, khách sạn 5*')).toBe('Lập trình C++ và C#, khách sạn 5*')
  })

  it('đổi dấu đánh dấu <-> HTML trực quan không hiện ký hiệu **', () => {
    expect(marksToHtml('Thiết kế **luồng onboarding** mới')).toBe('Thiết kế <strong>luồng onboarding</strong> mới')
    expect(marksToHtml('***Đậm nghiêng*** và ++gạch++')).toBe('<strong><em>Đậm nghiêng</em></strong> và <u>gạch</u>')
    const box = document.createElement('div')
    box.innerHTML = 'Thiết kế <strong>luồng onboarding</strong> mới<br>Và <em>nghiêng</em> <u>chân</u>'
    expect(htmlToMarks(box)).toBe('Thiết kế **luồng onboarding** mới\nVà *nghiêng* ++chân++')
  })

  it('bôi đậm/nghiêng nhiều dòng một lúc: mỗi dòng có dấu riêng, không vắt qua xuống dòng', () => {
    const box = document.createElement('div')
    box.innerHTML = '<b>dòng 1<br>dòng 2</b><br><i><u> a <br><br>b</u></i>'
    expect(htmlToMarks(box)).toBe('**dòng 1**\n**dòng 2**\n *++a++* \n\n*++b++*')
  })
})

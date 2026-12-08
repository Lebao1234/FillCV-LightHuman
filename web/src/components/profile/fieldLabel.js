// Đổi đường dẫn kỹ thuật (sections[4].cards[0]...) thành tên mục tiếng Việt dễ hiểu cho người dùng
export function formatViolationLocation(field, cv) {
  if (!field) return 'hồ sơ'
  if (field === 'full_name') return 'Họ và tên'
  if (field === 'target_title') return 'Chức danh mục tiêu'

  const factMatch = field.match(/^facts\[(\d+)\]/)
  if (factMatch) {
    const idx = Number(factMatch[1])
    const label = cv?.facts?.[idx]?.label
    return label ? `Thông tin "${label}"` : `Thông tin chung #${idx + 1}`
  }

  const statMatch = field.match(/^stats\[(\d+)\]/)
  if (statMatch) {
    const idx = Number(statMatch[1])
    const label = cv?.stats?.[idx]?.label
    return label ? `Ô số liệu "${label}"` : `Ô số liệu #${idx + 1}`
  }

  const secMatch = field.match(/^sections\[(\d+)\](.*)$/)
  if (secMatch) {
    const sIdx = Number(secMatch[1])
    const rest = secMatch[2] || ''
    const sec = cv?.sections?.[sIdx]
    const secName = sec?.title ? `mục "${sec.title}"` : `mục #${sIdx + 1}`

    const jobMatch = rest.match(/^\.jobs\[(\d+)\]/)
    if (jobMatch) {
      const jIdx = Number(jobMatch[1])
      const job = sec?.jobs?.[jIdx]
      const jobName = job?.company || job?.role
      return jobName ? `${secName} → "${jobName}"` : `${secName} (công việc #${jIdx + 1})`
    }

    const cardMatch = rest.match(/^\.cards\[(\d+)\]/)
    if (cardMatch) {
      const cIdx = Number(cardMatch[1])
      const cardTitle = sec?.cards?.[cIdx]?.title
      return cardTitle ? `${secName} → "${cardTitle}"` : `${secName} (nhóm #${cIdx + 1})`
    }

    const eduMatch = rest.match(/^\.education\[(\d+)\]/)
    if (eduMatch) {
      const eIdx = Number(eduMatch[1])
      const eduTitle = sec?.education?.[eIdx]?.title
      return eduTitle ? `${secName} → "${eduTitle}"` : `${secName} (dòng #${eIdx + 1})`
    }

    const refMatch = rest.match(/^\.references\[(\d+)\]/)
    if (refMatch) {
      const rIdx = Number(refMatch[1])
      const refName = sec?.references?.[rIdx]?.name
      return refName ? `${secName} → "${refName}"` : `${secName} (người tham chiếu #${rIdx + 1})`
    }

    return secName
  }

  return field
}

// Trả về id vùng DOM tương ứng để cuộn tới khi người dùng bấm vào cảnh báo
export function violationAnchorId(field) {
  if (!field) return 'cv-hero'
  if (field === 'full_name' || field === 'target_title' || field.startsWith('facts[')) return 'cv-hero'
  if (field.startsWith('stats[')) return 'cv-stats'
  const secMatch = field.match(/^sections\[(\d+)\]/)
  if (secMatch) return `cv-section-${secMatch[1]}`
  return 'cv-hero'
}

// Chuẩn hoá thông báo lỗi cấu trúc từ backend thành câu tiếng Việt dễ hiểu
export function formatStructureError(errText, cv) {
  if (!errText) return ''
  const idx = errText.indexOf(':')
  if (idx === -1) return errText
  const rawLoc = errText.slice(0, idx).trim()
  let msg = errText.slice(idx + 1).trim()

  msg = msg
    .replace(/String should have at least (\d+) characters?/i, 'cần nhập ít nhất $1 ký tự')
    .replace(/Input should be a valid string/i, 'cần nhập chữ hợp lệ')
    .replace(/Field required/i, 'không được để trống')

  // Chuyển dạng "sections.4.cards.0.title" -> "sections[4].cards[0].title" để dùng chung formatter
  const bracketed = rawLoc.replace(/\.(\d+)(?=\.|$)/g, '[$1]')
  const friendlyLoc = formatViolationLocation(bracketed, cv)
  return `${friendlyLoc}: ${msg}`
}

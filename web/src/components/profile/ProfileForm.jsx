import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import PortraitEditor from './PortraitEditor.jsx'
import GeneralInfoEditor from './GeneralInfoEditor.jsx'
import StatsEditor from './StatsEditor.jsx'
import {
  TextSection,
  BulletsSection,
  TagsSection,
  CardsSection,
  CareerPathSection,
  EducationSection,
  ReferencesSection,
  ExperienceSection,
} from './SectionEditors.jsx'

import Field from '../Field.jsx'
import { IconButton } from './parts.jsx'
import { animateReorder, focusAddedBlock } from './focusHelper.js'
import { formatStructureError, formatViolationLocation } from './fieldLabel.js'
const EDITORS_MAP = {
  text: TextSection,
  bullets: BulletsSection,
  tags: TagsSection,
  cards: CardsSection,
  career_path: CareerPathSection,
  education: EducationSection,
  references: ReferencesSection,
  experience: ExperienceSection,
}

const SECTION_TYPE_LABELS = {
  experience: 'Kinh nghiệm làm việc',
  education: 'Học vấn & bằng cấp',
  career_path: 'Quá trình công tác (tóm tắt)',
  cards: 'Nhóm mục có tiêu đề',
  bullets: 'Danh sách gạch đầu dòng',
  text: 'Đoạn văn mô tả',
  tags: 'Từ khóa ngắn (tag)',
  references: 'Người tham chiếu / Liên hệ',
}

const CONVERTIBLE_TYPES = ['tags', 'bullets', 'cards', 'text']

function extractFlatLines(sec) {
  if (sec.type === 'text') return (sec.paragraphs || []).filter((x) => x.trim())
  if (sec.type === 'bullets') return (sec.bullets || []).filter((x) => x.trim())
  if (sec.type === 'tags') return (sec.tags || []).filter((x) => x.trim())
  if (sec.type === 'cards') {
    const out = []
    for (const c of sec.cards || []) {
      if (c.title?.trim()) out.push(c.title.trim())
      for (const item of c.items || []) {
        if (item.trim()) out.push(item.trim())
      }
    }
    return out
  }
  return []
}

function convertSectionType(sec, nextType) {
  if (sec.type === nextType) return sec
  const lines = extractFlatLines(sec)
  const cleared = { ...sec, type: nextType, paragraphs: [], bullets: [], tags: [], cards: [] }
  if (nextType === 'tags') {
    return { ...cleared, tags: lines.map((s) => s.replace(/\*\*/g, '').trim()).filter(Boolean) }
  }
  if (nextType === 'bullets') return { ...cleared, bullets: lines }
  if (nextType === 'text') return { ...cleared, paragraphs: lines }
  if (nextType === 'cards') {
    return { ...cleared, cards: lines.length ? [{ title: '', items: lines }] : [] }
  }
  return sec
}

// Form chỉnh sửa toàn bộ nội dung hồ sơ ứng viên (cột trái, hiện sau khi đọc CV xong)
export default function ProfileForm({
  cv,
  onChangeCv,
  project,
  onChangeProject,
  position,
  onChangePosition,
  runId,
  photoUrl,
  rawPhotoUrl = null,
  onChangePhoto,
  isDirty = false,
  isSaving = false,
  savedAt = null,
  saveError = null,
  structureErrors = [],
  violations = [],
  onSave,
  onRevert,
  onViewPdf,
}) {
  const [openSections, setOpenSections] = useState({})
  const [newType, setNewType] = useState('experience')
  const sectionsContainerRef = useRef(null)

  const toggleSection = (idx) => {
    setOpenSections((prev) => ({ ...prev, [idx]: prev[idx] === false }))
  }

  const sections = cv?.sections || []

  const updateSection = (idx, updatedSec) => {
    const newSections = [...sections]
    newSections[idx] = updatedSec
    onChangeCv({ ...cv, sections: newSections })
  }

  const removeSection = (idx) => {
    const newSections = sections.filter((_, i) => i !== idx)
    onChangeCv({ ...cv, sections: newSections })
  }

  const moveSection = (idx, direction) => {
    const targetIdx = idx + direction
    if (targetIdx < 0 || targetIdx >= sections.length) return
    animateReorder(sectionsContainerRef.current, '.section-item', idx, targetIdx)
    const newSections = [...sections]
    const [moved] = newSections.splice(idx, 1)
    newSections.splice(targetIdx, 0, moved)
    setOpenSections((prev) => ({
      ...prev,
      [targetIdx]: prev[idx] !== false,
      [idx]: prev[targetIdx] !== false,
    }))
    onChangeCv({ ...cv, sections: newSections })
  }

  const addSection = () => {
    const baseSec = {
      type: newType,
      title: SECTION_TYPE_LABELS[newType] || 'Mục mới',
      paragraphs: [],
      bullets: [],
      cards: [],
      tags: [],
      career_path: [],
      education: [],
      references: [],
      jobs: [],
    }
    onChangeCv({ ...cv, sections: [...sections, baseSec] })
    setOpenSections((prev) => ({ ...prev, [sections.length]: true }))
    focusAddedBlock(sectionsContainerRef.current, '.section-item:last-of-type .section-title')
  }

  return (
    <div className="bg-white">
      {/* Lỗi cần sửa trước khi lưu: hiện ngay tại form này, không phải nhìn sang bản PDF mới thấy */}
      {structureErrors.length > 0 && (
        <div className="lh-alert err" role="alert">
          <div className="t">Cần sửa các chỗ sau rồi mới lưu được</div>
          <ul>
            {structureErrors.map((err, i) => (
              <li key={i}>{formatStructureError(err, cv)}</li>
            ))}
          </ul>
        </div>
      )}

      {violations.length > 0 && (
        <div className="lh-alert err" role="alert">
          <div className="t">Hồ sơ còn thông tin nhạy cảm — cần xoá trước khi tải PDF</div>
          <ul>
            {violations.map((v, i) => (
              <li key={i}>
                {v.kind} <code>{v.value}</code> tại <strong>{formatViolationLocation(v.field, cv)}</strong>
              </li>
            ))}
          </ul>
        </div>
      )}

      {saveError && (
        <div className="lh-alert err" role="alert">
          <div className="t">Chưa lưu được</div>
          <ul>
            <li>{saveError}</li>
          </ul>
        </div>
      )}

      {/* Dự án và Vị trí */}
      <section className="form-block">
        <h3>Hồ sơ gửi khách</h3>
        <div className="form-row">
          <Field label="Tên dự án">
            <input
              type="text"
              className="form-input"
              placeholder="Ví dụ: Message Coffee"
              value={project || ''}
              onChange={(e) => onChangeProject(e.target.value)}
            />
          </Field>
          <Field label="Vị trí (dùng cho tên file PDF)">
            <input
              type="text"
              className="form-input"
              placeholder="Ví dụ: Kế toán trưởng"
              value={position || ''}
              onChange={(e) => onChangePosition(e.target.value)}
            />
          </Field>
        </div>
      </section>

      {/* Ảnh chân dung */}
      <PortraitEditor runId={runId} photoUrl={photoUrl} rawPhotoUrl={rawPhotoUrl} onPhotoChange={onChangePhoto} />

      {/* Thông tin chung */}
      <GeneralInfoEditor cv={cv} onChange={onChangeCv} />

      {/* Hàng ô số liệu */}
      <StatsEditor cv={cv} onChange={onChangeCv} />

      {/* Danh sách các mục nội dung: mỗi mục là một dòng trong dàn ý, tiêu đề sửa ngay tại chỗ */}
      <section className="form-block">
        <h3>Các mục nội dung</h3>
        <p className="form-hint">Thứ tự ở đây là thứ tự các mục trong bản PDF.</p>

        {/* Bọc riêng danh sách mục để ":last-of-type" trỏ đúng mục cuối (không lẫn khối "Thêm mục mới") */}
        <div ref={sectionsContainerRef}>
          {sections.map((sec, idx) => {
            const isOpen = openSections[idx] !== false // Mặc định mở
            const EditorComponent = EDITORS_MAP[sec.type] || TextSection
            const convertible = CONVERTIBLE_TYPES.includes(sec.type)
            return (
              <Collapsible
                key={idx}
                open={isOpen}
                onOpenChange={() => toggleSection(idx)}
                className="section-item"
              >
                {/* Dòng tiêu đề của mục: mở/đóng, tên mục, kiểu trình bày, sắp xếp */}
                <div className="section-head">
                  <CollapsibleTrigger asChild>
                    <IconButton
                      icon="closed"
                      label={isOpen ? 'Thu gọn mục' : 'Mở mục'}
                      className="[&_svg]:transition-transform [&_svg]:duration-200 [&_svg]:ease-brand [&[aria-expanded=true]_svg]:rotate-90"
                    />
                  </CollapsibleTrigger>
                  <Input
                    type="text"
                    className="section-title border-transparent bg-transparent shadow-none"
                    placeholder="Tên mục"
                    aria-label="Tiêu đề mục"
                    value={sec.title || ''}
                    onChange={(e) => updateSection(idx, { ...sec, title: e.target.value })}
                  />
                  {convertible ? (
                    <Select value={sec.type} onValueChange={(val) => updateSection(idx, convertSectionType(sec, val))}>
                      <SelectTrigger size="sm" className="section-type border-transparent bg-transparent shadow-none hover:border-line focus-visible:border-navy" aria-label="Định dạng mục">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {CONVERTIBLE_TYPES.map((t) => (
                          <SelectItem key={t} value={t}>
                            {SECTION_TYPE_LABELS[t]}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <span className="section-type-fixed">{SECTION_TYPE_LABELS[sec.type] || sec.type}</span>
                  )}
                  <div className="flex">
                    <IconButton icon="up" label="Di chuyển lên" onClick={() => moveSection(idx, -1)} disabled={idx === 0} />
                    <IconButton
                      icon="down"
                      label="Di chuyển xuống"
                      onClick={() => moveSection(idx, 1)}
                      disabled={idx === sections.length - 1}
                    />
                    <IconButton icon="remove" label="Xoá mục này" danger onClick={() => removeSection(idx)} />
                  </div>
                </div>

                <CollapsibleContent>
                  <div className="section-body">
                    <EditorComponent section={sec} onChange={(updated) => updateSection(idx, updated)} />
                  </div>
                </CollapsibleContent>
              </Collapsible>
            )
          })}
        </div>

        {/* Thêm mục mới: đặt cuối danh sách, đúng chỗ mục mới sẽ hiện ra */}
        <div className="section-add">
          <label htmlFor="new-section-type" className="text-sm text-muted">
            Thêm mục mới dạng
          </label>
          <Select value={newType} onValueChange={setNewType}>
            <SelectTrigger id="new-section-type" className="w-auto min-w-52 bg-white">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(SECTION_TYPE_LABELS).map(([k, label]) => (
                <SelectItem key={k} value={k}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button type="button" variant="secondary" onClick={addSection}>
            + Thêm mục
          </Button>
        </div>
      </section>

      {/* Thanh lưu: luôn nằm sát đáy màn hình khi cuộn form dài */}
      <div className="sticky bottom-0 mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-white py-3">
        <div role="status" aria-live="polite" className="text-sm">
          {isSaving ? (
            <span className="text-muted">Đang lưu và dựng lại PDF...</span>
          ) : isDirty ? (
            <span className="font-semibold text-warn">Có thay đổi chưa lưu</span>
          ) : savedAt ? (
            <span className="font-semibold text-ok">
              Đã lưu lúc {savedAt.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })}, PDF đã cập nhật
            </span>
          ) : (
            <span className="text-muted">Chưa có thay đổi</span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onRevert && (
            <button type="button" className="btn btn-tertiary text-sm" onClick={onRevert} disabled={isSaving}>
              Khôi phục bản ban đầu
            </button>
          )}
          {onViewPdf && !isDirty && !isSaving && (
            <button type="button" className="btn btn-secondary text-sm" onClick={onViewPdf}>
              Xem bản PDF
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary text-sm"
            onClick={onSave}
            disabled={!isDirty || isSaving || structureErrors.length > 0}
          >
            {isSaving ? 'Đang lưu...' : 'Lưu & cập nhật PDF'}
          </button>
        </div>
      </div>
    </div>
  )
}

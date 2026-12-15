import { useRef } from 'react'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import Field from '../Field.jsx'
import { AddButton, AutoTextarea, IconButton, RowList } from './parts.jsx'
import { animateReorder, focusAddedBlock } from './focusHelper.js'

// Các component chỉnh sửa tương ứng từng loại mục (EDITORS_BY_TYPE)

// Đổi một ô của danh sách dòng trong mục (học vấn, lộ trình, người tham chiếu)
function updateRowOf(section, field, onChange) {
  return (idx, key, value) => {
    const items = [...(section[field] || [])]
    items[idx] = { ...items[idx], [key]: value }
    onChange({ ...section, [field]: items })
  }
}

// Bỏ một dòng khỏi danh sách dòng trong mục
function removeRowOf(section, field, onChange) {
  return (idx) => onChange({ ...section, [field]: (section[field] || []).filter((_, i) => i !== idx) })
}

// 1. Mục dạng đoạn văn (text)
export function TextSection({ section, onChange }) {
  return (
    <Field label="Nội dung đoạn văn (mỗi dòng là một đoạn riêng trên PDF)" small>
      <AutoTextarea
        minRows={3}
        placeholder="Nhập đoạn văn mô tả..."
        value={(section.paragraphs || []).join('\n')}
        onChange={(e) => onChange({ ...section, paragraphs: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 2. Mục dạng gạch đầu dòng (bullets)
export function BulletsSection({ section, onChange }) {
  return (
    <Field label="Các ý gạch đầu dòng (mỗi dòng là một ý riêng trên PDF)" small>
      <AutoTextarea
        minRows={3}
        placeholder="Nhập từng ý, mỗi ý một dòng..."
        value={(section.bullets || []).join('\n')}
        onChange={(e) => onChange({ ...section, bullets: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 3. Mục dạng từ khóa ngắn (tags)
export function TagsSection({ section, onChange }) {
  return (
    <Field label="Các từ khóa ngắn (mỗi dòng là một thẻ trên PDF)" small>
      <AutoTextarea
        minRows={3}
        placeholder="Ví dụ: Excel, Tiếng Anh (3/5)..."
        value={(section.tags || []).join('\n')}
        onChange={(e) => onChange({ ...section, tags: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 4. Mục dạng nhóm có tiêu đề (cards)
export function CardsSection({ section, onChange }) {
  const cards = section.cards || []
  const listRef = useRef(null)

  const updateCard = (idx, field, value) => {
    const newCards = [...cards]
    newCards[idx] = { ...newCards[idx], [field]: value }
    onChange({ ...section, cards: newCards })
  }

  const addCard = () => {
    onChange({ ...section, cards: [...cards, { title: `Nhóm ${cards.length + 1}`, items: [] }] })
    focusAddedBlock(listRef.current, '.card-editor-item:last-of-type input')
  }

  return (
    <div ref={listRef} className="space-y-3">
      {cards.map((c, idx) => (
        <Card key={idx} className="card-editor-item gap-2.5 border-line bg-soft/40 p-3.5 shadow-none">
          <div className="flex items-center gap-2">
            <Input
              type="text"
              className="bg-white font-medium"
              placeholder="Tên nhóm mục"
              aria-label="Tên nhóm mục"
              value={c.title || ''}
              onChange={(e) => updateCard(idx, 'title', e.target.value)}
            />
            <IconButton
              icon="remove"
              label="Xoá nhóm"
              danger
              onClick={() => onChange({ ...section, cards: cards.filter((_, i) => i !== idx) })}
            />
          </div>
          <AutoTextarea
            minRows={2}
            placeholder="Mỗi dòng là một ý"
            aria-label="Nội dung nhóm, mỗi dòng một ý"
            value={(c.items || []).join('\n')}
            onChange={(e) => updateCard(idx, 'items', e.target.value.split('\n'))}
          />
        </Card>
      ))}
      <AddButton onClick={addCard}>Thêm nhóm mục</AddButton>
    </div>
  )
}

// 5. Mục quá trình công tác tóm tắt (career_path)
export function CareerPathSection({ section, onChange }) {
  const items = section.career_path || []
  const updateRow = updateRowOf(section, 'career_path', onChange)
  return (
    <RowList
      layout="path"
      columns={[
        { key: 'period', label: 'Thời gian' },
        { key: 'title', label: 'Chức danh' },
        { key: 'company', label: 'Công ty' },
      ]}
      rows={items}
      onChangeCell={updateRow}
      onRemove={removeRowOf(section, 'career_path', onChange)}
      onAdd={() => onChange({ ...section, career_path: [...items, { period: '', title: '', company: '', current: false }] })}
      addLabel="Thêm mốc công tác"
      rowExtra={(row, idx) => (
        <label className="flex items-center gap-1.5 text-sm cursor-pointer whitespace-nowrap">
          <input type="checkbox" checked={Boolean(row.current)} onChange={(e) => updateRow(idx, 'current', e.target.checked)} />
          Hiện tại
        </label>
      )}
    />
  )
}

// 6. Mục học vấn (education)
export function EducationSection({ section, onChange }) {
  const items = section.education || []
  const updateRow = updateRowOf(section, 'education', onChange)
  return (
    <RowList
      layout="edu"
      columns={[
        { key: 'title', label: 'Văn bằng, chứng chỉ' },
        { key: 'detail', label: 'Trường, nơi cấp' },
        { key: 'period', label: 'Thời gian' },
      ]}
      rows={items}
      onChangeCell={updateRow}
      onRemove={removeRowOf(section, 'education', onChange)}
      onAdd={() => onChange({ ...section, education: [...items, { title: '', detail: '', period: '', note: '' }] })}
      addLabel="Thêm học vấn"
      rowNote={(row, idx) => (
        <AutoTextarea
          className="mt-1.5"
          minRows={2}
          placeholder="Đoạn mô tả thêm: tốt nghiệp loại khá/giỏi, GPA, học bổng, thành tích trong quá trình học..."
          aria-label="Mô tả thêm về quá trình học"
          value={row.note || ''}
          onChange={(e) => updateRow(idx, 'note', e.target.value)}
        />
      )}
    />
  )
}

// 7. Mục người tham chiếu / liên hệ (references)
export function ReferencesSection({ section, onChange }) {
  const items = section.references || []
  return (
    <RowList
      layout="triple"
      columns={[
        { key: 'name', label: 'Họ tên' },
        { key: 'title', label: 'Chức danh' },
        { key: 'company', label: 'Công ty' },
      ]}
      rows={items}
      onChangeCell={updateRowOf(section, 'references', onChange)}
      onRemove={removeRowOf(section, 'references', onChange)}
      onAdd={() => onChange({ ...section, references: [...items, { name: '', title: '', company: '', phone: '' }] })}
      addLabel="Thêm người tham chiếu"
      rowNote={(row, idx) => (
        <Input
          type="text"
          className="mt-1.5 bg-white"
          placeholder="Số điện thoại người tham chiếu (tùy chọn)"
          aria-label="Số điện thoại người tham chiếu"
          value={row.phone || ''}
          onChange={(e) => updateRowOf(section, 'references', onChange)(idx, 'phone', e.target.value)}
        />
      )}
    />
  )
}

// Bảng sửa dòng phụ (meta) của một công việc: nút thêm nằm ngay dưới danh sách để đổ xuống tự nhiên
function MetaEditor({ meta = [], onChange }) {
  const listRef = useRef(null)

  const handleAddMeta = () => {
    onChange([...meta, { label: '', text: '' }])
    focusAddedBlock(listRef.current, '.meta-row-item:last-of-type input')
  }

  return (
    <div ref={listRef} className="space-y-2">
      <div className="flex items-center justify-between">
        <Label className="text-xs font-medium text-muted">Thông tin bổ sung (tuỳ chọn)</Label>
      </div>
      {meta.length > 0 && (
        <div className="space-y-2">
          {meta.map((row, idx) => (
            <div key={idx} className="meta-row-item grid grid-cols-1 sm:grid-cols-[1fr_1.6fr_auto] gap-2 items-center">
              <Input
                type="text"
                className="bg-white"
                placeholder="Nhãn (vd: Quy mô)"
                aria-label="Tên dòng phụ"
                value={row.label || ''}
                onChange={(e) => {
                  const next = [...meta]
                  next[idx] = { ...next[idx], label: e.target.value }
                  onChange(next)
                }}
              />
              <Input
                type="text"
                className="bg-white"
                placeholder="Nội dung bổ sung"
                aria-label="Nội dung"
                value={row.text || ''}
                onChange={(e) => {
                  const next = [...meta]
                  next[idx] = { ...next[idx], text: e.target.value }
                  onChange(next)
                }}
              />
              <IconButton
                icon="remove"
                label="Xoá dòng phụ"
                danger
                onClick={() => onChange(meta.filter((_, i) => i !== idx))}
              />
            </div>
          ))}
        </div>
      )}
      <AddButton onClick={handleAddMeta}>Thêm dòng phụ</AddButton>
    </div>
  )
}

// Sửa các nhóm việc (groups): mỗi nhóm đặt trong khung trắng tách bạch, nút thêm nằm ngay bên dưới
function GroupsEditor({ groups = [], onChange }) {
  const named = groups.length > 1 || groups.some((g) => g.title)
  const listRef = useRef(null)

  const updateGroup = (idx, field, val) => {
    const next = [...groups]
    next[idx] = { ...next[idx], [field]: val }
    onChange(next)
  }

  const handleAddGroup = () => {
    onChange([...groups, { title: null, bullets: [] }])
    focusAddedBlock(listRef.current, '.group-editor-item:last-of-type input, .group-editor-item:last-of-type textarea')
  }

  return (
    <div ref={listRef} className="space-y-2.5">
      <Label className="text-xs font-medium text-muted">
        {named ? 'Các nhóm đầu việc' : 'Mô tả công việc (mỗi dòng là một ý)'}
      </Label>
      {groups.map((g, idx) => (
        <Card
          key={idx}
          className={`group-editor-item gap-2 shadow-none ${named ? 'border-line bg-white p-3' : 'border-0 bg-transparent p-0'}`}
        >
          {named && (
            <div className="flex items-center gap-2">
              <Input
                type="text"
                className="bg-white font-medium"
                placeholder="Tên nhóm việc (không bắt buộc)"
                aria-label="Tên nhóm việc (không bắt buộc)"
                value={g.title || ''}
                onChange={(e) => updateGroup(idx, 'title', e.target.value || null)}
              />
              {groups.length > 1 && (
                <IconButton
                  icon="remove"
                  label="Xoá nhóm việc"
                  danger
                  onClick={() => onChange(groups.filter((_, i) => i !== idx))}
                />
              )}
            </div>
          )}
          <AutoTextarea
            minRows={2}
            value={(g.bullets || []).join('\n')}
            onChange={(e) => updateGroup(idx, 'bullets', e.target.value.split('\n'))}
            placeholder="Mỗi dòng là một ý"
            aria-label="Mô tả công việc, mỗi dòng là một ý"
          />
        </Card>
      ))}
      <AddButton onClick={handleAddGroup}>Thêm nhóm việc</AddButton>
    </div>
  )
}

const EMPTY_GROUP = { title: null, bullets: [] }

// Phần thân dùng chung của công việc và vị trí con: tách rõ mô tả việc và thông tin bổ sung theo thứ tự đổ xuống
function RoleBody({ role, onChange, children }) {
  return (
    <div className="space-y-3 pt-1">
      <GroupsEditor groups={role.groups || []} onChange={(groups) => onChange({ ...role, groups })} />
      <Separator />
      <MetaEditor meta={role.meta || []} onChange={(meta) => onChange({ ...role, meta })} />
      {children}
    </div>
  )
}

// 8. Mục kinh nghiệm làm việc (experience)
export function ExperienceSection({ section, onChange }) {
  const jobs = section.jobs || []
  const jobsListRef = useRef(null)

  const updateJob = (idx, newJob) => {
    const newJobs = [...jobs]
    newJobs[idx] = newJob
    onChange({ ...section, jobs: newJobs })
  }

  const addJob = () => {
    onChange({
      ...section,
      jobs: [...jobs, { company: '', period: null, role: null, meta: [], groups: [{ ...EMPTY_GROUP }], sub_roles: [] }],
    })
    focusAddedBlock(jobsListRef.current, '.job-editor-card:last-of-type input')
  }

  const moveJob = (idx, direction) => {
    const targetIdx = idx + direction
    if (targetIdx < 0 || targetIdx >= jobs.length) return
    animateReorder(jobsListRef.current, '.job-editor-card', idx, targetIdx)
    const newJobs = [...jobs]
    const [moved] = newJobs.splice(idx, 1)
    newJobs.splice(targetIdx, 0, moved)
    onChange({ ...section, jobs: newJobs })
  }

  return (
    <div ref={jobsListRef} className="space-y-4">
      {jobs.map((job, idx) => {
        const subs = job.sub_roles || []
        const updateSub = (sIdx, newSub) => {
          const next = [...subs]
          next[sIdx] = newSub
          updateJob(idx, { ...job, sub_roles: next })
        }
        return (
          <Card key={idx} className="job-editor-card gap-3 border-line bg-soft/40 p-4 shadow-xs">
            {/* Dòng đầu: nhãn thứ tự công việc + các nút sắp xếp */}
            <CardHeader className="flex flex-row items-center justify-between gap-2 p-0">
              <Badge variant="secondary" className="font-medium text-navy">
                Công việc {idx + 1}
              </Badge>
              <div className="flex items-center">
                <IconButton icon="up" label="Di chuyển lên" onClick={() => moveJob(idx, -1)} disabled={idx === 0} />
                <IconButton icon="down" label="Di chuyển xuống" onClick={() => moveJob(idx, 1)} disabled={idx === jobs.length - 1} />
                <IconButton
                  icon="remove"
                  label="Xoá công việc này"
                  danger
                  onClick={() => onChange({ ...section, jobs: jobs.filter((_, i) => i !== idx) })}
                />
              </div>
            </CardHeader>

            <CardContent className="space-y-3 p-0">
              {/* Tách Công ty thành hàng riêng để không bị cắt chữ trên màn hình hẹp */}
              <Field label="Công ty / Tổ chức" small>
                <Input
                  type="text"
                  className="bg-white font-medium"
                  placeholder="Tên công ty hoặc tổ chức"
                  value={job.company || ''}
                  onChange={(e) => updateJob(idx, { ...job, company: e.target.value })}
                />
              </Field>
              <div className="grid grid-cols-1 sm:grid-cols-[1.5fr_1fr] gap-3">
                <Field label="Chức danh" small>
                  <Input
                    type="text"
                    className="bg-white"
                    placeholder="Ví dụ: Nhân viên kinh doanh"
                    value={job.role || ''}
                    onChange={(e) => updateJob(idx, { ...job, role: e.target.value || null })}
                  />
                </Field>
                <Field label="Thời gian" small>
                  <Input
                    type="text"
                    className="bg-white"
                    placeholder="03/2020 – Nay"
                    value={job.period || ''}
                    onChange={(e) => updateJob(idx, { ...job, period: e.target.value || null })}
                  />
                </Field>
              </div>

              <RoleBody role={job} onChange={(next) => updateJob(idx, next)}>
                {/* Vị trí con đặt trước nút "+ Thêm vị trí con" để phần mới luôn đổ xuống ngay bên dưới */}
                {subs.length > 0 && (
                  <>
                    <Separator />
                    <div className="space-y-3">
                      {subs.map((sub, sIdx) => (
                        <Card
                          key={sIdx}
                          className="subrole-editor-card gap-3 border-line border-l-4 border-l-navy bg-white p-3.5 shadow-none"
                        >
                          <div className="flex items-center justify-between">
                            <Badge variant="outline" className="text-navy">
                              Vị trí con {sIdx + 1}
                            </Badge>
                            <IconButton
                              icon="remove"
                              label="Xoá vị trí con"
                              danger
                              onClick={() => updateJob(idx, { ...job, sub_roles: subs.filter((_, i) => i !== sIdx) })}
                            />
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-[1.5fr_1fr] gap-3">
                            <Field label="Tên vị trí con" small>
                              <Input
                                type="text"
                                className="bg-white"
                                placeholder="Tên vị trí con"
                                value={sub.name || ''}
                                onChange={(e) => updateSub(sIdx, { ...sub, name: e.target.value })}
                              />
                            </Field>
                            <Field label="Thời gian" small>
                              <Input
                                type="text"
                                className="bg-white"
                                placeholder="03/2020 – 08/2021"
                                value={sub.period || ''}
                                onChange={(e) => updateSub(sIdx, { ...sub, period: e.target.value || null })}
                              />
                            </Field>
                          </div>
                          <RoleBody role={sub} onChange={(next) => updateSub(sIdx, next)} />
                        </Card>
                      ))}
                    </div>
                  </>
                )}
                <div className="pt-1">
                  <AddButton
                    onClick={() => {
                      updateJob(idx, {
                        ...job,
                        sub_roles: [...subs, { name: '', period: null, meta: [], groups: [{ ...EMPTY_GROUP }] }],
                      })
                      focusAddedBlock(jobsListRef.current, `.job-editor-card:nth-of-type(${idx + 1}) .subrole-editor-card:last-of-type input`)
                    }}
                  >
                    Thêm vị trí con
                  </AddButton>
                </div>
              </RoleBody>
            </CardContent>
          </Card>
        )
      })}
      <AddButton onClick={addJob}>Thêm công việc</AddButton>
    </div>
  )
}

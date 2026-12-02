import Field from '../Field.jsx'
import { AddButton, AutoTextarea, IconButton, RowList } from './parts.jsx'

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
    <Field label="Mỗi dòng là một đoạn văn" small>
      <AutoTextarea
        minRows={3}
        value={(section.paragraphs || []).join('\n')}
        onChange={(e) => onChange({ ...section, paragraphs: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 2. Mục dạng gạch đầu dòng (bullets)
export function BulletsSection({ section, onChange }) {
  return (
    <Field label="Mỗi dòng là một gạch đầu dòng" small>
      <AutoTextarea
        minRows={3}
        value={(section.bullets || []).join('\n')}
        onChange={(e) => onChange({ ...section, bullets: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 3. Mục dạng thẻ (tags)
export function TagsSection({ section, onChange }) {
  return (
    <Field label="Mỗi dòng là một thẻ" small>
      <AutoTextarea
        minRows={3}
        value={(section.tags || []).join('\n')}
        onChange={(e) => onChange({ ...section, tags: e.target.value.split('\n') })}
      />
    </Field>
  )
}

// 4. Mục dạng thẻ năng lực (cards)
export function CardsSection({ section, onChange }) {
  const cards = section.cards || []

  const updateCard = (idx, field, value) => {
    const newCards = [...cards]
    newCards[idx] = { ...newCards[idx], [field]: value }
    onChange({ ...section, cards: newCards })
  }

  const addCard = () => {
    onChange({ ...section, cards: [...cards, { title: `Thẻ ${cards.length + 1}`, items: [] }] })
  }

  return (
    <div>
      {cards.map((c, idx) => (
        <div key={idx} className="sub-block">
          <div className="flex items-center gap-2">
            <input
              type="text"
              className="form-input font-medium"
              placeholder="Tên thẻ"
              aria-label="Tên thẻ"
              value={c.title || ''}
              onChange={(e) => updateCard(idx, 'title', e.target.value)}
            />
            <IconButton
              icon="remove"
              label="Xoá thẻ"
              danger
              onClick={() => onChange({ ...section, cards: cards.filter((_, i) => i !== idx) })}
            />
          </div>
          <AutoTextarea
            className="mt-2"
            minRows={2}
            placeholder="Mỗi dòng là một ý"
            aria-label="Nội dung thẻ, mỗi dòng một ý"
            value={(c.items || []).join('\n')}
            onChange={(e) => updateCard(idx, 'items', e.target.value.split('\n'))}
          />
        </div>
      ))}
      <AddButton onClick={addCard}>Thêm thẻ năng lực</AddButton>
    </div>
  )
}

// 5. Mục lộ trình nghề nghiệp (career_path)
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
      addLabel="Thêm mốc lộ trình"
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

// 7. Mục người tham chiếu (references)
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
      onAdd={() => onChange({ ...section, references: [...items, { name: '', title: '', company: '' }] })}
      addLabel="Thêm người tham chiếu"
    />
  )
}

// Bảng sửa dòng phụ (meta) của một công việc: chỉ hiện khi đã có dòng
function MetaEditor({ meta = [], onChange }) {
  if (meta.length === 0) return null
  return (
    <div className="mt-3">
      <RowList
        layout="pair"
        columns={[
          { key: 'label', label: 'Tên dòng phụ', placeholder: 'Ví dụ: Quy mô (bỏ trống thì chữ in nghiêng)' },
          { key: 'text', label: 'Nội dung' },
        ]}
        rows={meta}
        onChangeCell={(idx, key, value) => {
          const next = [...meta]
          next[idx] = { ...next[idx], [key]: value }
          onChange(next)
        }}
        onRemove={(idx) => onChange(meta.filter((_, i) => i !== idx))}
        removeLabel="Xoá dòng phụ"
      />
    </div>
  )
}

// Sửa các nhóm việc (groups): một nhóm không tên thì chỉ là ô mô tả; từ 2 nhóm trở lên mới hiện tên nhóm
function GroupsEditor({ groups = [], onChange }) {
  const named = groups.length > 1 || groups.some((g) => g.title)

  const updateGroup = (idx, field, val) => {
    const next = [...groups]
    next[idx] = { ...next[idx], [field]: val }
    onChange(next)
  }

  return (
    <div className="mt-3">
      {!named && <div className="form-label form-label-sm mb-1">Mô tả công việc, mỗi dòng là một ý</div>}
      {groups.map((g, idx) => (
        <div key={idx} className={named ? 'group-block' : ''}>
          {named && (
            <div className="flex items-center gap-2 mb-2">
              <input
                type="text"
                className="form-input font-medium"
                placeholder="Tên nhóm việc (không bắt buộc)"
                aria-label="Tên nhóm việc (không bắt buộc)"
                value={g.title || ''}
                onChange={(e) => updateGroup(idx, 'title', e.target.value || null)}
              />
              {groups.length > 1 && (
                <IconButton icon="remove" label="Xoá nhóm việc" danger onClick={() => onChange(groups.filter((_, i) => i !== idx))} />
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
        </div>
      ))}
    </div>
  )
}

const EMPTY_GROUP = { title: null, bullets: [] }

// Phần thân dùng chung của công việc và vị trí con: dòng phụ, nhóm việc, các nút thêm
function RoleBody({ role, onChange, children }) {
  return (
    <>
      <MetaEditor meta={role.meta || []} onChange={(meta) => onChange({ ...role, meta })} />
      <GroupsEditor groups={role.groups || []} onChange={(groups) => onChange({ ...role, groups })} />
      <div className="flex flex-wrap gap-x-4 mt-1">
        <AddButton onClick={() => onChange({ ...role, meta: [...(role.meta || []), { label: '', text: '' }] })}>
          Thêm dòng phụ
        </AddButton>
        <AddButton onClick={() => onChange({ ...role, groups: [...(role.groups || []), { ...EMPTY_GROUP }] })}>
          Thêm nhóm việc
        </AddButton>
        {children}
      </div>
    </>
  )
}

// 8. Mục kinh nghiệm làm việc (experience)
export function ExperienceSection({ section, onChange }) {
  const jobs = section.jobs || []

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
  }

  const moveJob = (idx, direction) => {
    const targetIdx = idx + direction
    if (targetIdx < 0 || targetIdx >= jobs.length) return
    const newJobs = [...jobs]
    const [moved] = newJobs.splice(idx, 1)
    newJobs.splice(targetIdx, 0, moved)
    onChange({ ...section, jobs: newJobs })
  }

  return (
    <div>
      {jobs.map((job, idx) => {
        const subs = job.sub_roles || []
        const updateSub = (sIdx, newSub) => {
          const next = [...subs]
          next[sIdx] = newSub
          updateJob(idx, { ...job, sub_roles: next })
        }
        return (
          <div key={idx} className="sub-block">
            {/* Dòng đầu: thứ tự công việc + các nút sắp xếp */}
            <div className="flex items-center justify-between mb-1">
              <span className="text-sm text-muted">Công việc {idx + 1}</span>
              <div className="flex">
                <IconButton icon="up" label="Di chuyển lên" onClick={() => moveJob(idx, -1)} disabled={idx === 0} />
                <IconButton icon="down" label="Di chuyển xuống" onClick={() => moveJob(idx, 1)} disabled={idx === jobs.length - 1} />
                <IconButton
                  icon="remove"
                  label="Xoá công việc này"
                  danger
                  onClick={() => onChange({ ...section, jobs: jobs.filter((_, i) => i !== idx) })}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-[2fr_2fr_1.4fr] gap-3">
              <Field label="Công ty" small>
                <input
                  type="text"
                  className="form-input"
                  value={job.company || ''}
                  onChange={(e) => updateJob(idx, { ...job, company: e.target.value })}
                />
              </Field>
              <Field label="Chức danh" small>
                <input
                  type="text"
                  className="form-input"
                  value={job.role || ''}
                  onChange={(e) => updateJob(idx, { ...job, role: e.target.value || null })}
                />
              </Field>
              <Field label="Thời gian" small>
                <input
                  type="text"
                  className="form-input"
                  placeholder="03/2020 – Nay"
                  value={job.period || ''}
                  onChange={(e) => updateJob(idx, { ...job, period: e.target.value || null })}
                />
              </Field>
            </div>

            <RoleBody role={job} onChange={(next) => updateJob(idx, next)}>
              <AddButton
                onClick={() =>
                  updateJob(idx, {
                    ...job,
                    sub_roles: [...subs, { name: '', period: null, meta: [], groups: [{ ...EMPTY_GROUP }] }],
                  })
                }
              >
                Thêm vị trí con
              </AddButton>
            </RoleBody>

            {/* Vị trí con: thụt vào, nối bằng vạch dọc để thấy thuộc công việc phía trên */}
            {subs.map((sub, sIdx) => (
              <div key={sIdx} className="nested-block">
                <div className="grid grid-cols-[2fr_1.4fr_auto] gap-3 items-end">
                  <Field label={`Vị trí con ${sIdx + 1}`} small>
                    <input
                      type="text"
                      className="form-input"
                      placeholder="Tên vị trí con"
                      value={sub.name || ''}
                      onChange={(e) => updateSub(sIdx, { ...sub, name: e.target.value })}
                    />
                  </Field>
                  <Field label="Thời gian" small>
                    <input
                      type="text"
                      className="form-input"
                      value={sub.period || ''}
                      onChange={(e) => updateSub(sIdx, { ...sub, period: e.target.value || null })}
                    />
                  </Field>
                  <IconButton
                    icon="remove"
                    label="Xoá vị trí con"
                    danger
                    onClick={() => updateJob(idx, { ...job, sub_roles: subs.filter((_, i) => i !== sIdx) })}
                  />
                </div>
                <RoleBody role={sub} onChange={(next) => updateSub(sIdx, next)} />
              </div>
            ))}
          </div>
        )
      })}
      <AddButton onClick={addJob}>Thêm công việc</AddButton>
    </div>
  )
}

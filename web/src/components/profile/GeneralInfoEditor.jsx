
import Field from '../Field.jsx'
import { RowList } from './parts.jsx'

// Thành phần chỉnh sửa thông tin chung của ứng viên (họ tên, chức danh, năm sinh, giới tính, thông tin nhanh)
export default function GeneralInfoEditor({ cv, onChange }) {
  const updateField = (field, value) => {
    onChange({ ...cv, [field]: value })
  }

  const handleFactsChange = (index, key, val) => {
    const newFacts = [...(cv.facts || [])]
    newFacts[index] = { ...newFacts[index], [key]: val }
    onChange({ ...cv, facts: newFacts })
  }

  const addFact = () => {
    onChange({ ...cv, facts: [...(cv.facts || []), { label: '', value: '' }] })
  }

  const removeFact = (index) => {
    const newFacts = (cv.facts || []).filter((_, i) => i !== index)
    onChange({ ...cv, facts: newFacts })
  }

  return (
    <section className="form-block">
      <h3>Thông tin chung</h3>

      <div className="form-row mb-3">
        <Field label="Họ và tên (bắt buộc)">
          <input
            type="text"
            className="form-input"
            value={cv.full_name || ''}
            onChange={(e) => updateField('full_name', e.target.value)}
          />
        </Field>

        <Field label="Chức danh">
          <input
            type="text"
            className="form-input"
            value={cv.target_title || ''}
            onChange={(e) => updateField('target_title', e.target.value)}
          />
        </Field>
      </div>

      <div className="form-row mb-3">
        <Field label="Năm sinh">
          <input
            type="number"
            className="form-input"
            value={cv.birth_year || ''}
            onChange={(e) => updateField('birth_year', e.target.value ? parseInt(e.target.value, 10) : null)}
          />
        </Field>

        <Field label="Giới tính">
          <input
            type="text"
            className="form-input"
            value={cv.gender || ''}
            onChange={(e) => updateField('gender', e.target.value)}
            placeholder="Nam hoặc Nữ"
          />
        </Field>
      </div>

      {/* Dòng thông tin thêm (facts): hiện cạnh năm sinh, giới tính ở đầu hồ sơ */}
      <div className="form-label form-label-sm mb-1">Dòng thông tin thêm</div>
      <RowList
        layout="pair"
        columns={[
          { key: 'label', label: 'Tên dòng', placeholder: 'Ví dụ: Mong muốn' },
          { key: 'value', label: 'Nội dung' },
        ]}
        rows={cv.facts || []}
        onChangeCell={handleFactsChange}
        onRemove={removeFact}
        onAdd={addFact}
        addLabel="Thêm dòng thông tin"
      />
    </section>
  )
}


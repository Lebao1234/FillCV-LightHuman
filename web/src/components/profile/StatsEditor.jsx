import { RowList } from './parts.jsx'

const MAX_STATS = 4
const STAT_LABEL_MAX_LEN = 35

// Thành phần chỉnh sửa hàng ô số liệu (tối đa 4 ô): mỗi ô là một dòng "số liệu + chú thích"
export default function StatsEditor({ cv, onChange }) {
  const stats = cv.stats || []

  const handleStatChange = (index, field, value) => {
    const newStats = [...stats]
    newStats[index] = { ...newStats[index], [field]: value }
    onChange({ ...cv, stats: newStats })
  }

  return (
    <section className="form-block">
      <h3>Ô số liệu nổi bật</h3>
      <p className="form-hint">Hàng ô số to ở đầu hồ sơ, tối đa {MAX_STATS} ô.</p>
      <RowList
        layout="stat"
        columns={[
          { key: 'value', label: 'Số liệu', placeholder: 'Ví dụ: 10+' },
          { key: 'label', label: 'Chú thích', placeholder: 'Ví dụ: Năm kinh nghiệm' },
        ]}
        rows={stats}
        onChangeCell={handleStatChange}
        onRemove={(index) => onChange({ ...cv, stats: stats.filter((_, i) => i !== index) })}
        onAdd={stats.length < MAX_STATS ? () => onChange({ ...cv, stats: [...stats, { value: '', label: '', source: 'original' }] }) : null}
        addLabel="Thêm ô số liệu"
        removeLabel="Xoá ô"
        rowNote={(s) =>
          (s.label || '').length > STAT_LABEL_MAX_LEN ? (
            <span className="block text-xs text-warn" role="status">
              Chú thích dài hơn {STAT_LABEL_MAX_LEN} ký tự, chữ có thể tràn khỏi ô.
            </span>
          ) : null
        }
      />
    </section>
  )
}

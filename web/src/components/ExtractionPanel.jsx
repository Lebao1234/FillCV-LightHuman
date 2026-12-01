import { useEffect, useId, useRef, useState } from 'react'
import Field from './Field.jsx'


const ICON_FILE = (
  <svg
    width="20"
    height="20"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
    <path d="M14 3v5h5" />
    <path d="M9 13h6M9 17h4" />
  </svg>
)

const ICON_CHECK = (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <polyline points="20 6 9 17 4 12" />
  </svg>
)

const ICON_UPLOAD = (
  <svg
    width="28"
    height="28"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
    <polyline points="17 8 12 3 7 8" />
    <line x1="12" y1="3" x2="12" y2="15" />
  </svg>
)

// Khung trạng thái bóc tách CV dạng stateful pipeline theo dõi quy trình xử lý
export default function ExtractionPanel({
  isExtracting = false,
  isBuildingPdf = false,
  queuePos = 0,
  queueWhat = 'đọc CV',
  activeStep = 0,
  stageLabels = [],
  cvData = null,
  originalName = '',
  project = '',
  position = '',
  pdfLang = 'vi',
  keepContact = false,
  formatMode = 'template',
  hasPdf = false,
  photoUrl = null,
  elapsedSeconds = null,
  error = null,
  structureErrors = [],
  violations = [],
  onSubmitCv,
  onReset,
  children = null,
}) {
  const [file, setFile] = useState(null)
  const [inputProject, setInputProject] = useState(project || '')
  const [inputPosition, setInputPosition] = useState(position || '')
  const [inputLang, setInputLang] = useState(pdfLang || 'vi')
  const [inputKeepContact, setInputKeepContact] = useState(keepContact)
  const [inputFormatMode, setInputFormatMode] = useState(formatMode || 'template')
  const [isDragging, setIsDragging] = useState(false)
  const fileInputRef = useRef(null)
  const fileInputId = useId()

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setInputKeepContact(keepContact)
  }, [keepContact])

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setInputFormatMode(formatMode || 'template')
  }, [formatMode])

  const hasData = Boolean(cvData)
  const hasResult = hasData || (formatMode === 'header_footer' && hasPdf)
  const isBusy = isExtracting || isBuildingPdf

  // Xử lý gửi form nạp file CV
  const handleSubmit = (e) => {
    e.preventDefault()
    if (!file || isBusy) return
    onSubmitCv({
      file,
      project: inputProject,
      position: inputPosition,
      lang: inputLang,
      keepContact: inputKeepContact,
      formatMode: inputFormatMode,
    })
    setFile(null)
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  // Xử lý kéo thả file
  const handleDragOver = (e) => {
    e.preventDefault()
    setIsDragging(true)
  }

  const handleDragLeave = () => {
    setIsDragging(false)
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setIsDragging(false)
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setFile(e.dataTransfer.files[0])
    }
  }

  // Xử lý chọn file qua input
  const handleFileChange = (e) => {
    if (e.target.files && e.target.files[0]) {
      setFile(e.target.files[0])
    }
  }

  // Danh sách các bước bóc tách mặc định nếu chưa nhận từ SSE
  const defaultSteps = [
    'Nhận file CV và kiểm tra định dạng',
    'Đọc chữ trong CV',
    'Tách các mục, tìm họ tên và chức danh',
    'Ẩn số điện thoại, email, địa chỉ',
    'Tách kinh nghiệm, học vấn, kỹ năng',
    'Lấy ảnh chân dung từ CV gốc',
    'Dựng PDF và kiểm tra chất lượng',
  ]

  const steps = stageLabels && stageLabels.length > 0 ? stageLabels : defaultSteps

  // Trích xuất các ghi chú từ model_notes của CV
  const modelNotes = cvData?.model_notes || {}
  const removedFields = modelNotes.removed || []
  const totalErrors = structureErrors.length + violations.length

  return (
    <div className="stateful-panel">
      {/* Tiêu đề panel và nút làm mới */}
      <div className="lh-ph">
        <h2 className="h">Đọc CV ứng viên</h2>
        {(hasResult || isBusy || error) && (
          <button
            type="button"
            className="btn btn-tertiary"
            onClick={onReset}
            disabled={isBusy}
          >
            Làm CV khác
          </button>
        )}
      </div>

      <div className="stateful-body">
        {/* THẺ NẠP FILE CV: Hiển thị form nạp khi chưa có CV, hoặc hiển thị thẻ thông tin file đã nạp */}
        {!hasResult && !isBusy ? (
          <form className="upload-stateful-card" onSubmit={handleSubmit}>
            <label
              htmlFor={fileInputId}
              className={`dropzone-stateful ${isDragging ? 'dragging' : ''} ${file ? 'has-file' : ''}`}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
            >
              <div className="dropzone-icon">{ICON_UPLOAD}</div>
              <div className="dropzone-content">
                {file ? (
                  <>
                    <div className="dropzone-filename">{file.name}</div>
                    <div className="dropzone-hint">
                      {(file.size / 1024 / 1024).toFixed(2)} MB. Bấm để chọn file khác
                    </div>
                  </>
                ) : (
                  <>
                    <div className="dropzone-title">Kéo thả file CV vào đây hoặc bấm để chọn</div>
                    <div className="dropzone-hint">PDF, DOCX, PNG hoặc JPG, tối đa 20 MB</div>
                  </>
                )}
              </div>
              <input
                id={fileInputId}
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                className="sr-only"
                accept=".pdf,.docx,.png,.jpg,.jpeg"
              />
            </label>

            <div className="form-row">
              <Field label="Tên dự án">
                <input
                  type="text"
                  className="form-input"
                  placeholder="Ví dụ: Message Coffee"
                  value={inputProject}
                  onChange={(e) => setInputProject(e.target.value)}
                />
              </Field>
              <Field label="Vị trí ứng tuyển">
                <input
                  type="text"
                  className="form-input"
                  placeholder="Bỏ trống sẽ lấy theo CV"
                  value={inputPosition}
                  onChange={(e) => setInputPosition(e.target.value)}
                />
              </Field>
            </div>

            <fieldset className="form-fieldset min-w-0 mb-4">
              <legend className="form-label">Cách làm hồ sơ</legend>
              <div className="lang-options flex flex-wrap gap-x-4 gap-y-1.5">
                <label>
                  <input
                    type="radio"
                    name="formatMode"
                    value="template"
                    checked={inputFormatMode === 'template'}
                    onChange={() => setInputFormatMode('template')}
                  />
                  Làm lại theo mẫu Light Human
                </label>
                <label>
                  <input
                    type="radio"
                    name="formatMode"
                    value="header_footer"
                    checked={inputFormatMode === 'header_footer'}
                    onChange={() => setInputFormatMode('header_footer')}
                  />
                  Giữ nguyên CV gốc, chỉ thêm đầu trang &amp; chân trang
                </label>
              </div>
            </fieldset>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
              <fieldset className="form-fieldset min-w-0 mb-0">
                <legend className="form-label">Ngôn ngữ hồ sơ</legend>
                <div className="lang-options flex flex-wrap gap-x-4 gap-y-1.5">
                  <label>
                    <input
                      type="radio"
                      name="targetLang"
                      value="vi"
                      checked={inputLang === 'vi'}
                      onChange={() => setInputLang('vi')}
                    />
                    Tiếng Việt
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="targetLang"
                      value="en"
                      checked={inputLang === 'en'}
                      onChange={() => setInputLang('en')}
                    />
                    English
                  </label>
                </div>
              </fieldset>

              <fieldset className="form-fieldset min-w-0 mb-0">
                <legend className="form-label">Số điện thoại, email của ứng viên</legend>
                <div className="contact-options flex flex-wrap gap-x-4 gap-y-1.5">
                  <label>
                    <input
                      type="radio"
                      name="initialKeepContact"
                      value="strip"
                      checked={!inputKeepContact}
                      onChange={() => setInputKeepContact(false)}
                    />
                    Ẩn 
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="initialKeepContact"
                      value="keep"
                      checked={inputKeepContact}
                      onChange={() => setInputKeepContact(true)}
                    />
                    Giữ lại
                  </label>
                </div>
              </fieldset>
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={!file || isBusy}
            >
              {inputFormatMode === 'header_footer' ? 'Thêm đầu trang & chân trang' : 'Bắt đầu đọc CV'}
            </button>
          </form>
        ) : (
          /* THẺ NGUỒN FILE ĐÃ NẠP */
          <div className="source-file-badge">
            <div className="sf-left">
              <div className="sf-icon">{ICON_FILE}</div>
              <div className="sf-info">
                <div className="sf-name">{originalName || file?.name || 'File CV'}</div>
                <div className="sf-meta">
                  {formatMode === 'header_footer' ? 'Thêm đầu và chân trang LightHuman' : 'Mẫu Light Human'},{' '}
                  {pdfLang === 'en' ? 'tiếng Anh' : 'tiếng Việt'}, {keepContact ? 'giữ thông tin liên hệ' : 'đã ẩn thông tin liên hệ'}.
                  {(project || position) && (
                    <>
                      {' '}
                      {project ? <>Dự án <strong>{project}</strong></> : null}
                      {project && position ? ', ' : null}
                      {position ? <>{project ? 'vị trí' : 'Vị trí'} <strong>{position}</strong></> : null}.
                    </>
                  )}
                </div>
              </div>
            </div>
            <span className={`sf-status-tag ${hasResult ? 'success' : isBusy ? 'processing' : 'idle'}`}>
              {hasResult ? 'Đã xong' : isBusy ? 'Đang xử lý' : 'Chưa bắt đầu'}
            </span>
          </div>
        )}

        {/* CẢNH BÁO LỖI NẾU CÓ */}
        {error && (
          <div className="lh-alert err mt-3" role="alert">
            <div className="t">Chưa đọc được CV này</div>
            <div className="m">{error}</div>
          </div>
        )}

        {/* HÀNG CHỜ XỬ LÝ NẾU CÓ */}
        {isBusy && queuePos > 0 && (
          <div className="queue-banner" role="status" aria-live="polite">
            <div className="q-spinner" aria-hidden="true" />
            <div className="q-text">
              Đang chờ tới lượt {queueWhat}: <strong>bạn đứng thứ {queuePos}</strong>. Không cần bấm lại, hệ thống sẽ tự chạy khi tới lượt.
            </div>
          </div>
        )}

        {/* Chưa có kết quả: bảng các bước xử lý hiện đầy đủ để theo dõi */}
        {!hasData && (
          <>
          {/* STATEFUL PIPELINE STEPPER: Bảng theo dõi các bước bóc tách */}
          <div className="pipeline-card">
            <div className="pipeline-header">
              <div className="ph-title">Các bước xử lý</div>
              <div className="ph-badge" role="status" aria-live="polite">
                {hasResult
                  ? elapsedSeconds
                    ? `Xong sau ${elapsedSeconds} giây`
                    : 'Đã xong'
                  : isBusy
                  ? `Đang làm bước ${Math.min(activeStep + 1, steps.length)}/${steps.length}`
                  : 'Chưa bắt đầu'}
              </div>
            </div>

            <div className="pipeline-steps">
              {steps.map((label, idx) => {
                let stepState = 'pending'
                if (hasResult) {
                  stepState = 'completed'
                } else if (isBusy) {
                  if (idx < activeStep) stepState = 'completed'
                  else if (idx === activeStep) stepState = 'active'
                  else stepState = 'pending'
                }

                return (
                  <div key={idx} className={`pipe-step ${stepState}`}>
                    <div className="step-indicator">
                      {stepState === 'completed' ? (
                        <span className="dot-done">{ICON_CHECK}</span>
                      ) : stepState === 'active' ? (
                        <span className="dot-active" />
                      ) : (
                        <span className="dot-pending">{idx + 1}</span>
                      )}
                      {idx < steps.length - 1 && <span className="step-line" />}
                    </div>
                    <div className="step-body">
                      <div className="step-label">{label}</div>
                      {stepState === 'active' && (
                        <div className="step-subtext">Đang xử lý, vui lòng chờ...</div>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
          </>
        )}

        {/* Đã đọc xong: việc cần kiểm tra -> form chỉnh sửa -> thông tin đã đọc và các bước (thu gọn) */}
        {hasData && (
          <div className="insights-container">
            {/* Thông báo lỗi hồ sơ nếu có */}
            {totalErrors > 0 && (
              <div className="lh-alert err" role="alert">
                <div className="t">Còn {totalErrors} lỗi cần xử lý</div>
                <div className="m">Hãy sửa ở form bên dưới rồi mới tải được PDF.</div>
              </div>
            )}

            {children}

            <details className="border-t border-line pt-3">
              <summary className="cursor-pointer text-sm text-muted">
                Xem thông tin đã đọc từ CV và các bước xử lý
              </summary>
              <div className="flex flex-col gap-5 pt-4">
                {/* 1. Khối tóm tắt ứng viên (đọc đầu tiên) */}
                <div className="insight-card highlight">
                  <div className="ic-header">
                    <span className="ic-title">Thông tin ứng viên</span>
                    <span className="ic-badge ok">Đã đọc được</span>
                  </div>
                  <div className="ic-candidate">
                    <div className="c-name">{cvData.full_name || 'Chưa tìm thấy họ tên'}</div>
                    <div className="c-role">{cvData.target_title || position || 'Chưa có chức danh'}</div>
                    <div className="c-specs">
                      {cvData.birth_year && <span>Năm sinh: <strong>{cvData.birth_year}</strong></span>}
                      {cvData.gender && <span>Giới tính: <strong>{cvData.gender}</strong></span>}
                      <span>Ảnh chân dung: <strong>{photoUrl || cvData.has_photo ? 'Đã lấy từ CV gốc' : 'Không có trong CV'}</strong></span>
                      <span>
                        Ngôn ngữ CV gốc:{' '}
                        <strong>
                          {cvData.language === 'en'
                            ? 'Tiếng Anh'
                            : cvData.language === 'bilingual_vi_en'
                            ? 'Song ngữ'
                            : 'Tiếng Việt'}
                        </strong>
                      </span>
                    </div>
                  </div>

                  {/* Lương mong muốn & PII đã lọc xếp 2 cột gọn bên trong thẻ tổng quan */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-3 pt-3 border-t border-line">
                    <div className="min-w-0">
                      <div className="text-sm text-muted">Lương mong muốn (nội bộ)</div>
                      <div className="text-sm font-semibold text-navy mt-0.5">
                        {cvData.expected_salary || 'CV gốc không ghi mức lương'}
                      </div>
                      <div className="text-xs text-muted mt-0.5">Chỉ để tham khảo, không đưa vào PDF.</div>
                    </div>

                    {removedFields.length > 0 && (
                      <div className="min-w-0">
                        <div className="text-sm text-muted">Đã ẩn khỏi hồ sơ ({removedFields.length} loại thông tin)</div>
                        <ul className="ic-list mt-1">
                          {removedFields.map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </div>

                {/* STATEFUL PIPELINE STEPPER: Bảng theo dõi các bước bóc tách */}
                <div className="pipeline-card">
                  <div className="pipeline-header">
                    <div className="ph-title">Các bước xử lý</div>
                    <div className="ph-badge" role="status" aria-live="polite">
                      {hasResult
                        ? elapsedSeconds
                          ? `Xong sau ${elapsedSeconds} giây`
                          : 'Đã xong'
                        : isBusy
                        ? `Đang làm bước ${Math.min(activeStep + 1, steps.length)}/${steps.length}`
                        : 'Chưa bắt đầu'}
                    </div>
                  </div>

                  <div className="pipeline-steps">
                    {steps.map((label, idx) => {
                      let stepState = 'pending'
                      if (hasResult) {
                        stepState = 'completed'
                      } else if (isBusy) {
                        if (idx < activeStep) stepState = 'completed'
                        else if (idx === activeStep) stepState = 'active'
                        else stepState = 'pending'
                      }

                      return (
                        <div key={idx} className={`pipe-step ${stepState}`}>
                          <div className="step-indicator">
                            {stepState === 'completed' ? (
                              <span className="dot-done">{ICON_CHECK}</span>
                            ) : stepState === 'active' ? (
                              <span className="dot-active" />
                            ) : (
                              <span className="dot-pending">{idx + 1}</span>
                            )}
                            {idx < steps.length - 1 && <span className="step-line" />}
                          </div>
                          <div className="step-body">
                            <div className="step-label">{label}</div>
                            {stepState === 'active' && (
                              <div className="step-subtext">Đang xử lý, vui lòng chờ...</div>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              </div>
            </details>
          </div>
        )}
      </div>
    </div>
  )
}
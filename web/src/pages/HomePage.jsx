import { useOutletContext } from 'react-router-dom'
import ExtractionPanel from '../components/ExtractionPanel.jsx'
import StageScreen from '../components/StageScreen.jsx'
import PdfPanel from '../components/PdfPanel.jsx'
import OriginalCvPreview from '../components/OriginalCvPreview.jsx'
import ProfileForm from '../components/profile/ProfileForm.jsx'
import { TABS, CONTACT_LABELS } from '../constants.js'

// Ghi chú khi ngôn ngữ xuất khác ngôn ngữ CV gốc mà máy chủ không dịch được chiều đó: bản PDF chỉ đổi nhãn, nội dung giữ nguyên
function langNoteFor(cv, pdfLang, translation) {
  const names = { vi: 'tiếng Việt', en: 'tiếng Anh' }
  const source = cv?.language === 'en' ? 'en' : 'vi'
  if (pdfLang === source) return ''
  const targets = translation?.available ? translation.targets || ['en'] : []
  if (targets.includes(pdfLang)) {
    return translation.online ? 'Nội dung được dịch bằng dịch vụ online (gửi ra ngoài máy chủ); bản dịch là bản nháp, cần đọc lại.' : ''
  }
  return `CV gốc ${names[source]} và máy chủ chưa dịch được sang ${names[pdfLang]}: bản này chỉ đổi nhãn và tiêu đề mục, nội dung vẫn là ${names[source]}.`
}

// Trang chính (/): cột trái nạp CV rồi chỉnh sửa nội dung; cột phải có 2 tab: bản PDF, CV gốc
export default function HomePage() {
  const {
    isExtracting, isBuildingPdf, queuePos, queueWhat, activeStep, stageLabels, cvData, originalName,
    project, position, pdfLang, elapsedSeconds, summary, error, structureErrors, violations,
    handleSubmitCv, handleReset, isBusy, activeTab, setActiveTab, handleTabKeyDown, pdfData, pdfStatus,
    handleBuildPdf, runId, keepContact, formatMode = 'template', reviewed, setReviewed,
    handleChangeLang, handleChangeKeepContact, handleCvChange, setProject, setPosition, photoUrl, rawPhotoUrl, setPhotoUrl,
    handlePhotoChange, isDirty, savedAt, handleSaveEdits, handleRevert, translation, isTranslating,
    translateReport, translateError,
  } = useOutletContext()

  const isHeaderFooterOnly = formatMode === 'header_footer'
  const hasOutput = Boolean(cvData) || (isHeaderFooterOnly && Boolean(pdfData))
  const showForm = Boolean(cvData) && !isHeaderFooterOnly && !isExtracting

  return (
    <main className="app-grid grid grid-cols-1 lg:grid-cols-2 gap-6 lg:gap-8 items-start">
      {/* Cột trái: Đọc CV ứng viên (Stateful Pipeline & Dashboard) */}
      <section className="col-left min-w-0 flex flex-col overflow-x-clip">
        <ExtractionPanel
          isExtracting={isExtracting}
          isBuildingPdf={isBuildingPdf}
          queuePos={queuePos}
          queueWhat={queueWhat || (isBuildingPdf ? 'dựng PDF' : 'đọc CV')}
          activeStep={activeStep}
          stageLabels={stageLabels}
          cvData={cvData}
          photoUrl={photoUrl}
          originalName={originalName}
          project={project}
          position={position}
          pdfLang={pdfLang}
          keepContact={keepContact}
          formatMode={formatMode}
          hasPdf={Boolean(pdfData)}
          elapsedSeconds={elapsedSeconds}
          summary={summary}
          error={error}
          structureErrors={structureErrors}
          violations={violations}
          onSubmitCv={handleSubmitCv}
          onReset={handleReset}
        >
          {/* Đọc xong: form chỉnh sửa nằm ngay cột trái, cột phải chỉ xem bản PDF / CV gốc */}
          {showForm && (
            <ProfileForm
              cv={cvData}
              onChangeCv={handleCvChange}
              project={project}
              onChangeProject={setProject}
              position={position}
              onChangePosition={setPosition}
              runId={runId}
              photoUrl={photoUrl}
              rawPhotoUrl={rawPhotoUrl}
              onChangePhoto={handlePhotoChange || setPhotoUrl}
              isDirty={isDirty}
              isSaving={isBuildingPdf}
              savedAt={savedAt}
              saveError={error}
              structureErrors={structureErrors}
              violations={violations}
              onSave={handleSaveEdits}
              onRevert={handleRevert}
              onViewPdf={activeTab !== 'pdf' ? () => setActiveTab('pdf') : undefined}
              translationAvailable={Boolean(translation?.available)}
              isTranslating={isTranslating}
              translateReport={translateReport}
              translateError={translateError}
              lang={pdfLang}
              onChangeLang={handleChangeLang}
            />
          )}
        </ExtractionPanel>
      </section>

      {/* Cột phải: Hồ sơ PDF & Các tab chức năng */}
      <section className="col-right min-w-0 flex flex-col lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto">
        <div className="lh-ph flex items-center justify-between h-10 mb-3">
          <h2 className="h">
            Hồ sơ PDF
          </h2>
        </div>

        {isBusy ? (
          <StageScreen
            busy={true}
            step={activeStep}
            queuePos={queuePos}
            queueWhat={queueWhat || (isBuildingPdf ? 'dựng PDF' : 'đọc CV')}
            labels={stageLabels}
          />
        ) : !hasOutput ? (
          <StageScreen busy={false} />
        ) : (
          <div>
            {/* Thanh chọn Tab: theo mẫu WAI-ARIA tabs, đổi tab bằng phím mũi tên */}
            <div
              className="tabs-header flex border-b border-line mb-4"
              role="tablist"
              aria-label="Các chế độ xem hồ sơ"
              onKeyDown={handleTabKeyDown}
            >
              {TABS.map((t) => (
                <button
                  key={t.id}
                  id={`tab-${t.id}`}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === t.id}
                  aria-controls="tab-panel"
                  tabIndex={activeTab === t.id ? 0 : -1}
                  className={`tab-btn px-4 py-2 bg-transparent border-b-2 text-md font-medium cursor-pointer transition-colors duration-200 outline-none focus-visible:outline-2 focus-visible:outline-navy ${
                    activeTab === t.id
                      ? 'active text-navy border-navy font-semibold'
                      : 'text-muted border-transparent hover:text-ink'
                  }`}
                  onClick={() => setActiveTab(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {/* Nội dung Tab */}
            <div id="tab-panel" role="tabpanel" aria-labelledby={`tab-${activeTab}`}>
              {activeTab === 'pdf' && (
                <PdfPanel
                  cv={cvData}
                  pdfData={pdfData}
                  structureErrors={structureErrors}
                  violations={violations}
                  status={pdfStatus}
                  isBuilding={isBuildingPdf}
                  onUpdatePdf={() => handleBuildPdf(cvData, runId, project, position, pdfLang, keepContact, formatMode)}
                  reviewed={reviewed}
                  setReviewed={setReviewed}
                  pdfLang={pdfLang}
                  onChangeLang={handleChangeLang}
                  isTranslating={isTranslating}
                  translateError={translateError}
                  langNote={isHeaderFooterOnly ? '' : langNoteFor(cvData, pdfLang, translation)}
                  keepContact={keepContact}
                  contactMissing={!isHeaderFooterOnly && !(cvData?.facts || []).some((f) => CONTACT_LABELS.includes(f.label))}
                  onChangeKeepContact={handleChangeKeepContact}
                />
              )}

              {activeTab === 'original' && (
                <OriginalCvPreview runId={runId} originalName={originalName} />
              )}
            </div>
          </div>
        )}
      </section>
    </main>
  )
}

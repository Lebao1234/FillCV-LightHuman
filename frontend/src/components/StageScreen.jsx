// Màn hình chờ hoặc trạng thái chưa có hồ sơ dạng khung trang A4
export default function StageScreen({
  busy = false,
  step = 0,
  queuePos = 0,
  queueWhat = 'đọc CV',
  labels = null,
}) {
  const defaultIdleSteps = [
    'Chọn file CV ở khung bên trái',
    'Nhập tên dự án và vị trí (nếu có)',
    'Xem bản PDF, sửa nếu cần, rồi tải về',
  ]

  const defaultBusySteps = [
    'Đọc CV gốc và trích xuất nội dung',
    'Bỏ thông tin liên hệ, chuẩn hoá theo mẫu',
    'Dựng PDF và kiểm tra chất lượng',
  ]

  const stepLabels = labels && labels.length > 0 ? labels : busy ? defaultBusySteps : defaultIdleSteps
  const currentLabel = stepLabels[Math.min(step, stepLabels.length - 1)] || ''

  if (busy) {
    return (
      <div className="lh-stage lh-busy" role="status" aria-live="polite" aria-label="Đang xử lý hồ sơ">
        <div className="lh-loader-wrap">
          <div className="lh-loader" aria-hidden="true">
            <svg className="lh-loader-ring" viewBox="0 0 120 120">
              <circle className="lh-loader-track" cx="60" cy="60" r="54" />
              <circle className="lh-loader-arc" cx="60" cy="60" r="54" />
            </svg>
            <div className="lh-loader-core">
              {/* Biểu tượng 3 lớp xếp chồng 3D co giãn */}
              <svg className="lh-loader-icon" viewBox="0 0 32 32" aria-hidden="true">
                <path
                  className="lh-layer lh-layer-3"
                  d="M16 15.5L6.5 20.2L16 24.9L25.5 20.2L16 15.5Z"
                />
                <path
                  className="lh-layer lh-layer-2"
                  d="M16 11.5L6.5 16.2L16 20.9L25.5 16.2L16 11.5Z"
                />
                <path
                  className="lh-layer lh-layer-1"
                  d="M16 7.5L6.5 12.2L16 16.9L25.5 12.2L16 7.5Z"
                />
              </svg>
            </div>
          </div>

          {queuePos > 0 ? (
            <div className="lh-loader-text">
              <h3>Đang chờ tới lượt {queueWhat}</h3>
              <p>
                Đang có nhiều hồ sơ được xử lý cùng lúc — hồ sơ này đứng thứ <b>{queuePos}</b> trong hàng.
                Hệ thống sẽ tự {queueWhat} khi tới lượt, bạn không cần bấm lại.
              </p>
            </div>
          ) : (
            <div className="lh-loader-text">
              <h3>Đang xử lý hồ sơ</h3>
              {currentLabel && <p className="lh-loader-step">{currentLabel}</p>}
              <span className="lh-loader-count">
                Bước {Math.min(step + 1, stepLabels.length)} / {stepLabels.length}
              </span>
            </div>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="lh-stage">
      <div className="lh-sheet">
        <div className="hd">
          <div className="r w-[30%]" />
          <div className="r w-[22%]" />
        </div>
        <div className="r ttl" />
        <div className="r acc" />
        <div className="r w-[70%]" />
        <div className="gap" />
        <div className="r w-[40%]" />
        <div className="r w-[96%]" />
        <div className="r w-[90%]" />
        <div className="r w-[94%]" />
        <div className="r w-[62%]" />
        <div className="gap" />
        <div className="r w-[46%]" />
        <div className="r w-[92%]" />
        <div className="r w-[88%]" />
        <div className="r w-[70%]" />
      </div>

      <div className="txt">
        {busy ? (
          queuePos > 0 ? (
            <>
              <h3>Đang chờ tới lượt {queueWhat}</h3>
              <p>
                Đang có nhiều hồ sơ được xử lý cùng lúc — hồ sơ này đứng thứ <b>{queuePos}</b> trong hàng.
                Hệ thống sẽ tự {queueWhat} khi tới lượt, bạn không cần bấm lại.
              </p>
            </>
          ) : (
            <>
              <h3>Đang làm hồ sơ</h3>
              <p>
                Bạn có thể theo dõi từng bước ở khung bên trái trong lúc chờ.
              </p>
            </>
          )
        ) : (
          <>
            <h3>Chưa có hồ sơ</h3>
            <p>
              Bản PDF theo mẫu Light Human sẽ hiện ở đây. Bạn có thể sửa nội dung và so với CV gốc trước khi tải về.
            </p>
          </>
        )}

        <div className="lh-steps">
          {stepLabels.map((lbl, idx) => {
            let cls = ''
            if (busy) {
              if (idx < step) cls = 'done'
              else if (idx === step) cls = 'on'
            }
            return (
              <div key={idx} className={cls}>
                {lbl}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

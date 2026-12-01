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

  return (
    <div className={`lh-stage ${busy ? 'lh-busy' : ''}`}>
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

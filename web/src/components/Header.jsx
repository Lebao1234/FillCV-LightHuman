// Header của trang web: hiển thị logo, tiêu đề chuẩn thương hiệu Light Human và điều hướng chức năng
export default function Header({ logoB64, companyName = 'Light Human' }) {

  return (
    <header className="lh-top flex flex-wrap items-center justify-between gap-4 pb-6 mb-6 border-b border-line sm:gap-3 print:hidden">
      <div className="flex items-center gap-4 min-w-0">
        {logoB64 ? (
          <img className="h-10 object-contain" src={`data:image/png;base64,${logoB64}`} alt={companyName} />
        ) : (
          <div className="font-bold text-xl text-navy">
            {companyName}
          </div>
        )}
        <div className="id flex items-center gap-4 min-w-0">
          <div className="sep w-px h-7 bg-line hidden sm:block" />
          <h1 className="name m-0 font-semibold text-ink text-lg tracking-[-0.01em]">
            Hồ sơ ứng viên
            <small className="block text-xs text-muted font-normal mt-0.5">
              Làm lại CV theo mẫu Light Human để gửi khách hàng
            </small>
          </h1>
        </div>
      </div>
    </header>
  )
}

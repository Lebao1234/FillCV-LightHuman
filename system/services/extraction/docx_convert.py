# Chuyển đổi file Word (.docx) sang PDF bằng LibreOffice headless để dùng chung luồng đọc/xem trước/header-footer.
import logging
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from infra.logging_setup import log_error, mask_filename, tag_error
from services.extraction.base import ExtractionError

log = logging.getLogger(__name__)

# Giới hạn số tiến trình LibreOffice chạy song song để tránh ngốn RAM trong container
_CONVERT_SEM = threading.Semaphore(2)


# Tìm đường dẫn thực thi LibreOffice trên hệ thống
def _find_soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


# Kiểm tra môi trường hiện tại đã cài LibreOffice chưa
def available() -> bool:
    return _find_soffice() is not None


# Chuyển bytes file .docx sang bytes PDF chuẩn bằng LibreOffice headless
def to_pdf(data: bytes, filename: str = "cv.docx", timeout: float = 30.0) -> bytes:
    """Chuyển nội dung .docx sang PDF; ném ExtractionError tiếng Việt nếu thiếu LibreOffice hoặc chuyển đổi lỗi."""
    soffice = _find_soffice()
    if not soffice:
        raise ExtractionError(
            "Máy chủ chưa cài LibreOffice để đọc trực tiếp file DOCX. "
            "Vui lòng xuất CV thành PDF hoặc ảnh rồi gửi lại."
        )
    if not data:
        raise ExtractionError("File DOCX rỗng hoặc không đọc được.")

    masked = mask_filename(filename)
    with tempfile.TemporaryDirectory(prefix="fillcv-docx-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        in_path = tmp_path / "input.docx"
        out_path = tmp_path / "input.pdf"
        profile_dir = tmp_path / "profile"
        profile_dir.mkdir(exist_ok=True)
        in_path.write_bytes(data)

        cmd = [
            soffice,
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nodefault",
            f"-env:UserInstallation={profile_dir.as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp_path),
            str(in_path),
        ]

        try:
            with _CONVERT_SEM:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
        except subprocess.TimeoutExpired as exc:
            err_id = log_error(log, "DOCX_CONVERT_TIMEOUT", "Chuyển DOCX quá thời gian (%s)", masked, exc_info=False)
            raise tag_error(
                ExtractionError("File DOCX xử lý quá lâu. Vui lòng xuất CV thành PDF rồi gửi lại."),
                "DOCX_CONVERT_TIMEOUT",
                err_id,
            ) from exc
        except OSError as exc:
            err_id = log_error(log, "DOCX_CONVERT_FAILED", "Không chạy được LibreOffice (%s)", masked)
            raise tag_error(
                ExtractionError("Không chuyển đổi được file DOCX sang PDF. Vui lòng xuất CV thành PDF rồi gửi lại."),
                "DOCX_CONVERT_FAILED",
                err_id,
            ) from exc

        if proc.returncode != 0 or not out_path.is_file():
            err_id = log_error(
                log,
                "DOCX_CONVERT_FAILED",
                "LibreOffice trả mã %s khi chuyển %s",
                proc.returncode,
                masked,
                exc_info=False,
            )
            raise tag_error(
                ExtractionError("File DOCX bị lỗi hoặc không đúng định dạng Word. Hãy thử mở và lưu lại thành PDF."),
                "DOCX_CONVERT_FAILED",
                err_id,
            )

        pdf_bytes = out_path.read_bytes()
        if not pdf_bytes.startswith(b"%PDF"):
            err_id = log_error(log, "DOCX_CONVERT_INVALID", "Đầu ra không phải PDF (%s)", masked, exc_info=False)
            raise tag_error(
                ExtractionError("Không tạo được bản PDF hợp lệ từ file DOCX. Hãy lưu thành PDF rồi gửi lại."),
                "DOCX_CONVERT_INVALID",
                err_id,
            )
        return pdf_bytes


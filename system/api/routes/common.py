# Tiện ích dùng chung cho các nhóm route API: giới hạn tần suất, đọc upload/JSON an toàn, phản hồi lỗi và chuyển DOCX -> PDF.
import asyncio
import json
import logging
import time
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse

from api.state import RunData
from infra import logging_setup, settings
from services.extraction import base as extraction
from services.extraction import docx_convert
from services.pdf import render

log = logging.getLogger("app")


# Đọc dữ liệu file tải lên theo từng chunk, dừng sớm nếu vượt giới hạn dung lượng
async def read_upload_limited(file_field, max_mb: int) -> bytes:
    """Đọc tối đa `max_mb` MB từ UploadFile để tránh đưa file quá lớn vào RAM."""
    limit = max_mb * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file_field.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ValueError(f"File vượt quá dung lượng cho phép ({max_mb} MB).")
        chunks.append(chunk)
    return b"".join(chunks)


# Tạo JSONResponse lỗi nội bộ 5xx/4xx chuẩn hoá (kèm mã lỗi cho giao diện)
def server_error(message: str, error_code: str, error_id: str, status_code: int = 500) -> JSONResponse:
    return JSONResponse({"error": message, "error_code": error_code, "error_id": error_id}, status_code=status_code)


# Đọc thân request phải là JSON object ({...}); sai cú pháp hoặc không phải object -> None
async def read_json_object(request: Request) -> dict | None:
    try:
        body = await request.json()
    except Exception:
        logging_setup.log_error(log, "REQUEST_JSON_INVALID", "Thân request JSON không hợp lệ ở %s",
                                request.url.path, exc_info=False, level=logging.WARNING)
        return None
    if not isinstance(body, dict):
        logging_setup.log_error(log, "REQUEST_JSON_NOT_OBJECT", "Thân request JSON không phải object ở %s",
                                request.url.path, exc_info=False, level=logging.WARNING)
        return None
    return body


# Câu báo lỗi dựng PDF an toàn cho người dùng (chỉ giữ nguyên thông điệp RenderError viết sẵn)
def render_message(exc: Exception, fallback: str) -> str:
    """Không trả str(exc) của lỗi bất kỳ: có thể chứa đường dẫn máy chủ hoặc nội dung hồ sơ."""
    return str(exc) if isinstance(exc, render.RenderError) else fallback


# Bộ đếm giới hạn tần suất theo IP (tránh spam / nghẽn hàng đợi xử lý nặng)
class RateLimiter:
    """Giới hạn tần suất yêu cầu theo địa chỉ IP trong cửa sổ trượt."""

    def __init__(self, max_requests: int = 15, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._history: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()

    # Kiểm tra IP có còn lượt trong cửa sổ hiện tại không
    async def is_allowed(self, ip: str) -> bool:
        now = time.monotonic()
        async with self._lock:
            timestamps = self._history.get(ip, [])
            valid_timestamps = [t for t in timestamps if now - t < self.window_seconds]
            if len(valid_timestamps) >= self.max_requests:
                self._history[ip] = valid_timestamps
                return False
            valid_timestamps.append(now)
            self._history[ip] = valid_timestamps
            if len(self._history) > 1000:
                self._history = {k: v for k, v in self._history.items() if v and now - v[-1] < self.window_seconds}
            return True


extract_rate_limiter = RateLimiter(max_requests=settings.extract_rate_limit_per_min(), window_seconds=60.0)
heavy_rate_limiter = RateLimiter(max_requests=settings.rate_limit_per_min(), window_seconds=60.0)


# Lấy địa chỉ IP thực của client (chỉ đọc proxy headers khi bật TRUSTED_PROXY_HEADERS=1)
def client_ip(request: Request) -> str:
    if settings.trusted_proxy_headers():
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        forwarded = (request.headers.get("x-forwarded-for") or "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# Lấy bytes PDF gốc của phiên (nếu là DOCX thì chuyển sang PDF một lần và lưu cache trên run)
def ensure_original_pdf(run: RunData) -> bytes | None:
    if run.original_pdf_bytes is not None:
        return run.original_pdf_bytes
    if not run.original_bytes:
        return None
    ext = Path(run.original_name).suffix.lower()
    if ext == ".pdf":
        return run.original_bytes
    if ext == ".docx" and docx_convert.available():
        try:
            run.original_pdf_bytes = docx_convert.to_pdf(run.original_bytes, run.original_name)
            return run.original_pdf_bytes
        except extraction.ExtractionError:
            return None
    return None


# Định dạng 1 sự kiện SSE từ tên sự kiện và payload dict
def sse_event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


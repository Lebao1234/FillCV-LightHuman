"""Cấu hình log cho app + render_worker, và tiện ích log an toàn (KHÔNG để PII của ứng viên lọt vào log).

- File log xoay vòng: data/logs/app.log (app) và data/logs/render_worker.log (tiến trình dựng PDF).
  Hai tiến trình ghi hai file riêng để không tranh nhau khi xoay vòng file trên Windows.
- Mỗi lần xử lý một CV có một `run_id` (8 ký tự). app.py truyền run_id sang render_worker.py qua argv
  -> tìm `[a1b2c3d4]` trong cả hai file là thấy toàn bộ một lượt xử lý.
- Thư mục log đổi bằng biến môi trường LOG_DIR (mặc định data/logs, đã nằm trong .gitignore).
- Lỗi và cảnh báo còn được ghi thêm vào file JSON (mỗi dòng một bản ghi): data/logs/app_errors.jsonl và
  render_worker_errors.jsonl. Lỗi ghi bằng `log_error()` có `error_code` (loại lỗi) và `error_id` (8 ký tự, duy nhất
  cho từng lần lỗi); API trả hai trường này trong JSON lỗi -> lấy mã người dùng báo, tìm trong file là thấy.
"""
import contextvars
import hashlib
import json
import logging
import os
import secrets
import threading
import uuid
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _ROOT.parent if (_ROOT.parent / "backend").exists() else _ROOT
DEFAULT_LOG_DIR = _REPO_ROOT / "data" / "logs"   # gốc dự án / data / logs
LOG_FILE_MAX_BYTES = int(os.getenv("LOG_MAX_BYTES") or 1_000_000)   # ~1 MB mỗi file
LOG_BACKUP_COUNT = int(os.getenv("LOG_BACKUP_COUNT") or 5)          # giữ app.log.1 … app.log.5
LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(run_id)s] %(name)s: %(message)s"
# Giờ trong log luôn là giờ Việt Nam: container Docker mặc định UTC -> lệch 7 tiếng so với máy chạy trực tiếp
LOG_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


# Formatter ghi giờ theo LOG_TZ, không phụ thuộc múi giờ của hệ điều hành
class _LocalTimeFormatter(logging.Formatter):
    # Định dạng thời điểm của bản ghi theo giờ Việt Nam
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        t = datetime.fromtimestamp(record.created, LOG_TZ)
        return t.strftime(datefmt) if datefmt else f"{t:%Y-%m-%d %H:%M:%S},{int(record.msecs):03d}"

_run_id: contextvars.ContextVar[str] = contextvars.ContextVar("run_id", default="-")


# ---------------------------------------------------------------------------
# run_id
# ---------------------------------------------------------------------------

# Tạo mã cho một lượt xử lý CV (128-bit ngẫu nhiên, chống đoán ID phiên)
def new_run_id() -> str:
    """Mã ngẫu nhiên 32 ký tự hex (128-bit) cho một lượt xử lý CV."""
    return secrets.token_hex(16)


# Gắn run_id cho các dòng log tiếp theo
def set_run_id(run_id: str | None) -> None:
    """Gắn run_id cho mọi dòng log tiếp theo trong luồng/lượt chạy hiện tại."""
    _run_id.set(run_id or "-")


# Lấy run_id hiện tại
def get_run_id() -> str:
    return _run_id.get()


# Filter gắn run_id vào từng dòng log
class _RunIdFilter(logging.Filter):
    # Gắn run_id vào bản ghi log
    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = _run_id.get()
        return True


# ---------------------------------------------------------------------------
# Cấu hình
# ---------------------------------------------------------------------------

# Thư mục log (LOG_DIR hoặc mặc định)
def log_dir() -> Path:
    return Path(os.getenv("LOG_DIR") or DEFAULT_LOG_DIR)


_config_lock = threading.Lock()


# Gắn handler file log xoay vòng (chỉ 1 lần mỗi file)
def setup_logging(filename: str = "app.log", level: int = logging.INFO) -> Path:
    """Gắn handler ghi file xoay vòng vào root logger. Gọi nhiều lần vẫn chỉ gắn 1 handler cho mỗi file.

    Có khoá: nhiều phiên Streamlit (nhiều luồng) mở cùng lúc đều gọi hàm này — không khoá thì cả hai cùng thấy
    "chưa có handler" và cùng thêm, làm mỗi dòng log bị ghi 2 lần (phát hiện khi kiểm thử tải).
    """
    path = log_dir() / filename
    root = logging.getLogger()
    with _config_lock:
        for h in root.handlers:
            if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == path.resolve():
                return path
        path.parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(path, maxBytes=LOG_FILE_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8")
        h.setFormatter(_LocalTimeFormatter(LOG_FORMAT))
        h.addFilter(_RunIdFilter())
        root.addHandler(h)
        # File JSON riêng cho cảnh báo + lỗi: máy đọc được, lọc theo error_code / error_id / run_id
        j = RotatingFileHandler(error_log_path(filename), maxBytes=LOG_FILE_MAX_BYTES, backupCount=LOG_BACKUP_COUNT,
                                encoding="utf-8")
        j.setLevel(logging.WARNING)
        j.setFormatter(_JsonErrorFormatter())
        j.addFilter(_RunIdFilter())
        root.addHandler(j)
        if root.level == logging.NOTSET or root.level > level:
            root.setLevel(level)
    return path


# ---------------------------------------------------------------------------
# Log lỗi có mã nhận biết + file JSON
# ---------------------------------------------------------------------------

# Đường dẫn file JSON lỗi đi kèm một file log ("app.log" -> "app_errors.jsonl")
def error_log_path(filename: str = "app.log") -> Path:
    return log_dir() / f"{Path(filename).stem}_errors.jsonl"


# Formatter ghi mỗi cảnh báo/lỗi thành MỘT dòng JSON
class _JsonErrorFormatter(logging.Formatter):
    # Đổi bản ghi log thành chuỗi JSON (giờ Việt Nam, kèm mã lỗi và vết gọi nếu có)
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": datetime.fromtimestamp(record.created, LOG_TZ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "run_id": getattr(record, "run_id", "-"),
            "error_code": getattr(record, "error_code", None),
            "error_id": getattr(record, "error_id", None),
            "logger": record.name,
            "where": f"{record.module}.{record.funcName}:{record.lineno}",
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            data["exception"] = record.exc_info[0].__name__
            data["traceback"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


# Ghi một lỗi có mã nhận biết; trả error_id để đưa vào JSON trả về cho giao diện
def log_error(logger: logging.Logger, code: str, message: str, *args, exc_info: bool = True,
              level: int = logging.ERROR) -> str:
    """`code`: loại lỗi viết HOA cố định (vd "PDF_BUILD_FAILED") — dùng để lọc/đếm. `error_id`: mã riêng của lần lỗi này.
    Dòng log bắt đầu bằng "[CODE#error_id]". Gọi trong khối `except` thì kèm vết gọi (đặt exc_info=False khi thông điệp
    của ngoại lệ có thể chứa nội dung CV, vd ValidationError của pydantic). KHÔNG đưa nội dung CV/tên file vào message."""
    error_id = uuid.uuid4().hex[:8]
    logger.log(level, f"[{code}#{error_id}] {message}", *args, exc_info=exc_info, stacklevel=2,
               extra={"error_code": code, "error_id": error_id})
    return error_id


# Gắn mã lỗi vào ngoại lệ để tầng API đưa vào JSON trả về
def tag_error(exc: Exception, code: str, error_id: str) -> Exception:
    exc.error_code, exc.error_id = code, error_id
    return exc


# ---------------------------------------------------------------------------
# Log an toàn
# ---------------------------------------------------------------------------

# Che tên file khi ghi log
def mask_filename(filename: str) -> str:
    """Mô tả file trong log mà không lộ tên (S6). Tên file CV thường chính là họ tên ứng viên.

    'Nguyễn Văn A.pdf' -> 'pdf#1a2b3c4d' (đuôi file + 8 ký tự đầu sha256 của tên).
    Cùng một tên luôn ra cùng mã -> vẫn lần theo được một file qua nhiều dòng log.
    """
    ext = Path(filename or "").suffix.lower().lstrip(".") or "khong-duoi"
    digest = hashlib.sha256((filename or "").encode("utf-8")).hexdigest()[:8]
    return f"{ext}#{digest}"

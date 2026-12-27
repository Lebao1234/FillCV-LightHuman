# Gói infra/: hạ tầng dùng chung — cấu hình (settings), design tokens, log, lưu trữ file.
"""Cấu hình dùng chung — một chỗ đọc cho các giá trị trước đây viết cứng rải rác nhiều file.

- Thông tin công ty:  config/company.toml (A4)        -> company(), company_phone_digits()
- Đuôi file hỗ trợ:   CV_EXTENSIONS, IMAGE_EXTENSIONS (A5)
- Đường dẫn/timeout:  biến môi trường, mặc định giữ nguyên hành vi cũ
- Bộ trích xuất CV:   CV_EXTRACTOR -> extractor_name() ("hybrid" = luật + AI bên ngoài, chỉ dùng thử; xem ai_*())
- Mọi giá trị có mặc định ở đây; ghi đè bằng BIẾN MÔI TRƯỜNG của hệ điều hành (dự án không dùng file .env).

Không import Streamlit hay module nặng ở đây để mọi nơi (kể cả render_worker) dùng được.
"""
import os
import re
import tomllib
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent   # gốc mã nguồn backend (backend/)
REPO_ROOT = PROJECT_ROOT.parent if (PROJECT_ROOT.parent / "backend").exists() else PROJECT_ROOT


# Đọc đường dẫn từ biến môi trường
def _env_path(name: str, default: Path) -> Path:
    """Đường dẫn từ biến môi trường (tương đối thì tính từ thư mục dự án); trống -> mặc định."""
    value = os.getenv(name, "").strip()
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else REPO_ROOT / p


# Đọc số nguyên dương từ biến môi trường
def _env_int(name: str, default: int) -> int:
    try:
        num = int(os.getenv(name, ""))
        return num if num > 0 else default
    except ValueError:
        return default


# Đọc số nguyên không âm từ biến môi trường (cho phép 0)
def _env_nonneg_int(name: str, default: int) -> int:
    try:
        num = int(os.getenv(name, ""))
        return num if num >= 0 else default
    except ValueError:
        return default


# Đọc danh sách chuỗi phân cách bằng dấu phẩy từ biến môi trường
def _env_list(name: str, default: tuple[str, ...] = ()) -> list[str]:
    raw = os.getenv(name, "").strip()
    return [item.strip() for item in raw.split(",") if item.strip()] if raw else list(default)


# Địa chỉ bind của server API
def host() -> str:
    """Địa chỉ bind HTTP server. HOST; mặc định 127.0.0.1."""
    return os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"


# Cổng HTTP của server API
def port() -> int:
    """Cổng HTTP server. PORT; mặc định 8000."""
    return _env_int("PORT", 8000)


# Danh sách origin CORS hợp lệ (trống = chỉ cho phép cùng origin)
def cors_origins() -> list[str]:
    """Danh sách origin được phép gọi CORS. CORS_ORIGINS (phân cách bằng dấu phẩy); mặc định trống (same-origin)."""
    return _env_list("CORS_ORIGINS")


# Có tin cậy header X-Real-IP / X-Forwarded-For từ reverse proxy (nginx) không
def trusted_proxy_headers() -> bool:
    """TRUSTED_PROXY_HEADERS=1 khi chạy sau nginx/reverse proxy để lấy đúng IP thật của client."""
    return os.getenv("TRUSTED_PROXY_HEADERS", "0").strip().lower() in {"1", "true", "yes", "on"}


# Giới hạn bộ nhớ phiên RunStore trong RAM
def max_runs() -> int:
    """Số phiên tối đa lưu trong RAM. MAX_RUNS; mặc định 100."""
    return _env_int("MAX_RUNS", 100)


# Thời gian sống của một phiên trong RAM (phút)
def run_ttl_minutes() -> int:
    """Số phút giữ phiên trong RAM khi không truy cập. RUN_TTL_MINUTES; mặc định 120."""
    return _env_int("RUN_TTL_MINUTES", 120)


# Dung lượng RAM tối đa cho RunStore (MB)
def run_store_max_mb() -> int:
    """Tổng dung lượng tối đa của dữ liệu phiên trong RAM (MB). RUN_STORE_MAX_MB; mặc định 512."""
    return _env_int("RUN_STORE_MAX_MB", 512)


# Số trang ảnh PNG tối đa giữ trong cache xem trước
def preview_cache_max() -> int:
    """Số trang ảnh xem trước PDF tối đa trong RAM. PREVIEW_CACHE_MAX; mặc định 64."""
    return _env_int("PREVIEW_CACHE_MAX", 64)


# Giới hạn tần suất gửi CV trích xuất / phút / IP
def extract_rate_limit_per_min() -> int:
    """Số lượt trích xuất CV tối đa mỗi phút trên một IP. EXTRACT_RATE_LIMIT_PER_MIN; mặc định 15."""
    return _env_int("EXTRACT_RATE_LIMIT_PER_MIN", 15)


# Giới hạn tần suất các endpoint xử lý nặng khác / phút / IP
def rate_limit_per_min() -> int:
    """Số lượt gọi tối đa mỗi phút cho các endpoint dựng PDF / dịch / cắt ảnh. RATE_LIMIT_PER_MIN; mặc định 30."""
    return _env_int("RATE_LIMIT_PER_MIN", 30)


# Thư mục lưu log
def log_dir() -> Path:
    """Thư mục ghi log ứng dụng. LOG_DIR; mặc định data/logs ở gốc dự án."""
    return _env_path("LOG_DIR", REPO_ROOT / "data" / "logs")


# Số ngày giữ PDF/JSON đã xuất (0 = không tự xoá)
def output_retention_days() -> int:
    """Số ngày lưu trữ bản sao PDF/JSON trong OUTPUT_DIR. OUTPUT_RETENTION_DAYS; mặc định 30."""
    return _env_nonneg_int("OUTPUT_RETENTION_DAYS", 30)


# ---------------------------------------------------------------------------
# Đuôi file (A5) — trước đây lặp ở app.py, extract.py, render.py
# ---------------------------------------------------------------------------
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg")              # ảnh chân dung / CV dạng ảnh
CV_EXTENSIONS = (".pdf", *IMAGE_EXTENSIONS, ".docx")            # CV gốc được chấp nhận


# Đuôi file cho st.file_uploader
def uploader_types(exts: tuple[str, ...]) -> list[str]:
    """('.pdf', '.png') -> ['pdf', 'png'] cho st.file_uploader(type=...)."""
    return [d.lstrip(".") for d in exts]


# ---------------------------------------------------------------------------
# Đường dẫn & thời gian chờ (biến môi trường, mặc định = hành vi cũ)
# ---------------------------------------------------------------------------
# Thư mục lưu PDF đã xuất
def output_dir() -> Path:
    """Nơi lưu bản sao PDF đã xuất. Biến môi trường OUTPUT_DIR; mặc định data/output ở gốc dự án."""
    return _env_path("OUTPUT_DIR", REPO_ROOT / "data" / "output")


# Logo dùng trong PDF
def logo_pdf() -> Path:
    """Logo in trong PDF (đã cắt sát viền). Biến môi trường LOGO_PATH; mặc định assets/logo.png."""
    return _env_path("LOGO_PATH", PROJECT_ROOT / "assets" / "logo.png")


# Logo cho header web app
def logo_header() -> Path:
    """Logo gốc cho header web app. LOGO_HEADER_PATH; mặc định Logo.png, không có thì dùng logo PDF."""
    p = _env_path("LOGO_HEADER_PATH", PROJECT_ROOT / "Logo.png")
    return p if p.exists() else logo_pdf()


# Hạn giây cho một lần Chromium dựng PDF
def render_timeout() -> int:
    """Số giây tối đa cho một lần Chromium dựng PDF. RENDER_TIMEOUT; mặc định 120."""
    return _env_int("RENDER_TIMEOUT", 120)


# Số lượt dựng PDF chạy cùng lúc
def render_max_concurrent() -> int:
    """Số lượt dựng PDF được chạy CÙNG LÚC trên toàn app (mọi người dùng). RENDER_MAX_CONCURRENT; mặc định 2.

    Mỗi lượt là 1 tiến trình Python + Chromium (~300–400 MB). Kiểm thử tải cho thấy không giới hạn thì nhiều người
    dựng cùng lúc làm cạn RAM -> mọi lượt chậm 10–30 lần. Người thứ 3 trở đi xếp hàng chờ.
    """
    return _env_int("RENDER_MAX_CONCURRENT", 2)


# Hạn giây chờ tới lượt dựng PDF
def render_queue_timeout() -> int:
    """Số giây tối đa một người chờ tới lượt dựng PDF. RENDER_QUEUE_TIMEOUT; mặc định 300."""
    return _env_int("RENDER_QUEUE_TIMEOUT", 300)


# Số lượt đọc CV chạy cùng lúc
def extract_max_concurrent() -> int:
    """Số lượt trích xuất CV chạy CÙNG LÚC trên toàn app. EXTRACT_MAX_CONCURRENT; mặc định 2.

    Đọc PDF theo luật nhẹ (< 1 giây), nhưng giới hạn sẵn để sau này thêm OCR (tốn CPU/RAM) không làm treo máy.
    """
    return _env_int("EXTRACT_MAX_CONCURRENT", 2)


# Hạn giây chờ tới lượt đọc CV
def extract_queue_timeout() -> int:
    """Số giây tối đa một người chờ tới lượt đọc CV. EXTRACT_QUEUE_TIMEOUT; mặc định 300."""
    return _env_int("EXTRACT_QUEUE_TIMEOUT", 300)


# Số trang PDF tối đa được đọc tự động / xem trước
def max_cv_pages() -> int:
    """Số trang tối đa của CV PDF được đọc tự động và xem trước. MAX_CV_PAGES; mặc định 20.

    CV dài hơn -> chuyển khung nhập tay, tab CV gốc chỉ vẽ các trang đầu (PDF hàng trăm trang giữ lượt đọc rất lâu).
    """
    return _env_int("MAX_CV_PAGES", 20)


# Bật/tắt nhận dạng chữ (OCR) cho CV dạng ảnh và PDF scan
def ocr_enabled() -> bool:
    """OCR_ENABLED=0 để tắt hẳn OCR (CV ảnh/PDF scan chuyển khung nhập tay). Mặc định bật; máy chủ không cài
    Tesseract thì tự coi như không có OCR."""
    return os.getenv("OCR_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


# Ngôn ngữ nhận dạng của Tesseract
def ocr_langs() -> str:
    """Mã ngôn ngữ Tesseract nối bằng dấu +. OCR_LANGS; mặc định "vie" (cần gói vie; gói eng để đọc lại CV tiếng Anh).
    Không đặt "vie+eng": đo trên CV thật, trộn hai ngôn ngữ làm mất dấu nhiều chữ Việt (đúng 95% so với 99%)."""
    return os.getenv("OCR_LANGS", "vie").strip() or "vie"


# Thời gian tối đa nhận dạng một trang
def ocr_timeout() -> int:
    """Số giây tối đa cho Tesseract đọc MỘT trang (quá hạn -> bỏ, chuyển nhập tay). OCR_TIMEOUT; mặc định 60."""
    return _env_int("OCR_TIMEOUT", 60)


# Thời gian tối đa VietOCR đọc lại một trang (riêng, không chung với Tesseract)
def ocr_line_timeout() -> int:
    """Số giây tối đa cho VietOCR đọc lại chữ MỘT trang, tính từ lúc Tesseract xong — quá hạn thì các đoạn còn lại
    giữ chữ của Tesseract. OCR_LINE_TIMEOUT; mặc định 60."""
    return _env_int("OCR_LINE_TIMEOUT", 60)


# Độ tin cậy trung bình tối thiểu để nhận kết quả OCR
def ocr_min_confidence() -> int:
    """Độ tin cậy trung bình của Tesseract (0-100) thấp hơn mức này -> coi ảnh quá khó đọc, chuyển nhập tay.
    OCR_MIN_CONFIDENCE; mặc định 50."""
    return _env_int("OCR_MIN_CONFIDENCE", 50)


# Bật/tắt đọc lại chữ từng dòng bằng VietOCR sau Tesseract
def ocr_line_model_enabled() -> bool:
    """OCR_LINE_MODEL=0 để tắt (chỉ dùng chữ của Tesseract). Mặc định bật khi có mô hình ở OCR_LINE_MODEL_DIR."""
    return os.getenv("OCR_LINE_MODEL", "1").strip().lower() not in {"0", "false", "no", "off"}


# Thư mục mô hình VietOCR đã chuyển đổi (cnn.onnx, transformer.npz, vocab.json)
def ocr_line_model_dir() -> Path:
    """OCR_LINE_MODEL_DIR; mặc định data/models/vietocr. Tạo bằng scripts/convert_vietocr.py.
    Không có thư mục / thiếu onnxruntime thì tự tắt, app chỉ dùng Tesseract như trước."""
    return _env_path("OCR_LINE_MODEL_DIR", REPO_ROOT / "data" / "models" / "vietocr")


# Số luồng CPU cho phần CNN của VietOCR (onnxruntime)
def ocr_line_threads() -> int:
    """OCR_LINE_THREADS; mặc định 2 (bằng số CPU cấp cho container app). Đặt nhiều hơn số CPU thật thì các luồng
    tranh nhau và chậm hẳn (đo: 6 luồng trên 2 CPU chậm gấp ~4 lần)."""
    return max(1, _env_int("OCR_LINE_THREADS", 2))


# Bộ trích xuất CV đang dùng (services/extraction/base.BACKENDS)
def extractor_name() -> str:
    """Tên bộ trích xuất CV. CV_EXTRACTOR (biến môi trường); mặc định "rules" (đọc PDF theo luật).
    "manual" = luôn dựng khung trống để nhập tay. "hybrid" = luật + AI bên ngoài rà soát cuối và trả lệnh sửa nhỏ (chỉ dùng thử,
    gửi chữ CV đã che tên/liên hệ ra ngoài — xem docs/data-privacy-policy.md)."""
    return os.getenv("CV_EXTRACTOR", "").strip().lower() or "rules"


# Dịch nội dung CV: bật/tắt
def translator_name() -> str:
    """Bật/tắt dịch nội dung CV. CV_TRANSLATOR; mặc định "nmt" (bật; bộ dịch chọn bằng TRANSLATE_ENGINE).
    "none" = tắt hẳn, giao diện ẩn nút dịch."""
    return os.getenv("CV_TRANSLATOR", "").strip().lower() or "nmt"


# Bộ dịch nội dung CV: dịch máy trên máy chủ hay AI bên ngoài
def translate_engine() -> str:
    """TRANSLATE_ENGINE: "mt" (mặc định) = dịch máy EnViT5 chạy trên máy chủ; "ai" = gửi các đoạn cần dịch (đã che tên và
    liên hệ) tới dịch vụ AI theo các biến AI_* — AI lỗi thì quay về EnViT5 nếu có. "ai" chỉ dùng thử ở máy local; bật trên
    VPS cần duyệt riêng (docs/data-privacy-policy.md)."""
    val = os.getenv("TRANSLATE_ENGINE", "").strip().lower()
    return val if val in {"ai", "mt"} else "mt"


# Thư mục mô hình dịch hai chiều EnViT5 (bộ dịch máy duy nhất)
def translate_t5_model_dir() -> Path | None:
    """Thư mục mô hình EnViT5 (VietAI/envit5-translation, OpenRAIL) đã chuyển sang CTranslate2 (model.bin + spiece.model):
    một mô hình dịch cả hai chiều. TRANSLATE_T5_MODEL_DIR; mặc định data/models/envit5. Đặt "off" để tắt dịch máy."""
    if os.getenv("TRANSLATE_T5_MODEL_DIR", "").strip().lower() in {"off", "none", "0"}:
        return None
    return _env_path("TRANSLATE_T5_MODEL_DIR", REPO_ROOT / "data" / "models" / "envit5")


# Nạp sẵn mô hình dịch khi khởi động
def translate_preload() -> bool:
    """Nạp mô hình dịch ngay khi app khởi động (nền) để lần dịch đầu không phải chờ nạp. TRANSLATE_PRELOAD=0 để tắt
    (tiết kiệm RAM nếu hiếm khi dùng)."""
    return os.getenv("TRANSLATE_PRELOAD", "1").strip().lower() not in {"0", "false", "no", "off"}


# Số lượt dịch chạy cùng lúc
def translate_max_concurrent() -> int:
    """Số lượt dịch CV chạy CÙNG LÚC trên toàn app. TRANSLATE_MAX_CONCURRENT; mặc định 1 (mô hình nạp một lần, tốn CPU)."""
    return _env_int("TRANSLATE_MAX_CONCURRENT", 1)


# Hạn giây chờ tới lượt dịch
def translate_queue_timeout() -> int:
    """Số giây tối đa một người chờ tới lượt dịch. TRANSLATE_QUEUE_TIMEOUT; mặc định 120."""
    return _env_int("TRANSLATE_QUEUE_TIMEOUT", 120)


# Số luồng CPU cho một lượt dịch
def translate_threads() -> int:
    """Số luồng CPU của bộ dịch. TRANSLATE_THREADS; mặc định 2 (chừa CPU cho Chromium dựng PDF)."""
    return _env_int("TRANSLATE_THREADS", 2)


# S7: dung lượng tối đa của file tải lên (MB). Phải khớp server.maxUploadSize trong .streamlit/config.toml.
MAX_UPLOAD_MB = _env_int("MAX_UPLOAD_MB", 20)


# ---------------------------------------------------------------------------
# Thông tin công ty (A4)
# ---------------------------------------------------------------------------
# Đường dẫn file cấu hình công ty
def _company_file() -> Path:
    return _env_path("COMPANY_CONFIG", PROJECT_ROOT / "config" / "company.toml")


# Đọc file TOML công ty (cache)
@lru_cache(maxsize=4)
def _read_company(path: str) -> dict:
    return tomllib.loads(Path(path).read_text(encoding="utf-8"))


# Thông tin công ty từ config/company.toml
def company() -> dict:
    """{'company': {...}, 'pdf': {...}} từ config/company.toml (đọc 1 lần, có cache)."""
    return _read_company(str(_company_file()))


# SĐT công ty chỉ gồm chữ số
def company_phone_digits() -> str:
    """Chỉ chữ số: '028 3842 5188' -> '02838425188' (dùng cho danh sách được phép của bộ lọc PII)."""
    return re.sub(r"\D", "", company()["company"]["phone"])


# Khoá API của dịch vụ AI (chỉ dùng khi CV_EXTRACTOR=hybrid)
def ai_api_key() -> str:
    """AI_API_KEY (hoặc OPENROUTER_API_KEY). Trống -> bộ "hybrid" chỉ chạy phần luật. KHÔNG ghi khoá vào repo hay log."""
    return (os.getenv("AI_API_KEY") or os.getenv("OPENROUTER_API_KEY") or "").strip()


# Số token tối đa AI được trả lời (Workers AI mặc định chỉ 256 -> mô hình có bước suy luận bị cắt trước khi kịp trả JSON)
def ai_max_tokens() -> int:
    """AI_MAX_TOKENS; mặc định 8192."""
    return _env_int("AI_MAX_TOKENS", 8192)


# Mức suy luận của mô hình có bước suy luận (gpt-oss...): thấp -> nhanh, ít token nhưng hay đếm lệch chỉ số
def ai_reasoning_effort() -> str:
    """AI_REASONING_EFFORT: low | medium | high; mặc định "medium" (đo trên CV thật: low bỏ sót chức danh, đếm lệch
    dòng khi nối). Đặt "none" để không gửi trường này (mô hình không hỗ trợ)."""
    val = os.getenv("AI_REASONING_EFFORT", "").strip().lower() or "medium"
    return "" if val == "none" else val


# Tên mô hình AI (OpenRouter hoặc Cloudflare Workers AI dạng @cf/...)
def ai_model() -> str:
    """AI_MODEL; mặc định google/gemma-4-31b-it:free (gói free: nhà cung cấp có thể lưu dữ liệu — chỉ để thử)."""
    return os.getenv("AI_MODEL", "").strip() or "google/gemma-4-31b-it:free"


# Địa chỉ API tương thích OpenAI chat completions
def ai_base_url() -> str:
    """AI_BASE_URL; mặc định https://openrouter.ai/api/v1."""
    return (os.getenv("AI_BASE_URL", "").strip() or "https://openrouter.ai/api/v1").rstrip("/")


# Thời gian chờ tối đa một lần gọi AI (giây)
def ai_timeout() -> int:
    """AI_TIMEOUT; mặc định 180 giây (tổng cho một lượt gọi, kể cả chờ tới lượt). Quá giờ -> giữ kết quả bộ luật."""
    return _env_int("AI_TIMEOUT", 180)


# Số lượt gọi AI cùng lúc
def ai_max_concurrent() -> int:
    """AI_MAX_CONCURRENT; mặc định 1 (gói free giới hạn số yêu cầu mỗi phút)."""
    return max(1, _env_int("AI_MAX_CONCURRENT", 1))

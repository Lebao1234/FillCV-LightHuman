# Các endpoint hệ thống: kiểm tra sức khoẻ (/health) và cấu hình giao diện (/api/config).
import base64
import importlib.util
import io
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse

from api.routes.common import log
from core import pipeline
from infra import logging_setup, settings
from services.extraction.rules.ocr import tesseract as ocr
from services.pdf import labels, render
from services.translation import nmt


# Kiểm tra thư mục có quyền ghi được hay không (dùng cho /health)
def _dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".health_probe"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


# Kiểm tra sức khoẻ của ứng dụng và các thành phần phụ thuộc
async def health(request: Request) -> JSONResponse:
    """Kiểm tra server, quyền ghi OUTPUT_DIR/LOG_DIR và sự sẵn sàng của Playwright/OCR/NMT."""
    output_ok = _dir_writable(settings.output_dir())
    logs_ok = _dir_writable(logging_setup.log_dir())
    playwright_ok = importlib.util.find_spec("playwright") is not None
    checks_info = {
        "output_writable": output_ok,
        "logs_writable": logs_ok,
        "playwright_ready": playwright_ok,
        "ocr_ready": ocr.available(),
        "translation_ready": nmt.is_available(),
    }
    healthy = output_ok and logs_ok and playwright_ok
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks_info},
        status_code=200 if healthy else 503,
    )


# Lấy cấu hình khởi tạo cho client
async def get_config(request: Request) -> JSONResponse:
    """Trả về các thông số cấu hình và logo header dạng base64."""
    try:
        buf = io.BytesIO()
        cropped = render.crop_logo(settings.logo_header(), 640)
        cropped.save(buf, "PNG", optimize=True)
        logo_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        logging_setup.log_error(log, "CONFIG_LOGO_FAILED", "Không tạo được logo header base64")
        logo_b64 = ""

    return JSONResponse({
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "allowed_extensions": list(settings.CV_EXTENSIONS),
        "image_extensions": list(settings.IMAGE_EXTENSIONS),
        "pdf_languages": dict(labels.PDF_LANGS),
        "logo_header_b64": logo_b64,
        "default_stage_labels": pipeline.stage_labels(),
        "translation": {
            "available": nmt.is_available(),
            "source": "vi",
            "target": "en",
            "engine": nmt.engine_name() if nmt.is_available() else "",
            "targets": list(nmt.supported_targets()),
            "online": nmt.is_online() if nmt.is_available() else False,
        },
    })


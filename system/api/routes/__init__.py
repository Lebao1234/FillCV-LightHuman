# Gói api/routes/: gom các nhóm route API theo chức năng (system, cv, pdf, preview, photo) nhưng giữ nguyên giao diện gọi từ api.server.
from api.routes.common import RateLimiter
from api.routes.common import render_message as _render_message
from api.routes.cv import extract_cv, translate_cv, validate_cv
from api.routes.pdf import apply_header_footer, build_pdf, download_pdf, get_pdf_status
from api.routes.photo import crop_photo, delete_photo, preview_photo, preview_raw_photo
from api.routes.preview import (
    preview_original_file,
    preview_original_info,
    preview_original_page,
    preview_pdf_info,
    preview_pdf_page,
)
from api.routes.system import get_config, health
from core import pdf_status  # giữ tương thích monkeypatch routes.pdf_status trong test

__all__ = [
    "RateLimiter",
    "_render_message",
    "apply_header_footer",
    "build_pdf",
    "crop_photo",
    "delete_photo",
    "download_pdf",
    "extract_cv",
    "get_config",
    "get_pdf_status",
    "health",
    "pdf_status",
    "preview_original_file",
    "preview_original_info",
    "preview_original_page",
    "preview_pdf_info",
    "preview_pdf_page",
    "preview_photo",
    "preview_raw_photo",
    "translate_cv",
    "validate_cv",
]


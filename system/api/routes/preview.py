# Các endpoint xem trước CV gốc (PDF/DOCX/ảnh) và bản PDF đã dựng.
import asyncio
from collections import OrderedDict
import hashlib
import logging
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from api.routes.common import ensure_original_pdf, log, server_error
from api.state import run_store
from infra import logging_setup, settings

# Cache ảnh xem trước PDF (hash sha256 + page -> bytes png)
_preview_cache: OrderedDict[tuple[str, int], bytes] = OrderedDict()
_preview_cache_lock = asyncio.Lock()


# Lưu ảnh render trang PDF vào cache LRU
def _cache_preview(pdf_hash: str, page: int, png_bytes: bytes) -> None:
    max_items = settings.preview_cache_max()
    key = (pdf_hash, page)
    _preview_cache[key] = png_bytes
    _preview_cache.move_to_end(key)
    while len(_preview_cache) > max_items:
        _preview_cache.popitem(last=False)


# Trả nguyên bản file PDF gốc để xem trực tiếp trên trình duyệt
async def preview_original_file(request: Request) -> Response:
    """Trả về nguyên bản file PDF gốc với Content-Disposition inline."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.original_bytes:
        return JSONResponse({"error": "Không tìm thấy phiên xử lý hoặc file gốc."}, status_code=404)

    pdf_bytes = ensure_original_pdf(run)
    if not pdf_bytes:
        return JSONResponse({"error": "Chỉ hỗ trợ xem trực tiếp file PDF gốc (hoặc DOCX đã chuyển đổi)."}, status_code=400)

    return Response(
        pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="cv-goc.pdf"'},
    )


# Xem trước hình ảnh một trang của file CV gốc
async def preview_original_page(request: Request) -> Response:
    """Trả về hình ảnh PNG của trang thứ {page} của CV gốc."""
    run_id = request.path_params.get("run_id", "")
    try:
        page_num = int(request.path_params.get("page", 1))
    except ValueError:
        return JSONResponse({"error": "Số trang không hợp lệ."}, status_code=400)

    run = run_store.get(run_id)
    if not run or not run.original_bytes:
        return JSONResponse({"error": "Không tìm thấy phiên xử lý hoặc file gốc."}, status_code=404)

    ext = Path(run.original_name).suffix.lower()
    if ext in settings.IMAGE_EXTENSIONS:
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        return Response(run.original_bytes, media_type=mime)

    pdf_bytes = ensure_original_pdf(run)
    if not pdf_bytes:
        return JSONResponse({"error": "File DOCX: không xem trước được, hãy mở file gốc để đối chiếu."}, status_code=400)

    try:
        import pymupdf as fitz
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            if page_num < 1 or page_num > doc.page_count:
                return JSONResponse({"error": "Trang xem trước không tồn tại."}, status_code=404)
            pix = doc[page_num - 1].get_pixmap(dpi=110)
            png_bytes = pix.tobytes("png")
        return Response(png_bytes, media_type="image/png")
    except Exception:
        error_id = logging_setup.log_error(log, "PREVIEW_ORIGINAL_FAILED", "Không xem trước được file gốc %s",
                                           logging_setup.mask_filename(run.original_name))
        return server_error("Không xem trước được file gốc.", "PREVIEW_ORIGINAL_FAILED", error_id, 400)


# Lấy thông tin số trang và trạng thái xem trước của CV gốc
async def preview_original_info(request: Request) -> JSONResponse:
    """Trả về số trang và định dạng của file CV gốc."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.original_bytes:
        return JSONResponse({"error": "Không tìm thấy phiên xử lý."}, status_code=404)

    ext = Path(run.original_name).suffix.lower()
    if ext in settings.IMAGE_EXTENSIONS:
        return JSONResponse({
            "page_count": 1,
            "file_type": "image",
            "can_preview": True,
            "message": None,
        })

    pdf_bytes = ensure_original_pdf(run)
    if not pdf_bytes:
        return JSONResponse({
            "page_count": 0,
            "file_type": "docx" if ext == ".docx" else ext.lstrip("."),
            "can_preview": False,
            "message": "File DOCX: không xem trước được, hãy mở file gốc để đối chiếu.",
        })

    try:
        import pymupdf as fitz
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            count = doc.page_count
        return JSONResponse({
            "page_count": count,
            "file_type": "pdf",
            "can_preview": True,
            "message": None,
        })
    except Exception:
        logging_setup.log_error(log, "PREVIEW_ORIGINAL_INFO_FAILED", "Không đọc được số trang file gốc %s",
                                logging_setup.mask_filename(run.original_name), level=logging.WARNING)
        return JSONResponse({
            "page_count": 0,
            "file_type": "unknown",
            "can_preview": False,
            "message": "Không xem trước được file gốc (có thể file có mật khẩu hoặc định dạng đặc biệt).",
        })


# Xem trước hình ảnh một trang của file PDF đã dựng
async def preview_pdf_page(request: Request) -> Response:
    """Trả về ảnh PNG trang thứ {page} của bản PDF vừa dựng."""
    run_id = request.path_params.get("run_id", "")
    try:
        page_num = int(request.path_params.get("page", 1))
    except ValueError:
        return JSONResponse({"error": "Số trang không hợp lệ."}, status_code=400)

    run = run_store.get(run_id)
    if not run or not run.pdf_bytes:
        return JSONResponse({"error": "Chưa có bản PDF cho phiên này."}, status_code=404)

    pdf_hash = hashlib.sha256(run.pdf_bytes).hexdigest()
    async with _preview_cache_lock:
        cached = _preview_cache.get((pdf_hash, page_num))
        if cached is not None:
            _preview_cache.move_to_end((pdf_hash, page_num))
            return Response(cached, media_type="image/png")

    try:
        import pymupdf as fitz
        with fitz.open(stream=run.pdf_bytes, filetype="pdf") as doc:
            if page_num < 1 or page_num > doc.page_count:
                return JSONResponse({"error": "Trang xem trước không tồn tại."}, status_code=404)
            pix = doc[page_num - 1].get_pixmap(dpi=110)
            png_bytes = pix.tobytes("png")
        async with _preview_cache_lock:
            _cache_preview(pdf_hash, page_num, png_bytes)
        return Response(png_bytes, media_type="image/png")
    except Exception:
        error_id = logging_setup.log_error(log, "PREVIEW_PDF_FAILED", "Không tạo được ảnh xem trước PDF")
        return server_error("Không tạo được ảnh xem trước PDF.", "PREVIEW_PDF_FAILED", error_id, 400)


# Lấy thông tin số trang của bản PDF đã dựng
async def preview_pdf_info(request: Request) -> JSONResponse:
    """Trả về số trang của bản PDF vừa dựng."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.pdf_bytes:
        return JSONResponse({"error": "Chưa có bản PDF cho phiên này."}, status_code=404)

    try:
        import pymupdf as fitz
        with fitz.open(stream=run.pdf_bytes, filetype="pdf") as doc:
            count = doc.page_count
        return JSONResponse({"page_count": count})
    except Exception:
        logging_setup.log_error(log, "PREVIEW_PDF_INFO_FAILED", "Không đọc được số trang PDF đã dựng",
                                level=logging.WARNING)
        return JSONResponse({"page_count": 0})


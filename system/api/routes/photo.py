# Các endpoint xử lý ảnh chân dung: cắt ảnh (/api/photo/crop), xem trước và xoá ảnh phiên.
import base64
import hashlib

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from api.routes.common import client_ip, heavy_rate_limiter, log, read_upload_limited, server_error
from api.state import run_store
from infra import logging_setup, settings
from services import portrait
from services.extraction import base as extraction


# Cắt ảnh chân dung tỉ lệ 29:38 và lưu vào phiên nếu có run_id
async def crop_photo(request: Request) -> JSONResponse:
    """Cắt ảnh chân dung thành tỉ lệ 29:38 theo khuôn mặt (OpenCV); có run_id hợp lệ thì lưu vào run.photo."""
    if not await heavy_rate_limiter.is_allowed(client_ip(request)):
        return JSONResponse({"error": "Bạn thao tác quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    try:
        form = await request.form()
    except Exception:
        return JSONResponse({"error": "Dữ liệu form không hợp lệ."}, status_code=400)

    file_field = form.get("file")
    if not file_field or not hasattr(file_field, "read"):
        return JSONResponse({"error": "Vui lòng chọn file ảnh để tải lên."}, status_code=400)

    run_id = str(form.get("run_id") or "").strip()
    manual_crop = str(form.get("manual_crop") or "").strip().lower() in {"1", "true", "yes", "on"}
    filename = getattr(file_field, "filename", "") or "photo.png"
    try:
        photo_bytes = await read_upload_limited(file_field, settings.MAX_UPLOAD_MB)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=413)
    if not photo_bytes:
        return JSONResponse({"error": "File ảnh rỗng."}, status_code=400)

    try:
        extraction.check_file(photo_bytes, filename, allowed_exts=settings.IMAGE_EXTENSIONS)
        cropped_jpeg = portrait.normalize_portrait(photo_bytes) if manual_crop else portrait.crop_portrait(photo_bytes)
        saved = False
        if run_id:
            run = run_store.get(run_id)
            if run is not None:
                run.photo = cropped_jpeg
                run_store.set(run)
                saved = True
        photo_b64 = "data:image/jpeg;base64," + base64.b64encode(cropped_jpeg).decode("ascii")
        photo_id = f"photo_{hashlib.sha256(cropped_jpeg).hexdigest()[:10]}"
        return JSONResponse({
            "photo_b64": photo_b64,
            "photo_id": photo_id,
            "saved": saved,
        })
    except extraction.ExtractionError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception:
        error_id = logging_setup.log_error(log, "PHOTO_READ_FAILED", "Không đọc được ảnh chân dung tải lên %s",
                                           logging_setup.mask_filename(filename))
        return server_error("Không đọc được file ảnh này, hãy thử ảnh khác.", "PHOTO_READ_FAILED", error_id, 400)


# Xem trước ảnh chân dung của phiên
async def preview_photo(request: Request) -> Response:
    """Lấy ảnh chân dung của phiên với đúng định dạng JPEG/PNG."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.photo:
        return JSONResponse({"error": "Không có ảnh chân dung."}, status_code=404)
    media_type = "image/png" if run.photo.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
    return Response(run.photo, media_type=media_type)


# Lấy ảnh chân dung gốc (chưa cắt) trích từ CV của phiên
async def preview_raw_photo(request: Request) -> Response:
    """Lấy ảnh chân dung gốc chưa cắt trích từ CV (fallback về run.photo nếu không có bản gốc)."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    raw = (run.raw_photo or run.photo) if run else None
    if not raw:
        return JSONResponse({"error": "Không có ảnh chân dung."}, status_code=404)
    media_type = "image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
    return Response(raw, media_type=media_type)


# Bỏ ảnh chân dung khỏi phiên
async def delete_photo(request: Request) -> JSONResponse:
    """Xoá ảnh chân dung của phiên hiện tại."""
    run_id = request.path_params.get("run_id", "")
    run_store.clear_photo(run_id)
    return JSONResponse({"ok": True})


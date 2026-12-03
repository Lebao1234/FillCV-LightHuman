# Định nghĩa các endpoint API giao tiếp với frontend
"""Lớp API mỏng điều phối giữa giao diện web và các module nghiệp vụ trong core/.

Tuân thủ nghiêm ngặt các quy tắc từ CLAUDE.md:
- Không chứa logic nghiệp vụ; chỉ gọi qua tên module của core/, services/, infra/.
- Không ghi nội dung CV, họ tên hay tên file vào log hay thông báo lỗi.
- Chuỗi thông báo lỗi trả về cho người dùng hoàn toàn bằng tiếng Việt viết sẵn.
"""
import asyncio
import base64
from collections import OrderedDict
import hashlib
import importlib.util
import io
import json
import logging
import os
import threading
import time
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from core import pdf_status, pipeline
from infra import logging_setup, settings
from services.extraction import base as extraction
from services.extraction import docx_convert
from services.extraction.rules import ocr
from services.pdf import labels, render
from services.translation import nmt
from services.privacy import checks
from api.state import RunData, run_store

log = logging.getLogger("app")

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


# Kiểm tra thư mục có tồn tại/tạo được và có quyền ghi hay không (dùng cho /health)
def _dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".health_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


# Đọc file tải lên theo từng chunk, chặn sớm ngay khi vượt MAX_UPLOAD_MB trước khi giữ toàn bộ trong RAM
async def _read_upload_limited(file_field, max_mb: int) -> bytes:
    max_bytes = max_mb * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file_field.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"File vượt giới hạn {max_mb} MB. Hãy nén hoặc xuất lại file nhẹ hơn rồi gửi lại.")
        chunks.append(chunk)
    return b"".join(chunks)


# JSON báo lỗi phía máy chủ: câu tiếng Việt + mã loại lỗi + mã riêng của lần lỗi (tìm được trong app_errors.jsonl)
def _server_error(message: str, code: str, error_id: str | None, status_code: int = 500) -> JSONResponse:
    return JSONResponse({"error": message, "error_code": code, "error_id": error_id}, status_code=status_code)


# Đọc thân request JSON; trả None nếu không phải JSON hợp lệ hoặc không phải object (vd danh sách, số, chuỗi)
async def _read_json_object(request: Request) -> dict | None:
    try:
        body = await request.json()
    except Exception:
        # Thông điệp lỗi parse có thể chứa đoạn nội dung CV nên không kèm vết gọi
        logging_setup.log_error(log, "REQUEST_JSON_INVALID", "Thân request không phải JSON hợp lệ ở %s",
                                request.url.path, exc_info=False, level=logging.WARNING)
        return None
    if not isinstance(body, dict):
        logging_setup.log_error(log, "REQUEST_JSON_NOT_OBJECT", "Thân request JSON không phải object ở %s",
                                request.url.path, exc_info=False, level=logging.WARNING)
        return None
    return body


# Câu báo lỗi dựng PDF cho người dùng: chỉ dùng thông điệp viết sẵn của RenderError, lỗi khác dùng câu chung
def _render_message(exc: Exception, fallback: str) -> str:
    """Không trả str(exc) của lỗi bất kỳ: có thể chứa đường dẫn máy chủ hoặc nội dung hồ sơ."""
    return str(exc) if isinstance(exc, render.RenderError) else fallback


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
            "targets": list(nmt.supported_targets()),     # ngôn ngữ đích dịch được: ["en"], có thêm mô hình en-vi thì ["en", "vi"]
            "online": nmt.is_online() if nmt.is_available() else False,   # luôn False: dịch chạy offline trên máy chủ
        },
    })


# Bộ đếm giới hạn tần suất theo IP (tránh spam / làm nghẽn hàng đợi xử lý nặng)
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
            # Dọn bớt các IP cũ không hoạt động nếu bảng quá lớn
            if len(self._history) > 1000:
                self._history = {k: v for k, v in self._history.items() if v and now - v[-1] < self.window_seconds}
            return True


_extract_rate_limiter = RateLimiter(max_requests=settings.extract_rate_limit_per_min(), window_seconds=60.0)
_heavy_rate_limiter = RateLimiter(max_requests=settings.rate_limit_per_min(), window_seconds=60.0)


# Lấy địa chỉ IP thực của client (chỉ đọc X-Real-IP khi bật TRUSTED_PROXY_HEADERS=1)
def _client_ip(request: Request) -> str:
    if settings.trusted_proxy_headers():
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        forwarded = (request.headers.get("x-forwarded-for") or "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# Trích xuất nội dung CV và stream tiến độ/kết quả qua SSE
async def extract_cv(request: Request) -> Response:
    """Nhận file CV tải lên, xử lý qua pipeline.read_cv và stream tiến độ qua SSE."""
    client_ip = _client_ip(request)
    if not await _extract_rate_limiter.is_allowed(client_ip):
        log.warning("Rate limit trích xuất CV vượt ngưỡng đối với IP: %s", client_ip)
        return JSONResponse(
            {"error": "Bạn đang gửi CV quá nhanh. Vui lòng chờ ít phút rồi thử lại."},
            status_code=429,
        )

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        return JSONResponse({"error": "Yêu cầu phải là multipart/form-data."}, status_code=400)

    try:
        form = await request.form()
    except Exception:
        return JSONResponse({"error": "Dữ liệu gửi lên không đúng định dạng."}, status_code=400)

    file_field = form.get("file")
    if not file_field or not hasattr(file_field, "read"):
        return JSONResponse({"error": "Chị vui lòng đính kèm file CV trước khi gửi."}, status_code=400)

    filename = getattr(file_field, "filename", "") or "cv"
    project = str(form.get("project") or "").strip()
    position = str(form.get("position") or "").strip()
    keep_contact = str(form.get("keep_contact") or "").strip().lower() in {"1", "true", "yes", "on"}

    try:
        file_bytes = await _read_upload_limited(file_field, settings.MAX_UPLOAD_MB)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=413)
    if not file_bytes:
        return JSONResponse({"error": "File CV rỗng, vui lòng chọn file khác."}, status_code=400)

    # Kiểm tra kích thước và loại file trước khi đưa vào hàng đợi
    try:
        extraction.check_file(file_bytes, filename)
    except extraction.ExtractionError as e:
        return JSONResponse({"error": str(e)}, status_code=400)

    run_id = logging_setup.new_run_id()
    logging_setup.set_run_id(run_id)
    log.info("Nhận CV %s (%.0f KB)", logging_setup.mask_filename(filename), len(file_bytes) / 1024)

    run = RunData(
        run_id=run_id,
        original_bytes=file_bytes,
        original_name=filename,
        project=project,
        position=position,
    )
    run_store.set(run)

    # Generator tạo sự kiện Server-Sent Events (SSE)
    async def sse_event_stream():
        event_queue: asyncio.Queue = asyncio.Queue(maxsize=64)
        loop = asyncio.get_running_loop()
        labels_list = pipeline.stage_labels()
        cancel_event = threading.Event()

        def _push(ev_type: str, payload) -> None:
            if cancel_event.is_set():
                return
            try:
                event_queue.put_nowait((ev_type, payload))
            except asyncio.QueueFull:
                pass

        # Báo vị trí trong hàng đợi
        def on_wait(pos: int) -> None:
            if not cancel_event.is_set():
                loop.call_soon_threadsafe(_push, "wait", {"queue_pos": pos, "what": "đọc CV"})

        # Báo tiến độ giai đoạn thật
        def on_progress(step: int) -> None:
            if not cancel_event.is_set():
                step_label = labels_list[step] if step < len(labels_list) else ""
                loop.call_soon_threadsafe(_push, "progress", {"step": step, "label": step_label, "labels": labels_list})

        # Chạy trích xuất trong worker thread để không chặn event loop
        def run_extraction():
            logging_setup.set_run_id(run_id)
            t0 = time.monotonic()
            try:
                res = pipeline.read_cv(
                    file_bytes,
                    filename,
                    project,
                    position,
                    on_progress=on_progress,
                    on_wait=on_wait,
                    keep_contact=keep_contact,
                )
                elapsed = round(time.monotonic() - t0, 2)
                loop.call_soon_threadsafe(_push, "result", (res, elapsed))
            except Exception as exc:
                if not getattr(exc, "error_id", None):          # lỗi lọt qua read_cv mà chưa được ghi log
                    logging_setup.tag_error(exc, "CV_READ_FAILED", logging_setup.log_error(
                        log, "CV_READ_FAILED", "Lỗi khi đọc CV %s (%s)", logging_setup.mask_filename(filename),
                        type(exc).__name__))
                loop.call_soon_threadsafe(_push, "exception", exc)

        asyncio.create_task(asyncio.to_thread(run_extraction))

        try:
            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    break
                try:
                    item_type, item_data = await asyncio.wait_for(event_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if item_type == "wait":
                    yield f"event: wait\ndata: {json.dumps(item_data, ensure_ascii=False)}\n\n"
                elif item_type == "progress":
                    yield f"event: progress\ndata: {json.dumps(item_data, ensure_ascii=False)}\n\n"
                elif item_type == "result":
                    res, elapsed = item_data
                    run.photo = res.photo
                    payload = {
                        "run_id": run_id,
                        "cv": res.cv,
                        "has_photo": res.photo is not None,
                        "photo_url": f"/api/photo/preview/{run_id}" if res.photo is not None else None,
                        "warnings": [{"path": w.path, "message": w.message} for w in res.warnings],
                        "confidence": res.confidence,
                        "original_filename": filename,
                        "elapsed_seconds": elapsed,
                    }
                    yield f"event: done\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    break
                elif item_type == "exception":
                    err = item_data
                    error_msg = str(err) if isinstance(err, (pipeline.CVReadError, extraction.ExtractionError)) else pipeline.read_error_message(err)
                    error_data = {"error": error_msg, "error_code": getattr(err, "error_code", None),
                                  "error_id": getattr(err, "error_id", None)}
                    yield f"event: error\ndata: {json.dumps(error_data, ensure_ascii=False)}\n\n"
                    break
        finally:
            cancel_event.set()

    return StreamingResponse(
        sse_event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# Xác thực cấu trúc hồ sơ và thông tin nhạy cảm
async def validate_cv(request: Request) -> JSONResponse:
    """Kiểm tra hồ sơ theo schema CVData và quét vi phạm PII."""
    body = await _read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    cv = body.get("cv") or {}
    project = str(body.get("project") or "")
    position = str(body.get("position") or "")
    run_id = str(body.get("run_id") or "")
    lang = str(body.get("lang") or "vi")
    keep_contact = bool(body.get("keep_contact", False))

    cv_normalized, structure_errors = pipeline.validate_structure(cv)
    active_cv = cv_normalized if not structure_errors else cv
    violations = checks.scan_pii_export(active_cv, project, position, keep_contact=keep_contact)

    run = run_store.get(run_id) if run_id else None
    photo = run.photo if run else None
    fingerprint = pipeline.content_fingerprint(active_cv, project, position, photo, lang, keep_contact=keep_contact)

    return JSONResponse({
        "valid": not structure_errors and not violations,
        "structure_errors": structure_errors,
        "violations": violations,
        "normalized_cv": cv_normalized,
        "fingerprint": fingerprint,
    })


# Dịch nội dung hồ sơ tiếng Việt sang tiếng Anh (dịch máy offline)
async def translate_cv(request: Request) -> JSONResponse:
    """Dịch phần chữ tự do của hồ sơ sang `target` ("en" mặc định | "vi"). Trả hồ sơ đã dịch + báo cáo từng đoạn."""
    if not await _heavy_rate_limiter.is_allowed(_client_ip(request)):
        return JSONResponse({"error": "Bạn thao tác quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    body = await _read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    cv = body.get("cv")
    if not cv:
        return JSONResponse({"error": "Thiếu dữ liệu hồ sơ CV."}, status_code=400)
    target = str(body.get("target") or "en").strip().lower()
    if target not in ("en", "vi"):
        return JSONResponse({"error": "Ngôn ngữ đích không hợp lệ (chỉ nhận en hoặc vi)."}, status_code=400)
    if not nmt.is_available():
        return JSONResponse({"error": "Chưa bật dịch máy trên máy chủ (thiếu mô hình dịch). Hãy nhờ quản trị viên cài theo docs/dich-may-offline.md."}, status_code=503)

    if target not in nmt.supported_targets():
        return JSONResponse({"error": "Bộ dịch trên máy chủ chưa dịch được sang tiếng Việt (mô hình offline chỉ dịch Việt → Anh)."}, status_code=503)

    # Dịch trên hồ sơ đã dọn + kiểm tra cấu trúc (cùng luật với lúc lưu)
    cv, structure_errors = pipeline.validate_structure(cv)
    if structure_errors:
        return JSONResponse({"error": "Hồ sơ chưa hợp lệ nên chưa dịch được: " + "; ".join(structure_errors)}, status_code=400)

    run_id = str(body.get("run_id") or "")
    if run_id:
        logging_setup.set_run_id(run_id)

    # Chạy dịch trong luồng riêng (gắn run_id cho log)
    def do_translate():
        if run_id:
            logging_setup.set_run_id(run_id)
        return nmt.translate_cv(cv, target)

    try:
        result = await asyncio.to_thread(do_translate)
    except nmt.TranslateQueueTimeout as e:
        return JSONResponse({"error": str(e)}, status_code=429)
    except nmt.TranslatorUnavailable as e:
        return JSONResponse({"error": str(e)}, status_code=503)
    except Exception:
        # chỉ ghi loại lỗi + vết gọi, không ghi nội dung CV
        error_id = logging_setup.log_error(log, "TRANSLATE_FAILED", "Dịch máy thất bại")
        return _server_error("Dịch máy gặp lỗi. Vui lòng thử lại; nếu vẫn lỗi hãy báo quản trị viên.",
                             "TRANSLATE_FAILED", error_id)

    return JSONResponse({
        "cv": result.cv,
        "engine": result.engine,
        "target": target,
        "summary": result.summary(),
        "items": [i for i in result.items if i["status"] in ("kept", "skipped")],
    })


# Lưu kết quả dựng PDF vào phiên và tạo response chuẩn cho client
def _finalize_pdf_response(
    run: RunData,
    pdf_res: pipeline.PdfResult,
    fingerprint: str,
    cv: dict | None,
    project: str,
    position: str,
    keep_contact: bool,
    extra: dict | None = None,
) -> JSONResponse:
    """Cập nhật run_store, đếm số trang, tính pdf_status và trả JSONResponse thống nhất."""
    run.pdf_bytes = pdf_res.pdf_bytes
    run.pdf_name = pdf_res.filename
    run.pdf_cv = cv
    run.pdf_lang = pdf_res.lang
    run.pdf_fingerprint = fingerprint
    run.checklist = pdf_res.checklist
    run.summary = pdf_res.summary
    run.project = project
    run.position = position
    run.keep_contact = keep_contact
    run_store.set(run)

    import pymupdf as fitz
    with fitz.open(stream=pdf_res.pdf_bytes, filetype="pdf") as doc:
        page_count = doc.page_count

    status_obj = pdf_status.compute_status(
        has_pdf=True,
        pdf_fingerprint=fingerprint,
        current_fingerprint=fingerprint,
        checklist=pdf_res.checklist,
        has_violations=False,
        has_structure_errors=False,
        reviewed=False,
    )

    payload = {
        "run_id": run.run_id,
        "format_mode": run.format_mode,
        "filename": pdf_res.filename,
        "fingerprint": fingerprint,
        "lang": pdf_res.lang,
        "page_count": page_count,
        "summary": pdf_res.summary,
        "checklist": pdf_res.checklist,
        "cv": cv,
        "status": {
            "outdated": status_obj.outdated,
            "pdf_dirty": status_obj.pdf_dirty,
            "can_download": status_obj.can_download,
            "pill_kind": status_obj.pill_kind,
            "pill_text": status_obj.pill_text,
        },
    }
    if extra:
        payload.update(extra)
    return JSONResponse(payload)


# Dựng (hoặc lấy từ cache phiên) PDF chế độ chỉ chèn header & footer để tránh chạy lại OCR/Chromium khi tích giữ/ẩn contact
async def _build_hf_for_run(
    run: RunData,
    project: str,
    position: str,
    lang: str,
    keep_contact: bool,
) -> tuple[pipeline.PdfResult, str]:
    cache_key = (project, position, lang, keep_contact)
    cached = run.hf_cache.get(cache_key)
    if cached is not None:
        pdf_bytes, filename, checklist, summary, fingerprint = cached
        return pipeline.PdfResult(pdf_bytes, filename, checklist, summary, lang), fingerprint

    use_redacted = (not keep_contact) and (run.redacted_original_bytes is not None)
    if use_redacted:
        src_bytes = run.redacted_original_bytes
        src_name = f"{Path(run.original_name).stem}.pdf"
    elif run.original_pdf_bytes is not None:
        src_bytes = run.original_pdf_bytes
        src_name = f"{Path(run.original_name).stem}.pdf"
    else:
        src_bytes = run.original_bytes
        src_name = run.original_name

    # Gọi dựng trong worker thread (gắn run_id vào log)
    def do_build_hf():
        logging_setup.set_run_id(run.run_id)
        kwargs = {"lang": lang, "keep_contact": keep_contact}
        if use_redacted:
            kwargs["skip_redact"] = True
        return pipeline.make_header_footer_pdf(src_bytes, src_name, project, position, **kwargs)

    pdf_res = await asyncio.to_thread(do_build_hf)
    if getattr(pdf_res, "redacted_pdf_bytes", None) is not None and run.redacted_original_bytes is None:
        run.redacted_original_bytes = pdf_res.redacted_pdf_bytes

    fingerprint = pipeline.header_footer_fingerprint(
        run.original_bytes, project, position, lang, keep_contact=keep_contact
    )
    if len(run.hf_cache) >= 8:
        oldest_key = next(iter(run.hf_cache))
        del run.hf_cache[oldest_key]
    run.hf_cache[cache_key] = (pdf_res.pdf_bytes, pdf_res.filename, pdf_res.checklist, pdf_res.summary, fingerprint)
    return pdf_res, fingerprint


# Chèn header & footer Light Human trực tiếp lên CV gốc (giữ nguyên bố cục)
async def apply_header_footer(request: Request) -> Response:
    """Nhận file CV gốc (PDF/ảnh), giữ nguyên kiểu CV và chỉ chèn header & footer Light Human."""
    if not await _heavy_rate_limiter.is_allowed(_client_ip(request)):
        return JSONResponse({"error": "Bạn đang gửi CV quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        return JSONResponse({"error": "Yêu cầu phải là multipart/form-data."}, status_code=400)

    try:
        form = await request.form()
    except Exception:
        return JSONResponse({"error": "Dữ liệu gửi lên không đúng định dạng."}, status_code=400)

    file_field = form.get("file")
    if not file_field or not hasattr(file_field, "read"):
        return JSONResponse({"error": "Chị vui lòng đính kèm file CV trước khi gửi."}, status_code=400)

    filename = getattr(file_field, "filename", "") or "cv"
    project = str(form.get("project") or "").strip()
    position = str(form.get("position") or "").strip()
    lang = str(form.get("lang") or "vi").strip().lower()
    if lang not in ("vi", "en"):
        lang = "vi"
    keep_contact = str(form.get("keep_contact") or "").strip().lower() in {"1", "true", "yes", "on"}

    try:
        file_bytes = await _read_upload_limited(file_field, settings.MAX_UPLOAD_MB)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=413)
    if not file_bytes:
        return JSONResponse({"error": "File CV rỗng, vui lòng chọn file khác."}, status_code=400)

    try:
        extraction.check_file(file_bytes, filename)
    except extraction.ExtractionError as e:
        return JSONResponse({"error": str(e)}, status_code=400)

    ext = Path(filename).suffix.lower()
    if ext not in (".pdf", ".docx", *settings.IMAGE_EXTENSIONS):
        return JSONResponse(
            {"error": "Chế độ chỉ chèn header & footer hiện hỗ trợ file PDF, DOCX hoặc ảnh (PNG, JPG)."},
            status_code=400,
        )

    original_pdf_bytes: bytes | None = None
    if ext == ".docx":
        try:
            original_pdf_bytes = await asyncio.to_thread(docx_convert.to_pdf, file_bytes, filename)
        except extraction.ExtractionError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    run_id = logging_setup.new_run_id()
    logging_setup.set_run_id(run_id)
    log.info("Nhận CV %s chế độ header & footer (%.0f KB, keep_contact=%s)",
             logging_setup.mask_filename(filename), len(file_bytes) / 1024, keep_contact)

    run = RunData(
        run_id=run_id,
        original_bytes=file_bytes,
        original_name=filename,
        original_pdf_bytes=original_pdf_bytes,
        project=project,
        position=position,
    )
    run_store.set(run)
    run.format_mode = "header_footer"
    run.keep_contact = keep_contact

    t0 = time.monotonic()
    try:
        pdf_res, fingerprint = await _build_hf_for_run(run, project, position, lang, keep_contact)
    except pipeline.RenderQueueTimeout as e:
        return JSONResponse({"error": str(e)}, status_code=429)
    except Exception as e:
        error_id = logging_setup.log_error(log, "HEADER_FOOTER_FAILED", "Chèn header & footer thất bại %s",
                                           logging_setup.mask_filename(filename))
        return _server_error(_render_message(e, "Chưa chèn được đầu trang và chân trang cho file CV này. Hãy thử lại; "
                                                "nếu vẫn lỗi hãy báo quản trị viên."), "HEADER_FOOTER_FAILED", error_id)

    elapsed = round(time.monotonic() - t0, 2)
    return _finalize_pdf_response(
        run,
        pdf_res,
        fingerprint,
        cv=None,
        project=project,
        position=position,
        keep_contact=keep_contact,
        extra={"original_filename": filename, "elapsed_seconds": elapsed},
    )


# Dựng file PDF cho hồ sơ
async def build_pdf(request: Request) -> Response:
    """Dựng PDF từ hồ sơ đang sửa (hoặc dựng lại chế độ header_footer từ file gốc)."""
    if not await _heavy_rate_limiter.is_allowed(_client_ip(request)):
        return JSONResponse({"error": "Bạn thao tác quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    body = await _read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    run_id = str(body.get("run_id") or "")
    existing = run_store.get(run_id) if run_id else None
    format_mode = str(body.get("format_mode") or (existing.format_mode if existing else "template") or "template")

    if format_mode == "header_footer":
        if not existing or not existing.original_bytes:
            return JSONResponse({"error": "Không tìm thấy file CV gốc để chèn header & footer."}, status_code=404)
        run = existing
    else:
        # Không cho phép client tự gán run_id lạ chưa có trên máy chủ (chống ghi đè/IDOR)
        run = existing or RunData(run_id=logging_setup.new_run_id())
    logging_setup.set_run_id(run.run_id)

    project = str(body.get("project") or "")
    position = str(body.get("position") or "")
    lang = str(body.get("lang") or "vi")
    keep_contact = bool(body.get("keep_contact", False))

    if format_mode == "header_footer":
        run.format_mode = "header_footer"
        try:
            pdf_res, fingerprint = await _build_hf_for_run(run, project, position, lang, keep_contact)
        except pipeline.RenderQueueTimeout as e:
            return JSONResponse({"error": str(e)}, status_code=429)
        except Exception as e:
            error_id = logging_setup.log_error(log, "HEADER_FOOTER_FAILED", "Dựng lại PDF header & footer thất bại")
            return _server_error(_render_message(e, "Dựng PDF thất bại. Hãy thử lại; nếu vẫn lỗi hãy báo quản trị viên."),
                                 "HEADER_FOOTER_FAILED", error_id)

        return _finalize_pdf_response(run, pdf_res, fingerprint, None, project, position, keep_contact)

    cv = body.get("cv")
    if not cv:
        return JSONResponse({"error": "Thiếu dữ liệu hồ sơ CV."}, status_code=400)

    # PDF luôn dựng từ hồ sơ đã dọn + chuẩn hoá (không còn dòng trống); sai cấu trúc thì không dựng
    cv, structure_errors = pipeline.validate_structure(cv)
    if structure_errors:
        return JSONResponse(
            {"error": "Hồ sơ chưa hợp lệ nên chưa lưu và dựng PDF được: " + "; ".join(structure_errors)},
            status_code=400,
        )

    # Chạy make_pdf trong worker thread
    def do_build():
        logging_setup.set_run_id(run.run_id)
        return pipeline.make_pdf(
            cv,
            project,
            position,
            run.photo,
            on_wait=None,
            lang=lang,
            keep_contact=keep_contact,
        )

    try:
        pdf_res = await asyncio.to_thread(do_build)
    except pipeline.RenderQueueTimeout as e:
        return JSONResponse({"error": str(e)}, status_code=429)
    except Exception as e:
        error_id = logging_setup.log_error(log, "PDF_BUILD_FAILED", "Dựng PDF thất bại")
        return _server_error(_render_message(e, "Dựng PDF thất bại. Hãy thử lại; nếu vẫn lỗi hãy báo quản trị viên."),
                             "PDF_BUILD_FAILED", error_id)

    fingerprint = pipeline.content_fingerprint(cv, project, position, run.photo, lang, keep_contact=keep_contact)
    return _finalize_pdf_response(run, pdf_res, fingerprint, cv, project, position, keep_contact)


# Tính toán trạng thái thanh status bar và nút tải
async def get_pdf_status(request: Request) -> JSONResponse:
    """Tính toán trạng thái theo luật của core/pdf_status.py."""
    body = await _read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    has_pdf = bool(body.get("has_pdf"))
    pdf_fingerprint = body.get("pdf_fingerprint")
    current_fingerprint = str(body.get("current_fingerprint") or "")
    checklist = body.get("checklist")
    has_violations = bool(body.get("has_violations"))
    has_structure_errors = bool(body.get("has_structure_errors"))
    reviewed = bool(body.get("reviewed"))

    st = pdf_status.compute_status(
        has_pdf=has_pdf,
        pdf_fingerprint=pdf_fingerprint,
        current_fingerprint=current_fingerprint,
        checklist=checklist,
        has_violations=has_violations,
        has_structure_errors=has_structure_errors,
        reviewed=reviewed,
    )

    return JSONResponse({
        "outdated": st.outdated,
        "pdf_dirty": st.pdf_dirty,
        "can_download": st.can_download,
        "pill_kind": st.pill_kind,
        "pill_text": st.pill_text,
    })


# Trả về file PDF gốc (inline) để trình duyệt hiển thị trình xem PDF cho phép chọn/copy chữ
# Lấy bytes PDF gốc của phiên (nếu là DOCX thì chuyển sang PDF một lần và lưu cache trên run)
def _ensure_original_pdf(run: RunData) -> bytes | None:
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


# Trả nguyên bản file PDF gốc để xem trực tiếp trên trình duyệt
async def preview_original_file(request: Request) -> Response:
    """Trả về nguyên bản file PDF gốc với Content-Disposition inline."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.original_bytes:
        return JSONResponse({"error": "Không tìm thấy phiên xử lý hoặc file gốc."}, status_code=404)

    pdf_bytes = _ensure_original_pdf(run)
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

    pdf_bytes = _ensure_original_pdf(run)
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
        return _server_error("Không xem trước được file gốc.", "PREVIEW_ORIGINAL_FAILED", error_id, 400)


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

    pdf_bytes = _ensure_original_pdf(run)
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
        # file có mật khẩu/định dạng lạ: vẫn trả kết quả "không xem trước được", nhưng để lại dấu vết trong log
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
        return _server_error("Không tạo được ảnh xem trước PDF.", "PREVIEW_PDF_FAILED", error_id, 400)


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


# Tải file PDF về máy và lưu bản sao trên server
async def download_pdf(request: Request) -> Response:
    """Tải PDF về máy người dùng. Có save_copy=true thì lưu kèm bản sao trong data/output."""
    run_id = request.path_params.get("run_id", "")
    save_copy = request.query_params.get("save_copy", "true").lower() in ("true", "1")

    run = run_store.get(run_id)
    if not run or not run.pdf_bytes:
        return JSONResponse({"error": "Không tìm thấy file PDF để tải về."}, status_code=404)

    save_error = None
    if save_copy:
        save_error = pipeline.store_export(
            settings.output_dir(),
            run.pdf_name or "ho-so.pdf",
            run.pdf_bytes,
            run_id=run.run_id,
            cv=run.pdf_cv,
            project=run.project,
            position=run.position,
            lang=run.pdf_lang,
        )

    headers = {
        "Content-Disposition": f'attachment; filename="{run.pdf_name or "ho-so.pdf"}"',
        "Content-Type": "application/pdf",
    }
    if save_error:
        # Lỗi lưu bản sao không làm hỏng lượt tải về của người dùng (Q5/CLAUDE.md)
        headers["X-Save-Copy-Error"] = base64.b64encode(save_error.encode("utf-8")).decode("ascii")

    return Response(run.pdf_bytes, media_type="application/pdf", headers=headers)


# Cắt ảnh chân dung tỉ lệ 29:38 và lưu vào phiên nếu có run_id
async def crop_photo(request: Request) -> JSONResponse:
    """Cắt ảnh chân dung thành tỉ lệ 29:38 theo khuôn mặt (OpenCV); có run_id hợp lệ thì lưu vào run.photo."""
    if not await _heavy_rate_limiter.is_allowed(_client_ip(request)):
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
        photo_bytes = await _read_upload_limited(file_field, settings.MAX_UPLOAD_MB)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=413)
    if not photo_bytes:
        return JSONResponse({"error": "File ảnh rỗng."}, status_code=400)

    try:
        extraction.check_file(photo_bytes, filename, allowed_exts=settings.IMAGE_EXTENSIONS)
        cropped_jpeg = render.normalize_portrait(photo_bytes) if manual_crop else render.crop_portrait(photo_bytes)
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
        return _server_error("Không đọc được file ảnh này, hãy thử ảnh khác.", "PHOTO_READ_FAILED", error_id, 400)


# Xem trước ảnh chân dung của phiên
async def preview_photo(request: Request) -> Response:
    """Lấy ảnh chân dung của phiên với đúng định dạng JPEG/PNG."""
    run_id = request.path_params.get("run_id", "")
    run = run_store.get(run_id)
    if not run or not run.photo:
        return JSONResponse({"error": "Không có ảnh chân dung."}, status_code=404)
    media_type = "image/png" if run.photo.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
    return Response(run.photo, media_type=media_type)


# Bỏ ảnh chân dung khỏi phiên
async def delete_photo(request: Request) -> JSONResponse:
    """Xoá ảnh chân dung của phiên hiện tại."""
    run_id = request.path_params.get("run_id", "")
    run_store.clear_photo(run_id)
    return JSONResponse({"ok": True})

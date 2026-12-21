# Các endpoint xử lý nội dung CV: trích xuất SSE (/api/cv/extract), kiểm tra (/api/cv/validate) và dịch máy (/api/cv/translate).
import asyncio
import base64
import threading
import time

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from api.routes.common import (
    client_ip,
    extract_rate_limiter,
    heavy_rate_limiter,
    log,
    read_json_object,
    read_upload_limited,
    server_error,
    sse_event,
)
from api.state import RunData, run_store
from core import pipeline
from infra import logging_setup, settings
from services.extraction import base as extraction
from services.privacy import checks
from services.translation import nmt

HEARTBEAT_SECONDS = 15   # im lặng quá số giây này thì gửi dòng ": ping" giữ kết nối SSE


# Trích xuất nội dung CV và stream tiến độ/kết quả qua SSE
async def extract_cv(request: Request) -> Response:
    """Nhận file CV tải lên, xử lý qua pipeline.read_cv và stream tiến độ qua SSE."""
    ip = client_ip(request)
    if not await extract_rate_limiter.is_allowed(ip):
        log.warning("Rate limit trích xuất CV vượt ngưỡng đối với IP: %s", ip)
        return JSONResponse(
            {"error": "Bạn đang gửi CV quá nhanh. Vui lòng chờ ít phút rồi thử lại."},
            status_code=429,
        )

    if "multipart/form-data" not in request.headers.get("content-type", ""):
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
        file_bytes = await read_upload_limited(file_field, settings.MAX_UPLOAD_MB)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=413)
    if not file_bytes:
        return JSONResponse({"error": "File CV rỗng, vui lòng chọn file khác."}, status_code=400)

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
                loop.call_soon_threadsafe(_push, "result", (res, round(time.monotonic() - t0, 2)))
            except Exception as exc:
                if not getattr(exc, "error_id", None):
                    logging_setup.tag_error(exc, "CV_READ_FAILED", logging_setup.log_error(
                        log, "CV_READ_FAILED", "Lỗi khi đọc CV %s (%s)", logging_setup.mask_filename(filename),
                        type(exc).__name__))
                loop.call_soon_threadsafe(_push, "exception", exc)

        asyncio.create_task(asyncio.to_thread(run_extraction))

        try:
            idle = 0
            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    break
                try:
                    item_type, item_data = await asyncio.wait_for(event_queue.get(), timeout=1.0)
                except TimeoutError:
                    idle += 1
                    if idle >= HEARTBEAT_SECONDS:
                        # Dòng chú thích SSE (trình duyệt bỏ qua): giữ kết nối khi đọc ảnh lâu, Cloudflare cắt ở 100 giây im lặng
                        idle = 0
                        yield ": ping\n\n"
                    continue
                idle = 0
                if item_type in ("wait", "progress"):
                    yield sse_event(item_type, item_data)
                elif item_type == "result":
                    res, elapsed = item_data
                    run.photo = res.photo
                    run.raw_photo = res.raw_photo
                    photo_b64 = None
                    if res.photo is not None:
                        mime = "image/png" if res.photo.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
                        photo_b64 = f"data:{mime};base64," + base64.b64encode(res.photo).decode("ascii")
                    raw_photo_b64 = None
                    if res.raw_photo is not None:
                        raw_mime = "image/png" if res.raw_photo.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
                        raw_photo_b64 = f"data:{raw_mime};base64," + base64.b64encode(res.raw_photo).decode("ascii")
                    yield sse_event("done", {
                        "run_id": run_id,
                        "cv": res.cv,
                        "has_photo": res.photo is not None,
                        "photo_url": f"/api/photo/preview/{run_id}" if res.photo is not None else None,
                        "photo_b64": photo_b64,
                        "raw_photo_url": f"/api/photo/raw/{run_id}" if res.raw_photo is not None else None,
                        "raw_photo_b64": raw_photo_b64,
                        "warnings": [{"path": w.path, "message": w.message} for w in res.warnings],
                        "confidence": res.confidence,
                        "original_filename": filename,
                        "elapsed_seconds": elapsed,
                    })
                    break
                elif item_type == "exception":
                    err = item_data
                    error_msg = (
                        str(err)
                        if isinstance(err, (pipeline.CVReadError, extraction.ExtractionError))
                        else pipeline.read_error_message(err)
                    )
                    yield sse_event("error", {
                        "error": error_msg,
                        "error_code": getattr(err, "error_code", None),
                        "error_id": getattr(err, "error_id", None),
                    })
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
    body = await read_json_object(request)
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
    """Dịch phần chữ tự do của hồ sơ sang `target` ("en" mặc định | "vi")."""
    if not await heavy_rate_limiter.is_allowed(client_ip(request)):
        return JSONResponse({"error": "Bạn thao tác quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    body = await read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    cv = body.get("cv")
    if not cv:
        return JSONResponse({"error": "Thiếu dữ liệu hồ sơ CV."}, status_code=400)
    target = str(body.get("target") or "en").strip().lower()
    if target not in ("en", "vi"):
        return JSONResponse({"error": "Ngôn ngữ đích không hợp lệ (chỉ nhận en hoặc vi)."}, status_code=400)
    if not nmt.is_available():
        return JSONResponse(
            {"error": "Chưa bật dịch máy trên máy chủ (thiếu mô hình dịch). Hãy nhờ quản trị viên cài theo docs/dich-may-offline.md."},
            status_code=503,
        )
    if target not in nmt.supported_targets():
        return JSONResponse(
            {"error": "Bộ dịch trên máy chủ chưa dịch được sang tiếng Việt (mô hình offline chỉ dịch Việt → Anh)."},
            status_code=503,
        )

    cv, structure_errors = pipeline.validate_structure(cv)
    if structure_errors:
        return JSONResponse({"error": "Hồ sơ chưa hợp lệ nên chưa dịch được: " + "; ".join(structure_errors)}, status_code=400)

    run_id = str(body.get("run_id") or "")
    if run_id:
        logging_setup.set_run_id(run_id)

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
        error_id = logging_setup.log_error(log, "TRANSLATE_FAILED", "Dịch máy thất bại")
        return server_error("Dịch máy gặp lỗi. Vui lòng thử lại; nếu vẫn lỗi hãy báo quản trị viên.",
                            "TRANSLATE_FAILED", error_id)

    return JSONResponse({
        "cv": result.cv,
        "engine": result.engine,
        "target": target,
        "summary": result.summary(),
        "items": [i for i in result.items if i["status"] in ("kept", "skipped")],
    })


# Các endpoint dựng, kiểm tra trạng thái và tải PDF (gồm cả chế độ chèn header & footer trực tiếp).
import asyncio
import base64
import time
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from api.routes.common import (
    client_ip,
    heavy_rate_limiter,
    log,
    read_json_object,
    read_upload_limited,
    render_message,
    server_error,
)
from api.state import RunData, run_store
from core import pdf_status, pipeline
from infra import logging_setup, settings
from services.extraction import base as extraction
from services.extraction import docx_convert


# Giải mã chuỗi ảnh data URI (JPEG/PNG) tối đa 2 MB để khôi phục ảnh chân dung nếu phiên RAM đã hết hạn
def _decode_photo_b64(raw_b64: str | None) -> bytes | None:
    if not isinstance(raw_b64, str) or ";base64," not in raw_b64 or not raw_b64.startswith("data:image/"):
        return None
    _, b64_part = raw_b64.split(";base64,", 1)
    if len(b64_part) > 3 * 1024 * 1024:
        return None
    try:
        raw = base64.b64decode(b64_part, validate=True)
    except Exception:
        return None
    if not raw or len(raw) > 2 * 1024 * 1024:
        return None
    if raw.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        return raw
    return None


# Lưu kết quả dựng PDF vào phiên và tạo JSONResponse chuẩn cho client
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


# Dựng (hoặc lấy từ cache phiên) PDF chế độ chỉ chèn header & footer để tránh chạy lại OCR/Chromium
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
    """Nhận file CV gốc (PDF/DOCX/ảnh), giữ nguyên kiểu CV và chỉ chèn header & footer Light Human."""
    if not await heavy_rate_limiter.is_allowed(client_ip(request)):
        return JSONResponse({"error": "Bạn đang gửi CV quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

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
    lang = str(form.get("lang") or "vi").strip().lower()
    if lang not in ("vi", "en"):
        lang = "vi"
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
        return server_error(render_message(e, "Chưa chèn được đầu trang và chân trang cho file CV này. Hãy thử lại; "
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
    if not await heavy_rate_limiter.is_allowed(client_ip(request)):
        return JSONResponse({"error": "Bạn thao tác quá nhanh. Vui lòng chờ ít phút rồi thử lại."}, status_code=429)

    body = await read_json_object(request)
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
            return server_error(render_message(e, "Dựng PDF thất bại. Hãy thử lại; nếu vẫn lỗi hãy báo quản trị viên."),
                                "HEADER_FOOTER_FAILED", error_id)

        return _finalize_pdf_response(run, pdf_res, fingerprint, None, project, position, keep_contact)

    cv = body.get("cv")
    if not cv:
        return JSONResponse({"error": "Thiếu dữ liệu hồ sơ CV."}, status_code=400)

    # Khôi phục ảnh chân dung từ client nếu phiên trên RAM vừa khởi động lại hoặc hết hạn TTL
    if run.photo is None and body.get("photo_b64"):
        restored = _decode_photo_b64(body.get("photo_b64"))
        if restored is not None:
            run.photo = restored
            run_store.set(run)

    cv, structure_errors = pipeline.validate_structure(cv)
    if structure_errors:
        return JSONResponse(
            {"error": "Hồ sơ chưa hợp lệ nên chưa lưu và dựng PDF được: " + "; ".join(structure_errors)},
            status_code=400,
        )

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
        return server_error(render_message(e, "Dựng PDF thất bại. Hãy thử lại; nếu vẫn lỗi hãy báo quản trị viên."),
                            "PDF_BUILD_FAILED", error_id)

    fingerprint = pipeline.content_fingerprint(cv, project, position, run.photo, lang, keep_contact=keep_contact)
    return _finalize_pdf_response(run, pdf_res, fingerprint, cv, project, position, keep_contact)


# Tính toán trạng thái thanh status bar và nút tải
async def get_pdf_status(request: Request) -> JSONResponse:
    """Tính toán trạng thái theo luật của core/pdf_status.py."""
    body = await read_json_object(request)
    if body is None:
        return JSONResponse({"error": "Dữ liệu JSON không hợp lệ."}, status_code=400)

    st = pdf_status.compute_status(
        has_pdf=bool(body.get("has_pdf")),
        pdf_fingerprint=body.get("pdf_fingerprint"),
        current_fingerprint=str(body.get("current_fingerprint") or ""),
        checklist=body.get("checklist"),
        has_violations=bool(body.get("has_violations")),
        has_structure_errors=bool(body.get("has_structure_errors")),
        reviewed=bool(body.get("reviewed")),
    )

    return JSONResponse({
        "outdated": st.outdated,
        "pdf_dirty": st.pdf_dirty,
        "can_download": st.can_download,
        "pill_kind": st.pill_kind,
        "pill_text": st.pill_text,
    })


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

    # RFC 5987: filename* cho UTF-8, filename cho fallback latin-1 an toàn
    raw_name = run.pdf_name or "ho-so.pdf"
    # Fallback latin-1: chỉ giữ ASCII an toàn, thay thế ký tự khác bằng _
    safe_name = "".join(c if 32 <= ord(c) <= 126 and c not in '"\\' else "_" for c in raw_name)
    if not safe_name or safe_name == "ho-so.pdf":
        safe_name = "ho-so.pdf"
    # filename*: UTF-8 percent-encoded
    import urllib.parse
    encoded_name = urllib.parse.quote(raw_name.encode("utf-8"), safe="")
    content_disposition = f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{encoded_name}'

    headers = {
        "Content-Disposition": content_disposition,
        "Content-Type": "application/pdf",
    }
    if save_error:
        headers["X-Save-Copy-Error"] = base64.b64encode(save_error.encode("utf-8")).decode("ascii")

    return Response(run.pdf_bytes, media_type="application/pdf", headers=headers)


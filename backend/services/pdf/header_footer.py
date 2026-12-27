# Gói services/pdf/header_footer.py: che thông tin liên hệ trên CV gốc và chèn Header & Footer Light Human.
"""Chế độ xuất PDF giữ nguyên CV gốc (PDF/ảnh hoặc DOCX đã chuyển PDF), chỉ chèn header & footer Light Human.

Hàm chính: build_header_footer_pdf(file_bytes, filename, project, position, out_dir, ...) -> Path
"""
import io
import logging
import re
import statistics
import tempfile
import threading
from collections import OrderedDict
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps

from infra.logging_setup import log_error
from infra.settings import IMAGE_EXTENSIONS, company, logo_pdf
from infra.tokens import PDF_MARGIN_MM
from services.pdf import labels, render
from services.privacy import checks

log = logging.getLogger("render")

# Chống ảnh giải nén quá lớn khi chuyển ảnh CV sang trang PDF
if Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS > 50_000_000:
    Image.MAX_IMAGE_PIXELS = 50_000_000

MM_TO_PT = 72.0 / 25.4

_ORG_OR_SCHOOL_RE = re.compile(
    r"\b(?:đại học|dai hoc|cao đẳng|cao dang|học viện|hoc vien|trung cấp|thpt|thcs|"
    r"university|college|academy|school|công ty|cong ty|tập đoàn|tnhh|cổ phần|corporation|company)\b",
    re.IGNORECASE,
)

# Mốc thời gian "03/2020", "15/08/2020": có dạng số/số giống số nhà nên phải loại ra trước khi dò địa chỉ
_DATE_TOKEN_RE = re.compile(r"\b(?:\d{1,2}\s*/\s*)?(?:0?[1-9]|1[0-2])\s*/\s*(?:19|20)\d{2}\b")

_OCR_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._+\-]{2,}\s*@\s*[A-Za-z0-9.,\-]{3,}"
    r"|[A-Za-z0-9._+\-]{3,}(?:@|\s*[©®]\s*|\s+)(?:gmail|yahoo|outlook|hotmail|icloud|protonmail|ymail|live)[.,]?(?:com|vn)\b",
    re.IGNORECASE,
)

_HF_BASE_CACHE_MAX = 16
_hf_base_cache: OrderedDict[tuple[str, str, int, str], bytes] = OrderedDict()
_hf_base_lock = threading.Lock()


# Dựng HTML chỉ chứa header Light Human và đủ số trang trống để Chromium gắn footer từng trang
def render_header_footer_html(project: str, title: str, page_count: int = 1, lang: str = "vi") -> str:
    """Dựng HTML khung header trang 1 + phân trang để Chromium render header và footer chuẩn."""
    t = labels.texts(lang)
    return render.render_template(
        "header_footer.html",
        project=(project or "").strip(),
        title=title,
        logo=render.data_uri(logo_pdf().read_bytes(), "image/png"),
        css=render.pdf_css(11.5, 1.42, margin_top=10, margin_bottom=14),
        company_info=company()["company"],
        lang=lang,
        t=t,
        page_count=max(1, page_count),
    )


# Tìm khung bao nội dung thực tế của trang (cắt bỏ lề trắng thừa của CV gốc)
def _page_content_bbox(page):
    """Trả fitz.Rect bao trọn phần có mực (bỏ lề trắng xung quanh); trang trống -> page.rect."""
    import pymupdf as fitz

    rect = page.rect
    try:
        pix = page.get_pixmap(dpi=36, alpha=False)
        if pix.width < 4 or pix.height < 4:
            return rect
        with Image.frombytes("RGB", [pix.width, pix.height], pix.samples) as img:
            mask = img.convert("L").point(lambda v: 255 if v < 250 else 0)
            bbox = mask.getbbox()
        if not bbox:
            return rect
        sx = rect.width / pix.width
        sy = rect.height / pix.height
        pad = 4.0
        clipped = fitz.Rect(
            max(rect.x0, rect.x0 + bbox[0] * sx - pad),
            max(rect.y0, rect.y0 + bbox[1] * sy - pad),
            min(rect.x1, rect.x0 + bbox[2] * sx + pad),
            min(rect.y1, rect.y0 + bbox[3] * sy + pad),
        )
        if clipped.width < 20 or clipped.height < 20:
            return rect
        return clipped
    except Exception as e:
        log_error(log, "REDACT_CLIP_FAILED", "Không thu gọn được vùng che liên hệ (%s) — che cả khung", type(e).__name__,
                  level=logging.WARNING)
        return rect


# Lấy mẫu màu nền xung quanh vùng cần che để phần xoá contact hoà với nền
def _sample_bg_color(page, rect) -> tuple[float, float, float]:
    """Lấy màu nền trung vị tại 4 góc ngoài khung `rect`; lỗi hoặc không lấy được -> trắng."""
    try:
        pad = 2.0
        clip = type(rect)(
            max(page.rect.x0, rect.x0 - pad),
            max(page.rect.y0, rect.y0 - pad),
            min(page.rect.x1, rect.x1 + pad),
            min(page.rect.y1, rect.y1 + pad),
        )
        pix = page.get_pixmap(dpi=72, clip=clip, alpha=False)
        if pix.width < 2 or pix.height < 2:
            return (1.0, 1.0, 1.0)
        corners = [
            pix.pixel(0, 0),
            pix.pixel(pix.width - 1, 0),
            pix.pixel(0, pix.height - 1),
            pix.pixel(pix.width - 1, pix.height - 1),
        ]
        r = sorted(c[0] for c in corners)[1] / 255.0
        g = sorted(c[1] for c in corners)[1] / 255.0
        b = sorted(c[2] for c in corners)[1] / 255.0
        return (r, g, b)
    except Exception as e:
        log_error(log, "REDACT_COLOR_FAILED", "Không lấy được màu nền quanh vùng che liên hệ (%s) — dùng màu trắng",
                  type(e).__name__, level=logging.WARNING)
        return (1.0, 1.0, 1.0)


# Kiểm tra đoạn ngắn có phải địa chỉ liên hệ cá nhân không (tránh xoá nhầm tên trường/công ty hay câu mô tả dài)
def _is_contact_address_segment(seg: str, page_idx: int, page_y_ratio: float, line_has_contact: bool) -> bool:
    from services.extraction.rules.common import patterns as tp
    cleaned = re.sub(r"^[•·●▪*\-–\s]+", "", seg).strip()
    if not cleaned or len(cleaned.split()) > 10:
        return False
    if tp.ADDRESS_LABEL.match(cleaned):
        return True
    if _ORG_OR_SCHOOL_RE.search(cleaned):
        return False
    if not (line_has_contact or (page_idx == 0 and page_y_ratio <= 0.35)):
        return False
    return bool(tp.ADDRESS.search(_DATE_TOKEN_RE.sub(" ", cleaned)))


# Tìm thêm email/SĐT bị OCR rơi dấu chấm hoặc tách khoảng trắng quanh '@'
def _tolerant_contact_ranges(seg_text: str, page_idx: int, page_y_ratio: float, line_has_contact: bool) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for m in _OCR_EMAIL_RE.finditer(seg_text):
        ranges.append((m.start(), m.end()))
    cleaned = re.sub(r"^[•·●▪*\-–\s]+", "", seg_text).strip()
    if (line_has_contact or (page_idx == 0 and page_y_ratio <= 0.35)) and cleaned and len(cleaned.split()) <= 5:
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) >= 7 and not any(c.isalpha() for c in cleaned) and not re.search(r"\b(?:19|20)\d{2}\s*[-–/]", cleaned):
            m_lead = re.match(r"^[•·●▪*\-–\s]+", seg_text)
            ranges.append((m_lead.end() if m_lead else 0, len(seg_text)))
    return ranges


# Gom danh sách từ (x0, y0, x1, y1, text) thành từng dòng và từng ô ngang để tìm đúng khung cần che
def _find_contact_rects_from_words(
    word_boxes: list[tuple[float, float, float, float, str]],
    page_rect,
    page_idx: int,
) -> list:
    import pymupdf as fitz

    if not word_boxes:
        return []

    # 1. Gom các từ nằm trên cùng một hàng ngang dựa theo độ chồng lấn trục y
    sorted_words = sorted(word_boxes, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[list[tuple[float, float, float, float, str]]] = []
    for w in sorted_words:
        if not lines:
            lines.append([w])
            continue
        last_line = lines[-1]
        l_y0 = min(x[1] for x in last_line)
        l_y1 = max(x[3] for x in last_line)
        l_h = max(l_y1 - l_y0, 1.0)
        w_h = max(w[3] - w[1], 1.0)
        overlap = min(w[3], l_y1) - max(w[1], l_y0)
        cy_diff = abs((w[1] + w[3]) / 2 - (l_y0 + l_y1) / 2)
        if overlap > 0.35 * min(w_h, l_h) or cy_diff <= 0.55 * max(w_h, l_h):
            last_line.append(w)
        else:
            lines.append([w])

    rects = []
    pad = 1.5
    for line in lines:
        line.sort(key=lambda w: w[0])
        heights = [max(w[3] - w[1], 1.0) for w in line]
        lh = statistics.median(heights) if heights else 10.0
        line_cy = statistics.median((w[1] + w[3]) / 2 for w in line)
        page_y_ratio = (line_cy - page_rect.y0) / max(page_rect.height, 1.0)

        # 2. Tách dòng thành các ô ngang cách nhau bởi khoảng trống lớn
        segments: list[list[tuple[float, float, float, float, str]]] = [[line[0]]]
        for w in line[1:]:
            prev = segments[-1][-1]
            if w[0] - prev[2] > lh * 1.6:
                segments.append([w])
            else:
                segments[-1].append(w)

        seg_texts = [" ".join(w[4] for w in seg) for seg in segments]
        line_has_contact = any(
            checks.scan_text(t, keep_contact=False) or _OCR_EMAIL_RE.search(t) for t in seg_texts
        )

        for seg, seg_text in zip(segments, seg_texts):
            spans: list[tuple[int, int, tuple[float, float, float, float, str]]] = []
            pos = 0
            for idx, w in enumerate(seg):
                if idx > 0:
                    pos += 1
                end = pos + len(w[4])
                spans.append((pos, end, w))
                pos = end

            matched_ranges: list[tuple[int, int]] = []
            for _kind, val in checks.scan_text(seg_text, keep_contact=False):
                start = seg_text.find(val)
                if start >= 0:
                    matched_ranges.append((start, start + len(val)))
            matched_ranges.extend(_tolerant_contact_ranges(seg_text, page_idx, page_y_ratio, line_has_contact))
            if _is_contact_address_segment(seg_text, page_idx, page_y_ratio, line_has_contact):
                m_lbl = re.match(r"^(?:[•·●▪*\-–]+\s*)?(?:address|dia\s*chi|địa\s*chỉ)\s*:\s*", seg_text, re.IGNORECASE)
                if m_lbl and m_lbl.end() < len(seg_text):
                    matched_ranges.append((m_lbl.end(), len(seg_text)))
                else:
                    m_lead = re.match(r"^[•·●▪*\-–\s]+", seg_text)
                    matched_ranges.append((m_lead.end() if m_lead else 0, len(seg_text)))

            for m_start, m_end in matched_ranges:
                hit_words = [w for s0, s1, w in spans if s1 > m_start and s0 < m_end]
                if not hit_words:
                    continue
                r = fitz.Rect(
                    max(page_rect.x0, min(w[0] for w in hit_words) - pad),
                    max(page_rect.y0, min(w[1] for w in hit_words) - pad),
                    min(page_rect.x1, max(w[2] for w in hit_words) + pad),
                    min(page_rect.y1, max(w[3] for w in hit_words) + pad),
                )
                if r.width > 0 and r.height > 0 and not any(existing == r or existing.contains(r) for existing in rects):
                    rects.append(r)
    return rects


# Cắt bỏ liên kết và thông tin liên hệ trên từng trang PDF gốc (hỗ trợ PDF chữ, PDF scan/ảnh và file ảnh)
def _redact_pdf_contacts(doc, lang: str | None = None) -> None:
    """Xoá link liên hệ ngoài và redact SĐT, email, đường link, MXH, ngày sinh đầy đủ, địa chỉ liên hệ."""
    from services.extraction.rules.ocr import tesseract as ocr
    for page_idx, page in enumerate(doc):
        # 1. Xoá hyperlink liên hệ
        for lnk in list(page.get_links()):
            uri = (lnk.get("uri") or "").strip()
            if not uri:
                continue
            low = uri.lower()
            if low.startswith(("mailto:", "tel:")) or (
                low.startswith(("http://", "https://", "www.")) and not checks._is_allowed("Đường link", uri)
            ):
                page.delete_link(lnk)

        # 2. Tìm vùng che từ lớp chữ vector
        rects_to_redact = []
        raw_words = page.get_text("words") or []
        vector_words = [(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4])) for w in raw_words if w[4]]
        if not ocr.page_is_picture(page):
            rects_to_redact.extend(_find_contact_rects_from_words(vector_words, page.rect, page_idx))
            candidates: list[str] = [val for _, val in checks.scan_text(page.get_text("text"), keep_contact=False)]
            for val in sorted(set(candidates), key=len, reverse=True):
                found = page.search_for(val)
                if not found:
                    compact = re.sub(r"\s+", " ", val).strip()
                    if compact and compact != val:
                        found = page.search_for(compact)
                rects_to_redact.extend(found)

        # 3. Dùng OCR khi là PDF scan/ảnh hoặc trang 1 có ảnh mà vector text chưa bắt được liên hệ
        need_ocr = ocr.page_is_picture(page) or (
            page_idx == 0 and not rects_to_redact and bool(page.get_images())
        )
        if need_ocr and ocr.available():
            try:
                dpi = ocr._render_dpi(page.rect.width, page.rect.height)
                png_bytes = page.get_pixmap(dpi=dpi, alpha=False).tobytes("png")
                target_lang = (
                    ocr.ENGLISH_LANG
                    if lang == "en" and ocr.ENGLISH_LANG in ocr._installed_langs()
                    else None
                )
                ocr_words, img_w, img_h = ocr.read_words_exact(png_bytes, langs=target_lang, recover=False)
                if ocr_words and img_w > 0 and img_h > 0:
                    sx = page.rect.width / img_w
                    sy = page.rect.height / img_h
                    mapped = [
                        (
                            page.rect.x0 + w["x"] * sx,
                            page.rect.y0 + w["y"] * sy,
                            page.rect.x0 + (w["x"] + w["w"]) * sx,
                            page.rect.y0 + (w["y"] + w["h"]) * sy,
                            w["text"],
                        )
                        for w in ocr_words
                    ]
                    for r in _find_contact_rects_from_words(mapped, page.rect, page_idx):
                        if not any(existing == r or existing.contains(r) for existing in rects_to_redact):
                            rects_to_redact.append(r)
            except Exception as e:
                log_error(log, "REDACT_OCR_FAILED", "Không quét được liên hệ bằng OCR ở trang %d (%s)",
                          page_idx + 1, type(e).__name__, level=logging.WARNING, exc_info=False)

        if rects_to_redact:
            for rect in rects_to_redact:
                bg = _sample_bg_color(page, rect)
                page.add_redact_annot(rect, fill=bg)
            page.apply_redactions()


# Chuyển file CV gốc (PDF hoặc ảnh) thành tài liệu PyMuPDF để ghép
def _source_to_pdf_doc(file_bytes: bytes, filename: str):
    """Mở PDF gốc hoặc đổi ảnh (PNG/JPG) sang tài liệu PDF 1 trang."""
    import pymupdf as fitz

    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        if doc.page_count == 0:
            doc.close()
            raise ValueError("File PDF không có trang nào.")
        return doc
    if ext in IMAGE_EXTENSIONS:
        with Image.open(io.BytesIO(file_bytes)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            w_px, h_px = img.size
            buf = io.BytesIO()
            img.save(buf, format="PNG")
        doc = fitz.open()
        page = doc.new_page(width=float(w_px), height=float(h_px))
        page.insert_image(page.rect, stream=buf.getvalue())
        return doc
    raise ValueError(f"Chế độ chỉ chèn header & footer chỉ hỗ trợ file PDF hoặc ảnh (PNG, JPG). Không hỗ trợ '{ext}'.")


# Đo đáy của khối header Light Human trên trang 1 của PDF nền
def _measure_header_bottom(page) -> float:
    """Tìm toạ độ y thấp nhất của khối header .brand trên trang 1 (bỏ qua phần footer ở đáy trang)."""
    page_h = page.rect.height
    footer_limit = page_h - (PDF_MARGIN_MM["bottom"] * MM_TO_PT) - 2.0
    ys: list[float] = []
    for blk in page.get_text("blocks"):
        if blk[3] < footer_limit:
            ys.append(float(blk[3]))
    for drw in page.get_drawings():
        r = drw.get("rect")
        if r and r.y1 < footer_limit:
            ys.append(float(r.y1))
    for info in page.get_image_info(xrefs=False):
        bbox = info.get("bbox")
        if bbox and bbox[3] < footer_limit:
            ys.append(float(bbox[3]))
    default_bottom = PDF_MARGIN_MM["top"] * MM_TO_PT + 58.0
    return max(ys, default=default_bottom)


# Lấy PDF nền chỉ chứa Header & Footer từ cache hoặc dựng mới bằng Chromium
def _get_header_footer_base_pdf(project: str, title: str, page_count: int, lang: str) -> bytes:
    """Giữ cache LRU các khung Header & Footer đã dựng để đổi ẩn/hiện contact không cần mở lại Chromium."""
    key = ((project or "").strip(), title, max(1, page_count), lang)
    with _hf_base_lock:
        cached = _hf_base_cache.get(key)
        if cached is not None:
            _hf_base_cache.move_to_end(key)
            return cached

    with tempfile.TemporaryDirectory() as tmp:
        base_pdf_path = Path(tmp) / "hf_base.pdf"
        html = render_header_footer_html(project, title, page_count=page_count, lang=lang)
        render.html_to_pdf_batch([html], [base_pdf_path], lang=lang)
        pdf_bytes = base_pdf_path.read_bytes()

    with _hf_base_lock:
        _hf_base_cache[key] = pdf_bytes
        _hf_base_cache.move_to_end(key)
        while len(_hf_base_cache) > _HF_BASE_CACHE_MAX:
            _hf_base_cache.popitem(last=False)
    return pdf_bytes


# Dựng PDF giữ nguyên kiểu CV gốc, chỉ chèn header & footer Light Human
def build_header_footer_pdf(
    file_bytes: bytes,
    filename: str,
    project: str,
    position: str,
    out_dir: Path,
    d: date | None = None,
    lang: str = "vi",
    keep_contact: bool = False,
    skip_redact: bool = False,
    redacted_out: list[bytes] | None = None,
) -> Path:
    """Chèn header & footer Light Human lên CV gốc (PDF/ảnh), tuỳ chọn giữ hoặc cắt thông tin liên hệ."""
    import pymupdf as fitz

    out_dir.mkdir(parents=True, exist_ok=True)
    stem_name = re.sub(r"[_\-]+", " ", Path(filename).stem).strip() or "Ung vien"
    out_filename = render.build_filename(position or "", stem_name, d, lang)
    out_filename = re.sub(r"\s+", " ", out_filename).strip()
    title = Path(out_filename).stem
    target = out_dir / out_filename

    src_doc = _source_to_pdf_doc(file_bytes, filename)
    try:
        if not keep_contact and not skip_redact:
            _redact_pdf_contacts(src_doc, lang=lang)
            if redacted_out is not None:
                redacted_out.append(src_doc.tobytes())

        page_count = src_doc.page_count
        base_pdf_bytes = _get_header_footer_base_pdf(project, title, page_count, lang)
        with fitz.open(stream=base_pdf_bytes, filetype="pdf") as base_doc:
            header_bottom_y = _measure_header_bottom(base_doc[0])
            side_margin = PDF_MARGIN_MM["left"] * MM_TO_PT
            bottom_margin = 14.0 * MM_TO_PT
            for idx in range(min(page_count, base_doc.page_count)):
                dst_page = base_doc[idx]
                src_page = src_doc[idx]
                clip = _page_content_bbox(src_page)
                pw, ph = dst_page.rect.width, dst_page.rect.height
                top_y = (header_bottom_y + 3.0 * MM_TO_PT) if idx == 0 else (10.0 * MM_TO_PT)
                bottom_y = ph - bottom_margin
                avail_w = pw - 2.0 * side_margin
                avail_h = max(bottom_y - top_y, 50.0)
                scale = min(avail_w / max(clip.width, 1.0), avail_h / max(clip.height, 1.0), 1.05)
                draw_w = clip.width * scale
                draw_h = clip.height * scale
                dx = side_margin + (avail_w - draw_w) / 2.0
                dy = top_y
                target_rect = fitz.Rect(dx, dy, dx + draw_w, dy + draw_h)
                dst_page.show_pdf_page(target_rect, src_doc, idx, clip=clip, keep_proportion=True, overlay=True)

            meta = dict(base_doc.metadata or {})
            meta["title"] = title
            meta["keywords"] = "FillCV-LightHuman; mode header-footer"
            base_doc.set_metadata(meta)
            target.write_bytes(base_doc.tobytes())
    finally:
        src_doc.close()

    return target


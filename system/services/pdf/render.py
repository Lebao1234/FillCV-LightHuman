# Gói services/pdf/: dựng PDF — template.html -> HTML -> Chromium (render_worker, tiến trình riêng).
"""Bước 2: dựng JSON hồ sơ thành HTML rồi xuất PDF chuẩn Light Human.

Hàm chính: build_pdf(cv, project, position, photo_bytes, out_dir, lang='vi') -> Path
- Xử lý ảnh chân dung (dò mặt/cắt/trích từ CV): tách ở `services/portrait.py`.
- Chế độ chỉ chèn Header & Footer + che liên hệ: tách ở `services/pdf/header_footer.py`.
"""
import base64
import json
import logging
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape
from PIL import Image

from infra.logging_setup import get_run_id, log_error
from infra.settings import PROJECT_ROOT, company, logo_pdf, render_timeout
from infra.text_utils import BOLD_RE, ITALIC_RE, UNDERLINE_RE, sanitize_filename_part, strip_accents  # noqa: F401
from infra.tokens import FONT, PDF_MARGIN_MM, css_vars
from services.extraction import base as extraction
from services.pdf import labels
from services.pdf.pdf_utils import pdf_layout

log = logging.getLogger("render")

# Chống ảnh logo quá lớn
if Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS > 50_000_000:
    Image.MAX_IMAGE_PIXELS = 50_000_000

TEMPLATE_DIR = Path(__file__).parent / "template"
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

# Các mức cỡ chữ thử lần lượt (mục 4.5 SKILL.md): (cỡ chữ pt, line-height, thu gọn khoảng cách)
FONT_SIZE_ATTEMPTS = [(11.5, 1.42, False), (11.0, 1.38, True), (10.8, 1.34, True)]
LAST_PAGE_MIN_FILL = 0.30
SLOW_RENDER_RATIO = 0.5


# Ngày hôm nay theo giờ Việt Nam
def today_vn() -> date:
    return datetime.now(VN_TZ).date()


# Tên file PDF chuẩn
def build_filename(position: str, full_name: str, d: date | None = None, lang: str = "vi") -> str:
    """'LH - CV <Vị trí> - <Họ tên> - <ddmmyyyy>.pdf', không dấu. Bản tiếng Anh thêm hậu tố ' - EN'."""
    d = d or today_vn()
    # Chưa có vị trí -> "LH - CV - <Họ tên>" (không để hai dấu cách: tiêu đề PDF bị gộp cách nên lệch tên file)
    head = " ".join(p for p in ("LH - CV", sanitize_filename_part(position)) if p)
    return f"{head} - {sanitize_filename_part(full_name)} - {d:%d%m%Y}{labels.texts(lang)['file_suffix']}.pdf"


# Đổi bytes thành data URI dùng nhúng ảnh vào HTML template
def data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# Cắt sát viền trong suốt của logo và thu về chiều rộng width px
def crop_logo(src: Path, width: int) -> Image.Image:
    """Dùng chung cho logo trong PDF (prepare_logo) và logo trên header web app."""
    with Image.open(src) as orig_img:
        im = orig_img.convert("RGBA")
    im = im.crop(im.getbbox())
    return im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)


# Chuẩn bị file logo PDF
def prepare_logo(src: Path, dst: Path | None = None) -> None:
    """Cắt sát viền trong suốt và thu về ~1200px rộng (chạy 1 lần khi đổi logo). Mặc định ghi vào logo PDF."""
    crop_logo(src, 1200).save(dst or logo_pdf(), optimize=True)


# Filter Jinja: **đậm**, *nghiêng*, ++gạch chân++ -> thẻ span tương ứng
def bold_filter(text) -> Markup:
    """Escape trước để an toàn rồi mới đổi dấu thành <span class="k|i|u">."""
    safe = str(escape(text or ""))
    safe = BOLD_RE.sub(r'<span class="k">\1</span>', safe)
    safe = UNDERLINE_RE.sub(r'<span class="u">\1</span>', safe)
    return Markup(ITALIC_RE.sub(r'<span class="i">\1</span>', safe))


_env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html"]))
_env.filters["bold"] = bold_filter


# Render một file template HTML trong services/pdf/template/ bằng môi trường Jinja dùng chung
def render_template(template_name: str, **context) -> str:
    return _env.get_template(template_name).render(**context)


# CSS của PDF: phần đổi theo lần dựng + template.css tĩnh
def pdf_css(
    font_size: float,
    line_height: float,
    margin_top: float | None = None,
    margin_bottom: float | None = None,
) -> Markup:
    """Toàn bộ CSS của hồ sơ PDF, ghép bằng Python để template.html không còn biểu thức Jinja trong <style>."""
    m = PDF_MARGIN_MM
    top = m["top"] if margin_top is None else margin_top
    bottom = m["bottom"] if margin_bottom is None else margin_bottom
    return Markup("\n".join([
        f"@page {{ size: A4; margin: {top}mm {m['right']}mm {bottom}mm {m['left']}mm; }}",
        css_vars("pdf"),
        f"html, body, table, tr, td, th, div, p, span, h1, h2, ul, li {{ font-family:{FONT['serif-pdf']}; }}",
        f"body {{ font-size:{font_size}pt; line-height:{line_height}; }}",
        (TEMPLATE_DIR / "template.css").read_text(encoding="utf-8"),
    ]))


# Dựng HTML hồ sơ từ template chuẩn
def render_html(
    cv: dict,
    project: str,
    title: str,
    photo_bytes: bytes | None = None,
    font_size: float = 11.5,
    line_height: float = 1.42,
    compact: bool = False,
    lang: str = "vi",
) -> str:
    t = labels.texts(lang)
    return render_template(
        "template.html",
        cv=cv,
        project=(project or "").strip(),
        title=title,
        logo=data_uri(logo_pdf().read_bytes(), "image/png"),
        photo=data_uri(photo_bytes, "image/jpeg") if photo_bytes else None,
        compact=compact,
        css=pdf_css(font_size, line_height),
        company_info=company()["company"],
        ref_note=t["reference_note"],
        lang=lang,
        t=t,
    )


# Lỗi dựng PDF có thông điệp tiếng Việt viết sẵn, an toàn để hiện cho người dùng
class RenderError(RuntimeError):
    """Chỉ dùng cho lỗi của trình dựng (hết giờ, Chromium lỗi); chi tiết kỹ thuật nằm trong log."""


# Dựng một PDF từ HTML
def html_to_pdf(html: str, pdf_path: Path) -> None:
    """Dựng 1 bản PDF (xem html_to_pdf_batch)."""
    html_to_pdf_batch([html], [pdf_path])


# Dựng nhiều PDF trong một tiến trình render_worker
def html_to_pdf_batch(htmls: list[str], pdfs: list[Path], lang: str = "vi") -> None:
    """Dựng nhiều bản PDF trong MỘT lần gọi render_worker.py (1 tiến trình Python + 1 Chromium)."""
    with tempfile.TemporaryDirectory() as tmp:
        jobs = []
        for i, (html, pdf) in enumerate(zip(htmls, pdfs, strict=True)):
            f = Path(tmp) / f"cv_{i}.html"
            f.write_text(html, encoding="utf-8")
            jobs.append([str(f), str(pdf)])
        job_list = Path(tmp) / "jobs.json"
        job_list.write_text(json.dumps(jobs), encoding="utf-8")
        t0 = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, "-B", "-m", "services.pdf.render_worker", str(job_list), get_run_id(), lang],
                check=False,
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=render_timeout(),
            )
        except subprocess.TimeoutExpired:
            log_error(log, "RENDER_TIMEOUT", "render_worker không phản hồi sau %d giây (%d bản)", render_timeout(),
                      len(pdfs), exc_info=False)
            raise RenderError(f"Trình dựng PDF (Chromium) không phản hồi sau {render_timeout()} giây. "
                              "Hãy thử lại; nếu vẫn lỗi hãy báo người quản trị.") from None
    elapsed = time.monotonic() - t0
    if elapsed > render_timeout() * SLOW_RENDER_RATIO:
        log.warning("Dựng PDF chậm: %.1f giây cho %d bản (hết giờ ở %d giây) — kiểm tra CPU/RAM hoặc giảm "
                    "RENDER_MAX_CONCURRENT", elapsed, len(pdfs), render_timeout())
    if result.returncode != 0:
        log_error(log, "RENDER_WORKER_FAILED", "render_worker lỗi (mã %s):\n%s", result.returncode,
                  result.stderr[-4000:], exc_info=False)
        raise RenderError("Trình dựng PDF (Chromium) gặp lỗi. Chi tiết đã ghi vào log; "
                          "hãy thử lại, nếu vẫn lỗi hãy báo người quản trị.")


# Dựng PDF hoàn chỉnh, tự chọn cỡ chữ
def build_pdf(
    cv: dict,
    project: str,
    position: str,
    photo_bytes: bytes | None,
    out_dir: Path,
    d: date | None = None,
    lang: str = "vi",
) -> Path:
    """Dựng PDF bằng ngôn ngữ `lang`, tự chọn cỡ chữ để không có trang cuối gần trống."""
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = build_filename(position or cv.get("target_title") or "", cv["full_name"], d, lang)
    cv = labels.localize_cv(cv, lang)
    title = filename[:-4]
    target = out_dir / filename

    with tempfile.TemporaryDirectory() as tmp:
        variants = [Path(tmp) / f"variant_{i}.pdf" for i in range(len(FONT_SIZE_ATTEMPTS))]
        html_to_pdf_batch(
            [render_html(cv, project, title, photo_bytes, fs, lh, compact, lang)
             for fs, lh, compact in FONT_SIZE_ATTEMPTS],
            variants,
            lang,
        )
        chosen = pick_font_size([pdf_layout(p) for p in variants])
        target.write_bytes(write_metadata(variants[chosen].read_bytes()))
    return target


# Chọn bản cỡ chữ phù hợp giữa các biến thể đã render
def pick_font_size(layouts: list[tuple[int, float]]) -> int:
    """Trang cuối đủ đầy (>= 30%) hoặc chỉ 1 trang -> dùng cỡ chuẩn; không thì chọn bản nhỏ đầu tiên giảm được số trang."""
    first_page_count, first_fill = layouts[0]
    if first_fill >= LAST_PAGE_MIN_FILL or first_page_count == 1:
        return 0
    for i, (page_count, _) in enumerate(layouts[1:], start=1):
        if page_count < first_page_count:
            return i
    return 0


# Ghi phiên bản bộ trích xuất vào metadata PDF
def write_metadata(pdf_bytes: bytes, mode_note: str | None = None) -> bytes:
    """Ghi phiên bản bộ trích xuất vào trường keywords trong metadata PDF mà không đổi nội dung trang."""
    import pymupdf as fitz

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        meta = dict(doc.metadata or {})
        meta["keywords"] = mode_note or f"FillCV-LightHuman; extractor {extraction.extractor_version()}"
        doc.set_metadata(meta)
        return doc.tobytes()

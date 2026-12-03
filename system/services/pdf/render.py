# Gói services/pdf/: dựng PDF — template.html -> HTML -> Chromium (render_worker, tiến trình riêng).
"""Bước 2: dựng JSON hồ sơ thành HTML rồi xuất PDF chuẩn Light Human.

Hàm chính: build_pdf(cv, project, position, photo_bytes, out_dir, lang='vi') -> Path
`lang` = ngôn ngữ xuất PDF ('vi' | 'en'): nhãn cố định + tiêu đề mục chuẩn theo services/pdf/labels.py.
"""
import base64
from collections import OrderedDict
import io
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape
from PIL import Image, ImageOps

from infra.settings import PROJECT_ROOT, IMAGE_EXTENSIONS, company, logo_pdf, render_timeout
from infra.logging_setup import get_run_id, log_error
from infra.text_utils import sanitize_filename_part, strip_accents  # noqa: F401
from services.extraction import base as extraction
from services.pdf import labels
from services.pdf.pdf_utils import pdf_layout  # A3: hàm đo bố cục PDF nằm ở module riêng
from services.privacy import checks
from infra.tokens import FONT, PDF_MARGIN_MM, css_vars

log = logging.getLogger("render")   # giữ tên cũ cho log

# Chống ảnh giải nén quá lớn (decompression bomb)
if Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS > 50_000_000:
    Image.MAX_IMAGE_PIXELS = 50_000_000

DOCX_MAX_MEDIA_BYTES = 25 * 1024 * 1024
DOCX_MAX_TOTAL_BYTES = 50 * 1024 * 1024

TEMPLATE_DIR = Path(__file__).parent / "template"  # services/pdf/template/ — chứa template HTML & CSS
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

# Các mức cỡ chữ thử lần lượt (mục 4.5 SKILL.md): (cỡ chữ pt, line-height, thu gọn khoảng cách)
FONT_SIZE_ATTEMPTS = [(11.5, 1.42, False), (11.0, 1.38, True), (10.8, 1.34, True)]
# A6 (đã xác nhận là chủ ý): trang cuối dùng < 30% chiều cao -> thử cỡ chữ nhỏ hơn để lấp đầy.
# KHÁC ngưỡng 15% của checklist (checks.LAST_PAGE_ERROR_FILL): 30% là mức CỐ đạt, 15% mới là lỗi thật.
LAST_PAGE_MIN_FILL = 0.30
# Lượt dựng PDF mất quá tỉ lệ này của RENDER_TIMEOUT -> ghi WARNING (máy quá tải / thiếu RAM, sắp chạm hết giờ)
SLOW_RENDER_RATIO = 0.5


# ---------------------------------------------------------------------------
# Tên file (mục 3.6)
# ---------------------------------------------------------------------------

# Ngày hôm nay theo giờ Việt Nam
def today_vn() -> date:
    return datetime.now(VN_TZ).date()


# Tên file PDF chuẩn
def build_filename(position: str, full_name: str, d: date | None = None, lang: str = "vi") -> str:
    """'LH - CV <Vị trí> - <Họ tên> - <ddmmyyyy>.pdf', không dấu. Bản tiếng Anh thêm hậu tố ' - EN'."""
    d = d or today_vn()
    return (
        f"LH - CV {sanitize_filename_part(position)} - {sanitize_filename_part(full_name)} - "
        f"{d:%d%m%Y}{labels.texts(lang)['file_suffix']}.pdf"
    )


# ---------------------------------------------------------------------------
# Ảnh: logo + chân dung
# ---------------------------------------------------------------------------

# Đổi bytes thành data URI
def _data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# Cắt sát viền logo và đổi cỡ
def crop_logo(src: Path, width: int) -> Image.Image:
    """Cắt sát viền trong suốt của logo và đưa về chiều rộng `width` px (giữ tỉ lệ).

    Dùng chung cho logo trong PDF (prepare_logo) và logo trên header web app.
    """
    with Image.open(src) as orig_img:                      # Q3: đóng file logo sau khi đọc
        im = orig_img.convert("RGBA")
    im = im.crop(im.getbbox())
    return im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)


# Chuẩn bị file logo PDF
def prepare_logo(src: Path, dst: Path | None = None) -> None:
    """Cắt sát viền trong suốt và thu về ~1200px rộng (chạy 1 lần khi đổi logo). Mặc định ghi vào logo PDF."""
    crop_logo(src, 1200).save(dst or logo_pdf(), optimize=True)


PHOTO_ASPECT = 29 / 38               # khung ảnh chân dung 29x38 mm (mục 4.3 SKILL.md)

# ----- Tham số ảnh chân dung (bảng hardcode). Giá trị đã kiểm chứng bằng ảnh thật khi làm tính năng lấy ảnh;
# đổi giá trị nào thì chạy lại test ảnh và thử với vài CV thật. -----
FACE_DETECT_MAX_PX = 1600          # ảnh lớn hơn được thu nhỏ trước khi tìm mặt (cho nhanh)
FACE_SCALE_FACTOR = 1.1            # bước phóng của bộ dò Haar
FACE_MIN_NEIGHBORS = 6             # cao hơn = ít nhận nhầm chữ/hoa văn là mặt, nhưng dễ bỏ sót
FACE_MIN_SIZE_PX = 28        # bỏ qua "mặt" nhỏ hơn 28px
CROP_WIDTH_PER_FACE = 2.4          # khung cắt rộng ~2.4 lần khuôn mặt (lấy đầu + vai)
CROP_FACE_CENTER_Y = 0.40          # tâm khuôn mặt nằm ở 40% chiều cao khung
ROUND_AVATAR_MIN_PX = 40           # vùng không trong suốt nhỏ hơn -> không coi là avatar tròn
ROUND_AVATAR_CORNER_INSET = 0.04        # lùi vào 4% khi xét góc (tránh viền răng cưa)
ROUND_AVATAR_TRANSPARENT_ALPHA = 32      # alpha <= 32 coi là trong suốt
ROUND_AVATAR_SHRINK = 0.98          # thu khung trong elip thêm 2% cho chắc không chạm viền
PHOTO_MAX_WIDTH_PX = 600          # ảnh chân dung lưu tối đa 600px rộng
PHOTO_JPEG_QUALITY = 90
PORTRAIT_ASPECT = (1.05, 1.9)           # cao/rộng của ảnh "dọc" — chỉ nhận ảnh dọc khi KHÔNG tìm thấy mặt
ACCEPTED_ASPECT = (0.7, 1.9)      # cao/rộng chấp nhận (vuông, tròn, dọc)
BACKGROUND_IMAGE_PAGE_RATIO = 0.35        # ảnh hiển thị > 35% diện tích trang = ảnh nền / trang scan
EMBEDDED_IMAGE_MIN_PX = 80             # ảnh nhúng nhỏ hơn 80px -> icon
PHOTO_DISPLAY_MIN_PT = 40          # ảnh hiển thị nhỏ hơn 40pt -> icon
SCANNED_PAGE_DPI = 200              # độ phân giải dựng trang PDF scan để tìm mặt
PHOTO_SEARCH_PAGES = 2              # ảnh chân dung thường ở 1–2 trang đầu


# Bộ nhận diện khuôn mặt OpenCV (cache)
@lru_cache(maxsize=1)
def _face_detectors():
    """Tập các bộ nhận diện khuôn mặt Haar của OpenCV (frontal alt2, frontal default, profile)."""
    try:
        import cv2
    except ImportError:
        return []
    configs = [
        ("frontal_alt2", "haarcascade_frontalface_alt2.xml", 1.1, min(FACE_MIN_NEIGHBORS, 4)),
        ("frontal_default", "haarcascade_frontalface_default.xml", FACE_SCALE_FACTOR, FACE_MIN_NEIGHBORS),
        ("profile", "haarcascade_profileface.xml", 1.1, min(FACE_MIN_NEIGHBORS, 4)),
    ]
    detectors = []
    for tag, fname, sf, mn in configs:
        path = cv2.data.haarcascades + fname
        det = cv2.CascadeClassifier(path)
        if not det.empty():
            detectors.append((tag, det, sf, mn))
    return detectors


@lru_cache(maxsize=1)
def _face_detector():
    """Bộ nhận diện khuôn mặt Haar mặc định (giữ tương thích)."""
    dets = _face_detectors()
    for tag, det, _, _ in dets:
        if tag == "frontal_default":
            return det
    return dets[0][1] if dets else None


# Tìm khuôn mặt lớn nhất
def _find_face(im: Image.Image) -> tuple[int, int, int, int] | None:
    """Tìm khuôn mặt lớn nhất trong ảnh. Trả (x, y, w, h) theo pixel của ảnh gốc, hoặc None.

    Thử lần lượt frontal (alt2, default) và profile (góc nghiêng + lật ngang).
    """
    detectors = _face_detectors()
    if not detectors:
        return None
    import cv2
    import numpy as np

    gray = np.array(im.convert("L"))
    scale = min(1.0, FACE_DETECT_MAX_PX / max(gray.shape))            # ảnh quá lớn -> thu nhỏ cho nhanh
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    all_faces = []
    # 1. Thử nhận diện khuôn mặt chính diện trước
    for tag, det, sf, mn in detectors:
        if tag.startswith("frontal"):
            faces = det.detectMultiScale(
                gray,
                scaleFactor=sf,
                minNeighbors=mn,
                minSize=(FACE_MIN_SIZE_PX, FACE_MIN_SIZE_PX),
            )
            if len(faces) > 0:
                all_faces.extend(faces)
                break

    # 2. Nếu chưa thấy mặt chính diện, thử nhận diện mặt nghiêng (profile) và ảnh lật ngang
    if not all_faces:
        for tag, det, sf, mn in detectors:
            if tag == "profile":
                faces = det.detectMultiScale(
                    gray,
                    scaleFactor=sf,
                    minNeighbors=mn,
                    minSize=(FACE_MIN_SIZE_PX, FACE_MIN_SIZE_PX),
                )
                if len(faces) > 0:
                    all_faces.extend(faces)
                    break
                flipped = cv2.flip(gray, 1)
                f_flip = det.detectMultiScale(
                    flipped,
                    scaleFactor=sf,
                    minNeighbors=mn,
                    minSize=(FACE_MIN_SIZE_PX, FACE_MIN_SIZE_PX),
                )
                if len(f_flip) > 0:
                    w_img = gray.shape[1]
                    for (fx, fy, fw, fh) in f_flip:
                        orig_fx = w_img - (fx + fw)
                        all_faces.append((orig_fx, fy, fw, fh))
                    break

    if not all_faces:
        return None
    x, y, w, h = max(all_faces, key=lambda m: m[2] * m[3])
    return tuple(int(round(v / scale)) for v in (x, y, w, h))


# Khung 29:38 quanh khuôn mặt
def box_around_face(size: tuple[int, int], face: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Khung 29:38 lấy đầu + vai quanh khuôn mặt (mục 4.3 SKILL.md: selfie cắt quanh khuôn mặt).

    Rộng ~2.4 lần khuôn mặt, tâm mặt ở ~40% chiều cao khung; không vượt ra ngoài ảnh.
    """
    W, H = size
    x, y, w, h = face
    bw = w * CROP_WIDTH_PER_FACE
    bh = bw / PHOTO_ASPECT
    k = min(1.0, W / bw, H / bh)                      # khung lớn hơn ảnh -> thu nhỏ, giữ tỉ lệ
    bw, bh = bw * k, bh * k
    cx, cy = x + w / 2, y + h / 2
    left = min(max(cx - bw / 2, 0), W - bw)
    top = min(max(cy - bh * CROP_FACE_CENTER_Y, 0), H - bh)
    return round(left), round(top), round(left + bw), round(top + bh)


# Khung 29:38 nằm trong avatar tròn
def _box_inside_round_avatar(alpha: Image.Image) -> tuple[int, int, int, int] | None:
    """Avatar tròn/bo góc (4 góc trong suốt): trả khung 29:38 lớn nhất nằm gọn trong hình elip.

    Ảnh không trong suốt ở góc (ảnh tách nền bình thường...) -> None.
    """
    bbox = alpha.getbbox()
    if not bbox:
        return None
    l, t, r, b = bbox
    bw, bh = r - l, b - t
    if bw < ROUND_AVATAR_MIN_PX or bh < ROUND_AVATAR_MIN_PX:
        return None
    inset = ROUND_AVATAR_CORNER_INSET
    corners = [(l + bw * inset, t + bh * inset), (r - 1 - bw * inset, t + bh * inset),
           (l + bw * inset, b - 1 - bh * inset), (r - 1 - bw * inset, b - 1 - bh * inset)]
    if any(alpha.getpixel((round(x), round(y))) > ROUND_AVATAR_TRANSPARENT_ALPHA for x, y in corners):
        return None
    A, B, k = bw / 2, bh / 2, PHOTO_ASPECT                # elip bán trục A, B; khung rộng/cao = k
    h = 2 * A * B / (k * k * B * B + A * A) ** 0.5 * ROUND_AVATAR_SHRINK
    w = h * k
    cx, cy = l + A, t + B
    return round(cx - w / 2), round(cy - h / 2), round(cx + w / 2), round(cy + h / 2)


# Chuẩn hoá ảnh (xoay theo EXIF, thay nền trong suốt bằng trắng) và phát hiện avatar tròn nếu cần
def _prepare_portrait_rgb(img_bytes: bytes, detect_round: bool = False) -> tuple[Image.Image, tuple[int, int, int, int] | None]:
    """Mở ảnh chân dung, xoay đúng chiều EXIF và chuyển sang RGB nền trắng."""
    im = Image.open(io.BytesIO(img_bytes))
    im = ImageOps.exif_transpose(im)                  # xoay đúng chiều ảnh chụp từ điện thoại
    round_box = None
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")                       # ảnh đã tách nền -> đặt lên nền trắng
        if detect_round:
            round_box = _box_inside_round_avatar(im.getchannel("A"))
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    else:
        im = im.convert("RGB")
    return im, round_box


# Thu nhỏ ảnh vừa chiều rộng tối đa (nếu vượt) và nén ra JPEG chuẩn CV
def _encode_portrait_jpeg(im: Image.Image) -> bytes:
    """Giữ tỉ lệ hiện có của ảnh, giới hạn chiều rộng tối đa PHOTO_MAX_WIDTH_PX và xuất bytes JPEG."""
    if im.width > PHOTO_MAX_WIDTH_PX:
        new_h = max(1, round(im.height * PHOTO_MAX_WIDTH_PX / im.width))
        im = im.resize((PHOTO_MAX_WIDTH_PX, new_h), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=PHOTO_JPEG_QUALITY)
    return out.getvalue()


# Chuẩn hoá ảnh đã được người dùng tự cắt trên giao diện (không tự cắt lại theo khuôn mặt)
def normalize_portrait(img_bytes: bytes) -> bytes:
    """Chuẩn hoá ảnh chân dung do người dùng tự chọn khung cắt trên giao diện thành JPEG nền trắng."""
    im, _ = _prepare_portrait_rgb(img_bytes, detect_round=False)
    return _encode_portrait_jpeg(im)


# Cắt ảnh chân dung 29:38
def crop_portrait(img_bytes: bytes) -> bytes:
    """Cắt theo tỉ lệ 29:38 (quanh khuôn mặt nếu tìm thấy, không thì cắt giữa), KHÔNG mặt nạ tròn. Trả JPEG."""
    im, round_box = _prepare_portrait_rgb(img_bytes, detect_round=True)
    w, h = im.size
    ratio = PHOTO_ASPECT
    face = None if round_box else _find_face(im)
    if round_box:             # avatar tròn/bo góc -> khung 29:38 nằm gọn bên trong, không lộ góc
        box = round_box
    elif face:                  # có khuôn mặt -> cắt đầu + vai quanh mặt
        box = box_around_face((w, h), face)
    elif w / h > ratio:        # ảnh quá rộng -> cắt bớt hai bên
        nw = round(h * ratio)
        box = ((w - nw) // 2, 0, (w - nw) // 2 + nw, h)
    else:                      # ảnh quá cao -> cắt bớt, ưu tiên giữ phần trên (khuôn mặt)
        nh = round(w / ratio)
        top = min((h - nh) // 4, h - nh)
        box = (0, top, w, top + nh)
    im = im.crop(box)
    return _encode_portrait_jpeg(im)


# Chọn ảnh chân dung tốt nhất
def _pick_photo(candidates: list[tuple[bytes, float, int]]) -> bytes | None:
    """Chọn ảnh chân dung từ danh sách (ảnh, tỉ lệ cao/rộng khi hiển thị, độ ưu tiên vị trí).

    Có khuôn mặt hoặc avatar tròn bo góc -> ưu tiên. Không tìm được mặt -> chỉ nhận ảnh dọc (tránh lấy nhầm logo, mã QR vuông).
    """
    best = None
    for data, ratio, priority in candidates:
        try:
            with Image.open(io.BytesIO(data)) as orig_img:  # Q3
                im = orig_img.copy()
        except Exception as e:
            # R3: ảnh nhúng không đọc được (EMF, hỏng...) là chuyện thường gặp -> WARNING, bỏ qua ảnh đó
            log_error(log, "PHOTO_CANDIDATE_SKIPPED", "Bỏ qua một ảnh ứng viên không đọc được (%s)",
                      type(e).__name__, level=logging.WARNING)
            continue
        has_face = _find_face(im) is not None
        has_round = _box_inside_round_avatar(im.split()[-1]) is not None if "A" in im.mode else False
        if not has_face and not has_round and not (PORTRAIT_ASPECT[0] <= ratio <= PORTRAIT_ASPECT[1]):
            continue
        score = (has_face, has_round, priority, im.width * im.height)
        if best is None or score > best[0]:
            best = (score, data)
    return crop_portrait(best[1]) if best else None


# Lấy ảnh chân dung từ PDF
def extract_photo_from_pdf(pdf_bytes: bytes) -> bytes | None:
    """Tìm ảnh chân dung trong PDF gốc. Không có -> None.

    - Ảnh nhúng: nhận cả ảnh dọc, vuông, bo tròn; lọc theo kích thước HIỂN THỊ trên trang
      (bỏ icon nhỏ, bỏ ảnh nền/ảnh scan chiếm cả trang).
    - PDF scan (cả trang là 1 ảnh): dựng ảnh trang 1 rồi tìm khuôn mặt.
    """
    import pymupdf as fitz  # PyMuPDF

    candidates, has_scanned_page = [], False
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_no, page in enumerate(doc[:PHOTO_SEARCH_PAGES]):
            page_area = page.rect.width * page.rect.height
            for info in page.get_images(full=True):
                xref, w, h = info[0], info[2], info[3]
                rects = page.get_image_rects(xref)
                r = max(rects, key=lambda r: r.width * r.height) if rects else None
                if r is not None and r.width * r.height > BACKGROUND_IMAGE_PAGE_RATIO * page_area:
                    has_scanned_page = has_scanned_page or page_no == 0
                    continue
                if w < EMBEDDED_IMAGE_MIN_PX or h < EMBEDDED_IMAGE_MIN_PX or (r is not None and min(r.width, r.height) < PHOTO_DISPLAY_MIN_PT):
                    continue                          # icon / ảnh quá nhỏ
                ratio = r.height / r.width if r is not None else h / w
                if not (ACCEPTED_ASPECT[0] <= ratio <= ACCEPTED_ASPECT[1]):
                    continue
                pix = fitz.Pixmap(doc, xref)
                if pix.n - pix.alpha >= 4:            # CMYK -> RGB
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                smask = info[1]                       # lớp trong suốt (avatar tròn) nằm ở ảnh riêng
                if smask and not pix.alpha:
                    try:
                        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                    except Exception as e:
                        log_error(log, "PHOTO_SMASK_FAILED", "Không ghép được lớp trong suốt của ảnh (%s), dùng ảnh gốc",
                                  type(e).__name__, level=logging.WARNING)
                candidates.append((pix.tobytes("png"), ratio, -page_no))
        photo = _pick_photo(candidates)
        if photo is None and has_scanned_page:
            page_png = doc[0].get_pixmap(dpi=SCANNED_PAGE_DPI).tobytes("png")
            photo = extract_photo_from_image(page_png)
    return photo


# Lấy ảnh chân dung từ CV dạng ảnh
def extract_photo_from_image(img_bytes: bytes) -> bytes | None:
    """CV dạng ảnh (hoặc ảnh 1 trang PDF scan): tìm khuôn mặt rồi cắt quanh mặt. Không có mặt -> None."""
    with Image.open(io.BytesIO(img_bytes)) as orig_img:   # Q3
        im = ImageOps.exif_transpose(orig_img)
    if _find_face(im) is None:
        return None
    return crop_portrait(img_bytes)


# Lấy ảnh chân dung từ DOCX
def extract_photo_from_docx(docx_bytes: bytes) -> bytes | None:
    """Lấy ảnh chân dung trong DOCX (ảnh nằm trong word/media/), chặn zip bomb theo kích thước giải nén."""
    candidates = []
    total_read = 0
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        for info in z.infolist():
            filename = info.filename
            if not re.match(r"word/media/.+\.(png|jpe?g|bmp|gif|tiff?)$", filename, re.IGNORECASE):
                continue
            if info.file_size > DOCX_MAX_MEDIA_BYTES or total_read + info.file_size > DOCX_MAX_TOTAL_BYTES:
                log_error(log, "DOCX_ZIP_BOMB", "Bỏ qua ảnh DOCX vượt giới hạn giải nén", exc_info=False,
                          level=logging.WARNING)
                continue
            total_read += info.file_size
            data = z.read(filename)
            try:
                with Image.open(io.BytesIO(data)) as im:
                    w, h = im.size
            except Exception as e:
                log_error(log, "DOCX_IMAGE_SKIPPED", "Bỏ qua một ảnh trong DOCX không đọc được (%s)",
                          type(e).__name__, level=logging.WARNING)
                continue
            if w >= EMBEDDED_IMAGE_MIN_PX and h >= EMBEDDED_IMAGE_MIN_PX and ACCEPTED_ASPECT[0] <= h / w <= ACCEPTED_ASPECT[1]:
                candidates.append((data, h / w, 0))
    return _pick_photo(candidates)


# Lấy ảnh chân dung theo loại file
def extract_photo(file_bytes: bytes, filename: str) -> bytes | None:
    """Lấy ảnh chân dung từ CV gốc theo loại file. Lỗi bất kỳ -> None (không chặn luồng làm hồ sơ)."""
    ext = Path(filename).suffix.lower()
    try:
        if ext == ".pdf":
            return extract_photo_from_pdf(file_bytes)
        if ext == ".docx":
            return extract_photo_from_docx(file_bytes)
        if ext in IMAGE_EXTENSIONS:
            return extract_photo_from_image(file_bytes)
    except Exception:
        log_error(log, "PHOTO_EXTRACT_FAILED", "Lấy ảnh chân dung thất bại (file .%s) — hồ sơ tiếp tục không có ảnh",
                  ext.lstrip("."))
        return None
    return None


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

# Filter Jinja: **chữ** -> in đậm
def bold_filter(text) -> Markup:
    """Đổi **cụm từ** thành <span class="k">cụm từ</span>. Escape trước để an toàn."""
    safe = str(escape(text or ""))
    return Markup(re.sub(r"\*\*(.+?)\*\*", r'<span class="k">\1</span>', safe))


_env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html"]))
_env.filters["bold"] = bold_filter


# CSS của PDF: phần đổi theo lần dựng + template.css tĩnh
def pdf_css(font_size: float, line_height: float,
            margin_top: float | None = None, margin_bottom: float | None = None) -> Markup:
    """Toàn bộ CSS của hồ sơ PDF, ghép bằng Python để template.html không còn biểu thức Jinja trong <style>.

    Thứ tự giữ như bản cũ: lề @page (A7) -> biến màu (tokens.py) -> font/cỡ chữ của body -> template.css (tĩnh).
    template.css được đọc như file thường (Jinja không phân tích) nên viết gì trong đó cũng không làm vỡ template.
    """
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


# Dựng HTML hồ sơ từ template
def render_html(cv: dict, project: str, title: str, photo_bytes: bytes | None = None,
                font_size: float = 11.5, line_height: float = 1.42, compact: bool = False, lang: str = "vi") -> str:
    t = labels.texts(lang)
    return _env.get_template("template.html").render(
        cv=cv,
        project=(project or "").strip(),
        title=title,
        logo=_data_uri(logo_pdf().read_bytes(), "image/png"),
        photo=_data_uri(photo_bytes, "image/jpeg") if photo_bytes else None,
        compact=compact,
        css=pdf_css(font_size, line_height),                       # A7: lề, màu, font từ tokens.py
        company_info=company()["company"],                          # A4: header công ty
        ref_note=t["reference_note"],                               # A4: company.toml [pdf] / [pdf_en]
        lang=lang,
        t=t,                                                         # chữ cố định theo ngôn ngữ xuất
    )


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

# Lỗi dựng PDF có thông điệp tiếng Việt viết sẵn, an toàn để hiện cho người dùng
class RenderError(RuntimeError):
    """Chỉ dùng cho lỗi của trình dựng (hết giờ, Chromium lỗi); chi tiết kỹ thuật nằm trong log."""


# Dựng một PDF
def html_to_pdf(html: str, pdf_path: Path) -> None:
    """Dựng 1 bản PDF (xem html_to_pdf_batch)."""
    html_to_pdf_batch([html], [pdf_path])


# Dựng nhiều PDF trong một tiến trình render_worker
def html_to_pdf_batch(htmls: list[str], pdfs: list[Path], lang: str = "vi") -> None:
    """Dựng nhiều bản PDF trong MỘT lần gọi render_worker.py (1 tiến trình Python + 1 Chromium).

    Tiến trình riêng: xem giải thích trong render_worker.py.
    """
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
                [sys.executable, "-B", "-m", "services.pdf.render_worker", str(job_list), get_run_id(), lang],   # lang: footer
                cwd=PROJECT_ROOT,                  # chạy module trong package -> thư mục làm việc phải là gốc dự án
                capture_output=True, text=True, timeout=render_timeout(),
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
        # S5: chi tiết kỹ thuật (đường dẫn máy, traceback) chỉ vào log, giao diện chỉ hiện câu ngắn
        log_error(log, "RENDER_WORKER_FAILED", "render_worker lỗi (mã %s):\n%s", result.returncode,
                  result.stderr[-4000:], exc_info=False)
        raise RenderError("Trình dựng PDF (Chromium) gặp lỗi. Chi tiết đã ghi vào log; "
                          "hãy thử lại, nếu vẫn lỗi hãy báo người quản trị.")


# Dựng PDF hoàn chỉnh, tự chọn cỡ chữ
def build_pdf(cv: dict, project: str, position: str, photo_bytes: bytes | None,
              out_dir: Path, d: date | None = None, lang: str = "vi") -> Path:
    """Dựng PDF bằng ngôn ngữ `lang`, tự chọn cỡ chữ để không có trang cuối gần trống."""
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = build_filename(position or cv.get("target_title") or "", cv["full_name"], d, lang)
    cv = labels.localize_cv(cv, lang)          # bản sao: tiêu đề mục chuẩn, nhãn, ô số liệu theo ngôn ngữ xuất
    title = filename[:-4]
    target = out_dir / filename

    with tempfile.TemporaryDirectory() as tmp:
        # Dựng sẵn cả 3 cỡ chữ trong 1 lần mở Chromium (rẻ hơn nhiều so với mở lại cho mỗi cỡ chữ)
        variants = [Path(tmp) / f"variant_{i}.pdf" for i in range(len(FONT_SIZE_ATTEMPTS))]
        html_to_pdf_batch([render_html(cv, project, title, photo_bytes, fs, lh, compact, lang)
                           for fs, lh, compact in FONT_SIZE_ATTEMPTS], variants, lang)
        chosen = pick_font_size([pdf_layout(p) for p in variants])
        target.write_bytes(write_metadata(variants[chosen].read_bytes()))
    return target


# Chọn bản cỡ chữ phù hợp
def pick_font_size(layouts: list[tuple[int, float]]) -> int:
    """Chọn bản dùng trong các bản thử cỡ chữ [(số trang, độ đầy trang cuối), ...] — đúng luật cũ:

    bản đầu (cỡ chuẩn) ổn (trang cuối đủ đầy hoặc chỉ 1 trang) -> dùng; không thì lấy bản chữ nhỏ ĐẦU TIÊN
    giúp bớt được 1 trang so với bản đầu; không bản nào bớt được trang -> vẫn dùng bản đầu.
    """
    first_page_count, first_fill = layouts[0]
    if first_fill >= LAST_PAGE_MIN_FILL or first_page_count == 1:
        return 0
    for i, (page_count, _) in enumerate(layouts[1:], start=1):
        if page_count < first_page_count:
            return i
    return 0


# Ghi phiên bản bộ trích xuất vào metadata PDF
def write_metadata(pdf_bytes: bytes, mode_note: str | None = None) -> bytes:
    """Ghi phiên bản bộ trích xuất vào metadata PDF (trường keywords) — biết hồ sơ do bộ đọc nào tạo.

    Giữ nguyên tiêu đề (= tên file, checklist kiểm tra) và mọi metadata khác; nội dung trang không đổi.
    """
    import pymupdf as fitz
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        meta = dict(doc.metadata or {})
        meta["keywords"] = mode_note or f"FillCV-LightHuman; extractor {extraction.extractor_version()}"
        doc.set_metadata(meta)
        return doc.tobytes()


# ---------------------------------------------------------------------------
# Chế độ chỉ chèn Header & Footer (giữ nguyên kiểu CV gốc)
# ---------------------------------------------------------------------------

MM_TO_PT = 72.0 / 25.4


# Dựng HTML chỉ chứa header Light Human và đủ số trang trống để Chromium gắn footer từng trang
def render_header_footer_html(project: str, title: str, page_count: int = 1, lang: str = "vi") -> str:
    """Dựng HTML khung header trang 1 + phân trang để Chromium render header và footer chuẩn."""
    t = labels.texts(lang)
    return _env.get_template("header_footer.html").render(
        project=(project or "").strip(),
        title=title,
        logo=_data_uri(logo_pdf().read_bytes(), "image/png"),
        css=pdf_css(11.5, 1.42, margin_top=10, margin_bottom=14),
        company_info=company()["company"],
        lang=lang,
        t=t,
        page_count=max(1, page_count),
    )


# Tìm khung bao nội dung thực tế của trang (cắt bỏ lề trắng thừa của CV gốc để phóng đúng kích thước chuẩn)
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


# Lấy mẫu màu nền xung quanh vùng cần che để phần xoá contact hoà với nền (trắng hoặc sidebar màu)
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


_ORG_OR_SCHOOL_RE = re.compile(
    r"\b(?:đại học|dai hoc|cao đẳng|cao dang|học viện|hoc vien|trung cấp|thpt|thcs|"
    r"university|college|academy|school|công ty|cong ty|tập đoàn|tnhh|cổ phần|corporation|company)\b",
    re.IGNORECASE,
)


# Mốc thời gian "03/2020", "15/08/2020": có dạng số/số giống số nhà nên phải loại ra trước khi dò địa chỉ
_DATE_TOKEN_RE = re.compile(r"\b(?:\d{1,2}\s*/\s*)?(?:0?[1-9]|1[0-2])\s*/\s*(?:19|20)\d{2}\b")


# Kiểm tra đoạn ngắn có phải địa chỉ liên hệ cá nhân không (tránh xoá nhầm tên trường/công ty hay câu mô tả dài)
def _is_contact_address_segment(seg: str, page_idx: int, page_y_ratio: float, line_has_contact: bool) -> bool:
    from services.extraction.rules import text_patterns as tp

    cleaned = re.sub(r"^[•·●▪*\-–\s]+", "", seg).strip()
    if not cleaned or len(cleaned.split()) > 10:
        return False
    if tp.ADDRESS_LABEL.match(cleaned):
        return True
    if _ORG_OR_SCHOOL_RE.search(cleaned):
        return False
    if not (line_has_contact or (page_idx == 0 and page_y_ratio <= 0.35)):
        return False
    # Bỏ mốc thời gian trước khi dò địa chỉ: "03/2020 – Nay" không phải số nhà "12/5"
    return bool(tp.ADDRESS.search(_DATE_TOKEN_RE.sub(" ", cleaned)))


_OCR_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._+\-]{2,}\s*@\s*[A-Za-z0-9.,\-]{3,}"
    r"|[A-Za-z0-9._+\-]{3,}(?:@|\s*[©®]\s*|\s+)(?:gmail|yahoo|outlook|hotmail|icloud|protonmail|ymail|live)[.,]?(?:com|vn)\b",
    re.IGNORECASE,
)


# Tìm thêm email/SĐT bị OCR rơi dấu chấm hoặc tách khoảng trắng quanh '@'
def _tolerant_contact_ranges(seg_text: str, page_idx: int, page_y_ratio: float, line_has_contact: bool) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for m in _OCR_EMAIL_RE.finditer(seg_text):
        ranges.append((m.start(), m.end()))
    # Đoạn toàn số ngắn ở dải liên hệ đầu trang hoặc cùng dòng với email/SĐT (không phải mốc năm 2022 - 2025)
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
    import statistics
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

        # 2. Tách dòng thành các ô ngang cách nhau bởi khoảng trống lớn (vd SĐT | Email | Địa chỉ)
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
            # Lập chỉ mục ký tự của từng từ trong seg_text để khoanh đúng nhóm từ khớp regex
            spans: list[tuple[int, int, tuple[float, float, float, float, str]]] = []
            pos = 0
            for idx, w in enumerate(seg):
                if idx > 0:
                    pos += 1
                end = pos + len(w[4])
                spans.append((pos, end, w))
                pos = end

            matched_ranges: list[tuple[int, int]] = []
            for kind, val in checks.scan_text(seg_text, keep_contact=False):
                start = seg_text.find(val)
                if start >= 0:
                    matched_ranges.append((start, start + len(val)))
            matched_ranges.extend(_tolerant_contact_ranges(seg_text, page_idx, page_y_ratio, line_has_contact))
            if _is_contact_address_segment(seg_text, page_idx, page_y_ratio, line_has_contact):
                # Bỏ dấu đầu dòng nếu có và che phần giá trị sau ':' hoặc toàn bộ đoạn địa chỉ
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


# Cắt bỏ liên kết và thông tin liên hệ trên từng trang PDF gốc (hỗ trợ cả PDF chữ, PDF scan/ảnh và file ảnh)
def _redact_pdf_contacts(doc, lang: str | None = None) -> None:
    """Xoá link liên hệ ngoài và redact SĐT, email, đường link, MXH, ngày sinh đầy đủ, địa chỉ liên hệ.

    Nếu `lang == "en"` và đã cài gói `eng`, dùng thẳng gói `eng` (1 lượt) thay vì chạy lặp nhiều ngôn ngữ.
    """
    from services.extraction.rules import ocr

    for page_idx, page in enumerate(doc):
        # 1. Xoá hyperlink liên hệ (mailto, tel, URL ngoài Light Human)
        for lnk in list(page.get_links()):
            uri = (lnk.get("uri") or "").strip()
            if not uri:
                continue
            low = uri.lower()
            if low.startswith(("mailto:", "tel:")) or (
                low.startswith(("http://", "https://", "www.")) and not checks._is_allowed("Đường link", uri)
            ):
                page.delete_link(lnk)

        # 2. Tìm vùng che từ lớp chữ vector (nếu trang có chữ vector thật)
        rects_to_redact = []
        raw_words = page.get_text("words") or []
        vector_words = [(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4])) for w in raw_words if w[4]]
        if not ocr.page_is_picture(page):
            rects_to_redact.extend(_find_contact_rects_from_words(vector_words, page.rect, page_idx))
            # Dự phòng bằng search_for cho trường hợp từ nằm rời span trong text layer
            candidates: list[str] = [val for _, val in checks.scan_text(page.get_text("text"), keep_contact=False)]
            for val in sorted(set(candidates), key=len, reverse=True):
                found = page.search_for(val)
                if not found:
                    compact = re.sub(r"\s+", " ", val).strip()
                    if compact and compact != val:
                        found = page.search_for(compact)
                rects_to_redact.extend(found)

        # 3. Với PDF scan/ảnh hoặc file ảnh (hoặc trang 1 có ảnh nhưng lớp chữ chưa bắt được liên hệ nào) -> dùng OCR 1 lượt theo đúng ngôn ngữ đã chọn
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


_HF_BASE_CACHE_MAX = 16
_hf_base_cache: OrderedDict[tuple[str, str, int, str], bytes] = OrderedDict()
_hf_base_lock = threading.Lock()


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
        html_to_pdf_batch([html], [base_pdf_path], lang=lang)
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
    out_filename = build_filename(position or "", stem_name, d, lang)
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

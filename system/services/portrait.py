# Gói services/portrait.py: dò khuôn mặt OpenCV, cắt ảnh chân dung 29:38 và trích ảnh từ PDF/DOCX/ảnh gốc.
"""Xử lý ảnh chân dung ứng viên tách khỏi luồng dựng PDF.

Hàm chính:
  - extract_photo(file_bytes, filename) -> bytes | None: trích ảnh chân dung từ CV (PDF, DOCX, PNG/JPG).
  - crop_portrait(img_bytes) -> bytes: tự cắt khung 29:38 quanh khuôn mặt và xuất JPEG.
  - normalize_portrait(img_bytes) -> bytes: chuẩn hoá ảnh đã cắt thủ công trên UI sang JPEG nền trắng.
"""
import io
import logging
import re
import zipfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from infra.logging_setup import log_error
from infra.settings import IMAGE_EXTENSIONS

log = logging.getLogger("render")

# Chống ảnh giải nén quá lớn (decompression bomb)
if Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS > 50_000_000:
    Image.MAX_IMAGE_PIXELS = 50_000_000

DOCX_MAX_MEDIA_BYTES = 25 * 1024 * 1024
DOCX_MAX_TOTAL_BYTES = 50 * 1024 * 1024

PHOTO_ASPECT = 29 / 38                    # khung ảnh chân dung 29x38 mm (mục 4.3 SKILL.md)

# Tham số dò mặt & cắt ảnh đã kiểm chứng trên CV thật; đổi giá trị cần chạy lại test ảnh
FACE_DETECT_MAX_PX = 1600                 # ảnh lớn hơn được thu nhỏ trước khi tìm mặt
FACE_SCALE_FACTOR = 1.1                   # bước phóng của bộ dò Haar
FACE_MIN_NEIGHBORS = 6                    # cao hơn = ít nhận nhầm chữ/hoa văn là mặt, nhưng dễ bỏ sót
FACE_MIN_SIZE_PX = 28                     # bỏ qua "mặt" nhỏ hơn 28px
FACE_MAX_FLAT = 0.5                       # 3 sắc độ phổ biến nhất phủ > 50% vùng "mặt" -> chữ/biểu tượng màu phẳng, không phải ảnh
CROP_WIDTH_PER_FACE = 2.4                 # khung cắt rộng ~2.4 lần khuôn mặt (lấy đầu + vai)
CROP_FACE_CENTER_Y = 0.40                 # tâm khuôn mặt nằm ở 40% chiều cao khung
ROUND_AVATAR_MIN_PX = 40                  # vùng không trong suốt nhỏ hơn -> không coi là avatar tròn
ROUND_AVATAR_CORNER_INSET = 0.04          # lùi vào 4% khi xét góc (tránh viền răng cưa)
ROUND_AVATAR_TRANSPARENT_ALPHA = 32       # alpha <= 32 coi là trong suốt
ROUND_AVATAR_SHRINK = 0.98                # thu khung trong elip thêm 2% cho chắc không chạm viền
ROUND_FRAME_PER_FACE = (1.2, 6.0)         # khung ảnh tròn quanh mặt: bán kính 1.2–6 lần cỡ "mặt" dò được
ROUND_FRAME_MIN_CIRCULARITY = 0.9         # đường viền phải gần tròn (diện tích / hình tròn bao ngoài)
PHOTO_MAX_WIDTH_PX = 600                  # ảnh chân dung lưu tối đa 600px rộng
RAW_PHOTO_MAX_WIDTH_PX = 1200             # ảnh gốc trích từ CV giữ tới 1200px để cắt nét trên giao diện
PHOTO_JPEG_QUALITY = 90
PORTRAIT_ASPECT = (1.05, 1.9)             # cao/rộng của ảnh dọc — chỉ nhận khi KHÔNG tìm thấy mặt
ACCEPTED_ASPECT = (0.55, 2.4)             # cao/rộng chấp nhận (vuông, tròn, dọc, toàn thân)
BACKGROUND_IMAGE_PAGE_RATIO = 0.35        # ảnh hiển thị > 35% diện tích trang = ảnh nền / trang scan
EMBEDDED_IMAGE_MIN_PX = 80                # ảnh nhúng nhỏ hơn 80px -> icon
PHOTO_DISPLAY_MIN_PT = 40                 # ảnh hiển thị nhỏ hơn 40pt -> icon
SCANNED_PAGE_DPI = 200                    # độ phân giải dựng trang PDF scan để tìm mặt
PHOTO_SEARCH_PAGES = 2                    # ảnh chân dung thường ở 1–2 trang đầu


# Nạp tập bộ nhận diện khuôn mặt Haar của OpenCV (cache)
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


# Bộ nhận diện khuôn mặt Haar mặc định (giữ để kiểm tra nhanh khi cần)
@lru_cache(maxsize=1)
def _face_detector():
    dets = _face_detectors()
    for tag, det, _, _ in dets:
        if tag == "frontal_default":
            return det
    return dets[0][1] if dets else None


# Tìm khuôn mặt lớn nhất trong ảnh
def _find_face(im: Image.Image) -> tuple[int, int, int, int] | None:
    """Tìm khuôn mặt lớn nhất trong ảnh. Trả (x, y, w, h) theo pixel của ảnh gốc, hoặc None."""
    detectors = _face_detectors()
    if not detectors:
        return None
    import cv2
    import numpy as np

    gray = np.array(im.convert("L"))
    scale = min(1.0, FACE_DETECT_MAX_PX / max(gray.shape))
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
            faces = [f for f in faces if _photo_like(gray, f)]
            if faces:
                all_faces.extend(faces)
                break

    # 2. Nếu chưa thấy mặt chính diện, thử mặt nghiêng (profile) và ảnh lật ngang
    if not all_faces:
        for tag, det, sf, mn in detectors:
            if tag == "profile":
                faces = det.detectMultiScale(
                    gray,
                    scaleFactor=sf,
                    minNeighbors=mn,
                    minSize=(FACE_MIN_SIZE_PX, FACE_MIN_SIZE_PX),
                )
                faces = [f for f in faces if _photo_like(gray, f)]
                if faces:
                    all_faces.extend(faces)
                    break
                flipped = cv2.flip(gray, 1)
                f_flip = det.detectMultiScale(
                    flipped,
                    scaleFactor=sf,
                    minNeighbors=mn,
                    minSize=(FACE_MIN_SIZE_PX, FACE_MIN_SIZE_PX),
                )
                f_flip = [f for f in f_flip if _photo_like(flipped, f)]
                if f_flip:
                    w_img = gray.shape[1]
                    for (fx, fy, fw, fh) in f_flip:
                        all_faces.append((w_img - (fx + fw), fy, fw, fh))
                    break

    if not all_faces:
        return None
    x, y, w, h = max(all_faces, key=lambda m: m[2] * m[3])
    return tuple(round(v / scale) for v in (x, y, w, h))


# Vùng "mặt" có nhiều sắc độ như ảnh chụp; chữ in đậm đen/trắng hay biểu tượng hình người màu phẳng -> nhận nhầm
def _photo_like(gray, face) -> bool:
    import numpy as np

    x, y, w, h = (int(v) for v in face)
    box = gray[y:y + h, x:x + w]
    if box.size == 0:
        return False
    hist = np.bincount((box // 8).ravel(), minlength=32) / box.size
    return float(np.sort(hist)[-3:].sum()) <= FACE_MAX_FLAT


# Tính khung 29:38 quanh khuôn mặt
def box_around_face(size: tuple[int, int], face: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Khung 29:38 lấy đầu + vai quanh khuôn mặt; rộng ~2.4 lần khuôn mặt, tâm mặt ở ~40% chiều cao."""
    W, H = size
    x, y, w, h = face
    bw = w * CROP_WIDTH_PER_FACE
    bh = bw / PHOTO_ASPECT
    k = min(1.0, W / bw, H / bh)
    bw, bh = bw * k, bh * k
    cx, cy = x + w / 2, y + h / 2
    left = min(max(cx - bw / 2, 0), W - bw)
    top = min(max(cy - bh * CROP_FACE_CENTER_Y, 0), H - bh)
    return round(left), round(top), round(left + bw), round(top + bh)


# Khung 29:38 nằm gọn trong avatar tròn
def _box_inside_round_avatar(alpha: Image.Image) -> tuple[int, int, int, int] | None:
    """Avatar tròn/bo góc (4 góc trong suốt): trả khung 29:38 lớn nhất nằm gọn trong hình elip."""
    bbox = alpha.getbbox()
    if not bbox:
        return None
    l, t, r, b = bbox
    bw, bh = r - l, b - t
    if bw < ROUND_AVATAR_MIN_PX or bh < ROUND_AVATAR_MIN_PX:
        return None
    inset = ROUND_AVATAR_CORNER_INSET
    corners = [
        (l + bw * inset, t + bh * inset),
        (r - 1 - bw * inset, t + bh * inset),
        (l + bw * inset, b - 1 - bh * inset),
        (r - 1 - bw * inset, b - 1 - bh * inset),
    ]
    if any(alpha.getpixel((round(x), round(y))) > ROUND_AVATAR_TRANSPARENT_ALPHA for x, y in corners):
        return None
    return _box_in_ellipse(l + bw / 2, t + bh / 2, bw / 2, bh / 2)


# Khung 29:38 lớn nhất nằm gọn trong elip tâm (cx, cy), bán trục A (ngang), B (dọc)
def _box_in_ellipse(cx: float, cy: float, A: float, B: float) -> tuple[int, int, int, int]:
    k = PHOTO_ASPECT
    h = 2 * A * B / (k * k * B * B + A * A) ** 0.5 * ROUND_AVATAR_SHRINK
    w = h * k
    return round(cx - w / 2), round(cy - h / 2), round(cx + w / 2), round(cy + h / 2)


# Khung ảnh tròn bao quanh khuôn mặt trên trang CV dựng thành ảnh (avatar tròn Canva); trả (tâm x, tâm y, bán kính)
def _round_frame_around(im: Image.Image, face: tuple[int, int, int, int]) -> tuple[float, float, float] | None:
    """Bộ dò Haar hay chỉ bắt được một phần mặt nghiêng/tóc che (vùng miệng-cằm) -> khung cắt quanh "mặt" lệch hẳn.
    Ảnh nằm trong khung tròn thì lấy đường viền tròn NHỎ NHẤT chứa tâm "mặt" (mép trong của viền) làm khung ảnh."""
    import cv2
    import numpy as np

    gray = np.array(im.convert("L"))
    edges = cv2.dilate(cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 120), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    x, y, w, h = face
    fx, fy, size = x + w / 2, y + h / 2, max(w, h)
    best = None
    for c in contours:
        (cx, cy), r = cv2.minEnclosingCircle(c)
        if not ROUND_FRAME_PER_FACE[0] * size <= r <= ROUND_FRAME_PER_FACE[1] * size:
            continue
        if (fx - cx) ** 2 + (fy - cy) ** 2 >= r * r or cv2.contourArea(c) < ROUND_FRAME_MIN_CIRCULARITY * np.pi * r * r:
            continue
        if best is None or r < best[2]:
            best = (cx, cy, r)
    return best


# Chuẩn hoá ảnh (xoay theo EXIF, thay nền trong suốt bằng trắng) và phát hiện avatar tròn nếu cần
def _prepare_portrait_rgb(
    img_bytes: bytes, detect_round: bool = False
) -> tuple[Image.Image, tuple[int, int, int, int] | None]:
    """Mở ảnh chân dung, xoay đúng chiều EXIF và chuyển sang RGB nền trắng."""
    im = Image.open(io.BytesIO(img_bytes))
    im = ImageOps.exif_transpose(im)
    round_box = None
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        if detect_round:
            round_box = _box_inside_round_avatar(im.getchannel("A"))
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    else:
        im = im.convert("RGB")
    return im, round_box


# Thu nhỏ ảnh vừa chiều rộng tối đa (nếu vượt) và nén ra JPEG chuẩn CV
def _encode_portrait_jpeg(im: Image.Image, max_width: int = PHOTO_MAX_WIDTH_PX) -> bytes:
    """Giữ tỉ lệ hiện có của ảnh, giới hạn chiều rộng tối đa và xuất bytes JPEG."""
    if im.width > max_width:
        new_h = max(1, round(im.height * max_width / im.width))
        im = im.resize((max_width, new_h), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=PHOTO_JPEG_QUALITY)
    return out.getvalue()


# Chuẩn hoá ảnh đã được người dùng tự cắt trên giao diện (không tự cắt lại theo khuôn mặt)
def normalize_portrait(img_bytes: bytes, max_width: int = PHOTO_MAX_WIDTH_PX) -> bytes:
    """Chuẩn hoá ảnh chân dung thành JPEG nền trắng, giữ nguyên toàn bộ khung ảnh."""
    im, _ = _prepare_portrait_rgb(img_bytes, detect_round=False)
    return _encode_portrait_jpeg(im, max_width=max_width)


# Cắt ảnh chân dung 29:38
def crop_portrait(img_bytes: bytes) -> bytes:
    """Cắt theo tỉ lệ 29:38 (quanh khuôn mặt nếu tìm thấy, không thì cắt giữa), KHÔNG mặt nạ tròn. Trả JPEG."""
    im, round_box = _prepare_portrait_rgb(img_bytes, detect_round=True)
    w, h = im.size
    ratio = PHOTO_ASPECT
    face = None if round_box else _find_face(im)
    frame = _round_frame_around(im, face) if face else None
    if round_box:
        box = round_box
    elif frame:
        box = _box_in_ellipse(frame[0], frame[1], frame[2], frame[2])
    elif face:
        box = box_around_face((w, h), face)
    elif w / h > ratio:
        nw = round(h * ratio)
        box = ((w - nw) // 2, 0, (w - nw) // 2 + nw, h)
    else:
        nh = round(w / ratio)
        top = min((h - nh) // 4, h - nh)
        box = (0, top, w, top + nh)
    return _encode_portrait_jpeg(im.crop(box))


# Chọn ảnh chân dung tốt nhất và trả kèm bản gốc chưa cắt để người dùng tự căn chỉnh
def _pick_photo_with_raw(candidates: list[tuple[bytes, float, int]]) -> tuple[bytes | None, bytes | None]:
    """Ưu tiên ảnh có khuôn mặt hoặc avatar tròn; trả về (ảnh cắt 29:38, ảnh gốc đủ khung)."""
    best = None
    for data, ratio, priority in candidates:
        try:
            with Image.open(io.BytesIO(data)) as orig_img:
                im = orig_img.copy()
        except Exception as e:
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
    if not best:
        return None, None
    return crop_portrait(best[1]), normalize_portrait(best[1], max_width=RAW_PHOTO_MAX_WIDTH_PX)


# Chọn ảnh chân dung tốt nhất trong danh sách ứng viên
def _pick_photo(candidates: list[tuple[bytes, float, int]]) -> bytes | None:
    """Ưu tiên ảnh có khuôn mặt hoặc avatar tròn; không thấy mặt thì chỉ nhận ảnh dọc để tránh logo/QR."""
    return _pick_photo_with_raw(candidates)[0]


# Lấy ảnh chân dung (cả bản cắt 29:38 và bản gốc) từ PDF
def extract_photo_from_pdf_with_raw(pdf_bytes: bytes) -> tuple[bytes | None, bytes | None]:
    """Tìm ảnh chân dung trong PDF gốc, trả về (ảnh cắt 29:38, ảnh gốc chưa cắt)."""
    import pymupdf as fitz

    candidates, has_scanned_page = [], False
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_no, page in enumerate(doc[:PHOTO_SEARCH_PAGES]):
            page_area = page.rect.width * page.rect.height
            for info in page.get_images(full=True):
                xref, w, h = info[0], info[2], info[3]
                rects = page.get_image_rects(xref)
                r = max(rects, key=lambda rect: rect.width * rect.height) if rects else None
                if r is not None and r.width * r.height > BACKGROUND_IMAGE_PAGE_RATIO * page_area:
                    has_scanned_page = has_scanned_page or page_no == 0
                    continue
                if (
                    w < EMBEDDED_IMAGE_MIN_PX
                    or h < EMBEDDED_IMAGE_MIN_PX
                    or (r is not None and min(r.width, r.height) < PHOTO_DISPLAY_MIN_PT)
                ):
                    continue
                ratio = r.height / r.width if r is not None else h / w
                if not (ACCEPTED_ASPECT[0] <= ratio <= ACCEPTED_ASPECT[1]):
                    continue
                pix = fitz.Pixmap(doc, xref)
                if pix.n - pix.alpha >= 4:
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                smask = info[1]
                if smask and not pix.alpha:
                    try:
                        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                    except Exception as e:
                        log_error(log, "PHOTO_SMASK_FAILED", "Không ghép được lớp trong suốt của ảnh (%s), dùng ảnh gốc",
                                  type(e).__name__, level=logging.WARNING)
                candidates.append((pix.tobytes("png"), ratio, -page_no))
        photo, raw_photo = _pick_photo_with_raw(candidates)
        if photo is None and has_scanned_page:
            page_png = doc[0].get_pixmap(dpi=SCANNED_PAGE_DPI).tobytes("png")
            photo, raw_photo = extract_photo_from_image_with_raw(page_png)
    return photo, raw_photo


# Lấy ảnh chân dung từ PDF
def extract_photo_from_pdf(pdf_bytes: bytes) -> bytes | None:
    """Tìm ảnh chân dung trong PDF gốc (lọc icon/ảnh nền, hỗ trợ PDF scan trang 1)."""
    return extract_photo_from_pdf_with_raw(pdf_bytes)[0]


# Lấy ảnh chân dung (cả bản cắt 29:38 và bản gốc) từ CV dạng ảnh
def extract_photo_from_image_with_raw(img_bytes: bytes) -> tuple[bytes | None, bytes | None]:
    """CV dạng ảnh (hoặc ảnh 1 trang PDF scan): chỉ trả vùng avatar quanh mặt, không trả toàn trang CV."""
    with Image.open(io.BytesIO(img_bytes)) as orig_img:
        im = ImageOps.exif_transpose(orig_img)
    if _find_face(im) is None:
        return None, None
    cropped = crop_portrait(img_bytes)
    return cropped, cropped


# Lấy ảnh chân dung từ CV dạng ảnh
def extract_photo_from_image(img_bytes: bytes) -> bytes | None:
    """CV dạng ảnh (hoặc ảnh 1 trang PDF scan): tìm khuôn mặt rồi cắt quanh mặt. Không có mặt -> None."""
    return extract_photo_from_image_with_raw(img_bytes)[0]


# Lấy ảnh chân dung (cả bản cắt 29:38 và bản gốc) từ DOCX
def extract_photo_from_docx_with_raw(docx_bytes: bytes) -> tuple[bytes | None, bytes | None]:
    """Lấy ảnh chân dung trong DOCX (word/media/), trả về (ảnh cắt 29:38, ảnh gốc chưa cắt)."""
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
    return _pick_photo_with_raw(candidates)


# Lấy ảnh chân dung từ DOCX
def extract_photo_from_docx(docx_bytes: bytes) -> bytes | None:
    """Lấy ảnh chân dung trong DOCX (word/media/), chặn zip bomb theo kích thước giải nén."""
    return extract_photo_from_docx_with_raw(docx_bytes)[0]


# Lấy ảnh chân dung (cả bản cắt 29:38 và bản gốc chưa cắt) theo loại file
def extract_photo_with_raw(file_bytes: bytes, filename: str) -> tuple[bytes | None, bytes | None]:
    """Lấy ảnh chân dung từ CV gốc theo loại file, trả (ảnh cắt 29:38, ảnh gốc chưa cắt)."""
    ext = Path(filename).suffix.lower()
    try:
        if ext == ".pdf":
            return extract_photo_from_pdf_with_raw(file_bytes)
        if ext == ".docx":
            return extract_photo_from_docx_with_raw(file_bytes)
        if ext in IMAGE_EXTENSIONS:
            return extract_photo_from_image_with_raw(file_bytes)
    except Exception:
        log_error(log, "PHOTO_EXTRACT_FAILED", "Lấy ảnh chân dung thất bại (file .%s) — hồ sơ tiếp tục không có ảnh",
                  ext.lstrip("."))
        return None, None
    return None, None


# Lấy ảnh chân dung theo loại file
def extract_photo(file_bytes: bytes, filename: str) -> bytes | None:
    """Lấy ảnh chân dung từ CV gốc theo loại file. Lỗi bất kỳ -> None (không chặn luồng làm hồ sơ)."""
    return extract_photo_with_raw(file_bytes, filename)[0]


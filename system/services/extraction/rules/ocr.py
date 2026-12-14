"""Nhận dạng chữ (OCR) offline cho CV dạng ảnh và PDF scan — gọi chương trình Tesseract cài trên máy chủ (không mạng).

Luồng: ảnh -> tiền xử lý (xoay theo EXIF, xoá bóng, nắn nghiêng, đưa về cỡ ~300 DPI) -> `tesseract ... tsv` -> từng từ kèm
vị trí và độ tin cậy -> ghép thành các `Line` giống hệt dòng của bộ đọc PDF -> dùng chung phần nhận 2 cột, dọn dòng
(`pdf_text.layout_page` / `finalize_lines`) và toàn bộ giai đoạn phía sau. Không ghi nội dung chữ nhận dạng vào log.

Không dùng lớp OCR của PyMuPDF: nó làm mất khoảng trắng sau một số chữ có dấu ("Kếtoán", "Phụtrách"); gọi thẳng
Tesseract thì đúng ("Kế toán", "Phụ trách").
"""
import functools
import io
import itertools
import logging
import os
import re
import shutil
import statistics
import subprocess
import time

from infra import settings
from infra.logging_setup import log_error
from services.extraction.rules import line_ocr, pdf_text, rulebook
from services.extraction.rules.pdf_text import Line, Span, TextQualityError, TooManyPagesError

TIMEOUT_MESSAGE = ("Nhận dạng chữ trong ảnh mất quá lâu nên đã dừng — hãy gửi bản PDF hoặc ảnh nhỏ hơn, "
                   "hoặc nhập tay, đối chiếu tab CV gốc.")
TOO_LARGE_MESSAGE = ("Ảnh/trang CV quá lớn để nhận dạng chữ — hãy gửi ảnh nhỏ hơn hoặc bản PDF khổ A4, "
                     "hoặc nhập tay, đối chiếu tab CV gốc.")

log = logging.getLogger("app")

KEEP_SYMBOLS = set("-–—&+/|:@%.,")
# Chữ "nay" (cuối khoảng thời gian "T6/2025 - nay") bị font tròn đọc nhầm: "a" một nét -> o/d, "y" -> u/ụ
NAY_MISREADS = {"ngụ", "ngu", "nau", "noy", "nqy", "ndy", "nòy", "nơy", "nạy", "ngy", "nây"}


def _ocr_config() -> dict:
    """Lấy cấu hình OCR từ rulebook (file extraction_rules.toml -> [ocr])."""
    return rulebook.rules().get("ocr", {})


def _get_ocr(key: str, default):
    """Lấy giá trị OCR config với fallback về mặc định."""
    return _ocr_config().get(key, default)


# Các hằng số OCR lấy từ config (có giá trị mặc định khớp với extraction_rules.toml)
OCR_DPI = _get_ocr("dpi", 300)
PAGE_WIDTH_PT = _get_ocr("page_width_pt", 600)
LONG_SIDE_MIN = _get_ocr("long_side_min", 2200)
LONG_SIDE_MAX = _get_ocr("long_side_max", 3600)
MAX_UPSCALE = _get_ocr("max_upscale", 3.0)
MAX_PIXELS = _get_ocr("max_pixels", 50_000_000)
BORDER = _get_ocr("border", 30)
SIDEBAR_MIN_HEIGHT = _get_ocr("sidebar_min_height", 0.5)
SIDEBAR_MAX_WIDTH = _get_ocr("sidebar_max_width", 0.5)
PANEL_SCAN_WIDTH = _get_ocr("panel_scan_width", 400)
PANEL_DARK_LEVEL = _get_ocr("panel_dark_level", 90)
PANEL_MIN_AREA = _get_ocr("panel_min_area", 0.04)
PANEL_MAX_AREA = _get_ocr("panel_max_area", 0.85)
PANEL_FILL = _get_ocr("panel_fill", 0.8)
BANNER_MIN_AREA = _get_ocr("banner_min_area", 0.004)
BANNER_MIN_WIDTH = _get_ocr("banner_min_width", 0.25)
BANNER_MIN_RATIO = _get_ocr("banner_min_ratio", 4.0)
BANNER_LIGHT_MIN = _get_ocr("banner_light_min", 0.02)
BANNER_LIGHT_MAX = _get_ocr("banner_light_max", 0.4)
BULLET_DOT_MIN = _get_ocr("bullet_dot_min", 0.25)
BULLET_DOT_GAP = _get_ocr("bullet_dot_gap", 2.5)
ATTACH_MAX_GAP = _get_ocr("attach_max_gap", 3.0)
ICON_MIN_SIZE = _get_ocr("icon_min_size", 0.025)
ICON_MAX_SIZE = _get_ocr("icon_max_size", 0.09)
ICON_NEIGHBOR = _get_ocr("icon_neighbor", 1.5)
ICON_TEXT_RATIO = _get_ocr("icon_text_ratio", 0.75)
ICON_CLOSE = _get_ocr("icon_close", 0.005)
ICON_INK_LEVEL = _get_ocr("icon_ink_level", 200)
RECOVER_WORD_GAP = _get_ocr("recover_word_gap", 0.012)
RECOVER_MIN_H = _get_ocr("recover_min_h", 0.008)
RECOVER_MAX_H = _get_ocr("recover_max_h", 0.06)
RECOVER_MIN_INK = _get_ocr("recover_min_ink", 0.08)
RECOVER_MIN_CONF = _get_ocr("recover_min_conf", 60)
RECOVER_MAX_LINES = _get_ocr("recover_max_lines", 40)
RECOVER_MIN_SECONDS = _get_ocr("recover_min_seconds", 2.0)
MIN_RENDER_DPI = _get_ocr("min_render_dpi", 100)
PICTURE_COVER = _get_ocr("picture_cover", 0.8)
MIN_WORDS = _get_ocr("min_words", 15)
TAB_GAP = _get_ocr("tab_gap", 1.6)
SKEW_RANGE = _get_ocr("skew_range", 8.0)
SKEW_MIN = _get_ocr("skew_min", 0.4)
ENGLISH_LANG = _get_ocr("english_lang", "eng")
ENGLISH_MIN_WORDS = _get_ocr("english_min_words", 40)
ENGLISH_MAX_VI_RATIO = _get_ocr("english_max_vi_ratio", 0.04)
BULLET_MAX_HEIGHT = _get_ocr("bullet_max_height", 0.55)
JUNK_MAX_CONF = _get_ocr("junk_max_conf", 40)


# Đường dẫn chương trình Tesseract (None nếu máy chủ chưa cài)
@functools.lru_cache(maxsize=1)
def _tesseract_path() -> str | None:
    return shutil.which("tesseract")


# Các gói ngôn ngữ Tesseract đang cài trên máy chủ
@functools.lru_cache(maxsize=1)
def _installed_langs() -> frozenset[str]:
    exe = _tesseract_path()
    if not exe:
        return frozenset()
    try:
        out = subprocess.run([exe, "--list-langs"], check=False, capture_output=True, timeout=15, text=True, encoding="utf-8")
    except (OSError, subprocess.SubprocessError) as e:
        # OCR sẽ tự tắt: phải để lại dấu vết, nếu không ảnh/PDF scan chuyển nhập tay mà không ai biết vì sao
        log_error(log, "OCR_UNAVAILABLE", "Không hỏi được danh sách ngôn ngữ của Tesseract (%s) — OCR bị tắt",
                  type(e).__name__)
        return frozenset()
    return frozenset(l.strip() for l in out.stdout.splitlines()[1:] if l.strip())


# OCR dùng được không: bật trong cấu hình, có chương trình Tesseract và đủ gói ngôn ngữ yêu cầu
def available() -> bool:
    if not settings.ocr_enabled() or not _tesseract_path():
        return False
    return set(settings.ocr_langs().split("+")) <= _installed_langs()


# Xoá nhớ tạm về Tesseract (dùng trong test khi đổi PATH / cấu hình)
def reset_cache() -> None:
    _tesseract_path.cache_clear()
    _installed_langs.cache_clear()


# Đưa ảnh về cỡ hợp lý: nhỏ thì phóng to (chữ nhỏ Tesseract đọc kém), quá lớn thì thu nhỏ
def _fit_size(gray):
    import cv2

    h, w = gray.shape[:2]
    long_side = max(h, w)
    if long_side < LONG_SIDE_MIN:
        scale = min(MAX_UPSCALE, LONG_SIDE_MIN / long_side)
        return cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if long_side > LONG_SIDE_MAX:
        scale = LONG_SIDE_MAX / long_side
        return cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return gray


# Tìm các mảng nền tối chữ sáng (thanh bên, dải đầu trang của CV thiết kế); trả khung bao [(x0, y0, x1, y1)] theo điểm ảnh
def _dark_panels(gray) -> list[tuple[int, int, int, int]]:
    import cv2
    import numpy as np

    _h, w = gray.shape
    scale = PANEL_SCAN_WIDTH / w if w > PANEL_SCAN_WIDTH else 1.0
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    blurred = cv2.GaussianBlur(small, (0, 0), sigmaX=3)
    page_area = small.shape[0] * small.shape[1]
    boxes = []
    # Lượt 1: mảng nền tối (thanh bên tối, dải đầu trang tối)
    dark = (blurred < PANEL_DARK_LEVEL).astype(np.uint8)
    dark_mask = np.zeros_like(dark)
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw * bh < PANEL_MIN_AREA * page_area or bw * bh > PANEL_MAX_AREA * page_area:
            continue
        if dark[y:y + bh, x:x + bw].mean() < PANEL_FILL:
            continue
        dark_mask[y:y + bh, x:x + bw] = 1
        boxes.append(tuple(int(v / scale) for v in (x, y, x + bw, y + bh)))

    # Lượt 1b: dải banner tối chữ sáng (tên vị trí của từng công việc) — quá nhỏ cho lượt 1, và chữ trắng chiếm gần hết
    # chiều cao dải nên chẻ vùng tối thành mảnh rời: đóng (close) mặt nạ tối để lấp nét chữ trước khi tìm khối
    raw_dark = (small < PANEL_DARK_LEVEL).astype(np.uint8)
    closed = cv2.morphologyEx(raw_dark, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours_b, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours_b:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw * bh >= PANEL_MIN_AREA * page_area or dark_mask[y:y + bh, x:x + bw].any():
            continue
        if closed[y:y + bh, x:x + bw].mean() < PANEL_FILL:
            continue
        if not _is_banner(small[y:y + bh, x:x + bw], bw, bh, small.shape[1], page_area):
            continue
        dark_mask[y:y + bh, x:x + bw] = 1
        boxes.append(_tight_box(gray, tuple(int(v / scale) for v in (x, y, x + bw, y + bh))))

    # Lượt 2: mảng nền màu trung bình (xanh rêu, xanh dương, cam đất...) có chữ sáng bên trong
    mid = ((blurred < 185) & (dark_mask == 0)).astype(np.uint8)
    contours2, _ = cv2.findContours(mid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours2:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw * bh < PANEL_MIN_AREA * page_area or bw * bh > PANEL_MAX_AREA * page_area:
            continue
        if mid[y:y + bh, x:x + bw].mean() < PANEL_FILL:
            continue
        patch = small[y:y + bh, x:x + bw]
        med = float(np.median(patch))
        p95 = float(np.percentile(patch, 95))
        light_share = float((patch > med + 30).mean())
        if med < 180 and (p95 - med) >= 40 and 0.01 <= light_share <= 0.40:
            boxes.append(tuple(int(v / scale) for v in (x, y, x + bw, y + bh)))
    return boxes


# Khối tối nhỏ là dải banner chữ sáng: thanh ngang đủ rộng, có nét sáng bên trong (thanh kỹ năng đặc thì không)
def _is_banner(patch, bw: int, bh: int, page_w: int, page_area: int) -> bool:
    import numpy as np

    if bw < BANNER_MIN_RATIO * bh or bw < BANNER_MIN_WIDTH * page_w or bw * bh < BANNER_MIN_AREA * page_area:
        return False
    med = float(np.median(patch))
    light_share = float((patch > med + 30).mean())
    return float(np.percentile(patch, 99)) - med >= 40 and BANNER_LIGHT_MIN <= light_share <= BANNER_LIGHT_MAX


# Thu khung banner (tìm trên ảnh thu nhỏ + làm mờ nên rộng hơn thật) về đúng mép nền tối, để khi đảo màu
# phần nền trắng quanh banner không hoá thành viền đen bị đọc nhầm thành chữ
def _tight_box(gray, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    import numpy as np

    x0, y0, x1, y1 = box
    dark = gray[y0:y1, x0:x1] < PANEL_DARK_LEVEL
    rows = np.flatnonzero(dark.mean(axis=1) > 0.5)
    cols = np.flatnonzero(dark.mean(axis=0) > 0.5)
    if not len(rows) or not len(cols):
        return box
    return x0 + int(cols[0]), y0 + int(rows[0]), x0 + int(cols[-1]) + 1, y0 + int(rows[-1]) + 1


# Đảo màu riêng từng mảng nền tối để cả trang đồng nhất nền sáng chữ tối
def _invert_boxes(gray, boxes):
    out = gray.copy()
    for x0, y0, x1, y1 in boxes:
        out[y0:y1, x0:x1] = 255 - out[y0:y1, x0:x1]
    return out


# Xoá bóng / ánh sáng không đều của ảnh chụp; ảnh nền tối chữ sáng thì đảo màu
def _flatten_background(gray):
    import cv2
    import numpy as np

    if np.median(gray) < 100:
        gray = 255 - gray
    h, w = gray.shape
    k = max(9, (min(h, w) // 80) | 1)
    # dãn nở xoá nét chữ mảnh -> còn lại nền; làm mờ mạnh để ra mặt phẳng sáng, rồi chia để san đều
    background = cv2.dilate(gray, np.ones((k, k), np.uint8))
    background = cv2.GaussianBlur(background, (0, 0), sigmaX=max(10, min(h, w) / 30))
    flat = cv2.divide(gray, background, scale=255)
    if np.ptp(flat) < 16:                                      # ảnh gần như một màu (trang trắng): không kéo giãn tương phản
        return np.full_like(gray, 255)
    return cv2.normalize(flat, None, 0, 255, cv2.NORM_MINMAX)


# Xoay ảnh quanh tâm một góc (độ, dương = ngược chiều kim đồng hồ); phần trống tô theo `border`
def _rotate(img, angle: float, border: int, interpolation):
    import cv2

    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=interpolation, borderMode=cv2.BORDER_CONSTANT, borderValue=border)


# Ước lượng độ nghiêng của trang (độ) bằng cách tìm góc làm các dòng chữ "thẳng hàng" nhất
def _estimate_skew(gray) -> float:
    import cv2
    import numpy as np

    h, w = gray.shape
    scale = min(1.0, 900 / max(h, w))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]

    # Điểm "thẳng hàng" của trang khi xoay một góc (càng cao càng thẳng)
    def score(angle: float) -> float:
        # dòng chữ nằm ngang thì tổng điểm ảnh mực theo từng hàng dao động mạnh (hàng chữ / khe giữa hai dòng)
        return float(np.var(_rotate(ink, angle, 0, cv2.INTER_NEAREST).sum(axis=1)))

    coarse = max(np.arange(-SKEW_RANGE, SKEW_RANGE + 0.01, 0.5), key=score)
    fine = max(np.arange(coarse - 0.5, coarse + 0.51, 0.1), key=score)
    return float(fine)


# Nắn thẳng ảnh bị nghiêng (chụp lệch); lệch quá ít thì giữ nguyên
def _deskew(gray):
    import cv2

    angle = _estimate_skew(gray)
    if abs(angle) < SKEW_MIN:
        return gray
    return _rotate(gray, angle, 255, cv2.INTER_CUBIC)


# Xoá các thanh ngang đặc (thanh tiến độ kỹ năng) để Tesseract không đọc nhầm thành chữ rác
def _mask_bars(gray):
    import cv2
    import numpy as np

    ink = (gray < 150).astype(np.uint8)
    # RETR_LIST (không phải EXTERNAL): mép mảng nền đã đảo màu hay thành một khung tối bao quanh cả thanh bên,
    # lấy đường viền ngoài cùng thì các thanh nằm trong khung không bao giờ được xét
    cnts, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = gray
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw >= 4 * bh and 8 <= bh <= 60 and ink[y:y + bh, x:x + bw].mean() > 0.85:
            if out is gray:
                out = gray.copy()
            cv2.rectangle(out, (x, y), (x + bw, y + bh), 255, -1)
    return out


# Xoá biểu tượng lớn đứng trước chữ (bánh răng, cúp... trước tiêu đề/ý của CV thiết kế): Tesseract coi dòng chứa nó
# là hình và bỏ luôn chữ bên cạnh ("KỸ NĂNG" mất hẳn). Biểu tượng = khối gần vuông CAO HƠN HẲN chữ ngay bên phải;
# chữ to như họ tên ("LÊ VĂN AN") có từ bên cạnh cao bằng nó nên không bị xoá.
def _mask_icons(gray):
    import cv2
    import numpy as np

    page_w = gray.shape[1]
    k = max(3, int(page_w * ICON_CLOSE) | 1)
    # gom các nét rời của một biểu tượng (vòng tròn nhạt, răng cưa) thành một khối; chữ trong từ cũng gom thành khối từ
    ink = cv2.morphologyEx((gray < ICON_INK_LEVEL).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    cnts, _ = cv2.findContours(ink, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = [cv2.boundingRect(c) for c in cnts]
    out = gray
    for x, y, bw, bh in boxes:
        if not (ICON_MIN_SIZE * page_w <= bh <= ICON_MAX_SIZE * page_w and 0.8 <= bw / bh <= 1.25):
            continue
        mid = y + bh / 2
        right = [b for b in boxes if x + bw <= b[0] <= x + bw + bh * ICON_NEIGHBOR and b[1] <= mid <= b[1] + b[3]]
        if not right:
            continue                                           # không có chữ bên phải: không phải biểu tượng đầu dòng
        nearest = min(right, key=lambda b: b[0])
        if nearest[3] > bh * ICON_TEXT_RATIO:
            continue                                           # chữ bên cạnh cao ngang: chữ cái to, không phải biểu tượng
        if any(x - bh * ICON_NEIGHBOR <= b[0] + b[2] < x and b[1] <= mid <= b[1] + b[3] for b in boxes):
            continue                                           # có chữ sát bên trái: từ ngắn dấu chồng ("về"), không phải biểu tượng đầu dòng
        if out is gray:
            out = gray.copy()
        cv2.rectangle(out, (x, y), (x + bw, y + bh), 255, -1)
    return out


# Chuẩn bị ảnh cho Tesseract và tìm các mảng nền tối cần đọc riêng; trả (ảnh xám PIL, khung các mảng trên ảnh đó)
def prepare_page(data: bytes, deskew: bool = True):
    """Ảnh đã xoay theo EXIF, bỏ nền trong suốt, đúng cỡ, đảo màu mảng tối, xoá bóng, nắn nghiêng (tuỳ chọn), thêm lề trắng.
    Ảnh phải nắn nghiêng thì khung mảng tối không còn khớp -> trả danh sách rỗng (đọc cả trang một lượt)."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    im = Image.open(io.BytesIO(data))                          # chỉ đọc phần đầu file, chưa giải mã điểm ảnh
    if im.width * im.height > MAX_PIXELS:
        raise TextQualityError(TOO_LARGE_MESSAGE)
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, "white")
        base.alpha_composite(rgba)
        im = base
    rgb = _fit_size(np.asarray(im.convert("RGB")))
    lum = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    boxes = _dark_panels(lum)
    inv = _invert_boxes(rgb, boxes)
    if not boxes and np.median(lum) < 100:
        inv = 255 - inv
    # Lấy kênh tối nhất (min R,G,B) để chữ màu sáng (vàng cam, xanh nhạt) trên nền sáng vẫn giữ độ tương phản
    gray = _mask_bars(inv.min(axis=2))
    flat = _mask_bars(_flatten_background(gray))
    # Tăng tương phản quanh nền trắng (255) để chữ màu nhạt (vàng cam) đậm rõ hơn khi Tesseract nhị phân hoá
    flat = np.clip((flat.astype(np.float32) - 255.0) * 1.5 + 255.0, 0, 255).astype(np.uint8)
    # Thanh kỹ năng nhiều màu trên mảng nền tối chỉ đậm hẳn sau khi làm phẳng nền + tăng tương phản -> xoá thêm lượt nữa
    flat = _mask_icons(_mask_bars(flat))
    straight = _deskew(flat) if deskew else flat
    if straight is not flat:
        boxes = []
    boxes = [(x0 + BORDER, y0 + BORDER, x1 + BORDER, y1 + BORDER) for x0, y0, x1, y1 in boxes]
    return ImageOps.expand(Image.fromarray(straight), border=BORDER, fill=255), boxes


# Chuẩn bị ảnh cho Tesseract (chỉ lấy ảnh, không cần khung các mảng nền tối)
def prepare_image(data: bytes):
    """Trả ảnh xám PIL. Ảnh hỏng / quá lớn -> ném lỗi (probe_file đã bắt trước đó)."""
    return prepare_page(data)[0]


# Số giây còn lại tới hạn chót (mốc time.monotonic()); không có hạn chót -> OCR_TIMEOUT cho một lần gọi
def _remaining(deadline: float | None) -> float:
    return settings.ocr_timeout() if deadline is None else deadline - time.monotonic()


# Chạy Tesseract một lần trên một ảnh, trả danh sách từ [{block, par, line, word, x, y, w, h, conf, text}]
def run_tesseract(img, langs: str | None = None, psm: int = 3, deadline: float | None = None) -> list[dict]:
    """`deadline`: hạn chót chung của cả trang — lần gọi này chỉ được dùng phần thời gian còn lại."""
    exe = _tesseract_path()
    if not exe:
        raise TextQualityError("Máy chủ chưa cài bộ nhận dạng chữ (OCR) nên chưa đọc được CV dạng ảnh — "
                               "hãy gửi bản PDF, hoặc nhập tay, đối chiếu tab CV gốc.")
    timeout = _remaining(deadline)
    if timeout <= 0:
        raise TextQualityError(TIMEOUT_MESSAGE)
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    cmd = [exe, "stdin", "stdout", "-l", langs or settings.ocr_langs(), "--oem", "1", "--psm", str(psm), "--dpi", str(OCR_DPI), "tsv"]
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}              # 1 luồng/lượt: nhiều lượt đọc cùng lúc không tranh CPU
    try:
        done = subprocess.run(cmd, check=False, input=buf.getvalue(), capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise TextQualityError(TIMEOUT_MESSAGE) from None
    if done.returncode != 0:
        log.warning("Tesseract thoát với mã %s", done.returncode)        # không ghi stderr/stdout (có thể chứa chữ CV)
        raise TextQualityError("Bộ nhận dạng chữ (OCR) gặp lỗi khi đọc ảnh — hãy gửi bản PDF, hoặc nhập tay, "
                               "đối chiếu tab CV gốc.")
    return parse_tsv(done.stdout.decode("utf-8", "replace"))


# Đọc bảng TSV của Tesseract thành danh sách từ (chỉ lấy dòng cấp "từ", có chữ và độ tin cậy hợp lệ)
def parse_tsv(tsv: str) -> list[dict]:
    words = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        text = cols[11].strip()
        try:
            conf = float(cols[10])
            if not text or conf < 0:
                continue
            words.append({"block": int(cols[2]), "par": int(cols[3]), "line": int(cols[4]), "word": int(cols[5]),
                          "x": int(cols[6]), "y": int(cols[7]), "w": int(cols[8]), "h": int(cols[9]),
                          "conf": conf, "text": text})
        except ValueError:
            continue
    return words


# Độ tin cậy trung bình (0-100), mỗi từ tính theo số chữ cái để từ dài nặng hơn ký hiệu lẻ
def mean_confidence(words: list[dict]) -> float:
    weight = [(max(1, sum(c.isalnum() for c in w["text"])), w["conf"]) for w in words]
    total = sum(n for n, _ in weight)
    return sum(n * c for n, c in weight) / total if total else 0.0


# Nhóm từ theo dòng của Tesseract: {(vùng, lượt đọc, block, par, line): [từ theo thứ tự]}
def _group_lines(words: list[dict]) -> dict[tuple, list[dict]]:
    """`region` (0 = phần còn lại của trang, k = mảng nền tối thứ k) và `pass` (0 = lượt chính, k = dòng đọc bù thứ k)
    được gắn khi ghép kết quả nhiều lần gọi Tesseract — mỗi lần gọi đều đánh số block lại từ 1."""
    groups: dict[tuple, list[dict]] = {}
    for w in words:
        key = (w.get("region", 0), w.get("pass", 0), w["block"], w["par"], w["line"])
        groups.setdefault(key, []).append(w)
    for ws in groups.values():
        ws.sort(key=lambda w: w["x"])          # theo vị trí (không theo số thứ tự): dòng có thể nhận thêm từ đọc bù
    return groups


# Sửa dấu "/" của ngày bị đọc nhầm ("4!2024", "07I2026" -> "4/2024", "07/2026") và email rớt dấu "." trước đuôi miền
def _fix_date_token(text: str) -> str:
    m = re.fullmatch(r"(0?[1-9]|1[0-2])[Il|1!](19[5-9]\d|20[0-4]\d)", text)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m_mail = re.fullmatch(r"([\w.+\-]+@[a-z0-9\-]{3,})(com|net|org|vn|edu|gov|info|biz|io)", text, re.IGNORECASE)
    if m_mail:
        return f"{m_mail.group(1)}.{m_mail.group(2)}"
    return text


# Dòng dạng "<ký hiệu ngắn> TIÊU ĐỀ IN HOA": ký hiệu đầu dòng là biểu tượng của tiêu đề (CV thiết kế), không phải chữ
def _icon_before_heading(ws: list[dict]) -> bool:
    """Biểu tượng đọc ra chữ thường/ký hiệu ("e", "@") -> bỏ. Đọc ra chữ HOA ("(ÉP", "ĐI", "O") thì chỉ bỏ khi phần
    còn lại khớp bảng tiêu đề còn cả dòng thì không."""
    if len(ws) < 2 or len(ws[0]["text"]) > 3:
        return False
    # ký hiệu rời giữa biểu tượng và tiêu đề ("@ : MỤC TIÊU") bỏ qua; chính nó bị bỏ ở lượt xét kế tiếp
    rest_tokens = [w["text"] for w in ws[1:] if any(c.isalnum() for c in w["text"])]
    if not rest_tokens:
        return False
    known = bool(rulebook.match_heading(" ".join(rest_tokens)))
    if known and not rulebook.match_heading(" ".join([ws[0]["text"], *rest_tokens])):
        return True
    if not all(t.isalpha() and t.isupper() and len(t) >= 2 for t in rest_tokens):
        return False
    return not ws[0]["text"].isupper() and len(rest_tokens) >= 2


# Loại bỏ từ thuộc dòng bị Tesseract tách trùng chồng lên cùng toạ độ (giữ dòng có độ tin cậy cao hơn)
def _drop_overlapping_lines(words: list[dict]) -> list[dict]:
    lines = list(_group_lines(words).items())
    if len(lines) < 2:
        return words
    meta = []
    for k, ws in lines:
        x0 = min(w["x"] for w in ws)
        y0 = min(w["y"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws)
        y1 = max(w["y"] + w["h"] for w in ws)
        good_chars = sum(len(w["text"]) for w in ws if w["conf"] >= 60)
        meta.append((k, ws, x0, y0, x1, y1, (good_chars, mean_confidence(ws), len(ws), x1 - x0)))
    drop_keys: set[tuple] = set()
    for i, (k1, _, x10, y10, x11, y11, s1) in enumerate(meta):
        for k2, _, x20, y20, x21, y21, s2 in meta[i + 1:]:
            if k1[0] != k2[0]:
                continue
            oy = min(y11, y21) - max(y10, y20)
            ox = min(x11, x21) - max(x10, x20)
            min_h = max(1, min(y11 - y10, y21 - y20))
            min_w = max(1, min(x11 - x10, x21 - x20))
            if oy >= min_h * 0.5 and ox >= min_w * 0.5:
                drop_keys.add(k2 if s1 >= s2 else k1)
    if not drop_keys:
        return words
    return [w for w in words if (w.get("region", 0), w.get("pass", 0), w["block"], w["par"], w["line"]) not in drop_keys]


# Làm sạch kết quả Tesseract: đổi dấu đầu dòng bị đọc nhầm ("e", "se", "¢"...) về "•", bỏ rác quanh khung ảnh/hoạ tiết, sửa ngày
def clean_words(words: list[dict]) -> list[dict]:
    """Dấu đầu dòng nhận ra theo KÍCH THƯỚC (rất thấp so với chữ cùng dòng) chứ không theo ký tự, vì mỗi CV vẽ một kiểu."""
    words = _drop_overlapping_lines(words)
    out = []
    for ws in _group_lines(words).values():
        body = [w["h"] for w in ws if len(w["text"]) >= 3 and w["conf"] >= 50] or [w["h"] for w in ws]
        ref = statistics.median(body)
        prev = None
        start = len(out)
        for i, w in enumerate(ws):
            gap = w["x"] - (prev["x"] + prev["w"]) if prev else 1 << 30
            starts_item = prev is None or gap > ref * TAB_GAP
            if starts_item:
                # Tách đoạn tới TAB_GAP kế tiếp để kiểm tra "<biểu tượng> TIÊU ĐỀ IN HOA" (kể cả ở đầu dòng hoặc cột bên)
                seg = [w]
                for nxt in ws[i + 1:]:
                    if nxt["x"] - (seg[-1]["x"] + seg[-1]["w"]) > ref * TAB_GAP:
                        break
                    seg.append(nxt)
                if _icon_before_heading(seg):
                    continue
            if len(w["text"]) <= 3 and w["h"] < ref * BULLET_MAX_HEIGHT and starts_item and i + 1 < len(ws):
                w = {**w, "text": "•", "conf": 100.0}                  # dấu đầu dòng (ký hiệu nhỏ đứng đầu mục)
            elif not any(c.isalnum() for c in w["text"]) and w["text"] not in KEEP_SYMBOLS:
                continue                                                # ký hiệu lạ đứng riêng: rác
            elif w["text"] == "|" and (prev is None or i + 1 == len(ws)):
                continue                                                # "|" đầu/cuối dòng: mép khung/banner, không ngăn gì
            elif len(w["text"]) <= 2 and w["conf"] < JUNK_MAX_CONF:
                continue                                                # ngắn + độ tin cậy thấp: rác
            elif (len(out) - start >= 2 and w["text"].rstrip(".,;").lower() in NAY_MISREADS
                  and out[-1]["text"] in ("-", "–", "—") and re.search(r"\d{4}$", out[-2]["text"])):
                w = {**w, "text": "nay"}                                # "T6/2025 - ngụ": chữ "nay" của font tròn
            else:
                w = {**w, "text": _fix_date_token(w["text"])}
            out.append(w)
            prev = w
    return fix_pairs(out)


# Sửa các cặp từ hay đọc sai trong từng dòng (chạy cả sau khi VietOCR đọc lại, vì bước đó ghi đè chữ)
def fix_pairs(words: list[dict]) -> list[dict]:
    fixed = {}
    for ws in _group_lines(words).values():
        for a, b in itertools.pairwise(ws):
            new = _fix_pair(a, b)
            if new is not a:
                fixed[id(a)] = new
    return [fixed.get(id(w), w) for w in words] if fixed else words


# Cặp từ OCR hay đọc sai dấu, từ sau xác định đúng từ trước ("QUÁN TRỊ" -> "QUẢN TRỊ"); khoá đã bỏ hoa
PAIR_FIXES = {("quán", "trị"): "quản"}


# Sửa từ đầu của cặp nếu khớp PAIR_FIXES, giữ kiểu HOA / Hoa đầu từ
def _fix_pair(w: dict, nxt: dict) -> dict:
    fixed = PAIR_FIXES.get((w["text"].lower(), nxt["text"].rstrip(".,;:").lower()))
    if not fixed:
        return w
    text = fixed.upper() if w["text"].isupper() else (fixed.capitalize() if w["text"][:1].isupper() else fixed)
    return {**w, "text": text}


# Họ phổ biến bị OCR rơi/sai dấu ở chữ in hoa -> dạng đúng (chỉ những họ không nhập nhằng khi bỏ dấu)
SURNAMES = {"nguyen": "Nguyễn", "tran": "Trần", "pham": "Phạm", "dang": "Đặng", "bui": "Bùi"}


# Sửa dấu của họ ở đầu họ tên khi CV đọc từ ảnh ("NGUYÊN QUỐC BẢO" -> "NGUYỄN QUỐC BẢO"); tên khác giữ nguyên
def fix_surname(full_name: str) -> str:
    import unicodedata

    parts = full_name.split(" ", 1)
    plain = "".join(c for c in unicodedata.normalize("NFD", parts[0].replace("Đ", "D").replace("đ", "d"))
                    if not unicodedata.combining(c)).lower()
    if len(parts) < 2 or plain not in SURNAMES:
        return full_name
    fixed = SURNAMES[plain]
    return (fixed.upper() if parts[0].isupper() else fixed) + " " + parts[1]


# Ghép các từ thành dòng chữ giống dòng của bộ đọc PDF (toạ độ + cỡ chữ quy về thang điểm của trang A4)
def words_to_lines(words: list[dict], scale: float, page_no: int = 0) -> list[Line]:
    out = []
    for ws in _group_lines(words).values():
        height = statistics.median([w["h"] for w in ws if w["text"] != "•"] or [w["h"] for w in ws])
        text = ws[0]["text"]
        seg_x0, seg_x1 = ws[0]["x"], ws[0]["x"] + ws[0]["w"]
        tab_xs: list[tuple[float, float]] = []
        after_bullet = False
        for prev, cur in itertools.pairwise(ws):
            gap = cur["x"] - (prev["x"] + prev["w"])
            if cur["text"] == "•" and gap > height * TAB_GAP:
                tab_xs.append((seg_x0 * scale, seg_x1 * scale))
                seg_x0, seg_x1 = cur["x"] + cur["w"], cur["x"] + cur["w"]
                text += "\t"                                         # dấu đầu dòng của ô/cột kế bên: chỉ giữ chỗ ngăn cột
                after_bullet = True
                continue
            if not after_bullet and gap > height * TAB_GAP:
                tab_xs.append((seg_x0 * scale, seg_x1 * scale))
                seg_x0, seg_x1 = cur["x"], cur["x"] + cur["w"]
                text += "\t" + cur["text"]
            else:
                if after_bullet:
                    seg_x0 = cur["x"]
                seg_x1 = max(seg_x1, cur["x"] + cur["w"])
                text += ("" if after_bullet else " ") + cur["text"]
            after_bullet = False
        tab_xs.append((seg_x0 * scale, seg_x1 * scale))
        x0, y0 = min(w["x"] for w in ws) * scale, min(w["y"] for w in ws) * scale
        x1, y1 = max(w["x"] + w["w"] for w in ws) * scale, max(w["y"] + w["h"] for w in ws) * scale
        # hộp từ gồm cả nét trên/dưới nên cao hơn cỡ chữ thật khoảng 15%
        ln = Line(text, [Span(text)], x0, y0, x1, y1, page_no, round(height * scale / 1.15, 1))
        if len(tab_xs) >= 2:
            ln._tab_xs = tab_xs
        out.append(ln)
    return out


# Tỉ lệ từ có dấu tiếng Việt trong các từ chữ cái của trang (dùng đoán CV có phải tiếng Anh không)
def _vietnamese_ratio(words: list[dict]) -> float:
    from services.extraction.rules.translation import has_vi

    alpha = [w for w in words if len(w["text"]) >= 3 and w["text"].isalpha()]
    return sum(1 for w in alpha if has_vi(w["text"])) / len(alpha) if alpha else 1.0


# Các vùng trông như dòng chữ (nét mực xếp ngang) mà lượt đọc chính KHÔNG có từ nào phủ lên; trả khung [(x0, y0, x1, y1)]
def _missed_lines(img, words: list[dict], page_w: int) -> list[tuple[int, int, int, int]]:
    """Tesseract (--psm 3) coi vùng cạnh biểu tượng/hình vẽ là hình và bỏ cả dòng chữ ("KỸ NĂNG", khối học vấn
    cạnh hình chiếc cúp). Ở đây chỉ tìm chỗ bị bỏ: nét mực chưa phủ -> gom theo chiều ngang thành dòng."""
    import cv2
    import numpy as np

    gray = np.asarray(img)
    ink = (gray < 150).astype(np.uint8)
    for w in words:                                            # xoá phần đã đọc được rõ (giữ từ conf < 55 để lượt bù đọc lại cả dòng)
        if w["conf"] < 55:
            continue
        pad = int(w["h"] * 0.3) + 2
        ink[max(0, w["y"] - pad):w["y"] + w["h"] + pad, max(0, w["x"] - pad):w["x"] + w["w"] + pad] = 0
    gap = max(3, int(page_w * RECOVER_WORD_GAP))
    rows = cv2.dilate(ink, np.ones((3, gap), np.uint8))       # nối các chữ cùng dòng (không nối sang dòng trên/dưới)
    cnts, _ = cv2.findContours(rows, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        if not (RECOVER_MIN_H * page_w <= bh <= RECOVER_MAX_H * page_w and bw >= 2 * bh):
            continue                                           # nét lẻ, đường kẻ, hình lớn: không phải dòng chữ
        if ink[y:y + bh, x:x + bw].mean() < RECOVER_MIN_INK:
            continue
        out.append((x, y, x + bw, y + bh))
    return out[:RECOVER_MAX_LINES]


# Kết quả đọc bù dùng được không: đủ độ tin cậy và có ít nhất một từ thật (>= 2 chữ/số), không phải rác hình vẽ
def _usable_recovery(words: list[dict]) -> bool:
    return (bool(words) and mean_confidence(words) >= RECOVER_MIN_CONF
            and any(sum(c.isalnum() for c in w["text"]) >= 2 for w in words))


# Lượt đọc chính (--psm 3) + đọc bù từng dòng bị bỏ sót (--psm 7, một dòng chữ); từ đọc bù mang `pass` riêng
def _ocr_with_recovery(img, page_w: int, deadline: float | None, langs: str | None = None,
                       recover: bool = True) -> list[dict]:
    """`page_w`: bề rộng ảnh CẢ TRANG (ảnh truyền vào có thể chỉ là một mảng cắt ra) để ngưỡng theo tỉ lệ trang đúng.
    Đọc bù chỉ chạy khi `recover=True` và còn thời gian trong hạn chót của trang."""
    from PIL import ImageOps

    words = run_tesseract(img, langs, deadline=deadline)
    if not recover:
        return words
    for k, (x0, y0, x1, y1) in enumerate(_missed_lines(img, words, page_w), start=1):
        if _remaining(deadline) < RECOVER_MIN_SECONDS:
            break
        pad = (y1 - y0) // 2
        left, top = max(0, x0 - pad), max(0, y0 - pad)
        box = (left, top, min(img.width, x1 + pad), min(img.height, y1 + pad))   # không cắt ra ngoài ảnh (PIL tô đen)
        got = run_tesseract(ImageOps.expand(img.crop(box), border=BORDER, fill=255), langs, psm=7, deadline=deadline)
        if _usable_recovery(got):
            rec = [{**w, "x": w["x"] + left - BORDER, "y": w["y"] + top - BORDER, "pass": k} for w in got]
            # Bỏ từ biên đọc lại trùng lên từ conf >= 60 đã đọc rõ trước đó; ngược lại bỏ từ conf < 60 bị đọc đè
            rec = [
                rw for rw in rec
                if not any(
                    w["conf"] >= 60
                    and min(w["y"] + w["h"], rw["y"] + rw["h"]) - max(w["y"], rw["y"]) > min(w["h"], rw["h"]) * 0.4
                    and min(w["x"] + w["w"], rw["x"] + rw["w"]) - max(w["x"], rw["x"]) > min(w["w"], rw["w"]) * 0.3
                    for w in words
                )
            ]
            if rec:
                rx0, ry0 = min(w["x"] for w in rec), min(w["y"] for w in rec)
                rx1, ry1 = max(w["x"] + w["w"] for w in rec), max(w["y"] + w["h"] for w in rec)
                words = [
                    w for w in words
                    if not (
                        w["conf"] < 60
                        and min(w["y"] + w["h"], ry1) - max(w["y"], ry0) > 0
                        and min(w["x"] + w["w"], rx1) - max(w["x"], rx0) > 0
                    )
                ]
                words += _attach_to_lines(words, rec)
    return _add_bullet_dots(img, words)


# Khung một dòng chữ: (x0, y0, x1, y1, chiều cao chữ trung vị)
def _line_box(ws: list[dict]) -> tuple[int, int, int, int, float]:
    return (min(w["x"] for w in ws), min(w["y"] for w in ws), max(w["x"] + w["w"] for w in ws),
            max(w["y"] + w["h"] for w in ws), statistics.median(w["h"] for w in ws))


# Gắn từ đọc bù vào dòng của lượt chính nằm cùng hàng (lấp chỗ trống giữa dòng) — để riêng thì cả dòng đọc bù
# bị `_drop_overlapping_lines` coi là dòng trùng và bỏ mất, còn chỗ trống thành dấu tab làm vỡ câu
def _attach_to_lines(words: list[dict], rec: list[dict]) -> list[dict]:
    """Từ không cùng hàng với dòng nào (cả dòng bị bỏ sót) giữ nguyên `pass` riêng như cũ."""
    lines = [(k, _line_box(ws)) for k, ws in _group_lines(words).items()]
    out = []
    for rw in rec:
        best, best_overlap = None, 0.0
        for key, (x0, y0, x1, y1, lh) in lines:
            overlap = min(y1, rw["y"] + rw["h"]) - max(y0, rw["y"])
            gap = max(x0 - (rw["x"] + rw["w"]), rw["x"] - x1, 0)
            if overlap >= 0.5 * min(lh, rw["h"]) and gap <= ATTACH_MAX_GAP * lh and overlap > best_overlap:
                best, best_overlap = key, overlap
        if best is None:
            out.append(rw)
        else:
            region, pass_no, block, par, line = best
            out.append({**rw, "region": region, "pass": pass_no, "block": block, "par": par, "line": line})
    return out


# Dấu đầu dòng chấm tròn đặc mà Tesseract bỏ qua (không trả ký tự nào): tìm theo hình ngay bên trái từ đầu dòng,
# gắn ký hiệu "•" vào dòng đó — không có nó, các ý bị nối thành một đoạn và dòng "Công ty | 2024 - 2026" mất mốc
def _add_bullet_dots(img, words: list[dict]) -> list[dict]:
    """Chấm hợp lệ: gần tròn, đặc, cao 25-55% chữ của dòng, căn giữa theo chiều cao chữ, cách chữ đầu dòng không quá
    BULLET_DOT_GAP lần cao chữ và không nằm trong hộp từ nào đã đọc (ký tự rác Tesseract đọc ra ở đó đã đủ)."""
    import cv2
    import numpy as np

    groups = _group_lines(words)
    if not groups:
        return words
    ink = (np.asarray(img) < 128).astype(np.uint8)
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    dots = []
    for x, y, bw, bh, area in stats[1:n]:
        if bh >= 3 and 0.7 <= bw / bh <= 1.4 and area >= 0.6 * bw * bh:
            dots.append((int(x), int(y), int(bw), int(bh)))
    if not dots:
        return words
    boxes = [(w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]) for w in words]
    added = []
    for (region, pass_no, block, par, line), ws in groups.items():
        first = min(ws, key=lambda w: w["x"])
        body = [w["h"] for w in ws if sum(c.isalnum() for c in w["text"]) >= 2]
        if not body:
            continue
        lh = statistics.median(body)
        mid_lo, mid_hi = first["y"] + 0.2 * lh, first["y"] + first["h"]
        cands = [
            (x, y, bw, bh) for x, y, bw, bh in dots
            if BULLET_DOT_MIN * lh <= bh <= BULLET_MAX_HEIGHT * lh
            and 0 < first["x"] - (x + bw) <= BULLET_DOT_GAP * lh
            and mid_lo <= y + bh / 2 <= mid_hi
            and not any(bx0 <= x + bw / 2 <= bx1 and by0 <= y + bh / 2 <= by1 for bx0, by0, bx1, by1 in boxes)
        ]
        if not cands:
            continue
        x, y, bw, bh = max(cands, key=lambda d: d[0])
        added.append({"region": region, "pass": pass_no, "block": block, "par": par, "line": line, "word": 0,
                      "x": x, "y": y, "w": bw, "h": bh, "conf": 99.0, "text": "•"})
    return words + added


# Đọc một trang: ưu tiên mô hình tiếng Việt (đọc dấu tốt hơn khi KHÔNG trộn tiếng Anh); trang gần như không có dấu
# (CV tiếng Anh) thì đọc lại bằng mô hình tiếng Anh và giữ bản có độ tin cậy cao hơn
def _read_page(img, deadline: float | None, page_w: int | None = None, langs: str | None = None,
               recover: bool = True) -> list[dict]:
    page_w = page_w or img.width
    words = clean_words(_ocr_with_recovery(img, page_w, deadline, langs, recover=recover))
    if (langs is None and recover and len(words) >= ENGLISH_MIN_WORDS
            and _vietnamese_ratio(words) < ENGLISH_MAX_VI_RATIO
            and ENGLISH_LANG in _installed_langs() and settings.ocr_langs() != ENGLISH_LANG):
        english = clean_words(_ocr_with_recovery(img, page_w, deadline, ENGLISH_LANG, recover=recover))
        if mean_confidence(english) > mean_confidence(words):
            return english
    return words


# Đọc trang có mảng nền tối: chỉ tách đọc RIÊNG thanh bên/ô hẹp (tránh ghép chữ hai cột vào một dòng);
# dải đầu/chân trang trải rộng đã được `_invert_boxes` đảo màu sạch nên giữ nguyên để Tesseract đọc liền mạch
def _read_regions(img, boxes: list[tuple[int, int, int, int]],
                  deadline: float | None, langs: str | None = None,
                  recover: bool = True) -> tuple[list[dict], float | None]:
    """Trả (từ theo toạ độ ảnh cả trang, vị trí khe cột theo điểm ảnh nếu có thanh bên)."""
    from PIL import ImageDraw, ImageOps

    isolated = [b for b in boxes if b[2] - b[0] <= img.width * 0.55 or b[3] - b[1] >= img.height * SIDEBAR_MIN_HEIGHT]
    if not isolated:
        return _read_page(img, deadline, langs=langs, recover=recover), None
    rest = img.copy()
    draw = ImageDraw.Draw(rest)
    for box in isolated:
        draw.rectangle(box, fill=255)
    words = _read_page(rest, deadline, langs=langs, recover=recover)
    gutter = None
    for k, (x0, y0, x1, y1) in enumerate(isolated, start=1):
        crop = ImageOps.expand(img.crop((x0, y0, x1, y1)), border=BORDER, fill=255)
        for w in _read_page(crop, deadline, img.width, langs=langs, recover=recover):
            words.append({**w, "x": w["x"] + x0 - BORDER, "y": w["y"] + y0 - BORDER, "region": k})
        if y1 - y0 >= img.height * SIDEBAR_MIN_HEIGHT and x1 - x0 <= img.width * SIDEBAR_MAX_WIDTH:
            gutter = float(x1 if (x0 + x1) / 2 < img.width / 2 else x0)
    return words, gutter


# Kiểm tra một trang PDF có phải trang ảnh chụp/quét không (chỉ có ảnh phủ gần hết trang, không có chữ vector thật)
def page_is_picture(page) -> bool:
    """True khi trang có ảnh phủ >= PICTURE_COVER và không có lớp chữ vector thật (rỗng, 3 Tr hoặc GlyphLessFont)."""
    import pymupdf as fitz

    area = max(page.rect.width * page.rect.height, 1.0)
    biggest = max((abs((fitz.Rect(i["bbox"]) & page.rect).get_area()) for i in page.get_image_info()), default=0.0)
    if biggest / area < PICTURE_COVER:
        return False
    txt = page.get_text("text").strip()
    contents = page.read_contents() or b""
    has_hidden_ocr = bool(re.search(rb"\b3\s+Tr\b", contents))
    fonts = {f[3] or "" for f in page.get_fonts()}
    has_glyphless = any("glyphless" in f.lower() for f in fonts)
    return len(txt) < pdf_text.MIN_CHARS or has_hidden_ocr or has_glyphless


# PDF chỉ là ảnh chụp/quét: mỗi trang có một ảnh phủ gần hết trang (lớp chữ nếu có là do app chụp tự gắn, hay sai dấu)
def pdf_is_picture(data: bytes) -> bool:
    """True khi MỌI trang là ảnh chụp/quét (ảnh phủ >= PICTURE_COVER và không có lớp chữ vector thật; chỉ có lớp chữ ẩn `3 Tr` / `GlyphLessFont` hoặc rỗng).

    PDF thiết kế trên Canva/Figma có ảnh nền phủ 100% nhưng vẫn có chữ vector sắc nét phía trên -> trả False để đọc thẳng bằng pdf_text.
    """
    import pymupdf as fitz

    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.page_count == 0:
                return False
            return all(page_is_picture(page) for page in doc)
    except Exception as e:
        log_error(log, "PICTURE_PDF_CHECK_FAILED", "Không kiểm tra được PDF có phải ảnh chụp không (%s) — đọc theo "
                  "lớp chữ", type(e).__name__, level=logging.WARNING)
        return False


# Đọc các từ OCR giữ nguyên toạ độ không xoay nghiêng để xác định đúng vị trí che thông tin liên hệ
def read_words_exact(png_bytes: bytes, langs: str | None = None, recover: bool = True) -> tuple[list[dict], int, int]:
    """Trả (danh sách từ sạch theo toạ độ ảnh không kèm lề BORDER, width, height); lỗi/chưa bật OCR -> ([], 0, 0)."""
    if not available():
        return [], 0, 0
    deadline = time.monotonic() + settings.ocr_timeout()
    img, boxes = prepare_page(png_bytes, deskew=False)
    words, _ = _read_regions(img, boxes, deadline, langs=langs, recover=recover)
    w_no_border = max(1, img.width - 2 * BORDER)
    h_no_border = max(1, img.height - 2 * BORDER)
    clean = []
    for w in clean_words(words):
        clean.append({**w, "x": w["x"] - BORDER, "y": w["y"] - BORDER})
    return clean, w_no_border, h_no_border


# DPI dựng một trang PDF (khổ tính bằng điểm, 72 điểm = 1 inch): OCR_DPI, hạ xuống nếu ảnh sẽ vượt MAX_PIXELS
def _render_dpi(width_pt: float, height_pt: float) -> int:
    """Kiểm tra TRƯỚC khi dựng: PDF nhỏ có thể khai báo khổ trang khổng lồ (dựng 300 DPI sẽ cần hàng GB bộ nhớ).
    Phải hạ dưới MIN_RENDER_DPI mới vừa -> TextQualityError."""
    area_in2 = max(width_pt, 1.0) * max(height_pt, 1.0) / 72 ** 2
    dpi = min(OCR_DPI, int((MAX_PIXELS / area_in2) ** 0.5))
    if dpi < MIN_RENDER_DPI:
        raise TextQualityError(TOO_LARGE_MESSAGE)
    return dpi


# Ảnh từng trang của file: ảnh đơn -> 1 trang; PDF -> dựng từng trang thành ảnh (đã kiểm tra số trang trước)
def _page_images(data: bytes, filename: str, max_pages: int | None) -> list[bytes]:
    if not filename.lower().endswith(".pdf"):
        return [data]
    import pymupdf as fitz

    with fitz.open(stream=data, filetype="pdf") as doc:
        if max_pages and doc.page_count > max_pages:
            raise TooManyPagesError(f"CV dài {doc.page_count} trang, vượt giới hạn {max_pages} trang của bộ đọc "
                                    "tự động — hãy nhập tay, đối chiếu tab CV gốc.")
        return [page.get_pixmap(dpi=_render_dpi(page.rect.width, page.rect.height)).tobytes("png") for page in doc]


# Đọc CV ảnh / PDF scan bằng OCR thành danh sách dòng như read_lines của PDF; ảnh khó đọc -> TextQualityError
def read_lines_ocr(data: bytes, filename: str, max_pages: int | None = None) -> tuple[list[Line], dict]:
    """Trả (dòng, thông tin: pages, two_columns, chars, ocr=True, ocr_conf, ocr_words)."""
    info = {"pages": 0, "two_columns": False, "chars": 0, "ocr": True, "ocr_conf": 0.0, "ocr_words": 0}
    lines: list[Line] = []
    all_words: list[dict] = []
    for i, png in enumerate(_page_images(data, filename, max_pages)):
        deadline = time.monotonic() + settings.ocr_timeout()   # OCR_TIMEOUT là hạn cho CẢ trang (mọi lượt đọc)
        img, boxes = prepare_page(png)
        words, gutter = _read_regions(img, boxes, deadline)
        all_words += words                                     # độ tin cậy tính theo Tesseract (trước khi đọc lại)
        # Tesseract giữ bố cục/toạ độ; VietOCR (nếu có mô hình) đọc lại chữ từng đoạn — sửa lỗi font tròn (a -> o, 3 -> 5).
        # Trang tiếng Anh thì không: VietOCR làm dính từ tiếng Anh ("of goods" -> "ofgoods"), Tesseract "eng" đã đúng
        if _vietnamese_ratio(words) >= ENGLISH_MAX_VI_RATIO:
            words = fix_pairs(line_ocr.reread(img, words, _group_lines, deadline))
        scale = PAGE_WIDTH_PT / img.width
        lines += pdf_text.layout_page(words_to_lines(words, scale, i), PAGE_WIDTH_PT, img.height * scale, info,
                                      gutter=gutter * scale if gutter is not None else None)
        info["pages"] = i + 1
    info["ocr_words"], info["ocr_conf"] = len(all_words), round(mean_confidence(all_words), 1)
    log.info("OCR xong: %d trang, %d từ, độ tin cậy %.0f%%", info["pages"], info["ocr_words"], info["ocr_conf"])
    if info["ocr_words"] < MIN_WORDS or info["ocr_conf"] < settings.ocr_min_confidence():
        raise TextQualityError(f"Ảnh CV khó đọc (độ tin cậy nhận dạng chỉ {info['ocr_conf']:.0f}%) — ảnh có thể mờ, "
                               "tối, nghiêng nhiều hoặc quá nhỏ. Hãy chụp/quét lại rõ nét, gửi bản PDF, hoặc nhập tay, "
                               "đối chiếu tab CV gốc.")
    return pdf_text.finalize_lines(lines, info, source="ocr")

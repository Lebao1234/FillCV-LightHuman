"""Màu mực chữ của CV đọc bằng OCR: tìm dòng có màu nổi bật so với thân bài (tiêu đề hồng/xanh của CV thiết kế).

Tesseract đọc trên ảnh xám nên mất màu, cũng không biết chữ đậm: tiêu đề chỉ khác thân bài ở màu thì bộ tách mục coi
là dòng thường. Module này đo màu mực từng từ trên ảnh màu (đã biến đổi khớp toạ độ với ảnh xám), rồi đánh dấu từ có
màu khác hẳn màu thân bài. `words_to_lines` gom thành cờ `_accent` của dòng/ô; `sections` coi cờ đó như chữ đậm.
Không ghi nội dung chữ vào log.
"""
import math

from services.extraction.rules.common import rulebook


# Ngưỡng lấy từ [ocr] của extraction_rules.toml (có mặc định)
def _cfg(key: str, default: float) -> float:
    return rulebook.rules().get("ocr", {}).get(key, default)


ACCENT_DELTA_E = _cfg("accent_delta_e", 25.0)        # khác màu thân bài tối thiểu (khoảng cách màu Lab)
ACCENT_MIN_CHROMA = _cfg("accent_min_chroma", 20.0)  # độ đậm sắc tối thiểu (chữ xám không tính là màu nổi bật)
ACCENT_WORD_SHARE = _cfg("accent_word_share", 0.7)   # tỉ lệ ký tự của dòng/ô phải mang màu nổi bật
MIN_INK_PIXELS = 12


# Màu mực của một từ (L 0–100, a, b) trong khung (x, y, w, h); chữ quá nhỏ/không rõ mực -> None
def ink_color(rgb, box: tuple[int, int, int, int]) -> tuple[float, float, float] | None:
    """Nhị phân hoá (Otsu) trong khung từ: nhóm ít điểm ảnh hơn là mực (mực luôn ít hơn nền), đúng cả chữ tối trên
    nền sáng lẫn chữ sáng trên ô màu."""
    import cv2
    import numpy as np

    x, y, w, h = (int(v) for v in box)
    hh, ww = rgb.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(ww, x + w), min(hh, y + h)
    if x1 - x0 < 3 or y1 - y0 < 4:
        return None
    crop = np.ascontiguousarray(rgb[y0:y1, x0:x1])
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    if int(gray.max()) - int(gray.min()) < 30:
        return None                                          # khung một màu: không tách được mực
    t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    dark = gray <= t
    ink = dark if dark.mean() <= 0.5 else ~dark
    if int(ink.sum()) < MIN_INK_PIXELS:
        return None
    lab = cv2.cvtColor(crop, cv2.COLOR_RGB2LAB)[ink].astype(np.float32)
    lum, a, b = np.median(lab, axis=0)
    return float(lum) * 100.0 / 255.0, float(a) - 128.0, float(b) - 128.0


# Khoảng cách màu Lab giữa hai màu
def _delta_e(c1: tuple[float, ...], c2: tuple[float, ...]) -> float:
    return math.dist(c1, c2)


# Màu thân bài = trung vị (theo số ký tự) màu mực của mọi từ trên trang
def _body_color(words: list[dict]) -> tuple[float, float, float] | None:
    weighted = [(w["ink"], len(w["text"])) for w in words if w.get("ink") is not None]
    if not weighted:
        return None
    total = sum(n for _, n in weighted)
    out = []
    for k in range(3):
        acc = 0
        for value, n in sorted(((c[k], n) for c, n in weighted)):
            acc += n
            if acc * 2 >= total:
                out.append(value)
                break
    return out[0], out[1], out[2]


# Gắn màu mực ("ink") và cờ màu nổi bật ("accent") cho từng từ OCR của một trang (toạ độ theo ảnh `rgb`)
def mark_accent_words(words: list[dict], rgb) -> None:
    for w in words:
        w["ink"] = ink_color(rgb, (w["x"], w["y"], w["w"], w["h"])) if w["text"].strip() else None
    body = _body_color(words)
    for w in words:
        ink = w["ink"]
        w["accent"] = bool(body is not None and ink is not None
                           and math.hypot(ink[1], ink[2]) >= ACCENT_MIN_CHROMA
                           and _delta_e(ink, body) >= ACCENT_DELTA_E)


# Một dòng/ô có màu nổi bật: phần lớn ký tự (theo ACCENT_WORD_SHARE) thuộc từ có cờ "accent"
def accent_share(words: list[dict]) -> bool:
    words = [w for w in words if w["text"].strip() and w["text"] != "•"]
    total = sum(len(w["text"]) for w in words)
    marked = sum(len(w["text"]) for w in words if w.get("accent"))
    return total > 0 and marked >= ACCENT_WORD_SHARE * total

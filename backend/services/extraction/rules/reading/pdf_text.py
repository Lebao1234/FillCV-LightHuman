"""Giai đoạn a) — đọc chữ trong PDF bằng PyMuPDF: từng dòng kèm vị trí, cỡ chữ, in đậm/nghiêng, cột, ký hiệu đầu dòng.

Không tự OCR: PDF không có lớp chữ (bản scan) hoặc chữ lỗi mã hoá -> TextQualityError; extractor.py bắt lỗi này và thử
OCR (ocr/tesseract.py) nếu máy chủ có Tesseract, không thì chuyển nhập tay. `layout_page` / `finalize_lines` dùng chung với OCR.
"""
import itertools
import logging
import re
import unicodedata
from statistics import median

from infra.logging_setup import log_error
from infra.text_utils import fix_glued_punct
from services.extraction.rules.common import rulebook
from services.extraction.rules.reading import timeline
from services.extraction.rules.reading.lines import (
    BULLET_CHARS,
    BULLET_RE,
    DATE_RANGE_RE,
    PUA_RE,
    Line,
    Span,
    TextQualityError,
    TooManyPagesError,
    is_bullet_only,
    is_heading_line,
    split_tabs,
    strip_bullet,
    tidy_punct_spacing,
)

log = logging.getLogger("app")

_ICON_SYMBOLS = re.compile(r"[\ue000-\uf8ff\u2600-\u27bf\ufe0f\U0001f000-\U0001faff\U000f0000-\U0010ffff]")  # ký hiệu/icon Unicode ngoài chữ viết thông thường
_PAGE_NO = re.compile(r"^\s*(?:trang|page)?\s*\d{1,2}\s*(?:/|of|trên)\s*\d{1,2}\s*$", re.IGNORECASE)
_WATERMARK = re.compile(r"^\s*©")                 # dòng bản quyền của trang tạo CV ("© <tên trang>") — không phải nội dung
MIN_COLUMN_REGION = 0.4        # vùng 2 cột phía dưới khối đầu trang phải chứa ít nhất tỉ lệ này số chữ của trang
SUBCOLUMN_MIN_REGION = 0.08    # vùng 2 cột con trong một cột (Học vấn | Kỹ năng) chỉ cần tỉ lệ này, nhưng phải bắt đầu ở tiêu đề
SUBCOLUMN_MIN_SIDE = 0.03      # ... và một bên được ngắn (Học vấn 3 dòng cạnh Thành tích dài): đã bắt buộc mỗi bên có tiêu đề
REGION_MAX_CROSSING = 1        # ... và gần như không dòng nào cắt ngang khe (lưới thẻ 2 cột giữa CV 1 cột thì có)
REGION_MIN_SIDE = 0.06         # ... và sidebar hẹp ít chữ (liên hệ + sở thích) vẫn được: đã bắt buộc mỗi bên có tiêu đề
LONE_EDGE_REACH = 0.03         # dòng cách mép phải của cột không quá tỉ lệ này thì tính là chạm mép
LONE_EDGE_SLACK = 0.15         # chỉ một dòng chạm mép: nới mép phải ra tỉ lệ này (xem finalize_lines)
MIN_CHARS = 80                 # ít hơn số ký tự này trên cả file -> coi như không có lớp chữ
MAX_BAD_RATIO = 0.08           # tỉ lệ ký tự lỗi (�, ký tự điều khiển) vượt mức này -> chữ lỗi mã hoá


# Mảnh chữ có in đậm/nghiêng không (theo cờ font và tên font)
def _style(span: dict) -> tuple[bool, bool]:
    font = (span.get("font") or "").lower()
    flags = span.get("flags", 0)
    bold = bool(flags & 16) or any(k in font for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(flags & 2) or "italic" in font or "oblique" in font
    return bold, italic


# Khoảng giãn chữ đều của một span (trung vị khoảng cách giữa 2 chữ liền nhau), None nếu khoảng cách không đều
def _uniform_tracking(chars: list[dict]) -> float | None:
    gaps = [
        cur["bbox"][0] - prev["bbox"][2]
        for prev, cur in itertools.pairwise(chars)
        if not prev["c"].isspace() and not cur["c"].isspace() and unicodedata.category(cur["c"]) != "Mn"
    ]
    gaps = [g for g in gaps if g > 0]
    if len(gaps) < 4:
        return None
    mid = median(gaps)
    near = sum(1 for g in gaps if abs(g - mid) <= max(0.08, mid * 0.15))
    return mid if near >= len(gaps) * 0.8 else None


# Dựng lại chữ của một span từ rawdict (chèn dấu cách khi khoảng cách giữa 2 từ bị co sát dưới ngưỡng mặc định của PyMuPDF)
def _span_text(span: dict, line_tracking: float | None = None) -> str:
    """line_tracking: khoảng giãn chữ đều đo trên CẢ dòng — span ngắn (" th", "ng Qu" kẹp giữa chữ phông dự phòng) tự
    nó quá ít ký tự để đo."""
    chars = span.get("chars")
    if not chars:
        return span.get("text") or ""
    # Tách các ký tự thật (không phải khoảng trắng) và khoảng trắng thật (không phải synthetic)
    # synthetic=True: khoảng trắng chèn bởi PyMuPDF do letter-spacing; synthetic=False: khoảng trắng người dùng gõ.
    real_chars = [c for c in chars if not c["c"].isspace()]
    synthetic_spaces = [c for c in chars if c["c"].isspace() and c.get("synthetic", False)]

    # Nếu có nhiều khoảng trắng synthetic (letter-spacing), bỏ qua chúng để phân tích khoảng cách thật
    # Chỉ giữ real_chars + real_spaces để xử lý tiếp — giữ nguyên thứ tự gốc
    if synthetic_spaces and len(synthetic_spaces) >= len(real_chars) * 0.5:
        # Letter-spacing mạnh: PyMuPDF chèn synthetic space giữa hầu hết các chữ cái
        # Loại bỏ synthetic spaces, giữ real_chars và real_spaces theo thứ tự gốc
        analysis_chars = [c for c in chars if not (c["c"].isspace() and c.get("synthetic", False))]
    else:
        # Bình thường hoặc có explicit spaces: giữ đúng thứ tự ký tự gốc, chỉ bỏ synthetic space
        analysis_chars = [c for c in chars if not (c["c"].isspace() and c.get("synthetic", False))]

    if not analysis_chars:
        return ""

    size = float(span.get("size") or 11.0)
    intra_gaps = []
    letter_spaced_gaps = []
    for i in range(1, len(analysis_chars)):
        prev_c, cur_c = analysis_chars[i - 1], analysis_chars[i]
        if prev_c["c"].isspace() or cur_c["c"].isspace():
            continue
        g = cur_c["bbox"][0] - prev_c["bbox"][2]
        # Chỉ coi là intra-gap (khoảng cách trong từ) khi RẤT nhỏ (<= 0.02*size ≈ 0.22pt cho 11pt).
        # Khoảng cách từ chặt (0.3-0.5pt) không được tính vào intra_gaps để tránh làm sai base_gap.
        if 0 <= g <= size * 0.02:
            intra_gaps.append(g)
        elif size * 0.10 < g <= size * 0.45:
            letter_spaced_gaps.append(g)
    has_lower = any(c["c"].islower() for c in analysis_chars if not c["c"].isspace())
    if intra_gaps and len(intra_gaps) >= len(letter_spaced_gaps):
        base_gap = median(intra_gaps)
        # Giảm ngưỡng tối thiểu cho chữ thường (0.025*size ≈ 0.275pt) và offset (0.02*size ≈ 0.22pt)
        # để bắt được khoảng cách từ rất chặt trong văn bản căn đều.
        space_thresh = max(size * 0.025, base_gap + size * 0.02) if has_lower else max(size * 0.115, base_gap + size * 0.095)
    elif len(letter_spaced_gaps) >= 2:
        # Chữ giãn letter-spacing (vd: "C H U Y Ê N  V I Ê N"): phân tích phân bố khoảng cách
        # để tách khoảng cách giữa chữ (nhỏ, đều) và khoảng cách giữa từ (lớn hơn đáng kể).
        base_gap = median(letter_spaced_gaps)
        # Thu thập tất cả khoảng cách giữa các ký tự không phải khoảng trắng
        all_gaps = []
        for i in range(1, len(analysis_chars)):
            prev_c, cur_c = analysis_chars[i - 1], analysis_chars[i]
            if prev_c["c"].isspace() or cur_c["c"].isspace():
                continue
            g = cur_c["bbox"][0] - prev_c["bbox"][2]
            if g > 0:
                all_gaps.append(g)
        # Nếu có khoảng cách lớn hơn base_gap * 1.5 (ngưỡng phân tách từ), dùng ngưỡng thích nghi
        large_gaps = [g for g in all_gaps if g > base_gap * 1.5]
        if large_gaps:
            # Ngưỡng = trung bình giữa base_gap (khoảng chữ) và min large_gaps (khoảng từ nhỏ nhất)
            word_gap_min = min(large_gaps)
            space_thresh = (base_gap + word_gap_min) / 2
        else:
            space_thresh = max(size * 0.115, base_gap + size * 0.12)
    else:
        space_thresh = size * (0.025 if has_lower else 0.115)
    # Giãn chữ đều (tracking, Canva hay dùng ~5% cỡ chữ): mọi ký tự cách nhau gần như bằng nhau và
    # dấu cách giữa từ là ký tự thật — khoảng đều đó là giãn chữ, chỉ tách từ khi khoảng lớn hẳn lên
    tracked = _uniform_tracking(analysis_chars) or line_tracking
    if tracked is not None and tracked > space_thresh:
        space_thresh = tracked + size * 0.12

    # Xây dựng text kết quả từ analysis_chars (đã bỏ synthetic spaces)
    out = [analysis_chars[0]["c"]]
    for i in range(1, len(analysis_chars)):
        prev_c, cur_c = analysis_chars[i - 1], analysis_chars[i]
        ch = cur_c["c"]
        if (
            not prev_c["c"].isspace()
            and not ch.isspace()
            and unicodedata.category(ch) != "Mn"
            and ch not in ".,;:!?)]}%'\""
            and prev_c["c"] not in "([{'\""
        ):
            gap = cur_c["bbox"][0] - prev_c["bbox"][2]
            # Chữ HOA đầu span sát chữ thường ("K|inh" do font Type3 để K hơi xa): một từ, không tách
            kerned_cap = i == 1 and prev_c["c"].isupper() and ch.islower() and gap <= size * 0.06
            if gap > space_thresh and not kerned_cap:
                out.append(" ")
        out.append(ch)
    return "".join(out)

    out = [chars[0]["c"]]
    for i in range(1, len(chars)):
        prev_c, cur_c = chars[i - 1], chars[i]
        ch = cur_c["c"]
        if (
            not prev_c["c"].isspace()
            and not ch.isspace()
            and unicodedata.category(ch) != "Mn"
            and ch not in ".,;:!?)]}%'\""
            and prev_c["c"] not in "([{'\""
        ):
            gap = cur_c["bbox"][0] - prev_c["bbox"][2]
            if gap > space_thresh:
                out.append(" ")
        out.append(ch)
    return "".join(out)


# Thu thập các chấm tròn/vuông nhỏ vẽ bằng vector (Canva hay vẽ đầu dòng • bằng hình tròn thay vì ký tự)
def _vector_bullets(page) -> list[tuple[float, float, float, float]]:
    dots: list[tuple[float, float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception as e:
        log_error(log, "PDF_DRAWINGS_FAILED", "Không đọc được hình vẽ của trang (%s) — bỏ qua dấu đầu dòng dạng hình",
                  type(e).__name__, level=logging.WARNING)
        return dots
    for d in drawings:
        if d.get("fill") is None:
            continue
        r = d.get("rect")
        if r is None:
            continue
        w, h = r.width, r.height
        if 1.8 <= w <= 8.0 and 1.8 <= h <= 8.0 and abs(w - h) <= 2.5:
            dots.append((r.x0, r.y0, r.x1, r.y1))
    return dots


# Các dòng thô của một trang (mỗi dòng PyMuPDF = 1 dòng, kèm mảnh chữ)
def _raw_lines(page, page_no: int) -> list[Line]:
    out = []
    for block in page.get_text("rawdict")["blocks"]:
        if block.get("type", 0) != 0:
            continue
        for ln in block["lines"]:
            line_tracking = _uniform_tracking([c for s in ln["spans"] for c in s.get("chars") or []])
            spans = [(s, _span_text(s, line_tracking)) for s in ln["spans"]]
            spans = [(s, st) for s, st in spans if st]
            if not "".join(st for _, st in spans).strip():
                continue
            parts, text, last_x1, last_size = [], "", None, None
            # Nếu dòng gồm nhiều span 1 ký tự giãn đều (letter-spacing), nâng ngưỡng tách từ lên trên khoảng giãn chữ
            span_thresh = None
            if len(spans) >= 5 and sum(1 for _, st in spans if len(st.strip()) == 1) >= len(spans) * 0.6:
                ls_gaps = [
                    spans[k][0]["bbox"][0] - spans[k - 1][0]["bbox"][2]
                    for k in range(1, len(spans))
                    if 0 <= spans[k][0]["bbox"][0] - spans[k - 1][0]["bbox"][2] <= spans[k][0]["size"] * 0.45
                ]
                if len(ls_gaps) >= 4:
                    span_thresh = median(ls_gaps) + spans[0][0]["size"] * 0.12
            for s, st in spans:
                bold, italic = _style(s)
                if last_x1 is not None:
                    gap = s["bbox"][0] - last_x1
                    ref_size = min(last_size, s["size"]) if last_size else s["size"]
                    both_upper = not any(c.islower() for c in (text[-3:] + st[:3]))
                    thresh = span_thresh if span_thresh is not None else ref_size * (0.12 if both_upper else 0.06)
                    if gap > max(s["size"] * 1.5, 12):
                        parts.append(Span("\t"))                  # khoảng cách lớn (cột ngày tháng canh phải)
                        text += "\t"
                    elif (
                        gap > thresh
                        and not text.endswith((" ", "\t"))
                        and not st.startswith((" ", "\t", ".", ",", ";", ":", "!", "?", ")", "]", "}", "%"))
                    ):
                        parts.append(Span(" "))                   # khoảng cách giữa 2 mảnh chữ bị tách span không có dấu cách
                        text += " "
                parts.append(Span(st, bold, italic, s["bbox"][0], s["bbox"][2]))
                text += st
                last_x1 = s["bbox"][2]
                last_size = s["size"]
            x0, y0, x1, y1 = ln["bbox"]
            size = max(s["size"] for s, _ in spans)
            out.append(Line(tidy_punct_spacing(text), parts, x0, y0, x1, y1, page_no, round(size, 1)))
    dots = _vector_bullets(page)
    if dots:
        for ln in out:
            # icon tròn trước tiêu đề không phải chấm đầu dòng (xét cả phần trước tab: tiêu đề 2 cột gộp chung dòng)
            if BULLET_RE.match(ln.text) or rulebook.match_heading(ln.text) or rulebook.match_heading(ln.text.split("\t")[0]):
                continue
            ymid = (ln.y0 + ln.y1) / 2
            if any(-2.0 <= ln.x0 - dx1 <= 22.0 and abs((dy0 + dy1) / 2 - ymid) <= max(ln.size * 0.55, 5.0)
                   for _, dy0, dx1, dy1 in dots):
                ln.bullet = True
                ln._vector_bullet = True                       # chấm vẽ riêng: chữ bắt đầu ngay ở x0 của dòng
    return out


# Khoá cột của dòng để gộp/sắp xếp: (cột trang, cột con trong cột đó; -1 = không thuộc cột con nào)
def _col_key(ln: Line) -> tuple[int, int]:
    return (ln.col, getattr(ln, "_subcol", -1))


# Ô "4/2023 - 8/2023" canh phải, chữ nhỏ hơn và canh theo đỉnh tiêu đề (tâm lệch quá ngưỡng): cùng hàng khi 2 hộp chồng dọc >= 40%
def _date_cell_row(a: Line, b: Line) -> bool:
    if not (DATE_RANGE_RE.match(a.text) or DATE_RANGE_RE.match(b.text)):
        return False
    overlap = min(a.y1, b.y1) - max(a.y0, b.y0)
    if overlap >= 0.4 * min(a.y1 - a.y0, b.y1 - b.y0):
        return True
    # Ô ngày canh giữa khối tên công ty 2 dòng ("Beauty Shop, New" / "Zealand"): tâm cách dòng chữ <= 1.1 cỡ chữ
    return abs((a.y0 + a.y1) / 2 - (b.y0 + b.y1) / 2) <= 1.1 * max(a.size, b.size)


# Ô ngày ghép được vào dải đang gom: mỗi hàng một ô ngày; ô ngày nằm giữa hai dòng thì về dòng có tâm gần hơn
# (ngang nhau -> dòng trên)
def _date_joins_band(band: list[Line], ln: Line, nxt: Line | None) -> bool:
    band_dates = [b for b in band if DATE_RANGE_RE.match(b.text)]
    if DATE_RANGE_RE.match(ln.text):
        if band_dates or not any(_date_cell_row(b, ln) for b in band):
            return False
        mid = (ln.y0 + ln.y1) / 2
        near = min(abs((b.y0 + b.y1) / 2 - mid) for b in band)
        return not (nxt is not None and _col_key(nxt) == _col_key(ln) and _date_cell_row(ln, nxt)
                    and abs((nxt.y0 + nxt.y1) / 2 - mid) < near - 0.5)
    return len(band_dates) == len(band) and any(_date_cell_row(b, ln) for b in band)


# Gộp các dòng nằm cùng hàng TRONG CÙNG CỘT (PyMuPDF hay tách "Công ty ...   01/2019 - Nay" thành 2 khối)
# Chữ OCR đọc ở lượt khác/cỡ khác nằm gọn trong khoảng tab của một dòng cùng hàng ("KINH\tLÀM VIỆC" + "NGHIỆM"):
# chèn vào đúng khoảng đó; không có thì giữ nguyên
def _fill_tab_gaps(lines: list[Line]) -> list[Line]:
    out = list(lines)
    used: set[int] = set()
    for i, ln in enumerate(out):
        xs = getattr(ln, "_tab_xs", None)
        if "\t" not in ln.text or not xs or len(xs) != ln.text.count("\t") + 1:
            continue
        for j, m in enumerate(out):
            if j == i or j in used or m.page != ln.page or "\t" in m.text:
                continue
            if abs((m.y0 + m.y1) / 2 - (ln.y0 + ln.y1) / 2) > min(m.size, ln.size) * 0.6:
                continue
            k = next((k for k in range(len(xs) - 1) if xs[k][1] <= m.x0 and m.x1 <= xs[k + 1][0]), None)
            if k is None:
                continue
            parts = ln.text.split("\t")
            parts[k:k + 2] = [f"{parts[k].strip()} {m.text.strip()} {parts[k + 1].strip()}"]
            new_xs = [*xs[:k], (xs[k][0], xs[k + 1][1], *xs[k][2:]), *xs[k + 2:]]
            new = Line("\t".join(parts), ln.spans, ln.x0, ln.y0, ln.x1, ln.y1, ln.page, ln.size, ln.col, ln.bullet,
                       ln.left, ln.right, ln.cell, ln.accent)
            new._tab_xs = new_xs
            acc = getattr(ln, "_tab_accent", None)
            if acc and len(acc) == len(xs):
                new._tab_accent = [*acc[:k], acc[k] and acc[k + 1], *acc[k + 2:]]
            out[i] = ln = new
            xs = new_xs
            used.add(j)
            if "\t" not in ln.text:
                break
    return [ln for j, ln in enumerate(out) if j not in used]


def _merge_same_row(lines: list[Line]) -> list[Line]:
    # Gom các mảnh theo dải tung độ trước khi sắp xếp trái -> phải để lệch ~1pt giữa hai ô vẫn ghép đúng hàng
    by_col = sorted(lines, key=lambda ln: (*_col_key(ln), (ln.y0 + ln.y1) / 2, ln.x0))
    ordered: list[Line] = []
    band: list[Line] = []
    band_col: tuple[int, int] | None = None
    band_y, band_sz, band_x0, band_x1 = 0.0, 0.0, 0.0, 0.0
    for n, ln in enumerate(by_col):
        ymid = (ln.y0 + ln.y1) / 2
        key = _col_key(ln)
        disjoint_x = ln.x0 > band_x1 - min(band_sz, ln.size) * 0.2 or ln.x1 < band_x0 + min(band_sz, ln.size) * 0.2
        tol = max(band_sz, ln.size) * 0.65 if disjoint_x else min(band_sz, ln.size) * 0.45
        nxt = by_col[n + 1] if n + 1 < len(by_col) else None
        if band and key == band_col and (abs(ymid - band_y) < tol
                                         or (disjoint_x and _date_joins_band(band, ln, nxt))):
            band.append(ln)
            band_x0, band_x1 = min(band_x0, ln.x0), max(band_x1, ln.x1)
        else:
            if band:
                ordered.extend(sorted(band, key=lambda item: (round(item.x0), (item.y0 + item.y1) / 2)))
            band = [ln]
            band_col, band_y, band_sz, band_x0, band_x1 = key, ymid, ln.size, ln.x0, ln.x1
    if band:
        ordered.extend(sorted(band, key=lambda item: (round(item.x0), (item.y0 + item.y1) / 2)))

    out: list[Line] = []
    for ln in ordered:
        prev = out[-1] if out else None
        bullet_pair = prev is not None and is_bullet_only(prev.text)
        wide_pair = prev is not None and ln.x0 - prev.x1 > 12
        y_tol = max(prev.size, ln.size) * 0.65 if (bullet_pair or wide_pair) else (min(prev.size, ln.size) * 0.45 if prev else 0.0)
        same_row = (prev is not None and _col_key(prev) == _col_key(ln)
                    and (abs((prev.y0 + prev.y1) / 2 - (ln.y0 + ln.y1) / 2) < y_tol
                         or (wide_pair and _date_cell_row(prev, ln))))
        if same_row and ln.x0 >= prev.x1 - min(prev.size, ln.size) * 0.2:
            letter_spaced = (
                len(ln.text.strip()) == 1
                and ln.text.strip().isalpha()
                and ln.x0 - prev.x1 <= ln.size * 0.35
                and (len(prev.text.strip()) == 1 or (len(prev.text) >= 2 and prev.text[-1].isalpha()))
            )
            sep = (
                "\t"
                if ln.x0 - prev.x1 > max(ln.size * 1.5, 12)
                else ("" if letter_spaced or prev.text.endswith(" ") or ln.text.startswith(" ") else " ")
            )
            if bullet_pair:
                sep = " "                                          # "•" tách riêng một khối với nội dung
            if sep == "\t":
                prev._cell_x = ln.x0                               # lề trái ô sau tab (nối dòng xuống hàng trong ô)
            prev.text += sep + ln.text
            prev.spans += ([Span(sep)] if sep else []) + ln.spans
            prev.x1, prev.y0, prev.y1 = ln.x1, min(prev.y0, ln.y0), max(prev.y1, ln.y1)
            prev.size = max(prev.size, ln.size)
            prev.bullet = prev.bullet or ln.bullet
        else:
            out.append(ln)
    return out


# Tìm khe dọc chia trang thành 2 cột (CV có sidebar); không có -> None
def _find_gutter(lines: list[Line], width: float, max_crossing: int | None = None,
                 min_side: float | None = None) -> float | None:
    """`max_crossing`: số dòng tối đa được cắt ngang khe (mặc định 8% số dòng — đủ cho cả trang).
    `min_side`: tỉ lệ chữ tối thiểu của mỗi bên khe (mặc định 15% cả trang / 10% một vùng)."""
    total = sum(len(l.text) for l in lines)
    if total < 200 or len(lines) < 12:
        return None
    best = None
    for x in range(int(width * 0.22), int(width * 0.78), 3):
        crossing = [l for l in lines if l.x0 < x - 2 and l.x1 > x + 2]
        left = sum(len(l.text) for l in lines if l.x1 <= x + 2)
        right = sum(len(l.text) for l in lines if l.x0 >= x - 2)
        limit = max(2, len(lines) * 0.08) if max_crossing is None else max_crossing
        min_ratio = min_side if min_side is not None else (0.15 if max_crossing is None else 0.10)
        if len(crossing) > limit or min(left, right) < total * min_ratio:
            continue
        score = min(left, right) - 500 * len(crossing)
        if best is None or score > best[0]:
            best = (score, x)
    return float(best[1]) if best else None


# Tìm khe 2 cột cho cả trang, hoặc cho phần dưới một khối đầu trang trải ngang; trả (khe, y bắt đầu vùng 2 cột)
def _find_columns(lines: list[Line], width: float, min_region: float = MIN_COLUMN_REGION,
                  heading_top: bool = False, min_side: float | None = None) -> tuple[float | None, float]:
    """Nhiều mẫu CV có khối đầu trang toàn chiều ngang (tên, liên hệ, đoạn giới thiệu) rồi mới chia 2 cột:
    khối đó cắt ngang mọi khe nên tìm khe trên cả trang thất bại. Khi đó thử lần lượt từ trên xuống, lấy vùng
    LỚN NHẤT (bắt đầu sớm nhất) có khe và chiếm ít nhất MIN_COLUMN_REGION số chữ của trang.
    Vùng chỉ được nhận là 2 cột khi MỖI cột có ít nhất một tiêu đề mục (khớp bảng từ khoá) — sidebar thật luôn có;
    lưới thẻ 2 cột, bảng nhiều cột hay cột ngày tháng căn phải trong CV 1 cột thì không.
    `heading_top`: vùng chỉ được bắt đầu ở hàng có tiêu đề mục (dùng cho cột con, khi `min_region` thấp)."""
    gutter = _find_gutter(lines, width)
    if gutter is not None and any(ln.x0 < gutter - 2 and ln.x1 > gutter + 2 for ln in lines):
        # khe tốt nhất cắt ngang dòng (cột ngày timeline nằm giữa sidebar và nội dung): khe sạch có tiêu đề hai bên
        # (sidebar ít chữ) đúng hơn
        clean = _find_gutter(lines, width, 0, min_side)
        if clean is not None and _both_columns_have_heading(lines, clean):
            gutter = clean
    if gutter is not None or not lines:
        return gutter, float("-inf")
    if any("\t" in ln.text for ln in lines):
        expanded = [p for ln in lines for p in split_tabs(ln)]
        gutter = _find_gutter(expanded, width)
        if gutter is not None:
            return gutter, float("-inf")
    total = sum(len(ln.text) for ln in lines)
    for y in sorted({round(ln.y0) for ln in lines}):
        region = [ln for ln in lines if ln.y0 >= y - 1]
        if sum(len(ln.text) for ln in region) < total * min_region:
            break
        if heading_top and not any(round(ln.y0) == y and is_heading_line(ln) for ln in lines):
            continue
        gutter = _find_gutter(region, width, REGION_MAX_CROSSING, min_side)   # vùng nhỏ: 2 cột thật không có đoạn trải ngang
        if gutter is None and any("\t" in ln.text for ln in region):
            gutter = _find_gutter([p for ln in region for p in split_tabs(ln)], width, REGION_MAX_CROSSING, min_side)
        # tiêu đề 2 cột cùng hàng bị gộp bằng tab ("Kinh nghiệm ⇥ Sở thích"): xét từng mảnh
        if gutter is not None and _both_columns_have_heading([p for ln in region for p in split_tabs(ln)], gutter):
            return gutter, y - 1
    return None, float("-inf")


# Mỗi bên khe có ít nhất một dòng là tiêu đề mục (khớp bảng từ khoá),
# hoặc một bên có tiêu đề và bên kia là cột nội dung dài (CV không đặt tiêu đề cho cột kinh nghiệm chính)
def _both_columns_have_heading(lines: list[Line], gutter: float) -> bool:
    sides = set()
    side_lines: dict[int, list[Line]] = {0: [], 1: []}
    for ln in lines:
        col = 0 if ln.x1 <= gutter + 2 else (1 if ln.x0 >= gutter - 2 else -1)
        if col in (0, 1):
            side_lines[col].append(ln)
            if is_heading_line(ln):
                sides.add(col)
    if {0, 1} <= sides:
        return True
    # CV 2 cột dạng sidebar phải (vd Canva): cột phải có >= 2 tiêu đề mục, cột chính bên trái có nhiều dòng nội dung dài
    # (chỉ thiếu tiêu đề đầu mục); bảng nhãn bên trái (sides == {0}) không bị nhận nhầm thành 2 cột
    if sides == {1} and len(side_lines[0]) >= 6 and sum(len(l.text.strip()) for l in side_lines[0]) >= 150:
        return any(l.x1 - l.x0 >= 120 for l in side_lines[0]) and sum(1 for l in side_lines[1] if is_heading_line(l)) >= 2
    return False


# Gán cột cho từng dòng theo khe dọc (không có khe -> mọi dòng là -1; dòng phía trên vùng 2 cột cũng là -1)
def _assign_cols(lines: list[Line], gutter: float | None, top: float = float("-inf")) -> None:
    if gutter is None:
        for ln in lines:
            ln.col = -1
        return
    clean_right = [ln for ln in lines if ln.y0 >= top and ln.x0 >= gutter - 2]
    right_anchor = median(ln.x0 for ln in clean_right) if clean_right else gutter + 20.0
    for ln in lines:
        if ln.y0 < top:
            ln.col = -1
        elif ln.x1 <= gutter + 2:
            ln.col = 0
        elif ln.x0 >= gutter - 2:
            ln.col = 1
        elif ln.x0 < gutter - 30 and ln.x1 <= max(gutter + 48.0, right_anchor + 25.0) and ln.x1 - gutter < (gutter - ln.x0) * 0.5:
            # Dòng cột trái hơi tràn nhẹ sang khe dọc (tên trường/bằng cấp dài) -> vẫn thuộc cột trái, tránh cắt ngang trang
            ln.col = 0
        elif ln.x0 >= gutter - 25 and (gutter - ln.x0) < (ln.x1 - gutter) * 0.35:
            # Dòng cột phải hơi lệch trái nhẹ qua khe dọc -> vẫn thuộc cột phải
            ln.col = 1
        else:
            ln.col = -1


# Sắp thứ tự đọc: dòng toàn chiều ngang chia trang thành các đoạn; trong đoạn đọc hết cột trái rồi cột phải
def _reading_order(lines: list[Line]) -> list[Line]:
    table = [l for l in lines if getattr(l, "_table_row", None) is not None]
    if table:
        # Bảng cột khoá: đọc từng hàng (ô trái rồi khối phải), chèn ngay sau tiêu đề của bảng
        out = _reading_order([l for l in lines if getattr(l, "_table_row", None) is None])
        rows = sorted(table, key=lambda l: (l._table_row, l.col, l.y0, l.x0))
        head = next((i for i, l in enumerate(out) if getattr(l, "_table_head", False)), None)
        at = head + 1 if head is not None else next((i for i, l in enumerate(out) if l.y0 >= rows[0].y0), len(out))
        return out[:at] + rows + out[at:]
    lines = sorted(lines, key=lambda l: (l.y0, l.x0))
    if all(l.col == -1 and getattr(l, "_subcol", -1) == -1 for l in lines):
        return lines
    out, chunk = [], []
    for l in lines:
        if l.col == -1 and getattr(l, "_subcol", -1) == -1:
            out += sorted(chunk, key=lambda c: (*_col_key(c), c.y0, c.x0)) + [l]
            chunk = []
        else:
            chunk.append(l)
    return out + sorted(chunk, key=lambda c: (*_col_key(c), c.y0, c.x0))


MIN_FRAMED_COLUMNS = 3     # bảng kẻ khung từ 3 cột, hàng đầu đậm: mỗi cột là một nhóm riêng


# Hàng tiêu đề có thể của bảng kẻ khung: từ 3 dòng đậm ngắn cùng hàng (điều kiện rẻ, trước khi dò khung bằng find_tables)
def _has_header_row(raw: list[Line]) -> bool:
    bold = [ln for ln in raw if ln.bold and len(ln.text.split()) <= 5]
    return any(sum(abs(o.y0 - ln.y0) <= 2 for o in bold) >= MIN_FRAMED_COLUMNS for ln in bold)


# Chữ của một ô: nối các dòng bị ngắt vì hết bề rộng ô ("Good sales and" / "communication skills"); dòng còn chỗ mà vẫn
# xuống hàng, hoặc dòng sau mở đầu bằng ký hiệu gạch đầu dòng, là ý mới
def _join_cell_lines(cell: list[Line], right: float) -> list[Line]:
    out: list[Line] = []
    for ln in sorted(cell, key=lambda c: c.y0):
        text = ln.text.strip()
        prev = out[-1] if out else None
        if prev and text and not BULLET_RE.match(text):
            need = (ln.x1 - ln.x0) * (len(text.split()[0]) + 1) / max(len(ln.text), 1)
            if text[:1].islower() or prev._cell_x1 + need > right - prev.size * 0.4:
                prev.text = f"{prev.text.rstrip()} {text}"
                prev.spans = [*prev.spans, Span(" "), *ln.spans]
                prev._cell_x1 = ln.x1
                continue
        ln._cell_x1 = ln.x1
        out.append(ln)
    return out


# Bảng kẻ khung một hàng tiêu đề đậm + một hàng nội dung, từ 3 cột ("Tin học | Kỹ năng mềm | Ngoại ngữ"): xếp các cột
# nối nhau theo chiều dọc để đọc hết cột này mới sang cột kia; phần dưới bảng dời xuống tương ứng
def _stack_framed_columns(page, raw: list[Line]) -> list[Line]:
    if not _has_header_row(raw):
        return raw
    for table in page.find_tables().tables:
        rows = [[c for c in r.cells if c] for r in table.rows]
        if len(rows) != 2 or len(rows[0]) < MIN_FRAMED_COLUMNS or len(rows[0]) != len(rows[1]):
            continue
        cells = [[[ln for ln in raw if box[0] <= (ln.x0 + ln.x1) / 2 <= box[2] and box[1] <= (ln.y0 + ln.y1) / 2 <= box[3]]
                  for box in row] for row in rows]
        heads, bodies = cells
        if (not all(len(h) == 1 and h[0].bold for h in heads) or not all(bodies)
                or any(ln.bold for body in bodies for ln in body)):
            continue
        in_table = {id(ln) for cell in heads + bodies for ln in cell}
        left, top, _, bottom = table.bbox
        out = []
        for k, (head, body) in enumerate(zip(heads, bodies, strict=True)):
            dx, dy = left - rows[0][k][0], k * (bottom - top)
            for ln in [*head, *_join_cell_lines(body, rows[1][k][2])]:
                ln.x0, ln.x1, ln.y0, ln.y1 = ln.x0 + dx, ln.x1 + dx, ln.y0 + dy, ln.y1 + dy
                out.append(ln)
        extra = (len(heads) - 1) * (bottom - top)
        for ln in raw:
            if id(ln) not in in_table:
                if ln.y0 >= bottom - 1:
                    ln.y0, ln.y1 = ln.y0 + extra, ln.y1 + extra
                out.append(ln)
        raw = out
    return raw


# Đọc toàn bộ PDF thành danh sách dòng theo thứ tự đọc; kiểm tra chất lượng lớp chữ
def read_lines(pdf_bytes: bytes, max_pages: int | None = None) -> tuple[list[Line], dict]:
    """Trả (dòng, thông tin: số trang, có 2 cột không, số ký tự). Lỗi lớp chữ -> TextQualityError.

    `max_pages`: PDF dài hơn số trang này -> TooManyPagesError ngay, chưa đọc trang nào (None = không giới hạn).
    """
    import pymupdf as fitz
    lines: list[Line] = []
    info = {"pages": 0, "two_columns": False, "chars": 0}
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        info["pages"] = doc.page_count
        if max_pages and doc.page_count > max_pages:
            raise TooManyPagesError(f"CV dài {doc.page_count} trang, vượt giới hạn {max_pages} trang của bộ đọc "
                                    "tự động — hãy nhập tay, đối chiếu tab CV gốc.")
        for i, page in enumerate(doc):
            lines += layout_page(_stack_framed_columns(page, _raw_lines(page, i)), page.rect.width, page.rect.height, info)
    return finalize_lines(lines, info)


# Phát hiện vùng 2 cột con nằm trong cùng một cột (vd Học vấn | Kỹ năng ở cuối trang, hoặc Tóm tắt | Liên hệ ở giữa trang)
def _split_subcolumns(raw: list[Line], width: float, info: dict) -> list[Line]:
    out: list[Line] = []
    for col_id in sorted({l.col for l in raw}):
        col_lines = sorted([l for l in raw if l.col == col_id], key=lambda l: (l.y0, l.x0))
        expanded = [p for l in col_lines for p in split_tabs(l)]
        sub_gutter, sub_top = _find_columns(expanded, width, SUBCOLUMN_MIN_REGION, heading_top=True,
                                            min_side=SUBCOLUMN_MIN_SIDE)
        band_ranges: list[tuple[float, float, float]] = []
        idx = 0
        while idx < len(col_lines):
            ln = col_lines[idx]
            if "\t" in ln.text and (sub_gutter is None or ln.y0 < sub_top):
                parts = split_tabs(ln)
                if len(parts) == 2 and is_heading_line(parts[0]) and is_heading_line(parts[1]) and parts[0].x1 < parts[1].x0:
                    bg = (parts[0].x1 + parts[1].x0) / 2
                    end_y = ln.y1
                    j = idx + 1
                    while j < len(col_lines):
                        nxt = col_lines[j]
                        if "\t" not in nxt.text and nxt.x0 < bg - 2 and nxt.x1 > bg + 2:
                            break
                        end_y = nxt.y1
                        j += 1
                    if j - idx >= 2:
                        band_ranges.append((ln.y0 - 1, end_y + 1, bg))
                        idx = j
                        continue
            idx += 1
        if sub_gutter is None and not band_ranges:
            out.extend(col_lines)
            continue
        info["two_columns"] = True
        for l in col_lines:
            matched_bg = next((bg for y0, y1, bg in band_ranges if y0 <= l.y0 <= y1), None)
            if matched_bg is not None:
                for p in split_tabs(l):
                    p._subcol = 0 if p.x1 <= matched_bg + 2 else (1 if p.x0 >= matched_bg - 2 else -1)
                    out.append(p)
            elif sub_gutter is not None and l.y0 >= sub_top:
                for p in split_tabs(l):
                    p._subcol = 0 if p.x1 <= sub_gutter + 2 else (1 if p.x0 >= sub_gutter - 2 else -1)
                    out.append(p)
            else:
                out.append(l)
    return out


# Tách các dòng bị ghép 2 cột bằng '\t' khi biết khe dọc `gutter` (tránh trộn cột trái/phải thành col = -1)
def _split_cross_gutter_tabs(raw: list[Line], gutter: float | None, top: float) -> list[Line]:
    if gutter is None:
        return raw
    out: list[Line] = []
    for ln in raw:
        if "\t" in ln.text and ln.y0 >= top and ln.x0 < gutter - 2 and ln.x1 > gutter + 2:
            parts = split_tabs(ln)
            if len(parts) > 1:
                out.extend(parts)
                continue
        out.append(ln)
    return out


# Bảng cột khoá (cột trái: ngày + tên công ty, cột phải: chức danh + gạch đầu dòng) nằm dưới một tiêu đề cột trái mà cột
# phải không còn tiêu đề nào: đánh số hàng (`_table_row`) để đọc từng hàng thay vì hết cột trái rồi mới tới cột phải.
# Bảng chạy tới cuối trang -> phần đầu trang sau (trước tiêu đề đầu tiên) tách theo cùng mốc x (`info["_table_split"]`).
def _mark_key_table(raw: list[Line], gutter: float | None, info: dict) -> None:
    split = info.pop("_table_split", None)
    head, region, open_end = None, [], False
    if split is not None:
        first = min((l.y0 for l in raw if is_heading_line(l)), default=float("inf"))
        region = [l for l in raw if l.y0 < first and getattr(l, "_subcol", -1) == -1]
        if not region or any(split - 2 < l.x1 and l.x0 < split + 2 for l in region):
            split, region = None, []
        else:
            open_end = first == float("inf")
    if split is None and gutter is not None:
        heads = sorted((l for l in raw if l.col == 0 and is_heading_line(l)), key=lambda l: l.y0)
        right_heads = [l.y0 for l in raw if l.col == 1 and is_heading_line(l)]
        head = None
        for idx, h in enumerate(heads):
            nxt = heads[idx + 1].y0 if idx + 1 < len(heads) else float("inf")
            if not any(h.y0 - 2 <= ry < nxt for ry in right_heads):
                head = h
                break
        if head is None:
            return
        region = [l for l in raw if head.y1 - 1 < l.y0 < nxt and l.col in (0, 1)]
        open_end = nxt == float("inf")
    sides = [0 if (l.x1 <= split + 2 if head is None else l.col == 0) else 1 for l in region]
    left = sorted((l for l, s in zip(region, sides, strict=True) if s == 0), key=lambda l: l.y0)
    right = sorted((l for l, s in zip(region, sides, strict=True) if s == 1), key=lambda l: l.y0)
    if not left or not right or max(l.x1 for l in left) >= min(l.x0 for l in right):
        return
    if (not any(DATE_RANGE_RE.match(l.text) for l in left) or any(len(l.text.split()) > 8 for l in left)
            or sum(len(l.text) for l in right) < 2 * sum(len(l.text) for l in left)):
        return
    tops = [left[0]] + [b for a, b in itertools.pairwise(left) if b.y0 - a.y1 > 1.5 * max(a.size, b.size)]

    # Hàng bắt đầu ở `t` phải có một khối bên phải mở cùng hàng (dòng đầu, dòng đậm, hoặc cách dòng trên một khoảng),
    # hoặc ngay phía trên khi cột trái bỏ trống chức danh và chỉ có dòng thời gian
    def match_right(t: Line, min_y: float) -> Line | None:
        tol = 1.5 * t.size
        for k, r in enumerate(right):
            if r.y0 < min_y:
                continue
            if abs(r.y0 - t.y0) <= tol and (k == 0 or r.bold or r.y0 - right[k - 1].y1 > 1.2 * r.size):
                return r
        if DATE_RANGE_RE.match(t.text):
            for k, r in enumerate(right):
                if r.y0 >= min_y and 0 < t.y0 - r.y0 <= 3.0 * t.size and (
                    k == 0 or r.bold or r.y0 - right[k - 1].y1 > 1.2 * r.size
                ):
                    return r
        return None

    row_tops: list[float] = []
    min_y = float("-inf")
    for t in tops:
        mr = match_right(t, min_y)
        if mr is None:
            return
        row_tops.append(min(t.y0, mr.y0))
        min_y = mr.y1

    # Hàng đầu thẳng hàng hai bên; ngang tiêu đề bảng cột phải trống (sidebar thì cột phải chạy liền qua tiêu đề)
    if abs(right[0].y0 - tops[0].y0) > 0.8 * tops[0].size:
        return
    if head is not None and any(l.col == 1 and l.y1 > head.y0 and l.y0 < head.y1 for l in raw):
        return
    for l, s in zip(region, sides, strict=True):
        l.col = s
        l._table_col = s
        l._table_row = max(0, sum(1 for ry in row_tops if l.y0 >= ry - 1.5 * l.size) - 1)
    if head is not None:
        head.col, head._table_head = -1, True                  # tiêu đề bảng đứng sau cột phải phía trên nó
    if open_end:
        info["_table_split"] = (max(l.x1 for l in left) + min(l.x0 for l in right)) / 2


# Xếp các dòng thô của MỘT trang theo thứ tự đọc: bỏ dòng bản quyền, nhận 2 cột, gộp mảnh cùng hàng, bỏ số trang
def layout_page(raw: list[Line], width: float, height: float, info: dict, gutter: float | None = None) -> list[Line]:
    """Dùng chung cho PDF (dòng từ lớp chữ) và OCR (dòng từ Tesseract). `info["two_columns"]` được cập nhật.
    `gutter`: khe cột đã biết trước (OCR thấy thanh bên nền tối) -> dùng luôn, không dò khe theo chữ."""
    raw = [l for l in raw if not _WATERMARK.match(l.text)]
    gutter, top = (gutter, float("-inf")) if gutter is not None else _find_columns(raw, width, min_side=REGION_MIN_SIDE)
    if gutter is None and info.get("_gutter") is not None and raw:
        fb = info["_gutter"]
        left_n = sum(1 for ln in raw if ln.x1 <= fb + 2)
        right_n = sum(1 for ln in raw if ln.x0 >= fb - 2)
        cross_n = sum(1 for ln in raw if ln.x0 < fb - 2 and ln.x1 > fb + 2)
        if left_n >= 1 and right_n >= 1 and cross_n <= max(1, len(raw) * 0.08):
            gutter, top = fb, float("-inf")
    if gutter is not None:
        info["_gutter"] = gutter
    info["two_columns"] |= gutter is not None
    raw = _split_cross_gutter_tabs(raw, gutter, top)
    _assign_cols(raw, gutter, top)
    raw = timeline.lift_timeline_dates(timeline.lift_reversed_dates(raw, info))
    raw = _split_subcolumns(raw, width, info)
    _mark_key_table(raw, gutter, info)
    out = []
    for l in _reading_order(_fill_tab_gaps(_merge_same_row(raw))):
        l._edge = l.y0 < height * 0.08 or l.y1 > height * 0.92
        if getattr(l, "_table_row", None) is not None:
            l.col = -1                                     # bảng đã xếp theo hàng: một luồng đọc, không còn 2 cột
        if not _PAGE_NO.match(l.text):
            out.append(l)
    return out


# Hoàn thiện danh sách dòng của cả tài liệu: bỏ dòng lặp đầu/cuối trang, gán lề cột, kiểm tra chất lượng chữ, bỏ ký hiệu
def finalize_lines(lines: list[Line], info: dict, source: str = "pdf") -> tuple[list[Line], dict]:
    """`source`: "pdf" (lớp chữ có sẵn) hoặc "ocr" (chữ do nhận dạng ảnh) — chỉ khác câu báo lỗi chất lượng."""
    lines = _drop_running_lines(lines)
    edges: dict[tuple, list[float]] = {}                 # lề trái/phải của từng cột trên từng trang (cả tài liệu)
    for l in lines:
        e = edges.setdefault((l.page, l.col), [l.x0, l.x1])
        e[0], e[1] = min(e[0], l.x0), max(e[1], l.x1)
    for key, (lo, hi) in edges.items():
        # Chỉ MỘT dòng chạm mép phải thì chưa đủ căn cứ đó là lề (CV ít chữ: dòng chức danh dài nhất trang không phải
        # dòng bị ngắt). Nới mép ra để dòng đó không bị coi là "hết chỗ"; dòng sau viết thường vẫn được nối như cũ.
        reach = sum(1 for l in lines if (l.page, l.col) == key and l.x1 >= hi - LONE_EDGE_REACH * max(hi - lo, 1.0))
        if reach < 2:
            edges[key][1] = hi + LONE_EDGE_SLACK * max(hi - lo, 1.0)
    for l in lines:
        l.left, l.right = edges[(l.page, l.col)]
    text = "".join(l.text for l in lines)
    info["chars"] = len(text.strip())
    if info["chars"] < MIN_CHARS:
        if source == "ocr":
            raise TextQualityError("Không nhận dạng được đủ chữ trong ảnh CV (ảnh quá mờ, quá nhỏ hoặc không phải CV) — "
                                   "hãy chụp/quét lại rõ nét, hoặc nhập tay, đối chiếu tab CV gốc.")
        raise TextQualityError("PDF không có lớp chữ (có thể là bản scan/ảnh) nên chưa đọc tự động được — "
                               "hãy nhập tay, đối chiếu tab CV gốc.")
    bad = sum(1 for c in text if c == "�" or (ord(c) < 32 and c not in "\t\n"))
    pua = len(PUA_RE.findall(text))
    if (bad + max(0, pua - len(lines))) / max(len(text), 1) > MAX_BAD_RATIO:
        if source == "ocr":
            raise TextQualityError("Chữ nhận dạng từ ảnh có quá nhiều ký tự lỗi — hãy chụp/quét lại rõ nét, "
                                   "hoặc nhập tay, đối chiếu tab CV gốc.")
        raise TextQualityError("Chữ trong PDF bị lỗi mã hoá font nên đọc không chính xác — hãy nhập tay, "
                               "hoặc xuất lại CV thành PDF từ Word rồi gửi lại.")
    for l in lines:
        l.text = l.text.replace(" ", " ")
        strip_bullet(l)
        if _ICON_SYMBOLS.search(l.text):
            l.text = _ICON_SYMBOLS.sub("", l.text)
            for sp in l.spans:
                if _ICON_SYMBOLS.search(sp.text):
                    sp.text = _ICON_SYMBOLS.sub("", sp.text)
        l.text = fix_glued_punct(re.sub(r"[ ]{2,}", " ", l.text).strip(" "))
    lines = _attach_lone_bullets(lines)
    info.pop("_gutter", None)
    info.pop("_last_reversed", None)
    info.pop("_table_split", None)
    return [l for l in lines if l.text.strip()], info


# Ký hiệu đầu dòng nằm thành dòng riêng (lệch hàng 1-2pt so với chữ) -> gắn cờ gạch đầu dòng cho dòng chữ bên phải
def _attach_lone_bullets(lines: list[Line]) -> list[Line]:
    out = []
    for g in lines:
        t = g.text.strip()
        if t and len(t) <= 2 and all(c in BULLET_CHARS or PUA_RE.match(c) for c in t):
            mid = (g.y0 + g.y1) / 2
            near = [l for l in lines if l is not g and l.page == g.page and l.col == g.col and 0 < l.x0 - g.x0 < 30
                    and abs((l.y0 + l.y1) / 2 - mid) < max(g.size, l.size) * 0.65
                    and not all(c in BULLET_CHARS for c in l.text.strip())]
            if near:
                near[0].bullet = True
                continue
        out.append(g)
    return out


_TRAILING_PAGE_NO = re.compile(r"(?:\t|\s+)(?:trang|page)\s*\d{1,2}\s*(?:/|of|trên)\s*\d{1,2}\s*$", re.IGNORECASE)
_GENERATOR_FOOTER = re.compile(
    r"^\s*(?:nguồn|source)\s*:.*(?:xuất\s+ngày|exported|trang\s*\d+\s*/\s*\d+|page\s*\d+\s*/\s*\d+)",
    re.IGNORECASE,
)


# Bỏ dòng đầu/chân trang lặp lại (cùng chữ, bỏ qua số trang) ở mép trên/dưới của từ 2 trang trở lên
def _drop_running_lines(lines: list[Line]) -> list[Line]:
    def key(l: Line) -> str:
        t = _TRAILING_PAGE_NO.sub("", l.text)
        return re.sub(r"\d+", "#", re.sub(r"\s+", " ", t)).strip().lower()

    pages: dict[str, set[int]] = {}
    for l in lines:
        if getattr(l, "_edge", False):
            pages.setdefault(key(l), set()).add(l.page)
    repeated = {k for k, ps in pages.items() if len(ps) >= 2}
    sizes = sorted(l.size for l in lines)
    tiny = sizes[len(sizes) // 2] * 0.7 if sizes else 0          # chữ nhỏ hơn 70% cỡ chữ phổ biến
    # Bỏ: dòng lặp ở mép trang (header/footer), chân trang nguồn xuất file, chân trang có "Page 1 of 1", và dòng rất nhỏ ở mép dưới
    return [l for l in lines if not (getattr(l, "_edge", False) and (
        key(l) in repeated
        or _GENERATOR_FOOTER.search(l.text)
        or (_TRAILING_PAGE_NO.search(l.text) and l.y0 > 400)
        or (l.size < tiny and l.y0 > 400)
    ))]



"""Giai đoạn a) — đọc chữ trong PDF bằng PyMuPDF: từng dòng kèm vị trí, cỡ chữ, in đậm/nghiêng, cột, ký hiệu đầu dòng.

Không tự OCR: PDF không có lớp chữ (bản scan) hoặc chữ lỗi mã hoá -> TextQualityError; extractor.py bắt lỗi này và thử
OCR (ocr.py) nếu máy chủ có Tesseract, không thì chuyển nhập tay. `layout_page` / `finalize_lines` dùng chung với OCR.
"""
import itertools
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from statistics import median

from infra.logging_setup import log_error
from infra.text_utils import fix_glued_punct
from services.extraction.rules import rulebook

log = logging.getLogger("app")

BULLET_CHARS = "•●▪■◦○◆◇►▶➢➤➣✓✔✗✦★☐❖·‣⁃−–—-+*"
_PUA = re.compile(r"[\ue000-\uf8ff]")                       # ký hiệu font Symbol/Wingdings của Word (vd \uf0b7)
_ICON_SYMBOLS = re.compile(r"[\ue000-\uf8ff\u2600-\u27bf\ufe0f\U0001f000-\U0001faff\U000f0000-\U0010ffff]")  # ký hiệu/icon Unicode ngoài chữ viết thông thường
_BULLET = re.compile(rf"^\s*(?:[{re.escape(BULLET_CHARS)}]|[-]|o(?=\s))\s*")
_NUMBERED = re.compile(r"^\s*(?:\d{1,2}|[a-z])[.)]\s+(?=\S)")
_PAGE_NO = re.compile(r"^\s*(?:trang|page)?\s*\d{1,2}\s*(?:/|of|trên)\s*\d{1,2}\s*$", re.IGNORECASE)
_WATERMARK = re.compile(r"^\s*©")                 # dòng bản quyền của trang tạo CV ("© <tên trang>") — không phải nội dung
MIN_COLUMN_REGION = 0.4        # vùng 2 cột phía dưới khối đầu trang phải chứa ít nhất tỉ lệ này số chữ của trang
SUBCOLUMN_MIN_REGION = 0.08    # vùng 2 cột con trong một cột (Học vấn | Kỹ năng) chỉ cần tỉ lệ này, nhưng phải bắt đầu ở tiêu đề
SUBCOLUMN_MIN_SIDE = 0.03      # ... và một bên được ngắn (Học vấn 3 dòng cạnh Thành tích dài): đã bắt buộc mỗi bên có tiêu đề
HEADING_MAX_WORDS = 8          # dòng dài hơn thì không xét là tiêu đề mục khi kiểm tra 2 cột
REGION_MAX_CROSSING = 1        # ... và gần như không dòng nào cắt ngang khe (lưới thẻ 2 cột giữa CV 1 cột thì có)
REGION_MIN_SIDE = 0.06         # ... và sidebar hẹp ít chữ (liên hệ + sở thích) vẫn được: đã bắt buộc mỗi bên có tiêu đề
LONE_EDGE_REACH = 0.03         # dòng cách mép phải của cột không quá tỉ lệ này thì tính là chạm mép
LONE_EDGE_SLACK = 0.15         # chỉ một dòng chạm mép: nới mép phải ra tỉ lệ này (xem finalize_lines)
MIN_CHARS = 80                 # ít hơn số ký tự này trên cả file -> coi như không có lớp chữ
MAX_BAD_RATIO = 0.08           # tỉ lệ ký tự lỗi (�, ký tự điều khiển) vượt mức này -> chữ lỗi mã hoá


# PDF không đọc tự động được (không có lớp chữ / chữ lỗi)
class TextQualityError(Exception):
    """Thông điệp là câu tiếng Việt cho người dùng."""


# PDF dài quá số trang cho phép (không đọc tự động để khỏi giữ lượt đọc quá lâu)
class TooManyPagesError(TextQualityError):
    """Thông điệp là câu tiếng Việt cho người dùng."""


# Một đoạn chữ cùng định dạng trong dòng
@dataclass
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    x0: float = 0.0
    x1: float = 0.0


# Một dòng chữ trên trang (đã gộp các mảnh cùng hàng)
@dataclass
class Line:
    text: str
    spans: list[Span] = field(default_factory=list)
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    page: int = 0
    size: float = 11.0
    col: int = -1              # -1: toàn chiều ngang; 0/1: cột trái/phải
    bullet: bool = False       # dòng bắt đầu bằng ký hiệu đầu dòng (đã bỏ ký hiệu khỏi text)
    left: float = 0.0          # lề trái/phải của cột chứa dòng (tính trên cả trang) — để biết dòng có bị ngắt không
    right: float = 0.0
    cell: bool = False         # một ô tách ra từ bố cục dạng lưới (không bao giờ gộp với dòng khác)
    accent: bool = False       # OCR: chữ có màu nổi bật so với thân bài (tiêu đề màu của CV thiết kế) — như chữ đậm

    @property
    def bold(self) -> bool:
        """Cả dòng in đậm (bỏ qua khoảng trắng)."""
        parts = [s for s in self.spans if s.text.strip()]
        return bool(parts) and all(s.bold for s in parts)

    @property
    def italic(self) -> bool:
        """Cả dòng in nghiêng."""
        parts = [s for s in self.spans if s.text.strip()]
        return bool(parts) and all(s.italic for s in parts)

    @property
    def upper(self) -> bool:
        """Dòng viết HOA toàn bộ (có ít nhất 3 chữ cái)."""
        letters = [c for c in self.text if c.isalpha()]
        return len(letters) >= 3 and all(c.isupper() for c in letters)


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


# Tách dấu câu/ký hiệu bị dính sát chữ khi PDF căn đều hoặc tách span ("CV,dao", "Sở thích:Du lịch", "Tham mưu&Phối hợp", "cơ sở(Hà Nội")
def _tidy_punct_spacing(text: str) -> str:
    text = re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ0-9]),(?=[A-Za-zÀ-Ỹà-ỹ])", ", ", text)
    text = re.sub(r"(?<!https)(?<!http):(?=[A-Za-zÀ-Ỹà-ỹ])", ": ", text)
    text = re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ]{2})&(?=[A-Za-zÀ-Ỹà-ỹ]{2})", " & ", text)
    return re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ0-9])\((?=[A-Za-zÀ-Ỹà-ỹ])", " (", text)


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
            out.append(Line(_tidy_punct_spacing(text), parts, x0, y0, x1, y1, page_no, round(size, 1)))
    dots = _vector_bullets(page)
    if dots:
        for ln in out:
            # icon tròn trước tiêu đề không phải chấm đầu dòng (xét cả phần trước tab: tiêu đề 2 cột gộp chung dòng)
            if _BULLET.match(ln.text) or rulebook.match_heading(ln.text) or rulebook.match_heading(ln.text.split("\t")[0]):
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


# Dòng chỉ gồm ký hiệu đầu dòng (tách riêng một hộp chữ ở lề trái trong Canva/Word)
def _is_bullet_only(text: str) -> bool:
    return bool(text.strip()) and all(c in BULLET_CHARS or _PUA.match(c) or c.isspace() for c in text)


_DATE_RANGE = re.compile(r"^\s*(?:\d{1,2}\s*[/.]\s*)?(?:19|20)\d{2}\s*[-–—]\s*"
                         r"(?:(?:\d{1,2}\s*[/.]\s*)?(?:19|20)\d{2}|nay|hiện\s*tại|present|now)\s*$", re.IGNORECASE)


# Ô "4/2023 - 8/2023" canh phải, chữ nhỏ hơn và canh theo đỉnh tiêu đề (tâm lệch quá ngưỡng): cùng hàng khi 2 hộp chồng dọc >= 40%
def _date_cell_row(a: Line, b: Line) -> bool:
    if not (_DATE_RANGE.match(a.text) or _DATE_RANGE.match(b.text)):
        return False
    overlap = min(a.y1, b.y1) - max(a.y0, b.y0)
    if overlap >= 0.4 * min(a.y1 - a.y0, b.y1 - b.y0):
        return True
    # Ô ngày canh giữa khối tên công ty 2 dòng ("Beauty Shop, New" / "Zealand"): tâm cách dòng chữ <= 1.1 cỡ chữ
    return abs((a.y0 + a.y1) / 2 - (b.y0 + b.y1) / 2) <= 1.1 * max(a.size, b.size)


# Ô ngày ghép được vào dải đang gom: mỗi hàng một ô ngày; ô ngày nằm giữa hai dòng thì về dòng có tâm gần hơn
# (ngang nhau -> dòng trên)
def _date_joins_band(band: list[Line], ln: Line, nxt: Line | None) -> bool:
    band_dates = [b for b in band if _DATE_RANGE.match(b.text)]
    if _DATE_RANGE.match(ln.text):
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
        bullet_pair = prev is not None and _is_bullet_only(prev.text)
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
    if gutter is not None or not lines:
        return gutter, float("-inf")
    if any("\t" in ln.text for ln in lines):
        expanded = [p for ln in lines for p in _split_tabs(ln)]
        gutter = _find_gutter(expanded, width)
        if gutter is not None:
            return gutter, float("-inf")
    total = sum(len(ln.text) for ln in lines)
    for y in sorted({round(ln.y0) for ln in lines}):
        region = [ln for ln in lines if ln.y0 >= y - 1]
        if sum(len(ln.text) for ln in region) < total * min_region:
            break
        if heading_top and not any(round(ln.y0) == y and _is_heading(ln) for ln in lines):
            continue
        gutter = _find_gutter(region, width, REGION_MAX_CROSSING, min_side)   # vùng nhỏ: 2 cột thật không có đoạn trải ngang
        if gutter is None and any("\t" in ln.text for ln in region):
            gutter = _find_gutter([p for ln in region for p in _split_tabs(ln)], width, REGION_MAX_CROSSING, min_side)
        # tiêu đề 2 cột cùng hàng bị gộp bằng tab ("Kinh nghiệm ⇥ Sở thích"): xét từng mảnh
        if gutter is not None and _both_columns_have_heading([p for ln in region for p in _split_tabs(ln)], gutter):
            return gutter, y - 1
    return None, float("-inf")


# Dòng ngắn khớp bảng tiêu đề mục
def _is_heading(ln: Line) -> bool:
    return len(ln.text.split()) <= HEADING_MAX_WORDS and bool(rulebook.match_heading(ln.text))


# Mỗi bên khe có ít nhất một dòng là tiêu đề mục (khớp bảng từ khoá)
def _both_columns_have_heading(lines: list[Line], gutter: float) -> bool:
    sides = set()
    for ln in lines:
        if _is_heading(ln):
            sides.add(0 if ln.x1 <= gutter + 2 else (1 if ln.x0 >= gutter - 2 else -1))
    return {0, 1} <= sides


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


# Bỏ ký hiệu đầu dòng / số thứ tự, đánh dấu dòng là gạch đầu dòng
def _strip_bullet(ln: Line) -> None:
    m = _BULLET.match(ln.text) or _NUMBERED.match(ln.text)
    if not m or not ln.text[m.end():].strip():
        return
    lead = m.group(0).strip()
    if lead in ("-", "–", "—") and re.match(r"\s*[-–—]\s*\d", ln.text):
        return                                                     # "- 2019" không phải gạch đầu dòng
    if lead == "+" and re.match(r"\s*\+\d[\d\s.\-]{5,}", ln.text):
        return                                                     # "+84 912...", "+945 033 001": SĐT; "+ 3 năm..." vẫn là gạch đầu dòng
    # icon font (PUA) đứng trước tiêu đề mục ("\uf0c0 Employment history/ ..."): chỉ bỏ icon, không phải gạch đầu dòng
    ln.bullet = not (_PUA.match(lead) and rulebook.match_heading(ln.text[m.end():].split("\t")[0]))
    cut = m.end()
    ln.text = ln.text[cut:]
    rest = []
    for s in ln.spans:                                             # cắt đúng số ký tự khỏi các mảnh đầu
        if cut <= 0:
            rest.append(s)
        elif len(s.text) <= cut:
            cut -= len(s.text)
        else:
            rest.append(Span(s.text[cut:], s.bold, s.italic))
            cut = 0
    ln.spans = rest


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
            lines += layout_page(_raw_lines(page, i), page.rect.width, page.rect.height, info)
    return finalize_lines(lines, info)


# Tách dòng chứa "\t" thành các ô (ưu tiên toạ độ từng đoạn từ OCR nếu có, không thì chia đều)
def _split_tabs(ln: Line) -> list[Line]:
    if "\t" not in ln.text or ln.x1 <= ln.x0:
        return [ln]
    parts = [p.strip() for p in ln.text.split("\t") if p.strip()]
    if len(parts) < 2:
        return [ln]
    tab_xs = getattr(ln, "_tab_xs", None)
    if tab_xs and len(tab_xs) == len(parts):
        # ô từ OCR mang (x0, x1[, cỡ chữ, y0, y1]) riêng; thiếu thì lấy của cả dòng
        accents = getattr(ln, "_tab_accent", None) or [ln.accent] * len(parts)
        return [Line(p, [Span(p, ln.bold, ln.italic, t[0], t[1])], t[0], t[3] if len(t) > 3 else ln.y0, t[1],
                     t[4] if len(t) > 3 else ln.y1, ln.page, t[2] if len(t) > 3 else ln.size, ln.col, ln.bullet,
                     accent=acc)
                for p, t, acc in zip(parts, tab_xs, accents)]
    groups: list[list[Span]] = [[]]
    for sp in ln.spans:
        if sp.text == "\t":
            if groups[-1]:
                groups.append([])
        elif sp.text.strip():
            groups[-1].append(sp)
    groups = [g for g in groups if g]
    if len(groups) == len(parts) and all(any(s.x1 > s.x0 for s in g) for g in groups):
        out_parts: list[Line] = []
        for p, g in zip(parts, groups):
            xs0 = [s.x0 for s in g if s.x1 > s.x0]
            xs1 = [s.x1 for s in g if s.x1 > s.x0]
            out_parts.append(Line(p, g, min(xs0), ln.y0, max(xs1), ln.y1, ln.page, ln.size, ln.col, ln.bullet))
        return out_parts
    span_w = ln.x1 - ln.x0
    step = span_w / len(parts)
    return [Line(p, [Span(p, ln.bold, ln.italic)],
                 ln.x0 + i * step + (2 if i > 0 else 0), ln.y0,
                 ln.x0 + (i + 1) * step - (2 if i + 1 < len(parts) else 0), ln.y1,
                 ln.page, ln.size, ln.col, ln.bullet)
            for i, p in enumerate(parts)]


# Phát hiện vùng 2 cột con nằm trong cùng một cột (vd Học vấn | Kỹ năng ở cuối trang, hoặc Tóm tắt | Liên hệ ở giữa trang)
def _split_subcolumns(raw: list[Line], width: float, info: dict) -> list[Line]:
    out: list[Line] = []
    for col_id in sorted({l.col for l in raw}):
        col_lines = sorted([l for l in raw if l.col == col_id], key=lambda l: (l.y0, l.x0))
        expanded = [p for l in col_lines for p in _split_tabs(l)]
        sub_gutter, sub_top = _find_columns(expanded, width, SUBCOLUMN_MIN_REGION, heading_top=True,
                                            min_side=SUBCOLUMN_MIN_SIDE)
        band_ranges: list[tuple[float, float, float]] = []
        idx = 0
        while idx < len(col_lines):
            ln = col_lines[idx]
            if "\t" in ln.text and (sub_gutter is None or ln.y0 < sub_top):
                parts = _split_tabs(ln)
                if len(parts) == 2 and _is_heading(parts[0]) and _is_heading(parts[1]) and parts[0].x1 < parts[1].x0:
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
                for p in _split_tabs(l):
                    p._subcol = 0 if p.x1 <= matched_bg + 2 else (1 if p.x0 >= matched_bg - 2 else -1)
                    out.append(p)
            elif sub_gutter is not None and l.y0 >= sub_top:
                for p in _split_tabs(l):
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
            parts = _split_tabs(ln)
            if len(parts) > 1:
                out.extend(parts)
                continue
        out.append(ln)
    return out


# Xếp các dòng thô của MỘT trang theo thứ tự đọc: bỏ dòng bản quyền, nhận 2 cột, gộp mảnh cùng hàng, bỏ số trang
def layout_page(raw: list[Line], width: float, height: float, info: dict, gutter: float | None = None) -> list[Line]:
    """Dùng chung cho PDF (dòng từ lớp chữ) và OCR (dòng từ Tesseract). `info["two_columns"]` được cập nhật.
    `gutter`: khe cột đã biết trước (OCR thấy thanh bên nền tối) -> dùng luôn, không dò khe theo chữ."""
    # import muộn: timeline dùng Line của module này
    from services.extraction.rules import timeline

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
    raw = timeline.lift_timeline_dates(raw)
    raw = _split_subcolumns(raw, width, info)
    out = []
    for l in _reading_order(_fill_tab_gaps(_merge_same_row(raw))):
        l._edge = l.y0 < height * 0.08 or l.y1 > height * 0.92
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
    pua = len(_PUA.findall(text))
    if (bad + max(0, pua - len(lines))) / max(len(text), 1) > MAX_BAD_RATIO:
        if source == "ocr":
            raise TextQualityError("Chữ nhận dạng từ ảnh có quá nhiều ký tự lỗi — hãy chụp/quét lại rõ nét, "
                                   "hoặc nhập tay, đối chiếu tab CV gốc.")
        raise TextQualityError("Chữ trong PDF bị lỗi mã hoá font nên đọc không chính xác — hãy nhập tay, "
                               "hoặc xuất lại CV thành PDF từ Word rồi gửi lại.")
    for l in lines:
        l.text = l.text.replace(" ", " ")
        _strip_bullet(l)
        if _ICON_SYMBOLS.search(l.text):
            l.text = _ICON_SYMBOLS.sub("", l.text)
            for sp in l.spans:
                if _ICON_SYMBOLS.search(sp.text):
                    sp.text = _ICON_SYMBOLS.sub("", sp.text)
        l.text = fix_glued_punct(re.sub(r"[ ]{2,}", " ", l.text).strip(" "))
    lines = _attach_lone_bullets(lines)
    info.pop("_gutter", None)
    return [l for l in lines if l.text.strip()], info


# Ký hiệu đầu dòng nằm thành dòng riêng (lệch hàng 1-2pt so với chữ) -> gắn cờ gạch đầu dòng cho dòng chữ bên phải
def _attach_lone_bullets(lines: list[Line]) -> list[Line]:
    out = []
    for g in lines:
        t = g.text.strip()
        if t and len(t) <= 2 and all(c in BULLET_CHARS or _PUA.match(c) for c in t):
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


# Chữ của dòng có giữ cụm in đậm dạng **...** (quy ước schema), dùng cho nội dung
def marked_text(ln: Line) -> str:
    """Chỉ đánh dấu khi dòng có CẢ chữ thường lẫn chữ đậm (cả dòng đậm thì không đánh dấu)."""
    parts = [s for s in ln.spans if s.text]
    if not any(s.bold and s.text.strip() for s in parts) or ln.bold:
        return ln.text
    out, buf, cur = [], "", None
    for s in parts:
        b = s.bold and bool(s.text.strip())
        if cur is None or b == cur or not s.text.strip():
            buf += s.text
            cur = b if cur is None or s.text.strip() else cur
        else:
            out.append((buf, cur))
            buf, cur = s.text, b
    out.append((buf, cur))
    text = ""
    for chunk, b in out:
        core = chunk.strip()
        if b and len(core) >= 2:
            lead, trail = chunk[:len(chunk) - len(chunk.lstrip())], chunk[len(chunk.rstrip()):]
            text += f"{lead}**{core}**{trail}"
        else:
            text += chunk
    return _tidy_punct_spacing(re.sub(r"[ ]{2,}", " ", text.replace("\t", " ")).strip())

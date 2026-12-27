"""Giai đoạn b) — tách CV thành các mục theo tiêu đề.

Tiêu đề = dòng ngắn khớp bảng từ khoá (config/extraction_rules.toml), hoặc dòng có CÙNG KIỂU CHỮ với các tiêu đề
đã khớp (cỡ chữ, đậm, viết hoa) — để nhận cả tiêu đề viết lạ mà không nhầm tên công ty in hoa thành tiêu đề.
Khi CV có tiêu đề NỔI BẬT (to hơn thân bài / đậm / in hoa), dòng khớp từ khoá nhưng trông như thân bài
("Thành tựu:", "Tin học văn phòng:") là nhãn bên trong mục, không mở mục mới. Tiêu đề không bao giờ bắt đầu bằng
chữ thường hay kết thúc bằng dấu câu (đó là phần đuôi của câu bị xuống dòng). Tiêu đề chữ to bị ngắt 2 dòng
("About" / "me") được ghép lại trước khi tra bảng.
"""
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from statistics import median

from infra.text_utils import collapse_letter_spacing
from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.common.patterns import ADDRESS
from services.extraction.rules.reading.lines import Line, strip_bullet
from services.privacy import checks

MAX_HEADING_WORDS = 8
STANDOUT_SIZE = 1.15          # tiêu đề nổi bật: cỡ chữ >= 115% thân bài (hoặc in đậm / in hoa)
AMBIGUOUS_BIG = 1.5           # tiêu đề nhập nhằng ("Công việc") khác cỡ tiêu đề khác vẫn được nhận nếu to >= 150% thân bài
UPPER_HEADINGS_MIN = 3       # từ 3 tiêu đề khớp từ khoá trở lên...
UPPER_HEADINGS_SHARE = 0.8    # ... và >= 80% viết HOA thì tiêu đề viết thường bị coi là ý trong mục
SPLIT_HEADING_LOOKAHEAD = 4  # tìm nửa sau của tiêu đề bị ngắt dòng trong số dòng kế tiếp này
SPLIT_HEADING_SIZE_RATIO = 0.15  # hai nửa in hoa được lệch cỡ chữ tới 15% (OCR đo cỡ chữ theo hộp, có dấu thì cao hơn)


# Một mục thô: tiêu đề + các dòng nội dung (chưa dựng theo schema)
@dataclass
class RawSection:
    title: str
    key: str | None            # khoá trong bảng từ khoá (None = tiêu đề lạ)
    type: str                  # loại theo bảng ("auto" = tự chọn theo nội dung, "personal" = thông tin cá nhân)
    lang: str                  # vi | en | ?
    lines: list[Line] = field(default_factory=list)
    confidence: float = 0.9
    reason: str = ""           # lý do khi không chắc (do code soạn)


# "Nhà hàng X (2015)", "Khách sạn Y (2016-2018)<Tab>Lễ tân", "Cửa hàng Z (since 2021)": tên nơi làm kèm năm trong ngoặc
_NAME_YEARS = re.compile(r"^([^(\t]{3,80}?)\s*\(((?:since\s+|từ\s+)?(?:19|20)\d{2}(?:\s*[-–]\s*(?:(?:19|20)\d{2}|nay|present|now))?)\)"
                         r"\s*(\t.*)?$", re.IGNORECASE)
HEADLESS_JOBS_MIN = 3


# CV đọc từ ảnh mất tiêu đề "Kinh nghiệm làm việc": từ 3 dòng "nơi làm (năm)" nằm ở phần đầu CV và không có mục kinh nghiệm
# nào -> dựng mục từ dòng đầu tiên như vậy tới hết cột (nếu không, cả phần kinh nghiệm bị bỏ). Trả (phần đầu còn lại, mục)
def headless_jobs(pre: list[Line], raws: list[RawSection]) -> tuple[list[Line], RawSection | None]:
    """Dòng nơi làm được gắn `_job` = (nơi làm, năm, phần sau tab) để bộ dựng kinh nghiệm mở việc ngay tại đó."""
    heads = [l for l in pre if not l.bullet and _NAME_YEARS.match(l.text.strip())]
    if len(heads) < HEADLESS_JOBS_MIN or any(r.type == "experience" for r in raws):
        return pre, None
    first = min(heads, key=lambda l: (l.page, l.y0))
    body = [l for l in pre if l.col == first.col and (l.page, l.y0) >= (first.page, first.y0)]
    for l in heads:
        if any(l is b for b in body):
            name, years, rest = _NAME_YEARS.match(l.text.strip()).groups()
            l._job = (name.strip(), years.strip(), (rest or "").strip())
    lang = "en" if raws and all(r.lang == "en" for r in raws) else "vi"
    title = "WORK EXPERIENCE" if lang == "en" else "KINH NGHIỆM LÀM VIỆC"
    sec = RawSection(title, "experience", "experience", lang, body, 0.5,
                     "không đọc được tiêu đề mục trong ảnh — hệ thống tự đặt tên mục, kiểm tra lại từng công việc")
    return [l for l in pre if not any(l is b for b in body)], sec


# Cỡ chữ thân bài (trung vị theo số ký tự)
def body_size(lines: list[Line]) -> float:
    """Cỡ chữ phổ biến nhất của nội dung — để nhận tiêu đề/tên to hơn thân bài."""
    sizes = [l.size for l in lines for _ in range(max(1, len(l.text) // 10))]
    return median(sizes) if sizes else 11.0


# Thử khớp dòng với bảng tiêu đề; trả (khoá, loại, ngôn ngữ, phần nội dung cùng dòng nếu có)
def heading_of(line: Line) -> tuple[str, str, str, str] | None:
    """'KINH NGHIỆM LÀM VIỆC / WORK EXPERIENCE' -> experience; 'Ngoại ngữ: Tiếng Anh B1' -> languages + phần sau ':'.
    Dòng có ký hiệu đầu dòng ('◆ HỌC VẤN') chỉ là tiêu đề khi in đậm/viết hoa và khớp nguyên dòng."""
    max_words = MAX_HEADING_WORDS + (12 if "/" in line.text else 6)
    if len(line.text.split()) > max_words:
        return None
    text = collapse_letter_spacing(line.text.replace("\t", " ").strip())
    hit = rulebook.match_heading(text)
    # Chỉ xét chữ có hoa/thường: "工作经验 (KINH NGHIỆM)" vẫn là dòng viết HOA dù chữ Hán đầu dòng bị coi như ký hiệu
    cased = [c for c in text if c.isupper() or c.islower()]
    upper = line.upper or (len(cased) >= 3 and all(c.isupper() for c in cased))
    if line.bullet and not (line.bold or upper):
        return None
    if line.bullet and text.endswith(":") and not upper:
        return None
    if hit and len(text.split()) <= MAX_HEADING_WORDS:
        return (*hit, "")
    extra = rulebook.known_heading_part(text) if line.bold or upper or line.accent else None
    if extra and not text.rstrip().endswith((".", ",", ";")):     # "KỸ NĂNG BẢN THÂN"
        return (*rulebook.match_heading(extra), "")
    # tiêu đề song ngữ; dòng mở đầu bằng chữ thường ("skills - gained ...") là phần giữa của một câu
    for part in [] if text[:1].islower() else re.split(r"\s+[/|–—-]\s+|\s*/\s*", text):
        hit = rulebook.match_heading(part)
        if hit and len(text.split()) <= MAX_HEADING_WORDS * 2:
            return (*hit, "")
    if (line.bold or line.upper) and not dates.find_period(text):  # tiêu đề ghép 'KỸ NĂNG & HOẠT ĐỘNG' -> theo vế đầu
        first = re.split(r"\s*/\s*", text)[0]
        # Tách bằng "VÀ" / "VA" / "&" / "AND" (không phân biệt hoa thường)
        parts = re.split(r"\s+(?:&|và|va|and)\s+|\s*&\s*", first, flags=re.IGNORECASE)
        # Thử vế đầu trước
        head_first = parts[0] if parts else first
        hit = rulebook.match_heading(head_first)
        if hit and head_first != first and len(head_first.split()) <= MAX_HEADING_WORDS and len(first.split()) <= MAX_HEADING_WORDS * 2:
            return (*hit, "")
        # Nếu vế 1 KHÔNG khớp & vế 2 KHỚP (mapping đến auto/experience) -> theo vế 2
        if len(parts) >= 2:
            head_second = parts[1]
            hit2 = rulebook.match_heading(head_second)
            if hit2 and hit2[1] in ("auto", "experience") and len(head_second.split()) <= MAX_HEADING_WORDS:
                return (*hit2, "")
    if line.bullet:
        return None
    if ":" in text:                                                # "Kỹ năng: Excel, Word" (nội dung cùng dòng)
        label, rest = text.split(":", 1)
        hit = rulebook.match_heading(label)
        if hit and rest.strip() and hit[1] != "personal" and not _ambiguous(label):
            return (*hit, rest.strip())
    return None


# Chữ vừa có thể là tiêu đề mục vừa là nhãn bên trong công việc ("Thành tích", "Dự án"...)
def _ambiguous(text: str) -> bool:
    exp = rulebook.rules()["experience"]
    return rulebook.in_list(text, exp["meta_labels"] + exp["group_labels"])


# Dòng đứng riêng đúng bằng tên mục chính dài ("Kinh nghiệm làm việc", "Quá trình học tập"): luôn là tiêu đề dù
# không nổi bật / không viết HOA như các tiêu đề khác (OCR không biết chữ đậm) — không phải một ý trong mục khác
def _major_heading(line: Line, hit) -> bool:
    return (bool(hit) and not hit[3] and hit[0] in ("experience", "education") and len(line.text.split()) >= 3
            and not line.bullet and not line.text.rstrip().endswith(":") and not _ambiguous(line.text))


# Kiểu chữ của một dòng để so với kiểu tiêu đề: (cỡ chữ làm tròn, đậm, viết hoa)
def _style(line: Line) -> tuple:
    return round(line.size), line.bold, line.upper, line.accent


# Dòng có kiểu chữ nổi bật hơn thân bài (to hơn, đậm hoặc in hoa)
def _standout(line: Line, body: float) -> bool:
    return line.size >= body * STANDOUT_SIZE or line.bold or line.upper or line.accent


# Phần đuôi của câu bị xuống dòng: bắt đầu bằng chữ thường hoặc kết thúc bằng dấu câu — không bao giờ là tiêu đề
def _sentence_tail(text: str) -> bool:
    t = text.strip()
    return bool(t) and (t[0].islower() or t.endswith((".", ",", ";")))


# Ghép tiêu đề chữ to bị ngắt thành 2 dòng ("About" ... "me") khi hai nửa ghép lại khớp bảng tiêu đề
def _join_split_headings(lines: list[Line], body: float) -> list[Line]:
    """Hai nửa có cùng cỡ chữ, cùng trang, cách nhau không quá một dòng; giữa chúng có thể chen dòng của cột
    bên cạnh (thứ tự đọc theo toạ độ y) — nên tìm nửa sau trong vài dòng kế tiếp."""
    out, used = [], set()
    for i, line in enumerate(lines):
        if i in used:
            continue
        known = heading_of(line) is not None
        if _standout(line, body) and (not known or line.upper):
            for j in range(i + 1, min(i + 1 + SPLIT_HEADING_LOOKAHEAD, len(lines))):
                other = lines[j]
                both_upper = line.upper and other.upper
                # chữ in hoa đọc từ ảnh: hộp chữ có dấu cao hơn -> cỡ chữ hai nửa lệch nhau nhiều hơn chữ PDF
                tolerance = max(0.5, SPLIT_HEADING_SIZE_RATIO * line.size) if both_upper else 0.5
                if (j in used or other.page != line.page or other.col != line.col
                        or other.y0 < line.y0 - line.size * 0.5
                        or abs(other.size - line.size) > tolerance
                        or other.y0 - line.y1 > line.size):
                    continue
                # nửa đầu đã là tiêu đề ("MỤC TIÊU"): chỉ ghép nửa sau in hoa, ngắn, không tự là tiêu đề, ngay bên dưới
                if known and not (both_upper and other.y0 >= line.y0 and len(other.text.split()) <= 3
                                  and abs(other.x0 - line.x0) <= line.size * 2 and heading_of(other) is None):
                    break
                joined = replace(line, text=f"{line.text} {other.text}", spans=line.spans + other.spans,
                                 x1=max(line.x1, other.x1), y1=other.y1)
                if heading_of(joined):
                    line = joined
                    used.add(j)
                break
        out.append(line)
    return out


# Nhãn ngắn ở ô đầu của hàng "Nhãn⇥Nội dung" (1-4 từ); dòng khác -> None
def _row_label(line: Line) -> str | None:
    label, sep, rest = line.text.partition("\t")
    label = label.strip()
    return label if sep and rest.strip() and 1 <= len(label.split()) <= 4 and not line.bullet else None


# Hàng k thuộc bảng nhãn trong một mục: nằm trong dải >= 2 hàng "Nhãn⇥Nội dung" liền nhau (cùng trang, cùng lề trái)
# có ít nhất một nhãn KHÔNG phải tiêu đề mục ("Tài liệu", "Công cụ AI") — khi đó "Công cụ"/"Ngoại ngữ" là nhãn hàng
def _in_label_table(lines: list[Line], labels: list[str | None], k: int) -> bool:
    if labels[k] is None:
        return False

    # Hàng j cùng dải với hàng liền trước nó
    def same_run(j: int) -> bool:
        return (labels[j] is not None and labels[j - 1] is not None and lines[j].page == lines[j - 1].page
                and abs(lines[j].x0 - lines[j - 1].x0) < 3)

    lo = k
    while lo > 0 and same_run(lo):
        lo -= 1
    hi = k
    while hi + 1 < len(lines) and same_run(hi + 1):
        hi += 1
    return hi > lo and any(not rulebook.match_heading(labels[j]) for j in range(lo, hi + 1))


# CV kiểu "cột nhãn": tiêu đề mục bên trái, nội dung bắt đầu cùng hàng bên phải ('SUMMARY\tHaving worked...')
def _split_label_rows(lines: list[Line]) -> list[Line]:
    """Tách thành dòng tiêu đề + dòng nội dung, giữ các mảnh chữ (in đậm, gạch đầu dòng) của phần nội dung.
    Chỉ tách khi ô đầu viết HOA hoặc in đậm, khớp bảng tiêu đề, và phần sau không phải tiêu đề khác.
    Không tách hàng của bảng nhãn trong một mục ("Công cụ⇥Jira · Figma" giữa "Tài liệu⇥..." và "Công cụ AI⇥...")."""
    out: list[Line] = []
    labels = [_row_label(ln) for ln in lines]
    for k, line in enumerate(lines):
        if _in_label_table(lines, labels, k):
            out.append(line)
            continue
        label, sep, rest = line.text.partition("\t")
        label = label.strip()
        cut = next((k for k, s in enumerate(line.spans) if s.text == "\t"), None)
        head_spans = line.spans[:cut] if cut is not None else []
        cell_accent = getattr(line, "_tab_accent", None) or [line.accent, line.accent]
        head = Line(label, head_spans, line.x0, line.y0, line.x1, line.y1, line.page, line.size, line.col,
                    accent=cell_accent[0])
        if (not sep or not rest.strip() or line.bullet or len(label.split()) > MAX_HEADING_WORDS
                or not (head.upper or head.bold) or not rulebook.match_heading(label)
                or rulebook.match_heading(rest.split("\t")[0].strip()) or _tile_row(line.text)):
            out.append(line)
            continue
        rest_spans = line.spans[cut + 1:] if cut is not None else []
        drawn = [s for s in rest_spans if s.x1 > s.x0]
        body = Line("".join(s.text for s in rest_spans) if rest_spans else rest, rest_spans,
                    min((s.x0 for s in drawn), default=line.x0), line.y0, line.x1, line.y1, line.page, line.size,
                    line.col, left=line.left, right=line.right, accent=all(cell_accent[1:]))
        head.x1 = max((s.x1 for s in head_spans if s.x1 > s.x0), default=line.x0)
        strip_bullet(body)
        body.text = body.text.strip()
        out += [head, body]
    return out


# Hàng ô số liệu của CV thiết kế ("KINH NGHIỆM ⇥ QUY TRÌNH (SOP) ⇥ DỰ ÁN VẬN HÀNH"): từ 3 ô trở lên, ô nào cũng in hoa
# -> là nhãn các ô, không phải tiêu đề mục + nội dung
def _tile_row(text: str) -> bool:
    cells = [c.strip() for c in text.split("\t") if c.strip()]
    return len(cells) >= 3 and all(c.upper() == c and any(ch.isalpha() for ch in c) for c in cells)


# Dòng có thể là tiêu đề lạ (không có trong bảng) nhưng cùng kiểu với các tiêu đề đã biết
def _looks_like_heading(line: Line, styles: set, nxt: Line | None) -> bool:
    words = line.text.split()
    if line.bullet or not words or len(words) > 6 or _style(line) not in styles or ":" in line.text.rstrip(":"):
        return False
    if _sentence_tail(line.text):
        return False
    if any(c.isdigit() for c in line.text) or dates.find_period(line.text):
        return False
    r = rulebook.rules()
    if rulebook.contains_any(line.text, r["experience"]["company_words"]):
        return False
    if rulebook.norm(line.text) in ("nam", "nu", "male", "female"):
        return False
    return nxt is not None and not dates.find_period(nxt.text)


# Tiêu đề lạ phải thẳng lề trái với một tiêu đề đã biết cùng cột/trang: dòng IN HOA thụt vào ("TƯ DUY NGƯỜI XÂY HỆ
# THỐNG" dưới "ĐIỂM MẠNH") là tên ý trong mục. Cột/trang chưa có tiêu đề đã biết nào thì không xét được -> cho qua.
def _aligned(line: Line, head_xs: dict[tuple[int, int], list[float]]) -> bool:
    xs = head_xs.get((line.col, line.page))
    return not xs or any(abs(line.x0 - x) <= max(line.size * 1.5, 6.0) for x in xs)


# Tách danh sách dòng thành (các dòng trước tiêu đề đầu tiên, các mục)
def split_sections(lines: list[Line]) -> tuple[list[Line], list[RawSection]]:
    """Dòng trước tiêu đề đầu tiên thường là khối tên + liên hệ (xử lý ở giai đoạn lọc thông tin cá nhân)."""
    body = body_size(lines)
    lines = _join_split_headings(_split_label_rows(lines), body)
    hits = [heading_of(l) for l in lines]
    # CV có tiêu đề nổi bật -> CHỈ trong cùng section/cột: dòng khớp từ khoá nhưng KHÔNG nổi bật
    # là nhãn bên trong mục ("Thành tựu:", "Tin học văn phòng:") chứ không mở mục mới.
    # Xử lý theo từng cột (col 0, 1, -1) và trang để không lan sang section khác.
    standout_by_col_page: dict[tuple[int, int], list[int]] = {}  # (col, page) -> list index của standout heading
    for idx, (ln, h) in enumerate(zip(lines, hits)):
        if h and not h[3] and _standout(ln, body):
            standout_by_col_page.setdefault((ln.col, ln.page), []).append(idx)

    # Với mỗi nhóm (cột, trang), chỉ demote các heading nằm GIỮA hai standout heading liên tiếp
    for standout_indices in standout_by_col_page.values():
        standout_indices.sort()
        for start_idx, end_idx in zip([-1] + standout_indices, standout_indices + [len(lines)]):
            # start_idx = standout trước (hoặc -1 = đầu trang/cột), end_idx = standout sau
            for idx in range(start_idx + 1, end_idx):
                ln, h = lines[idx], hits[idx]
                if h and not h[3] and not _standout(ln, body) and not _major_heading(ln, h):
                    hits[idx] = None  # demote thành nội dung trong section của standout heading trước
    # CV có tiêu đề viết HOA (gần như tất cả) -> dòng viết thường khớp từ khoá là một ý trong mục ("Tin học văn phòng"
    # trong mục KỸ NĂNG), không mở mục mới. Cần cho CV đọc bằng OCR: không có cờ đậm và cỡ chữ ước lượng dao động.
    heads = [l for l, h in zip(lines, hits) if h and not h[3]]
    # Tiêu đề viết thường lặp lại (>= 2 lần) giữa CV có tiêu đề viết HOA: nhãn trong từng công việc ("Dự án tiêu biểu"
    # dưới mỗi công ty) — mục thật chỉ xuất hiện một lần
    repeats = Counter(rulebook.norm(l.text) for l in heads)
    if any(l.upper for l in heads):
        hits = [None if h and not h[3] and not l.upper and repeats[rulebook.norm(l.text)] >= 2 else h
                for l, h in zip(lines, hits)]
        heads = [l for l, h in zip(lines, hits) if h and not h[3]]
    if len(heads) >= UPPER_HEADINGS_MIN and sum(l.upper for l in heads) >= UPPER_HEADINGS_SHARE * len(heads):
        hits = [None if h and not h[3] and not l.upper and not _major_heading(l, h) else h for l, h in zip(lines, hits)]
    styles = {_style(l) for l, h in zip(lines, hits) if h and not h[3] and not _ambiguous(l.text)}
    head_xs: dict[tuple[int, int], list[float]] = {}
    for l, h in zip(lines, hits):
        if h and not h[3]:
            head_xs.setdefault((l.col, l.page), []).append(l.x0)
    # Tiêu đề "nhập nhằng" chỉ được nhận khi cùng kiểu chữ với các tiêu đề rõ ràng, hoặc in đậm và to không kém
    # tiêu đề rõ ràng nhỏ nhất (Canva cho mỗi tiêu đề một cỡ hơi khác) — không thì là nhãn trong công việc
    min_head = min((s[0] for s in styles), default=0)
    hits = [None if h and styles and _ambiguous(l.text) and _style(l) not in styles
            and not (l.bold and not l.text.rstrip().endswith(":") and round(l.size) >= min_head
                     and l.size >= body * AMBIGUOUS_BIG) else h
            for l, h in zip(lines, hits)]
    # Kiểu chữ phổ biến nhất của tiêu đề: tiêu đề cùng loại với mục đang mở nhưng KHÁC kiểu này là tiêu đề phụ
    # ("Quá trình học tập" in đậm thường nằm trong mục "HỌC VẤN") -> bỏ dòng, không mở mục mới
    main_style = Counter(_style(l) for l, h in zip(lines, hits) if h and not h[3]).most_common(1)
    main_style = main_style[0][0] if main_style else None
    pre: list[Line] = []
    out: list[RawSection] = []
    in_col: dict[int, tuple[RawSection, float, int]] = {}   # cột -> (mục đang mở, lề trái, trang) của CV 2 cột
    carry: RawSection | None = None                          # mục nhận phần tiếp nối ở đầu trang mới
    for i, (line, hit) in enumerate(zip(lines, hits)):
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if hit or (styles and not hit and _looks_like_heading(line, styles, nxt) and _aligned(line, head_xs)):
            carry = None
        elif out and line.col == -1 and len(in_col) == 2 and all(pg < line.page for _, _, pg in in_col.values()):
            # Đầu trang mới sau trang 2 cột: phần tiếp thuộc mục của cột có cùng lề trái, không phải mục cuối cột phải
            carry = carry or min(in_col.values(), key=lambda v: abs(v[1] - line.x0))[0]
        if carry is not None and not hit:
            carry.lines.append(line)
            continue
        # "Kỹ năng mềm" cùng kiểu chữ với "Kỹ năng chuyên môn" đang mở: hai mục ngang hàng, không phải nhóm con
        sibling = bool(out) and out[-1].type == "tags" and out[-1].lines and getattr(out[-1], "_style", None) == _style(line)
        if (hit and out and not hit[3] and _style(line) != main_style and not sibling
                and (out[-1].key == hit[0] or (out[-1].type == hit[1] and hit[1] in ("education", "experience")))):
            # Mục kỹ năng: tiêu đề phụ ("KỸ NĂNG MỀM" dưới "KỸ NĂNG") là tên nhóm -> giữ làm dòng tiêu đề thẻ
            if out[-1].type == "tags":
                out[-1].lines.append(replace(line, text=line.text.rstrip(" :") + ":"))
            continue
        in_hero_header = (
            line.page == 0
            and line.col not in in_col
            and any(p.page == 0 and p.col == line.col and p.size >= body * 1.45 for p in pre)
        )
        cur_col_sec = (
            in_col[line.col][0] if (line.col in (0, 1) and line.col in in_col and in_col[line.col][2] <= line.page)
            else (out[-1] if out else None)
        )
        # Nhãn nội dung cùng dòng (Tools: Canva, CapCut) nằm ngay trong mục Kỹ năng/Kinh nghiệm/Học vấn, chữ thường -> không tách mục mới
        if (hit and hit[3] and cur_col_sec is not None and not _standout(line, body)
                and (cur_col_sec.key == hit[0]
                     or (cur_col_sec.key == "skills" and hit[0] in ("tools", "languages", "competencies")))):
            hit = None
        if hit:
            key, typ, lang, inline = hit
            out.append(RawSection(line.text.split(":")[0].strip() if inline else _clean_title(line.text),
                                  key, typ, lang))
            target_sec = out[-1]
            target_sec._style = _style(line)
            if inline:
                target_sec.lines.append(Line(inline, [], line.x0, line.y0, line.x1, line.y1, line.page, line.size,
                                             line.col))
            if line.col == -1:
                in_col.clear()       # mục mới ngoài vùng 2 cột -> hết phần tiếp nối của các cột trang trước
        # dòng ngay dưới tiêu đề đã biết còn trống ("HỌC VẤN" rồi "ĐẠI HỌC KINH TẾ") là nội dung, không phải mục lạ mới
        elif (styles and not in_hero_header and not (out and out[-1].type in ("experience", "personal"))
              and not (out and out[-1].key and not out[-1].lines) and _looks_like_heading(line, styles, nxt)
              and _aligned(line, head_xs)):
            out.append(RawSection(_clean_title(line.text), None, "auto", "?", confidence=0.6,
                                  reason="tiêu đề mục không có trong bảng từ khoá — loại mục được đoán theo nội dung"))
            target_sec = out[-1]
            if line.col == -1:
                in_col.clear()
        elif out:
            # Đầu cột phải trang 1 (trước tiêu đề đầu tiên của cột phải) là khối tên/liên hệ -> đưa vào `pre`, không nhét vào mục cuối cột trái
            if line.page == 0 and line.col > 0 and line.col not in in_col and all(c < line.col for c in in_col):
                pre.append(line)
                continue
            target_sec = (
                in_col[line.col][0]
                if (line.col in (0, 1) and line.col in in_col and in_col[line.col][2] <= line.page)
                else out[-1]
            )
            hit_same = not target_sec.lines and rulebook.match_heading(line.text)
            if hit_same and hit_same[0] == target_sec.key:
                continue     # dòng đầu mục chỉ nhắc lại tên mục (bản dịch "Education" dưới "HỌC VẤN", chữ trên logo)
            target_sec.lines.append(line)
        else:
            pre.append(line)
            continue
        if line.col in (0, 1) and out:
            sec, left, _ = in_col.get(line.col, (None, line.x0, 0))
            in_col[line.col] = (target_sec, min(left, line.x0) if sec is target_sec else line.x0, line.page)
    # CV 2 cột mà cột trái (col=0) liệt kê thẳng kinh nghiệm không có tiêu đề (chỉ cột phải có tiêu đề):
    # tách phần col=0 có nhiều mốc thời gian thành mục Kinh nghiệm riêng, không để lẫn vào khối giới thiệu `pre`
    # Cần ít nhất 2 dòng có mốc thời gian, trong đó có 1 khoảng thật ("2023 - 2025"): cột liên hệ chỉ có năm đơn (năm sinh,
    # "IELTS 2021") không tính; dòng trông như liên hệ/địa chỉ ở lại `pre` để bước xoá thông tin cá nhân còn xử lý
    if 0 not in in_col and out:
        col0 = [l for l in pre if l.col == 0 and not _contact_like(l.text)]
        dated = [l for l in col0 if dates.find_period(l.text) or re.search(r"\b(?:19|20)\d{2}\b", l.text)]
        if len(col0) >= 4 and len(dated) >= 2 and any(_has_range(l.text) for l in dated):
            pre = [l for l in pre if l not in col0]
            exp_lang = "en" if any(s.lang == "en" for s in out) and not any(s.lang == "vi" for s in out) else "vi"
            exp_title = "Work Experience" if exp_lang == "en" else "Kinh nghiệm làm việc"
            out.insert(0, RawSection(exp_title, "experience", "experience", exp_lang, col0, 0.7,
                                     "cột nội dung chính không có tiêu đề mục — hệ thống xếp vào Kinh nghiệm làm việc"))
    # "Language: English - Korean" ở khối tên/liên hệ đầu cột phải: mục riêng đúng một dòng, không để rơi khỏi hồ sơ
    for line in [l for l in pre if out and l.col > 0]:
        hit = heading_of(line)
        if hit and hit[0] == "languages" and hit[3]:
            pre.remove(line)
            out.append(RawSection(line.text.split(":")[0].strip(), *hit[:3], [
                Line(hit[3], [], line.x0, line.y0, line.x1, line.y1, line.page, line.size, line.col)]))
    return pre, out


# Dòng có khoảng thời gian thật ("01/2020 - 12/2022", "2019 - nay"), không tính mốc đơn
def _has_range(text: str) -> bool:
    period = dates.find_period(text)
    return bool(period and period.is_range)


# Dòng không có khoảng thời gian mà trông như liên hệ / ngày sinh / link / địa chỉ (không nhãn)
def _contact_like(text: str) -> bool:
    return not _has_range(text) and bool(checks.scan_text(text) or ADDRESS.search(text))


# Tiêu đề hiển thị: bỏ dấu ':' cuối, số thứ tự đầu dòng, khoảng trắng thừa
def _clean_title(text: str) -> str:
    t = re.sub(r"^\s*(?:[0-9]{1,2}|[IVXivx]{1,4})[.)]\s+", "", text.replace("\t", " "))
    t = re.sub(r"\s+(?:[^\w\s()]|[\u02b0-\u02ff]){1,2}\s*$", "", t)  # ký hiệu rác OCR cuối dòng ("... làm việc ˆ")
    m = re.match(r"^\s*(\S{1,6})\s+(.+)$", t)                   # biểu tượng đọc thành chữ rác trước tiêu đề
    if m and re.search(r"[^\w\s&()]", m.group(1)) and m.group(2).isupper() and rulebook.match_heading(m.group(2)):
        t = m.group(2)
    return rulebook.respace_heading(collapse_letter_spacing(re.sub(r"\s+", " ", t).strip(" :")))

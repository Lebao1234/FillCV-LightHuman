"""Nhận khoảng thời gian trong CV: '03/2019 – Nay', 'T3/2019 - 12/2021', '2019 - 2021', 'Jan 2019 – Present'...

Tháng/năm trả dạng (năm, tháng). Chỉ có năm: mốc bắt đầu tính tháng 1, mốc kết thúc tính tháng 12.
Chữ khoảng thời gian giữ NGUYÊN VĂN như CV (chỉ chuẩn gạch nối thành " – ").
"""
import re
from dataclasses import dataclass
from datetime import date

_MON = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
        r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
_MON_INDEX = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                               "nov", "dec"])}
_YEAR = r"(?:19[5-9]\d|20[0-4]\d)"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
# Một mốc: ngày/tháng/năm, tháng/năm, "Tháng 3 năm 2019", "T3/2019", ngày đầy đủ tiếng Anh ("June 16, 2021",
# "16 June 2021", "May 8th, 2020"), "Jan 2019", hoặc chỉ năm. Dạng có ngày đứng TRƯỚC dạng "Jan 2019" để không bị cắt
# mất phần "June 16" (trước đây chỉ bắt được "2021", phần "June 16" bị bỏ lại trong chữ)
_POINT = (rf"(?:(?:ngày\s*)?\d{{1,2}}\s*[/.\-]\s*\d{{1,2}}\s*[/.\-]\s*{_YEAR}"
          rf"|(?:(?:đầu|giữa|cuối|dau|giua|cuoi)\s+)?(?:tháng|thang|thg|th|t)\s*\.?\s*\d{{1,2}}\s*(?:[/.\-]|\s*năm\s*|\s+)\s*{_YEAR}"
          rf"|\d{{1,2}}\s*[/.\-]\s*{_YEAR}"
          rf"|(?:{_MON})\.?\s+{_DAY}\s*,?\s*{_YEAR}"
          rf"|{_DAY}\s+(?:of\s+)?(?:{_MON})\.?\s*,?\s*{_YEAR}"
          rf"|(?:{_MON})\.?\s*,?\s*{_YEAR}"
          rf"|{_YEAR}\s*[/.]\s*(?:0?[1-9]|1[0-2])(?!\d)"     # năm/tháng kiểu TopCV, CV tiếng Trung: "2023/09"
          rf"|{_YEAR})")
_PRESENT = r"(?:đến\s+nay|tới\s+nay|hiện\s+tại|hiện\s+nay|nay|present|now|current|today|hiện\s+giờ|đến)"
# "2022 – Dự kiến tốt nghiệp 2026" / "2022 - expected 2026": chữ "dự kiến" sau dấu nối vẫn là khoảng a – b
_SEP = (r"\s*(?:-|–|—|~|->|=>|>|→|đến|tới|to|until)\s*(?:năm\s+)?"                    # "từ năm 2020 đến năm 2022"
        r"(?:(?:dự\s*kiến|expected)(?:\s+(?:tốt\s*nghiệp|ra\s*trường|graduation))?(?:\s+(?:năm|in))?\s*)?")
# Không có chữ/số liền trước: chữ cái cuối tên công ty không được thành tiền tố "T" (tháng) của ngày
# ("Công ty Tinasoft<Tab>06/2024" -> "t 06/2024"; "VNPT-IT<Tab>02/2024" -> "T 02/2024")
_RANGE = re.compile(rf"(?<![\w/])(?:từ\s+|from\s+)?(?:năm\s+)?(?P<a>{_POINT}){_SEP}(?P<b>{_POINT}|{_PRESENT})(?![\w/])",
                    re.IGNORECASE)
# "… | since 2025" / "… từ 03/2024" ở CUỐI dòng: đang làm từ mốc đó đến nay (chỉ xét khi không có khoảng "a – b";
# giữa câu như "tăng doanh thu từ 2020 ..." thì không phải mốc làm việc)
_SINCE = re.compile(rf"(?:^|[|\t(,–-])\s*(?P<w>since|từ)\s+(?:năm\s+)?(?P<a>{_POINT})\s*\)?\s*$", re.IGNORECASE)
_SINGLE = re.compile(rf"(?<![\w/])(?P<a>{_POINT})(?![\w/])", re.IGNORECASE)
_PRESENT_RE = re.compile(rf"^{_PRESENT}$", re.IGNORECASE)
# Khoảng "a – b" nằm ở cuối dòng (ô ngày ghi 2 lần: lấy khoảng cuối)
_RANGE_END = re.compile(rf"(?<![\w/.])(?P<a>{_POINT}){_SEP}(?P<b>{_POINT}|{_PRESENT})\s*$", re.IGNORECASE)
# Một từ của ô ngày: tháng chữ (kể cả lỗi chính tả "Febuary"), số/dấu nối, hoặc chữ "nay/present"
_DATE_TOKEN = re.compile(rf"(?:{_MON}|febuary)\.?|[\d.,/\-–—~>]+|hiện|tại|nay|đến|tới|present|now|current|today",
                         re.IGNORECASE)


# Vị trí đầu đoạn đuôi dòng chỉ gồm từ ngày tháng ("ANABUKI July 2022 – April 2023" -> vị trí "July"); không có -> None
def _date_tail_start(text: str) -> int | None:
    start = None
    for m in reversed(list(re.finditer(r"\S+", text))):
        if not _DATE_TOKEN.fullmatch(m.group(0)):
            break
        start = m.start()
    return start


# Một khoảng thời gian tìm thấy trong dòng
@dataclass
class Period:
    text: str                       # chữ hiển thị, vd "03/2019 – Nay"
    start: tuple[int, int]          # (năm, tháng)
    end: tuple[int, int] | None     # None = đến nay
    span: tuple[int, int]           # vị trí trong dòng gốc
    is_range: bool = True
    present: bool = False


# Đổi một mốc thành (năm, tháng); is_end: chỉ có năm thì lấy tháng 12
def parse_point(text: str, is_end: bool = False) -> tuple[int, int] | None:
    """'03/2019' -> (2019, 3); 'Jan 2019' -> (2019, 1); '2019' -> (2019, 1|12)."""
    t = text.strip().lower()
    y = re.search(_YEAR, t)
    if not y:
        return None
    year = int(y.group(0))
    before = t[:y.start()]
    m = re.search(_MON, before, re.IGNORECASE)
    if m:
        return year, _MON_INDEX[m.group(0)[:3]]
    nums = [int(n) for n in re.findall(r"\d{1,2}", before)]
    if nums and 1 <= nums[-1] <= 12:
        return year, nums[-1]
    after = re.match(r"\s*[/.]\s*(\d{1,2})(?!\d)", t[y.end():])         # "2023/09": tháng đứng sau năm
    if after and 1 <= int(after.group(1)) <= 12:
        return year, int(after.group(1))
    return year, 12 if is_end else 1


# Từ khóa ngữ cảnh cho mốc đơn (chỉ nhận năm đơn khi có từ khóa này gần đó)
_SINGLE_CONTEXT = re.compile(
    r"(?i)(?:năm|year|graduated|t[oô]t\s+nghi[ëe]p|c[âa]p|n[ăa]m\s+t[oô]t\s+nghi[ëe]p|n[ăa]m\s+c[âa]p|"
    r"sinh\s+n[ăa]m|born|n[ăa]m\s+sinh|kh[oô]i|kh[oô]i\s+n[ăa]m|th[oô]ng\s+n[ăa]m|"
    r"ch[ưu]ng\s+nh[âa]n|certificate|cert|gi[ảa]i|award|prize|cu[oọ]c\s+thi|contest|competition|"
    r"ho[àa]n\s+th[àa]nh|completed|finish|kh[oô]a\s+h[oọ]c|course|training|hu[âa]n\s+luyi[êe]n|"
    r"d[uự]\s+[aá]n|du\s+an|project)"
)

# Giá trị (đầu, cuối, đến nay) của một khoảng khớp regex; sai thứ tự / ở tương lai -> None
def _range_value(m: re.Match, today: date) -> tuple | None:
    a = parse_point(m.group("a"))
    present = bool(_PRESENT_RE.match(m.group("b").strip()))
    b = None if present else parse_point(m.group("b"), is_end=True)
    if a is None or (b is None and not present) or (b is not None and b < a) or a > (today.year, today.month):
        return None
    return a, b, present


# Tìm khoảng thời gian (ưu tiên dạng "từ – đến") trong một dòng; không có -> None
def find_period(text: str, today: date | None = None) -> Period | None:
    """Khoảng có điểm đầu/cuối hợp lệ (đầu <= cuối). Không có khoảng thì nhận MỘT mốc đơn (vd năm tốt nghiệp) — CHỈ khi có ngữ cảnh hoặc căn tab cuối dòng."""
    today = today or date.today()
    text = text or ""
    found = next(((m, *v) for m in _RANGE.finditer(text) if (v := _range_value(m, today))), None)
    # Ô ngày ghi 2 lần "July 2022 – April 2023 - 07.2022 - 04.2023": cả ô sau tab chỉ là ngày -> lấy khoảng số cuối ô,
    # span phủ cả ô để phần ngày chữ không còn sót trong tên công ty/chức danh
    cell = _date_tail_start(text)
    tail = _RANGE_END.search(text, cell) if cell is not None else None
    tail_v = tail and _range_value(tail, today)
    if tail_v and (found is None or (found[0].start() >= cell and tail.start() > found[0].start()
                                     and tail_v[0][0] == found[1][0] and (tail_v[1] or (0,))[0] == (found[2] or (0,))[0])):
        found = (tail, *tail_v)
        span = (cell, len(text.rstrip()))
    elif found:
        span = found[0].span()
    if found:
        m, a, b, present = found
        shown = re.sub(r"(?<=\d)\s*([./])\s*(?=\d)", r"\1", f"{m.group('a').strip()} – {m.group('b').strip()}")  # "05 .2018"
        return Period(shown, a, b, span, True, present)
    m = _SINCE.search(text or "")
    if m:
        a = parse_point(m.group("a"))
        if a and a <= (today.year, today.month):
            now = "Present" if m.group("w").lower() == "since" else "Nay"
            return Period(f"{m.group('a').strip()} – {now}", a, None, m.span(), True, True)
    m = _SINGLE.search(text or "")
    if m:
        a = parse_point(m.group("a"))
        if a:
            # Kiểm tra ngữ cảnh: năm đơn phải có từ khóa gần đó hoặc đứng sau tab ở cuối dòng (căn phải trong Kinh nghiệm/Dự án)
            span_start, span_end = m.span()
            context_window = text[max(0, span_start - 30):span_end + 30]
            tab_aligned = bool(re.search(r"\t\s*$", text[:span_start])) and not text[span_end:].strip() and a[0] <= today.year
            if _SINGLE_CONTEXT.search(context_window) or tab_aligned:
                return Period(m.group("a").strip(), a, a, m.span(), False, False)
    return None


# Số tháng giữa hai mốc (tính cả tháng đầu và tháng cuối)
def months(start: tuple[int, int], end: tuple[int, int] | None, today: date) -> int:
    """(2019, 3) -> (2019, 12) = 10 tháng; end None = đến tháng hiện tại."""
    e = end or (today.year, today.month)
    return max(0, (e[0] - start[0]) * 12 + e[1] - start[1] + 1)


# Gộp các khoảng chồng nhau, trả tổng số tháng không tính trùng
def total_months(ranges: list[tuple[tuple[int, int], tuple[int, int] | None]], today: date) -> int:
    """Dùng cho số năm kinh nghiệm: không cộng trùng những đoạn làm song song."""
    now = (today.year, today.month)
    iv = sorted((s[0] * 12 + s[1], (e or now)[0] * 12 + (e or now)[1]) for s, e in ranges)
    total, cur = 0, None
    for a, b in iv:
        if cur and a <= cur[1] + 1:
            cur = (cur[0], max(cur[1], b))
        else:
            if cur:
                total += cur[1] - cur[0] + 1
            cur = (a, b)
    if cur:
        total += cur[1] - cur[0] + 1
    return total

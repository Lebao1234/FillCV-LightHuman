# Tiện ích dùng chung cho các bộ dựng nội dung mục (content/*.py): gộp dòng, tách phần theo dấu ngăn, nhận diện nhãn & mốc thời gian.
import itertools
import re
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from infra.text_utils import tidy_inline
from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.common.patterns import label_of
from services.extraction.rules.reading.lines import Line, marked_text

_SPLIT = re.compile(r"\s*(?:\t+|\s\|\s|\|| [–—-] | · )\s*")

# Nhãn ngày đứng cuối phần chữ trước ngày ("Graduation Date:", "Ngày tốt nghiệp:"...) — bỏ khi đã tách ngày riêng
_DATE_LABEL_TAIL = re.compile(
    r"[\s|,–—-]*(?:graduation\s+date|date\s+of\s+graduation|graduated(?:\s+on)?|completion\s+date|date\s+of\s+issue|"
    r"issued(?:\s+on)?|expected\s+graduation|ngày\s+tốt\s+nghiệp|tốt\s+nghiệp(?:\s+năm)?|ngày\s+cấp|năm\s+tốt\s+nghiệp)"
    r"\s*[:：]?\s*$"
    r"|[\s|,–—-]*(?:thời\s+gian(?:\s+làm\s+việc)?|time|period|duration)\s*[:：]\s*$",   # "(Thời gian: 2024 - 2025)"
    re.IGNORECASE,
)

# Ký hiệu đứng trước tiêu đề nhóm việc (khác ký hiệu gạch đầu dòng)
GROUP_MARKS = ("▸", "▹", "»")


# Một "ý" sau khi gộp các dòng bị ngắt (một gạch đầu dòng, một đoạn văn, một dòng tiêu đề...)
@dataclass
class Item:
    text: str                       # có đánh dấu **in đậm**
    plain: str                      # không đánh dấu
    lines: list[Line] = field(default_factory=list)
    bullet: bool = False

    # Dòng đầu tiên của ý
    @property
    def first(self) -> Line:
        return self.lines[0]

    # Số từ của ý
    @property
    def words(self) -> int:
        return len(self.plain.split())


# Kết quả dựng một mục: dữ liệu theo schema + cảnh báo/độ tin cậy theo đường dẫn tương đối trong mục
@dataclass
class Built:
    section: dict
    notes: list[tuple[str, str]] = field(default_factory=list)       # (đường dẫn tương đối, câu)
    confidence: dict[str, float] = field(default_factory=dict)       # đường dẫn tương đối ("" = cả mục)


# Nhãn thuộc danh sách từ khoá không (nhãn song ngữ 'Vị trí/ Position' -> thử từng phần)
def label_in(label: str, words: list[str]) -> bool:
    """'Vị trí/ Location' thuộc ['vi tri', ...] -> True."""
    return any(rulebook.in_list(p, words) for p in [label] + re.split(r"\s*/\s*", label or "") if p.strip())


# Có khoảng thời gian dạng "từ – đến" trong chữ không
def has_range(text: str) -> bool:
    p = dates.find_period(text)
    return bool(p and p.is_range)


# Dòng CHỈ ghi một mốc thời gian ("THÁNG 12/2021", "T8/2025", "2021"): ngày của một công việc, không phải phần xuống dòng
LONE_POINT = re.compile(r"^\s*(?:T|Th[áa]ng\s*)?(?:\d{1,2}[/.])?(?:19|20)\d{2}\s*$", re.IGNORECASE)


# Từ đứng ngay trước mốc thời gian trong câu ("... trưởng nhóm từ năm" / "2019"): mốc ở dòng sau là phần tiếp của câu
_DATE_LEADS = {"năm", "tháng", "từ", "đến", "tới", "vào", "trong", "in", "since", "from", "until", "to"}

# Từ nối cuối dòng: câu chắc chắn còn tiếp ở dòng sau
_WRAP_CONNECTORS = {"the", "a", "an", "on", "of", "to", "and", "or", "with", "for", "in", "at", "by", "from",
                    "và", "với", "của", "trong", "cho", "về", "các", "những", "để", "tại"}


# Gộp các dòng bị ngắt thành từng ý logic
def logical_items(lines: list[Line], join_upper: bool = True) -> list[Item]:
    """Nối dòng bị xuống hàng (cùng trang/cột, sát nhau, chạm lề phải, không mở câu mới/nhãn/ngày)."""
    items: list[Item] = []
    prev: Line | None = None
    gaps = [b.y0 - a.y1 for a, b in itertools.pairwise(lines) if b.page == a.page and b.col == a.col and b.y0 - a.y1 > 0]
    typical_gap = median(gaps) if gaps else 0.0
    for ln in lines:
        cont = False
        # Kế tiếp trang: chữ thường, số thứ tự (1., 2., a., b.), hoặc ký hiệu mở rộng
        next_page = False
        if prev is not None and ln.page == prev.page + 1:
            first_char = ln.text.lstrip()[:1]
            next_page = first_char.islower() or first_char.isdigit() or first_char in ('"', "'", "“", "‘", "•", "·", "-")
        if (
            prev is not None and items and not ln.bullet and not ln.cell and not prev.cell
            and (ln.page == prev.page or next_page) and ln.col == prev.col
        ):
            lo, hi = (prev.left, prev.right) if prev.right > prev.left else (prev.x0, prev.x1)
            span_w = max(hi - lo, 1)
            first_char = ln.text.lstrip()[:1]
            lower_cont = first_char.islower()
            quote_cont = first_char in ('"', "'", "“", "‘")
            # Số thứ tự tiếp theo (1. -> 2.) cũng là tiếp nối
            number_cont = first_char.isdigit() and len(ln.text.split()) >= 2
            first_word = ln.text.lstrip().split()[0].rstrip(",;:") if ln.text.strip() else ""
            acronym_cont = (
                join_upper and items[-1].bullet and not has_range(prev.text)
                and ("," in ln.text or prev.text.rstrip().endswith(":"))
                and len(first_word) >= 2 and first_word.isupper() and any(c.isalpha() for c in first_word)
            )
            colon_list_cont = (
                join_upper and items[-1].bullet and prev.text.rstrip().endswith(":")
                and ("," in ln.text or acronym_cont) and len(ln.text.split()) <= 8
            )
            # Chỉ coi là đuôi ngắn nếu dòng sau bắt đầu bằng chữ thường HOẶC dòng trước kết thúc bằng dấu câu (.,!,?)
            short_tail = len(ln.text.split()) <= 3 and (lower_cont or prev.text.rstrip().endswith((".", "!", "?")))
            prev_ends_punct = prev.text.rstrip().endswith((":", ".", "!", "?"))
            bullet_wrap = items[-1].bullet and (lower_cont or acronym_cont or colon_list_cont) and (not prev_ends_punct or colon_list_cont)
            margin = 0.50 if bullet_wrap else (0.32 if (lower_cont or quote_cont or number_cont) else (0.25 if short_tail else 0.12))
            full = prev.x1 >= hi - margin * span_w
            # Đuôi ngắn toàn chữ hoa không dấu ("CNC.") có khung thấp hơn dòng trên nên khoảng trống đo được phình ra:
            # trừ phần chênh chiều cao khung
            gap = ln.y0 - prev.y1
            if len(ln.text.split()) <= 2 and ln.size < prev.size:
                gap -= prev.size - ln.size
            close = next_page or gap < max(ln.size * (1.4 if quote_cont else 0.9), typical_gap * 1.25)
            has_label = label_of(ln.text) is not None and not (lower_cont or quote_cont or number_cont)
            # Dòng trước kết thúc bằng dấu câu nhưng dòng sau là tiếp nối (chữ thường/ngoặc đơn/số/liệt kê sau ':')
            # -> không coi là mới nếu dòng sau thỏa điều kiện tiếp nối
            lone_date = bool(LONE_POINT.match(ln.text)) and (prev.text.lower().split() or [""])[-1] not in _DATE_LEADS
            fresh = has_label or has_range(ln.text) or lone_date or (prev_ends_punct and not (lower_cont or quote_cont or number_cont or colon_list_cont))
            # Trong danh sách kỹ năng/thẻ: dòng mới bắt đầu bằng chữ HOA mà dòng trước không kết thúc bằng dấu phẩy/từ nối -> mục mới
            # (trừ đuôi 1–2 từ kết thúc bằng "." của gạch đầu dòng chạm lề phải: "… phục vụ gia công" / "CNC.")
            wrapped_tail = (items[-1].bullet and full and len(ln.text.split()) <= 2 and ln.text.rstrip().endswith(".")
                            and not prev_ends_punct)
            if not join_upper and first_char.isupper() and not wrapped_tail:
                prev_tail = prev.text.rstrip().lower().split()[-1] if prev.text.strip() else ""
                if not prev.text.rstrip().endswith((",", ";", "(")) and prev_tail not in (
                    "và", "với", "của", "trong", "cho", "về", "and", "or", "with", "of", "in", "for",
                ):
                    fresh = True
            # Kiểm tra in đậm: nếu cả hai đều in đậm hoặc cả hai đều không in đậm thì OK
            bold_match = prev.bold == ln.bold
            cont = (
                full and close and not fresh and "\t" not in prev.text and bold_match
                if ln.bold or prev.bold
                else full and close and not fresh and "\t" not in prev.text
            )
            # Mục trước còn ngoặc "(" chưa đóng ("( Quận 3,4,5, Thủ" / "Đức như: BV ...") -> dòng sau vẫn thuộc mục đó
            open_paren = items[-1].plain.count("(") > items[-1].plain.count(")")
            if not cont and close and open_paren and not has_range(ln.text) and "\t" not in prev.text:
                cont = True
            # Thụt lề treo: dòng KHÔNG có ký hiệu đầu dòng, thẳng hàng với chữ của gạch đầu dòng ngay trên (thụt hơn lề
            # cột) -> phần xuống dòng của gạch đó dù chưa chạm lề phải ("Tin học: MS Word;" / "MS Excel; MS PowerPoint")
            # Chỉ với chấm đầu dòng vẽ riêng (Canva): ký hiệu nằm ngoài dòng nên x0 của dòng đầu = lề chữ. Ký hiệu gõ
            # trong dòng ("• Công ty ...") thì x0 là vị trí ký hiệu, dòng thẳng hàng với nó là ý/chức danh mới.
            head = items[-1].lines[0]
            hanging = (items[-1].bullet and getattr(head, "_vector_bullet", False) and abs(ln.x0 - head.x0) <= 2
                       # chấm vẽ nằm bên trái chữ nên chữ thụt khỏi lề cột ít nhất cỡ một chấm (Canva cột hẹp: ~5pt)
                       and head.x0 - lo >= 4 and not prev.text.rstrip().endswith((".", "!", "?", ":")))
            if not cont and close and hanging and not has_label and not has_range(ln.text) and "\t" not in prev.text:
                cont = True
            # Tên công việc in đậm xuống dòng 1–2 từ cùng cỡ, cùng lề ("THU NGÂN KS TÂN SƠN" / "NHẤT"); dòng sau là
            # chức danh/công ty riêng ("KẾ TOÁN", "CÔNG TY ABC") thì không nối
            exp = rulebook.rules()["experience"]
            title_wrap = (
                prev.bold and ln.bold and not prev.bullet and abs(prev.size - ln.size) <= 0.5
                and abs(ln.x0 - prev.x0) <= 2 and len(ln.text.split()) <= 2 and len(prev.text.split()) >= 3
                and (ln.y0 - prev.y1) < ln.size * 0.6 and not prev_ends_punct and not has_label
                and not has_range(ln.text) and "\t" not in prev.text + ln.text
                and not rulebook.contains_any(ln.text, exp["role_words"] + exp["company_words"])
            )
            if not cont and title_wrap:
                cont = True
            # Gạch đầu dòng dừng ở từ nối ("... information on" / "Vietnamese market ..."): dòng sau dù viết hoa vẫn là
            # phần tiếp, khi sát dòng trên và không lùi ra trái
            last_word = prev.text.rstrip().split()[-1].lower() if prev.text.strip() else ""
            if (not cont and items[-1].bullet and close and not fresh and not has_label and "\t" not in prev.text
                    and last_word in _WRAP_CONNECTORS and ln.x0 >= items[-1].lines[0].x0 - 2):
                cont = True
            # Bảng "nhãn ⇥ giá trị": dòng xuống hàng thẳng lề ô giá trị là phần tiếp của ô đó
            # ("Project description ⇥ Building ... inventory," / "and sales data for ...")
            cell_x = getattr(prev, "_cell_x", None)
            if (not cont and cell_x is not None and prev.text.count("\t") == 1 and "\t" not in ln.text
                    and abs(ln.x0 - cell_x) <= 4 and close and not fresh and not has_label and not prev_ends_punct):
                cont = True
            if not cont and close and not fresh and (lower_cont or quote_cont) and "\t" not in prev.text:
                centered = abs((ln.x0 + ln.x1) - (prev.x0 + prev.x1)) <= 4 and abs(ln.x0 - prev.x0) > 2
                cont = prev.text.rstrip().endswith(",") or centered or (items[-1].bullet and lower_cont and not prev_ends_punct)
        if cont and not getattr(ln, "_job", None) and not getattr(prev, "_job", None):   # dòng mở việc luôn đứng riêng
            it = items[-1]
            it.text = f"{it.text} {marked_text(ln)}".strip()
            it.plain = f"{it.plain} {ln.text.replace(chr(9), ' ')}".strip()
            it.lines.append(ln)
        else:
            items.append(Item(marked_text(ln), re.sub(r"\s+", " ", ln.text.replace("\t", " ")).strip(), [ln], ln.bullet))
        prev = ln
    for it in items:
        it.text = re.sub(r"\*\*\s+\*\*", " ", it.text)
    return items


# Tách một chuỗi thành các phần theo dấu ngăn (tab, |, " – ", " - ", " · ")
def parts_of(text: str) -> list[str]:
    """'Công ty ABC | Kế toán' -> ['Công ty ABC', 'Kế toán']."""
    return [p.strip(" ,;:") for p in _SPLIT.split(text or "") if p.strip(" ,;:")]


# Bỏ khoảng thời gian khỏi chữ, trả (phần còn lại, Period | None)
def cut_period(text: str, today: date) -> tuple[str, dates.Period | None]:
    """'Công ty ABC\t03/2019 - Nay' -> ('Công ty ABC', Period(03/2019 – Nay))."""
    p = dates.find_period(text, today)
    if not p:
        return text, None
    before = _DATE_LABEL_TAIL.sub("", text[:p.span[0]])
    rest = re.sub(r"\(\s*\)", " ", before + " " + text[p.span[1]:]).strip(" \t|,–—-:")
    rest = rest.removeprefix("(") if rest.count("(") > rest.count(")") and rest.startswith("(") else rest
    rest = rest.removesuffix(")") if rest.count(")") > rest.count("(") and rest.endswith(")") else rest
    rest = re.sub(r"\s*\($", "", rest)
    return tidy_inline(re.sub(r"\s{2,}", " ", rest)) or "", p


# Có phải dòng tiêu đề nhóm việc không (kết thúc bằng ':', nhãn nhóm, hoặc dòng đậm đứng trước bullet)
def is_group_title(it: Item, nxt: Item | None) -> bool:
    # tiêu đề dự án in đậm viết hoa toàn bộ thường dài hơn ("TÍCH HỢP THANH TOÁN VPBANK CHO LIÊN HIỆP HỢP TÁC XÃ")
    caps_title = it.first.bold and it.plain.isupper() and it.words <= 16
    if it.bullet or (it.words > 10 and not caps_title):
        return False
    if it.plain.startswith(GROUP_MARKS) or it.plain.endswith(":") \
            or rulebook.in_list(it.plain, rulebook.rules()["experience"]["group_labels"]):
        return True
    return it.first.bold and nxt is not None and nxt.bullet


# Chữ tiêu đề nhóm: bỏ ký hiệu nhóm và dấu ':' cuối
def group_title(it: Item) -> str:
    return it.plain.lstrip("".join(GROUP_MARKS) + " ").rstrip(":").strip()


# Phần nội dung sau nhãn, giữ đánh dấu in đậm nếu có
def after_label(marked: str, plain_value: str) -> str:
    m = re.match(r"^[^:：]*[:：]\s*(?:\*\*\s*)?(.*)$", marked)
    out = m.group(1).strip() if m else plain_value
    return out if out.count("**") % 2 == 0 else plain_value


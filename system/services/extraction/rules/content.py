"""Giai đoạn c) d) e) — dựng nội dung từng mục theo schema: gộp dòng bị ngắt, tách công việc / học vấn / tham chiếu,
chọn `type` cho mục. Không đoán bừa: thiếu thì để trống và ghi cảnh báo + độ tin cậy thấp.
"""
import re
from dataclasses import dataclass, field, replace
from datetime import date
from statistics import median

from infra.text_utils import tidy_inline
from services.extraction.rules import rulebook
from services.extraction.rules.pdf_text import Line, Span, marked_text
from services.extraction.rules.sections import RawSection
from services.extraction.rules import dates

_LABEL = re.compile(r"^\s*([^:：\t]{1,40}?)\s*[:：]\s*(.*)$")
_SPLIT = re.compile(r"\s*(?:\t+|\s\|\s|\|| [–—-] | · )\s*")


# Một "ý" sau khi gộp các dòng bị ngắt (một gạch đầu dòng, một đoạn văn, một dòng tiêu đề...)
@dataclass
class Item:
    text: str                       # có đánh dấu **in đậm**
    plain: str                      # không đánh dấu
    lines: list[Line] = field(default_factory=list)
    bullet: bool = False

    @property
    def first(self) -> Line:
        """Dòng đầu tiên của ý."""
        return self.lines[0]

    @property
    def words(self) -> int:
        """Số từ."""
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


# Dòng dạng "Nhãn: nội dung" -> (nhãn, nội dung) nếu nhãn ngắn
def label_of(text: str) -> tuple[str, str] | None:
    """'Lĩnh vực: Bán lẻ' -> ('Lĩnh vực', 'Bán lẻ'). Bỏ qua link 'https://...' và giờ '10:30'."""
    m = _LABEL.match(text or "")
    if not m or re.search(r"https?$|\d$", m.group(1)) or len(m.group(1).split()) > 5:
        return None
    return m.group(1).strip(), m.group(2).strip()


# Gộp các dòng bị ngắt thành từng ý
def logical_items(lines: list[Line]) -> list[Item]:
    """Dòng sau là phần tiếp của dòng trước khi: không phải gạch đầu dòng, cùng trang/cột, sát nhau, dòng trước
    chạm gần lề phải (bị ngắt vì hết chỗ), và không phải dòng "Nhãn:"/dòng có khoảng thời gian."""
    items: list[Item] = []
    prev: Line | None = None
    # Khoảng cách dòng điển hình của mục: CV giãn dòng rộng (gấp ~2 lần chữ) vẫn nối được dòng bị xuống hàng
    gaps = [b.y0 - a.y1 for a, b in zip(lines, lines[1:]) if b.page == a.page and b.col == a.col and b.y0 - a.y1 > 0]
    typical_gap = median(gaps) if gaps else 0.0
    for l in lines:
        cont = False
        # câu bị ngắt sang trang sau: dòng đầu trang mới bắt đầu bằng chữ thường
        next_page = prev is not None and l.page == prev.page + 1 and l.text[:1].islower()
        if (prev is not None and items and not l.bullet and not l.cell and not prev.cell
                and (l.page == prev.page or next_page) and l.col == prev.col):
            lo, hi = (prev.left, prev.right) if prev.right > prev.left else (prev.x0, prev.x1)
            span_w = max(hi - lo, 1)
            lower_cont = l.text[:1].islower()
            quote_cont = l.text[:1] in ('"', "'", "“", "‘")
            short_tail = len(l.text.split()) <= 3 and not prev.text.rstrip().endswith((".", "!", "?"))
            margin = 0.32 if (lower_cont or quote_cont) else (0.25 if short_tail else 0.12)
            full = prev.x1 >= hi - margin * span_w
            close = next_page or (l.y0 - prev.y1) < max(l.size * (1.4 if quote_cont else 0.9), typical_gap * 1.25)
            has_label = label_of(l.text) is not None and not lower_cont
            fresh = has_label or _has_range(l.text) or prev.text.rstrip().endswith((":", ".", "!", "?"))
            cont = (full and close and not fresh and "\t" not in prev.text and prev.bold == l.bold
                    if l.bold or prev.bold else full and close and not fresh and "\t" not in prev.text)
            # chữ ngắn căn giữa bị ngắt dòng (chú thích dưới icon): dòng sau viết thường và dòng trước kết thúc bằng
            # dấu phẩy, hoặc hai dòng cùng tâm nhưng lệch lề trái — danh sách căn trái thì không bao giờ khớp
            if not cont and close and not fresh and lower_cont and "\t" not in prev.text:
                centered = abs((l.x0 + l.x1) - (prev.x0 + prev.x1)) <= 4 and abs(l.x0 - prev.x0) > 2
                cont = prev.text.rstrip().endswith(",") or centered
        if cont:
            it = items[-1]
            it.text = f"{it.text} {marked_text(l)}".strip()
            it.plain = f"{it.plain} {l.text.replace(chr(9), ' ')}".strip()
            it.lines.append(l)
        else:
            items.append(Item(marked_text(l), re.sub(r"\s+", " ", l.text.replace("\t", " ")).strip(), [l], l.bullet))
        prev = l
    for it in items:                                                 # gộp "**a** **b**" kề nhau
        it.text = re.sub(r"\*\*\s+\*\*", " ", it.text)
    return items


# Có khoảng thời gian dạng "từ – đến" trong chữ không
def _has_range(text: str) -> bool:
    p = dates.find_period(text)
    return bool(p and p.is_range)


# Tách một chuỗi thành các phần theo dấu ngăn (tab, |, " – ", " - ", " · ")
def parts_of(text: str) -> list[str]:
    """'Công ty ABC | Kế toán' -> ['Công ty ABC', 'Kế toán']."""
    return [p.strip(" ,;:") for p in _SPLIT.split(text or "") if p.strip(" ,;:")]


# Nhãn ngày đứng cuối phần chữ trước ngày ("Graduation Date:", "Ngày tốt nghiệp:"...) — bỏ khi đã tách ngày ra riêng
_DATE_LABEL_TAIL = re.compile(
    r"[\s|,–—-]*(?:graduation\s+date|date\s+of\s+graduation|graduated(?:\s+on)?|completion\s+date|date\s+of\s+issue|"
    r"issued(?:\s+on)?|expected\s+graduation|ngày\s+tốt\s+nghiệp|tốt\s+nghiệp(?:\s+năm)?|ngày\s+cấp|năm\s+tốt\s+nghiệp)"
    r"\s*[:：]?\s*$",
    re.IGNORECASE,
)


# Bỏ khoảng thời gian khỏi chữ, trả (phần còn lại, Period | None)
def cut_period(text: str, today: date) -> tuple[str, dates.Period | None]:
    """'Công ty ABC\t03/2019 - Nay' -> ('Công ty ABC', Period(03/2019 – Nay))."""
    p = dates.find_period(text, today)
    if not p:
        return text, None
    # Nhãn đứng ngay trước ngày ("Graduation Date: May 8, 2020", "Ngày tốt nghiệp: 06/2015") là thừa khi ngày đã tách riêng
    before = _DATE_LABEL_TAIL.sub("", text[:p.span[0]])
    rest = re.sub(r"\(\s*\)", " ", before + " " + text[p.span[1]:]).strip(" \t|,–—-:")
    rest = rest.removeprefix("(") if rest.count("(") > rest.count(")") and rest.startswith("(") else rest
    rest = rest.removesuffix(")") if rest.count(")") > rest.count("(") and rest.endswith(")") else rest
    rest = re.sub(r"\s*\($", "", rest)                           # "Kế toán (" còn lại khi ngày nằm trong ngoặc
    return _tidy(re.sub(r"\s{2,}", " ", rest)) or "", p


# Có phải dòng tiêu đề nhóm việc không (kết thúc bằng ':' hoặc nhãn nhóm, hoặc dòng đậm ngắn đứng trước gạch đầu dòng)
def _is_group_title(it: Item, nxt: Item | None) -> bool:
    if it.bullet or it.words > 10:
        return False
    if it.plain.startswith(GROUP_MARKS) or it.plain.endswith(":") \
            or rulebook.in_list(it.plain, rulebook.rules()["experience"]["group_labels"]):
        return True
    return it.first.bold and nxt is not None and nxt.bullet


# Ký hiệu đứng trước tiêu đề nhóm việc (khác ký hiệu gạch đầu dòng)
GROUP_MARKS = ("▸", "▹", "»")


# Chữ tiêu đề nhóm: bỏ ký hiệu nhóm và dấu ':' cuối
def _group_title(it: Item) -> str:
    return it.plain.lstrip("".join(GROUP_MARKS) + " ").rstrip(":").strip()


# =============================================================================== Kinh nghiệm làm việc
# Dòng mở đầu một công việc: ngắn, có khoảng thời gian "từ – đến" (cho phép bullet nếu là dòng neo công ty/ngày)
def _is_anchor(it: Item) -> bool:
    if it.words > 25 or not _has_range(it.plain):
        return False
    if not it.bullet:
        return True
    rest = cut_period(it.plain, date.today())[0]
    return (
        "\t" in it.first.text
        or _companyish(rest, it.first)
        or (it.words <= 15 and 1 <= len(rest.split()) <= 6 and not rest.endswith((".", ":", ";")) and not label_of(rest))
    )


# Một phần đầu công việc có vẻ là tên công ty không
def _companyish(part: str, line: Line | None) -> bool:
    words = rulebook.rules()["experience"]["company_words"]
    if rulebook.contains_any(part, words):
        return True
    letters = [c for c in part if c.isalpha()]
    return bool(line and letters and (line.bold or all(c.isupper() for c in letters)) and not line.italic)


# Chia các phần đầu công việc thành (công ty, chức danh, phần còn lại)
def _assign_head(parts: list[tuple[str, Line]]) -> tuple[str, str, list[str]]:
    exp = rulebook.rules()["experience"]
    for k, (p, l) in enumerate(parts):                         # "Vị trí: Kế toán trưởng" -> chức danh theo nhãn
        lab = label_of(p)
        if lab and lab[1] and label_in(lab[0], exp["role_labels"]):
            comp, _, others = _assign_head(parts[:k] + parts[k + 1:])
            return comp, lab[1], others
    role_words = exp["role_words"]
    comp = (
        next(
            (p for p, ln in parts
             if not ln.bullet and rulebook.contains_any(p, exp["company_words"]) and not rulebook.contains_any(p, role_words)),
            None,
        )
        or next(
            (p for p, _ in parts if rulebook.contains_any(p, exp["company_words"]) and not rulebook.contains_any(p, role_words)),
            None,
        )
        or next((p for p, _ in parts if rulebook.contains_any(p, exp["company_words"])), None)
    )
    if comp is None:
        # Không có từ khoá công ty: chỉ lấy phần đậm không chứa từ khoá chức danh làm công ty
        comp = next(
            (p for p, l in parts if _companyish(p, l) and not rulebook.contains_any(p, role_words)),
            None,
        )
        if comp is None and not any(rulebook.contains_any(p, role_words) for p, _ in parts):
            comp = next((p for p, l in parts if _companyish(p, l)), None)
    rest = [(p, l) for p, l in parts if p != comp]
    # Chức danh: có từ chỉ chức danh (tới 12 từ cho chức danh song ngữ) > in đậm-nghiêng > dòng thường đầu tiên.
    # Dòng CHỈ in nghiêng mà không có từ chỉ chức danh thường là dòng mô tả công ty -> để làm dòng phụ.
    role = (next((p for p, l in rest if rulebook.contains_any(p, role_words) and len(p.split()) <= 12), None)
            or next((p for p, l in rest if l.italic and l.bold and len(p.split()) <= 10), None)
            or next((p for p, l in rest if not l.italic and len(p.split()) <= 8), None))
    others = [p for p, l in rest if p != role]
    if comp is None and role and others:
        # Không có từ khoá công ty lẫn cờ đậm: phần đầu còn lại (ngắn, không nghiêng) là tên công ty/nhãn hàng
        cand = next((p for p, l in rest if p != role and not l.italic and len(p.split()) <= 10), None)
        if cand:
            comp = cand
            others = [p for p in others if p != cand]
    if comp and not role:
        m = re.match(r"^(.+?)\s+(?:tại|at)\s+(.+)$", comp, re.IGNORECASE)
        if m and len(m.group(1).split()) <= 8 and rulebook.contains_any(m.group(2), exp["company_words"]):
            role, comp = m.group(1).strip(), m.group(2).strip()
    return comp or "", role or "", others


# Mốc công ty dùng khi mục kinh nghiệm không ghi khoảng thời gian
def _is_company_anchor(it: Item, has_standout: bool) -> bool:
    if it.bullet or it.words > 15 or label_of(it.plain) or it.plain.endswith((":", ".", ";")):
        return False
    words = rulebook.rules()["experience"]["company_words"]
    if not rulebook.contains_any(it.plain, words):
        return False
    if it.first.bold or it.first.upper:
        return True
    if has_standout:
        return False
    toks = rulebook.tokens(it.plain)
    edge = " ".join(toks[:2] + toks[-2:])
    return it.words <= 10 and not it.plain[:1].islower() and rulebook.contains_any(edge, words)


# Dựng mục kinh nghiệm: tách công việc, dòng phụ, nhóm việc, vị trí con
def build_experience(raw: RawSection, items: list[Item], today: date) -> Built | None:
    """None nếu không thấy công việc nào (không có khoảng thời gian lẫn tên công ty) -> người gọi chọn loại khác."""
    anchors = [i for i, it in enumerate(items) if _is_anchor(it)]
    has_dates = bool(anchors)
    if not anchors:
        has_standout = any(not it.bullet and (it.first.bold or it.first.upper) for it in items)
        comp_anchors = [i for i, it in enumerate(items) if _is_company_anchor(it, has_standout)]
        if raw.type == "experience" and comp_anchors or len(comp_anchors) >= 2:
            anchors = comp_anchors
        elif raw.type == "experience" and any(it.bullet for it in items):
            # Mục kinh nghiệm không ghi ngày và không có từ khoá "Công ty": nhận dòng tiêu đề ngắn đứng trước gạch đầu dòng
            hdr_anchors: list[int] = []
            for i, it in enumerate(items):
                is_hdr = (
                    not it.bullet
                    and 1 <= it.words <= 15
                    and not label_of(it.plain)
                    and not it.plain.endswith((":", ".", ";"))
                )
                prev_was_hdr = bool(hdr_anchors and hdr_anchors[-1] == i - 1)
                if is_hdr and not prev_was_hdr:
                    hdr_anchors.append(i)
            anchors = hdr_anchors
    if not anchors:
        return None
    built = Built({"type": "experience", "title": raw.title, "jobs": []})
    used: set[int] = set()
    has_bold_items = any(not it.bullet and it.first.bold for it in items)
    starts: list[tuple[int, int, list[int]]] = []           # (anchor, đầu khối, các ý thuộc phần đầu)
    for n, a in enumerate(anchors):
        head = [a]
        lo = (starts[-1][0] + 1) if starts else 0
        b = a - 1
        while b >= lo and len(head) < 3:                     # nhìn lùi: tên công ty/chức danh đứng trước dòng ngày
            it = items[b]
            long_name = it.words > 12 and not (it.words <= 20 and _companyish(it.plain, None))
            is_role_line = it.words <= 12 and rulebook.contains_any(it.plain, rulebook.rules()["experience"]["role_words"])
            # CV kiểu TopCV hay đặt chấm tròn đầu dòng trước chức danh (đậm hoặc Type3 không có cờ đậm) ngay trên dòng ngày tháng
            bullet_role_font = it.first.bold or (
                not has_bold_items and is_role_line and not any(ch in it.plain for ch in ",.;")
            )
            prev_company_or_bold = (
                b == a - 2
                and not items[a - 1].bullet
                and (items[a - 1].first.bold or _companyish(items[a - 1].plain, items[a - 1].first))
            )
            bullet_role = (
                it.bullet
                and bullet_role_font
                and not label_of(it.plain)
                and not it.plain.endswith((":", ".", ";"))
                and it.words <= 15
                and (b == a - 1 or prev_company_or_bold)
            )
            if ((it.bullet and not bullet_role) or long_name or label_of(it.plain) or it.plain.endswith((":", ".", ";")) or b in used
                    or _is_anchor(it) or it.first.x0 > items[a].first.x0 + 8
                    or not (it.first.bold or it.first.upper or _companyish(it.plain, None) or is_role_line)):
                break
            words = rulebook.rules()["experience"]["company_words"]
            known = [items[h].plain for h in head if h != a or not label_of(cut_period(items[a].plain, today)[0])]
            if not is_role_line and rulebook.contains_any(it.plain, words) and any(rulebook.contains_any(k, words) for k in known):
                break                                        # đã có tên công ty; dòng trên là tiêu đề phụ của mục
            head.insert(0, b)
            b -= 1
        nxt_anchor = anchors[n + 1] if n + 1 < len(anchors) else len(items)
        f = a + 1
        while f < nxt_anchor and len(head) < 4:              # nhìn tới: công ty/chức danh ngay sau dòng ngày
            if not has_dates and len(head) >= 2:
                break
            it = items[f]
            nxt_after = items[f + 1] if f + 1 < len(items) else None
            explicit_group = (
                it.plain.startswith(GROUP_MARKS)
                or it.plain.endswith(":")
                or rulebook.in_list(it.plain, rulebook.rules()["experience"]["group_labels"])
            )
            group_break = explicit_group or (len(head) >= 2 and _is_group_title(it, nxt_after))
            company_or_bold = it.first.bold or it.first.upper or _companyish(it.plain, None)
            max_indent = 28 if (len(head) == 1 and company_or_bold) else 8
            same_row_right = abs(it.first.y0 - items[a].first.y0) <= max(items[a].first.size * 0.7, 5.0) and it.first.x0 > items[a].first.x0
            if (it.bullet or it.words > 12 or label_of(it.plain) or it.plain.endswith((":", ".", ";"))
                    or (not has_dates and (it.words > 12 or it.plain[:1].islower()))
                    or (not same_row_right and it.first.x0 > items[a].first.x0 + max_indent)
                    or group_break):
                break
            # dòng ngắn ngay sau nhưng là phần đầu của công việc kế tiếp (nhìn lùi của anchor sau) -> dừng
            if f + 1 == nxt_anchor and not it.bullet and (it.first.bold or it.first.upper) and f + 1 < len(items):
                break
            head.append(f)
            f += 1
        used.update(head)
        starts.append((a, head[0], head))
    job = None
    built_anchor_x = 0.0                                          # lề trái của dòng thời gian công việc gần nhất
    for n, (a, first, head) in enumerate(starts):
        end = starts[n + 1][1] if n + 1 < len(starts) else len(items)
        parts: list[tuple[str, Line]] = []
        period = None
        for i in head:
            text = items[i].first.text if len(items[i].lines) == 1 else items[i].plain
            rest, p = cut_period(text, today) if i == a and has_dates else (text, None)
            period = p or period
            parts += [(x, items[i].first) for x in parts_of(rest)]
        comp, role, others = _assign_head(parts)
        # Tên công ty bị ngắt 2 dòng khi dòng đầu ghép chung ngày tháng ("Công ty ...  03/2014 - 05/2016" + "Khẩu Bình Tây")
        if comp and others and len(others[0].split()) <= 5 and not label_of(others[0]) \
                and not rulebook.contains_any(others[0], rulebook.rules()["experience"]["role_words"]) \
                and any(i == a + 1 for i in head):
            comp = f"{comp} {others.pop(0)}"
        indented = job is not None and items[a].first.x0 > built_anchor_x + 8
        marked = items[a].plain.startswith(GROUP_MARKS)           # "▸ Giai đoạn kế toán (2019 – 2020)" trong 1 công ty
        if job is not None and (marked or not comp and (indented or items[a].first.italic or len(head) == 1)):
            name = role or comp or (others[0] if others else "")
            sub = {"name": name.lstrip("".join(GROUP_MARKS) + " "), "period": period.text if period else None,
                   "meta": [], "groups": []}
            job["sub_roles"].append(sub)
            target = sub
            path = f"jobs[{len(built.section['jobs']) - 1}].sub_roles[{len(job['sub_roles']) - 1}]"
            built.confidence[path] = 0.6
            built.notes.append((path, "vị trí con được nhận theo dòng thời gian thụt vào — kiểm tra lại"))
        else:
            job = {"company": comp, "period": period.text if period else None, "role": role or None,
                   "meta": [{"label": None, "text": o} for o in others], "groups": [], "sub_roles": [],
                   "_range": (period.start, period.end) if period else None}
            built.section["jobs"].append(job)
            built_anchor_x = items[a].first.x0
            target = job
            path = f"jobs[{len(built.section['jobs']) - 1}]"
            missing = [k for k, v in (("tên công ty", comp), ("chức danh", role)) if not v]
            built.confidence[path] = 0.9 if not missing else (0.6 if len(missing) == 1 else 0.4)
            if missing:
                built.notes.append((path, f"chưa tách được {' và '.join(missing)}"))
            if period is None:
                built.confidence[path] = min(built.confidence[path], 0.7)
                built.notes.append((path, "chưa thấy mốc thời gian làm việc — kiểm tra lại"))
        _fill_body(target, items[max(head) + 1:end])
    return built


# Đưa các ý thân công việc vào dòng phụ / nhóm việc / gạch đầu dòng
def _fill_body(target: dict, body: list[Item]) -> None:
    exp = rulebook.rules()["experience"]
    group = None
    for k, it in enumerate(body):
        nxt = body[k + 1] if k + 1 < len(body) else None
        lab = label_of(it.plain) if not it.bullet else None
        if lab and lab[1] and "role" in target and not target["role"] and label_in(lab[0], exp["role_labels"]):
            target["role"] = lab[1]                               # "Vị trí: ..." ngay dưới tên công ty
            continue
        if lab and lab[1] and "role" in target and not target["role"] and label_in(lab[0], exp["progression_labels"]):
            last = re.split(r"\s*(?:→|->|⇒|»|>)\s*", lab[1])[-1]   # "Lộ trình: A (2019) → B (2021)" -> chức danh B
            last = re.split(r"\s*\.\s+|;\s*", cut_period(last, date.today())[0])[0]
            target["role"] = last.strip(" .") or None
        if lab and lab[1] and (label_in(lab[0], exp["meta_labels"]) or label_in(lab[0], exp["group_labels"])):
            label, value = lab
            target["meta"].append({"label": label, "text": _after_label(it.text, value)})
            continue
        if _is_group_title(it, nxt) or (lab and not lab[1]):
            group = {"title": _group_title(it), "bullets": []}
            target["groups"].append(group)
            continue
        if group is None:
            group = {"title": None, "bullets": []}
            target["groups"].append(group)
        if " • " in it.text or it.text.rstrip().endswith(" •") or len(it.text.split(" · ")) >= 3:
            parts = [p.strip() for p in re.split(r"\s*[•·]\s*", it.text) if p.strip()]
            group["bullets"].extend(parts)
        else:
            group["bullets"].append(it.text)
    target["groups"] = [g for g in target["groups"] if g["bullets"] or g["title"]]


# Phần nội dung sau nhãn, giữ đánh dấu in đậm nếu có
def _after_label(marked: str, plain_value: str) -> str:
    m = re.match(r"^[^:：]*[:：]\s*(?:\*\*\s*)?(.*)$", marked)
    out = m.group(1).strip() if m else plain_value
    return out if out.count("**") % 2 == 0 else plain_value


# =============================================================================== Học vấn / chứng chỉ
# Nhãn trong mục học vấn -> (loại degree | major | school, nhãn, nội dung)
def _edu_label(text: str) -> tuple[str, str, str] | None:
    lab = label_of(text)
    if not lab:
        return None
    edu = rulebook.rules()["education"]
    for kind in ("degree", "major", "school"):
        if label_in(lab[0], edu[f"{kind}_labels"]):
            return kind, lab[0], lab[1]
    return None


# Bỏ mọi khoảng thời gian + chữ "năm/year" đứng thừa; trả (phần chữ còn lại, khoảng thời gian đầu tiên)
def _cut_dates(text: str, today: date) -> tuple[str, dates.Period | None]:
    """'Năm 2008\tChuyên ngành: Kế toán năm 2008' -> ('Chuyên ngành: Kế toán', 2008)."""
    first = None
    for _ in range(3):
        text, p = cut_period(text, today)
        if not p:
            break
        first = first or p
    text = re.sub(r"(?i)(?:^|(?<=\s))(?:vào năm|năm|nam|year)\s*(?=$|[\t.,;])", " ", text)
    return re.sub(r"\s{2,}", " ", text.replace("\t", " ")).strip(" .,;–-"), first


# Tách "<văn bằng> tại <trường>" -> (văn bằng, trường)
def _split_at(text: str) -> tuple[str, str | None]:
    words = rulebook.rules()["education"]["at_words"]
    m = re.search(r"\s+(?:" + "|".join(re.escape(w) for w in words) + r")\s+", text)
    if not m or m.start() == 0:
        return text, None
    return text[:m.start()].strip(), text[m.end():].strip() or None


# Dọn khoảng trắng thừa trong ngoặc: '( Đại học )' -> '(Đại học)' (dùng chung từ infra.text_utils)
def _tidy(text: str | None) -> str | None:
    return tidy_inline(text)
def _tidy(text: str | None) -> str | None:
    return tidy_inline(text)


# Một văn bằng từ các phần đã gom: (chữ, nhãn) + khoảng thời gian
def _edu_entry(pieces: list[tuple[str, tuple | None]], period: dates.Period | None) -> dict | None:
    """Tên bằng = phần ĐẦU TIÊN (theo thứ tự) là nhãn 'Bằng cấp: ...' có nội dung, hoặc chữ thường không chỉ là tên
    trường; dòng chỉ có tên trường -> chi tiết."""
    edu = rulebook.rules()["education"]
    major = next((lab for _, lab in pieces if lab and lab[0] == "major" and lab[2]), None)
    details = [lab[2] for _, lab in pieces if lab and lab[0] == "school" and lab[2]]
    title = None
    for text, lab in pieces:
        if lab:
            if lab[0] == "degree" and lab[2] and title is None:
                title = lab[2]
            continue
        head, school = _split_at(re.sub(r"^\d{1,2}[.)]\s+", "", text))
        if title is None:
            parts = parts_of(head) or [head]
            deg = next((x for x in parts if rulebook.contains_any(x, edu["degree_words"])), None)
            not_school = next((x for x in parts if not rulebook.contains_any(x, edu["school_words"])), None)
            title = deg or not_school
            details += [x for x in parts if x != title]
        else:
            details.append(head)
        if school:
            details.append(school)
    if major:
        title = f"{title}, {major[1].lower()} {major[2]}" if title else major[2]
    if not title and details:
        title = details.pop(0)
    if not title:
        return None
    return {"title": _tidy(title), "detail": _tidy(" – ".join(d for d in details if d)) or None,
            "period": period.text if period else None}


# Học vấn dạng bảng "nội dung trước, ngày ở ô bên cạnh": ngày đứng riêng gắn vào văn bằng ngay trên chưa có ngày
def _education_content_led(infos: list[tuple[Item, str, dates.Period | None]]) -> list[dict]:
    """Văn bằng mới bắt đầu ở gạch đầu dòng, dòng đậm, dòng thụt ra trái, hoặc dòng có ngày khi văn bằng đang xét đã
    có ngày. Dòng 'Chuyên ngành:/Bằng cấp:' luôn thuộc văn bằng đang xét."""
    entries: list[dict] = []
    prev_x = None
    for it, rest, p in infos:
        if not rest.strip(" :"):                                          # ô chỉ có ngày
            if not p:
                continue
            if entries and entries[-1]["period"] is None:
                entries[-1]["period"] = p
            elif not (entries and entries[-1]["period"].text == p.text):
                entries.append({"pieces": [], "period": p})
            continue
        lab = _edu_label(rest)
        new = not entries or (bool(entries[-1]["pieces"]) and not lab and (
            it.bullet or it.first.bold or (prev_x is not None and it.first.x0 < prev_x - 20)
            or (p is not None and entries[-1]["period"] is not None)))
        if new:
            entries.append({"pieces": [], "period": None})
        entries[-1]["pieces"].append((rest, lab))
        if p and entries[-1]["period"] is None:
            entries[-1]["period"] = p
        prev_x = it.first.x0
    return [e for e in (_edu_entry(x["pieces"], x["period"]) for x in entries) if e]


_EDU_NOTE_RE = re.compile(
    r"^(?:tot\s+nghiep|loai\s+tot\s+nghiep|xep\s+loai|gpa|diem|hoc\s+bong|thanh\s+tich|giai\s+thuong|"
    r"dat\s+|hoan\s+thanh|honors?|awards?|scholarship|classification|grade|distinction|merit)\b",
    re.IGNORECASE,
)


# Dựng mục học vấn: mỗi văn bằng một dòng (tên bằng – nơi cấp, năm)
def build_education(raw: RawSection, items: list[Item], today: date) -> Built:
    """Ý mới bắt đầu ở dòng có năm, gạch đầu dòng hoặc dòng đậm; dòng tiếp theo không có năm -> nối vào chi tiết.
    Bảng 'nội dung trước, ngày ở ô riêng' (ý đầu tiên không có ngày, có dòng chỉ có ngày) -> _education_content_led."""
    infos = [(it, *_cut_dates(it.first.text if len(it.lines) == 1 else it.plain, today)) for it in items]
    first = next((x for x in infos if x[1].strip(" :")), None)
    if first is not None and first[2] is None and any(not r.strip(" :") and p for _, r, p in infos):
        built = Built({"type": "education", "title": raw.title, "education": _education_content_led(infos)})
        for n, e in enumerate(built.section["education"]):
            if not e["period"]:
                built.confidence[f"education[{n}]"] = 0.65
        return built
    entries: list[list[Item]] = []
    for it in items:
        it_period = dates.find_period(it.plain, today)
        if not entries or (it.bullet and not _edu_label(it.plain)) or it.first.bold or it_period:
            if entries and not it.bullet and not it_period and len(entries[-1]) == 1 \
                    and dates.find_period(entries[-1][0].plain, today) and not entries[-1][0].plain.strip(" 0123456789/–-"):
                entries[-1].append(it)                           # dòng chỉ có năm, tên trường ở dòng sau
                continue
            # Văn bằng/trường ở dòng trên chưa có mốc thời gian, dòng dưới là "năm + Tốt nghiệp:/Chuyên ngành:" -> gộp chung
            prev_has_period = bool(entries and any(dates.find_period(prev.plain, today) for prev in entries[-1]))
            rest_no_date = _cut_dates(it.first.text if len(it.lines) == 1 else it.plain, today)[0].strip(" :") if it_period else ""
            if (
                entries
                and not it.bullet
                and it_period
                and not prev_has_period
                and (not rest_no_date or label_of(rest_no_date) or _edu_label(rest_no_date))
            ):
                entries[-1].append(it)
                continue
            is_cert_line = it.plain.lower().startswith(("chứng nhận", "chung nhan", "chứng chỉ", "chung chi", "certificate"))
            if (
                entries
                and not it_period
                and not is_cert_line
                and (
                    label_of(it.plain)
                    or _EDU_NOTE_RE.match(it.plain)
                    or (
                        rulebook.contains_any(it.plain, rulebook.rules()["education"]["degree_words"])
                        and not any(
                            rulebook.contains_any(
                                p.plain,
                                ["cu nhan", "ky su", "thac si", "tien si", "cao dang", "trung cap",
                                 "bachelor", "master", "mba", "msc", "phd"],
                            )
                            for p in entries[-1]
                        )
                    )
                )
            ):
                entries[-1].append(it)
                continue
            entries.append([it])
        else:
            entries[-1].append(it)
    built = Built({"type": "education", "title": raw.title, "education": []})
    for n, group in enumerate(entries):
        text = " | ".join(i.first.text if len(i.lines) == 1 else i.plain for i in group)
        rest, p = cut_period(text, today)
        parts = parts_of(rest)
        if not parts:
            continue
        edu = rulebook.rules()["education"]
        deg = next((x for x in parts if rulebook.contains_any(x, edu["degree_words"])), None)
        not_school = next(
            (x for x in parts if not rulebook.contains_any(x, edu["school_words"]) and not _edu_label(x) and not label_of(x)),
            None,
        )
        title = deg or not_school or parts[0]
        rest_parts = [x for x in parts if x != title]
        detail_parts = [x for x in rest_parts if not _EDU_NOTE_RE.match(x)]
        note_parts = [x for x in rest_parts if _EDU_NOTE_RE.match(x)]
        detail = " – ".join(detail_parts) or None
        note = " – ".join(note_parts) or None
        built.section["education"].append({"title": title, "detail": detail, "period": p.text if p else None, "note": note})
        if not p:
            built.confidence[f"education[{len(built.section['education']) - 1}]"] = 0.65
    return built


# =============================================================================== Lộ trình, tham chiếu, thẻ, đoạn văn
# Dựng lộ trình sự nghiệp: thời gian – chức danh – công ty
def build_career_path(raw: RawSection, items: list[Item], today: date) -> Built:
    """Mỗi ý có khoảng thời gian là một dòng; ý không có thời gian bị bỏ qua và ghi cảnh báo."""
    built = Built({"type": "career_path", "title": raw.title, "career_path": []})
    for it in items:
        rest, p = cut_period(it.first.text if len(it.lines) == 1 else it.plain, today)
        if not p:
            built.notes.append(("", "có dòng không có mốc thời gian nên không đưa vào lộ trình"))
            continue
        comp, role, others = _assign_head([(x, it.first) for x in parts_of(rest)])
        built.section["career_path"].append({"period": p.text, "title": role or (others[0] if others else ""),
                                             "company": comp, "current": p.present})
    return built


# Dựng người tham chiếu: chỉ giữ họ tên, chức danh, công ty (SĐT/email bị bỏ)
def build_references(raw: RawSection, items: list[Item], removed: set[str]) -> Built:
    """Ý mới ở gạch đầu dòng/dòng đậm/dòng không có nhãn; 'Chức vụ: ...', 'Công ty: ...' gán vào người đang xét."""
    r = rulebook.rules()
    built = Built({"type": "references", "title": raw.title, "references": []})
    cur = None
    for it in items:
        lab = label_of(it.plain)
        if lab and rulebook.in_list(lab[0], r["labels"]["remove"]):
            removed.add(rulebook.rules()["_removed_index"].get(rulebook.norm(lab[0]), "phone"))
            continue
        if lab and cur is not None:
            key = rulebook.norm(lab[0])
            if key in ("chuc vu", "chuc danh", "vi tri", "position", "title"):
                cur["title"] = lab[1] or None
            elif key in ("cong ty", "don vi", "noi lam viec", "company", "organization"):
                cur["company"] = lab[1] or None
            continue
        if it.words > 30 or (it.words > 12 and not re.search(r" [–—|-] |,", it.plain)):
            continue                                                 # câu ghi chú, không phải một người
        parts = [x for p in parts_of(it.plain) for x in re.split(r"\s*,\s*", p) if x and not _contactish(x)]
        if lab and rulebook.norm(lab[0]) in ("ho ten", "ho va ten", "name", "full name"):
            parts = [lab[1]]
        if not parts:
            continue
        comp = next((x for x in parts[1:] if rulebook.contains_any(x, r["experience"]["company_words"])), None)
        title = next((x for x in parts[1:] if x != comp), None)
        cur = {"name": parts[0], "title": title, "company": comp}
        built.section["references"].append(cur)
    return built


# Chuỗi trông như SĐT/email/link (để bỏ khỏi thông tin người tham chiếu)
def _contactish(text: str) -> bool:
    return bool(re.search(r"@|https?://|www\.|(?:\+?84|0)[\d .\-]{8,}", text))


# Dựng mục thẻ (kỹ năng, công cụ, phần mềm): tách danh sách ngắn theo dấu phẩy/chấm phẩy/gạch đứng
def build_tags(raw: RawSection, items: list[Item]) -> Built:
    """'Excel, Word; SAP | Misa' -> 4 thẻ. Ý dài (> 6 từ và có vế > 4 từ) giữ nguyên làm một thẻ."""
    tags = []
    for idx, it in enumerate(items):
        # Bỏ tiêu đề phụ lặp lại tên mục (vd dòng "Kỹ năng" ngay dưới "NĂNG LỰC (KSA)")
        if idx == 0 and raw.key == "skills" and it.words <= 4:
            hit = rulebook.match_heading(it.plain)
            if hit and hit[0] == "skills":
                continue
        lab = label_of(it.plain)
        body = (lab[1] if lab and lab[1] else it.plain.rstrip(":")).strip()
        if not body:
            continue
        parts = [p.strip() for p in re.split(r"\s*[,;|•·]\s*", body) if p.strip()]
        split_list = len(parts) > 1 and (len(body.split()) <= 6 or all(len(p.split()) <= 4 for p in parts))
        candidates = parts if split_list else [it.plain.rstrip(":").strip() if lab and lab[1] else body]
        for t in candidates:
            if t not in tags:
                tags.append(t)
    return Built({"type": "tags", "title": raw.title, "tags": tags})


# Dựng mục đoạn văn (mục tiêu, giới thiệu)
def build_text(raw: RawSection, items: list[Item]) -> Built:
    """Ý liền nhau không có gạch đầu dòng gộp thành một đoạn; gạch đầu dòng là đoạn riêng."""
    paras: list[str] = []
    for it in items:
        if paras and not it.bullet and not paras[-1].endswith((".", "!", "?", ":")) and it.plain[:1].islower():
            paras[-1] += " " + it.text
        else:
            paras.append(it.text)
    return Built({"type": "text", "title": raw.title, "paragraphs": paras})


# Dựng mục gạch đầu dòng
def build_bullets(raw: RawSection, items: list[Item]) -> Built:
    """Mỗi ý là một gạch đầu dòng (CV không có ký hiệu đầu dòng thì mỗi dòng/ý là một gạch)."""
    return Built({"type": "bullets", "title": raw.title, "bullets": [it.text for it in items]})


# Dựng mục thẻ năng lực: tiêu đề nhóm + các ý bên dưới
def build_cards(raw: RawSection, items: list[Item]) -> Built:
    """Dùng khi mục có các tiêu đề nhóm ('Chuyên môn:', dòng đậm ngắn) theo sau là gạch đầu dòng."""
    cards: list[dict] = []
    for k, it in enumerate(items):
        nxt = items[k + 1] if k + 1 < len(items) else None
        lab = label_of(it.plain) if not it.bullet else None
        if _is_card_title(it, nxt):
            cards.append({"title": _group_title(it), "items": []})
        elif lab and lab[1] and not it.bullet and it.words <= 30:
            cards.append({"title": lab[0], "items": [x.strip() for x in re.split(r"\s*[,;]\s*", lab[1]) if x.strip()]})
        elif cards:
            cards[-1]["items"].append(it.text)
        else:
            cards.append({"title": "", "items": [it.text]})
    return Built({"type": "cards", "title": raw.title, "cards": [c for c in cards if c["title"] or c["items"]]})


# Tiêu đề thẻ: tiêu đề nhóm, hoặc dòng đậm ngắn mà dòng sau không đậm (thẻ không có ký hiệu đầu dòng)
def _is_card_title(it: Item, nxt: Item | None) -> bool:
    return _is_group_title(it, nxt) or (not it.bullet and it.words <= 6 and it.first.bold and nxt is not None
                                        and not nxt.first.bold)


# Mục có cấu trúc "tiêu đề nhóm + gạch đầu dòng" không (để chọn dạng thẻ)
def has_groups(items: list[Item]) -> bool:
    """Ít nhất 2 tiêu đề nhóm, hoặc 2 dòng 'Nhãn: a, b, c'."""
    groups = sum(1 for k, it in enumerate(items) if _is_card_title(it, items[k + 1] if k + 1 < len(items) else None))
    labeled = sum(1 for it in items if not it.bullet and (lab := label_of(it.plain)) and lab[1] and "," in lab[1])
    return groups >= 2 or labeled >= 2


# Bố cục dạng lưới (2+ thẻ/ô nằm cạnh nhau, cách nhau bằng khoảng trống lớn): tách ô, đọc theo từng cột
def split_grid(lines: list[Line]) -> list[Line]:
    """Chỉ áp dụng khi phần lớn dòng có nhiều ô. Hàng toàn chữ đậm (tiêu đề thẻ) mở một khối mới; trong khối đọc
    hết cột 1 rồi cột 2... Mỗi ô thành một dòng riêng (không bao giờ bị gộp như dòng bị ngắt)."""
    if not lines or sum("\t" in l.text for l in lines) * 2 < len(lines):
        return lines
    blocks: list[list[list[Line]]] = []
    for l in lines:
        cells, cur = [], []
        for s in l.spans + [Span("\t")]:
            if s.text == "\t":
                if "".join(x.text for x in cur).strip():
                    t = "".join(x.text for x in cur).strip()
                    cells.append(replace(l, text=t, spans=cur, bullet=l.bullet, cell=True))
                cur = []
            else:
                cur.append(s)
        if not cells:
            continue
        title_row = all(c.bold for c in cells) and len(cells) > 1
        if title_row or not blocks:
            blocks.append([])
        blocks[-1].append(cells)
    out: list[Line] = []
    if not any(len(rows[0]) > 1 and all(c.bold for c in rows[0]) for rows in blocks):
        return [c for rows in blocks for r in rows for c in r]      # không có hàng tiêu đề thẻ -> đọc theo hàng
    for rows in blocks:
        for c in range(max(len(r) for r in rows)):
            out += [r[c] for r in rows if c < len(r)]
    return out


# Nhận diện và gom dòng cho bảng 2 cột (cột trái: nhãn/tên; cột phải: mô tả nhiều dòng)
def _parse_two_col_table(lines: list[Line]) -> list[dict] | None:
    """Trả danh sách hàng [{'left': [(text, bold)], 'right': [(text, bold)]}] nếu các dòng tạo thành bảng 2 cột; ngược lại None."""
    from statistics import median

    if len(lines) < 2:
        return None
    tab_entries: list[tuple[Line, float]] = []
    for ln in lines:
        if ln.text.count("\t") != 1:
            continue
        tab_idx = next((idx for idx, sp in enumerate(ln.spans) if sp.text == "\t"), None)
        if tab_idx is None:
            continue
        rx0 = next((sp.x0 for sp in ln.spans[tab_idx + 1:] if sp.x0 > 0), 0.0)
        if rx0 > 0:
            tab_entries.append((ln, rx0))
    if len(tab_entries) < 2:
        return None
    split_x = median(rx0 for _, rx0 in tab_entries)
    if sum(abs(rx0 - split_x) <= 25 for _, rx0 in tab_entries) < 0.8 * len(tab_entries):
        return None
    min_left = min(ln.x0 for ln in lines)
    if split_x <= min_left + 40:
        return None
    non_tab = [ln for ln in lines if "\t" not in ln.text]
    if non_tab:
        aligned = sum(1 for ln in non_tab if ln.x0 >= split_x - 15 or ln.x1 <= split_x - 2
                      or _split_spans_at(ln, split_x) is not None)
        if aligned < 0.85 * len(non_tab):
            return None

    gaps = [b.y0 - a.y1 for a, b in zip(lines, lines[1:]) if b.page == a.page and b.y0 - a.y1 > 0]
    line_gap = median(gaps) if gaps else 4.0

    rows: list[dict] = []
    prev_ln: Line | None = None
    prev_has_left = False
    for ln in lines:
        glued = _split_spans_at(ln, split_x) if "\t" not in ln.text and ln.x0 < split_x - 15 else None
        left_x1 = ln.x1
        if glued is not None:                                     # "Chăm sóc khách hàng & Báo Theo dõi tiến trình..."
            lsp, rsp = glued
            left_text = "".join(s.text for s in lsp).strip()
            right_text = "".join(s.text for s in rsp).strip()
            left_bold = all(s.bold for s in lsp if s.text.strip())
            right_bold = all(s.bold for s in rsp if s.text.strip())
            left_x1 = max((s.x1 for s in lsp if s.x1 > s.x0), default=split_x)
        elif ln.text.count("\t") == 1:
            tab_idx = next((idx for idx, sp in enumerate(ln.spans) if sp.text == "\t"), None)
            lsp = ln.spans[:tab_idx] if tab_idx is not None else []
            rsp = ln.spans[tab_idx + 1:] if tab_idx is not None else []
            left_text = "".join(s.text for s in lsp).strip()
            right_text = "".join(s.text for s in rsp).strip()
            left_bold = bool([s for s in lsp if s.text.strip()]) and all(s.bold for s in lsp if s.text.strip())
            right_bold = bool([s for s in rsp if s.text.strip()]) and all(s.bold for s in rsp if s.text.strip())
            left_x1 = max((s.x1 for s in lsp if s.x1 > s.x0), default=split_x)
        elif ln.x0 >= split_x - 15:
            left_text, left_bold = "", False
            right_text, right_bold = ln.text.strip(), ln.bold
        else:
            left_text, left_bold = ln.text.strip(), ln.bold
            right_text, right_bold = "", False

        gap = (ln.y0 - prev_ln.y1) if (prev_ln is not None and ln.page == prev_ln.page) else 999.0
        large_gap = prev_ln is not None and gap > max(ln.size * 0.85, line_gap * 1.45)
        prev_right_done = bool(rows and rows[-1]["right"] and rows[-1]["right"][-1][0].rstrip().endswith((".", "!", "?")))
        prev_is_bold_header = (
            len(rows) == 1
            and bool(rows[0]["left"] and rows[0]["right"])
            and all(b for _, b in rows[0]["left"] + rows[0]["right"])
            and bool(left_text)
            and not right_bold
        )
        new_row = (
            not rows
            or large_gap
            or prev_is_bold_header
            or (bool(left_text) and (not prev_has_left or prev_right_done))
        )
        if new_row:
            rows.append({"left": [], "right": [], "left_x1": []})
        if left_text:
            rows[-1]["left"].append((left_text, left_bold))
            rows[-1]["left_x1"].append(left_x1)
        if right_text:
            rows[-1]["right"].append((right_text, right_bold))
        prev_ln = ln
        prev_has_left = bool(left_text)

    if len(rows) >= 2:
        r0 = rows[0]
        l_words = sum(len(t.split()) for t, _ in r0["left"])
        r_words = sum(len(t.split()) for t, _ in r0["right"])
        header_bold = bool(r0["left"] and r0["right"]) and all(b for _, b in r0["left"] + r0["right"])
        body_non_bold = any(not b for r in rows[1:] for _, b in r["right"])
        if header_bold and l_words <= 6 and r_words <= 6 and body_non_bold:
            rows = rows[1:]
    _join_wrapped_left(rows, min_left, split_x)
    return rows or None


# Tách các mảnh chữ của một dòng KHÔNG có tab tại vạch chia cột của bảng; không có mảnh nào bắt đầu ở cột phải -> None
def _split_spans_at(ln: Line, split_x: float) -> tuple[list[Span], list[Span]] | None:
    """Ô trái dài tới sát ô phải thì hai ô bị ghép bằng một dấu cách (không có tab). Nhận ra nhờ toạ độ từng mảnh:
    có mảnh bắt đầu quanh vạch chia (±15) và trước nó có chữ thuộc ô trái."""
    cut = next((i for i, sp in enumerate(ln.spans) if sp.text.strip() and sp.x1 > sp.x0 and abs(sp.x0 - split_x) <= 15), None)
    if cut is None or not any(sp.text.strip() for sp in ln.spans[:cut]):
        return None
    return ln.spans[:cut], ln.spans[cut:]


# Nối các dòng của ô trái bị xuống hàng vì hết chỗ ("Chứng chỉ Chăm sóc da cơ" + "bản") thành một dòng
def _join_wrapped_left(rows: list[dict], min_left: float, split_x: float) -> None:
    """Dòng trước chạm gần mép phải của ô trái và cùng kiểu đậm với dòng sau -> dòng sau là phần xuống hàng.
    Dòng ngắn rồi mới xuống dòng (tên ngành / tên trường) là hai ý riêng, giữ nguyên."""
    edges = [x for r in rows for x in r["left_x1"]]
    full = max(edges) - 0.15 * max(max(edges) - min_left, 1.0) if edges else split_x
    for r in rows:
        merged: list[tuple[str, bool]] = []
        prev_x1 = 0.0
        for (text, bold), x1 in zip(r["left"], r["left_x1"]):
            if merged and prev_x1 >= full and merged[-1][1] == bold and not merged[-1][0].rstrip().endswith((".", ":")):
                merged[-1] = (f"{merged[-1][0]} {text}", bold)
            else:
                merged.append((text, bold))
            prev_x1 = x1
        r["left"] = merged
        del r["left_x1"]


# Dựng mục học vấn từ bảng 2 cột (cột trái: bằng cấp/chuyên ngành/trường; cột phải: mô tả)
def _build_education_table(raw: RawSection, rows: list[dict], today: date) -> Built:
    edu_rules = rulebook.rules()["education"]
    entries: list[dict] = []
    confidence: dict[str, float] = {}
    for row in rows:
        left_parts = [t for t, _ in row["left"] if t]
        right_text = " ".join(t for t, _ in row["right"] if t).strip()
        all_parts = left_parts + ([right_text] if right_text else [])
        combined = " | ".join(all_parts)
        _, p = cut_period(combined, today)
        cleaned_left = [_cut_dates(part, today)[0] for part in left_parts]
        cleaned_left = [c for c in cleaned_left if c]
        cleaned_right = _cut_dates(right_text, today)[0] if right_text else ""
        if not cleaned_left and not cleaned_right:
            continue
        deg = next((x for x in cleaned_left if rulebook.contains_any(x, edu_rules["degree_words"])), None)
        not_school = next((x for x in cleaned_left if not rulebook.contains_any(x, edu_rules["school_words"])), None)
        title = deg or not_school or (cleaned_left[0] if cleaned_left else cleaned_right)
        detail_parts = [x for x in cleaned_left if x != title]
        if cleaned_right and cleaned_right != title:
            detail_parts.append(cleaned_right)
        detail = _tidy(" – ".join(detail_parts)) or None
        entries.append({"title": _tidy(title), "detail": detail, "period": p.text if p else None})
        if not p:
            confidence[f"education[{len(entries) - 1}]"] = 0.65
    built = Built({"type": "education", "title": raw.title, "education": entries}, confidence=confidence)
    built.confidence.setdefault("", raw.confidence)
    return built


# Cột phải của bảng là câu mô tả (trung bình trên 6 từ mỗi hàng) chứ không phải giá trị ngắn
def _long_right(rows: list[dict]) -> bool:
    return sum(len(" ".join(t for t, _ in r["right"]).split()) for r in rows) / len(rows) > 6


# =============================================================================== Chọn loại mục
# Dựng một mục: chọn type theo bảng từ khoá + nội dung, ghi lý do khi không chắc
def build_section(raw: RawSection, today: date, removed: set[str]) -> Built:
    """Trả Built với độ tin cậy "" (cả mục) và các cảnh báo (đường dẫn tương đối trong mục)."""
    table_rows = _parse_two_col_table(raw.lines) if raw.type in ("education", "tags", "bullets", "auto") else None
    if table_rows and raw.type == "education":
        return _with_reason(_build_education_table(raw, table_rows, today), raw.reason)
    if table_rows and raw.type == "tags" and _long_right(table_rows):
        cards = [{"title": " – ".join(t for t, _ in r["left"] if t).strip(),
                  "items": [x for x in [" ".join(t for t, _ in r["right"] if t).strip()] if x]} for r in table_rows]
        cards = [c for c in cards if c["title"] or c["items"]]
        if cards:
            built = Built({"type": "cards", "title": raw.title, "cards": cards})
            built.confidence.setdefault("", raw.confidence)
            return _with_reason(built, raw.reason)
    if table_rows and raw.type == "tags":
        tags = []
        for r in table_rows:
            l_txt = " – ".join(t for t, _ in r["left"] if t).strip()
            if l_txt and l_txt not in tags:
                tags.append(l_txt)
        if tags:
            built = Built({"type": "tags", "title": raw.title, "tags": tags})
            built.confidence.setdefault("", raw.confidence)
            return _with_reason(built, raw.reason)
    if table_rows and raw.type in ("bullets", "auto"):
        if _long_right(table_rows):
            bullets = []
            for r in table_rows:
                l_txt = " – ".join(t for t, _ in r["left"] if t).strip()
                r_txt = " ".join(t for t, _ in r["right"] if t).strip()
                if l_txt and r_txt:
                    bullets.append(f"**{l_txt}:** {r_txt}")
                elif l_txt or r_txt:
                    bullets.append(l_txt or r_txt)
            built = Built({"type": "bullets", "title": raw.title, "bullets": bullets})
            built.confidence.setdefault("", raw.confidence if raw.type != "auto" else min(raw.confidence, 0.65))
            return _with_reason(built, raw.reason)

    grid = raw.type in ("bullets", "tags") or (raw.type == "auto" and not any(_has_range(l.text) for l in raw.lines))
    items = logical_items(split_grid(raw.lines) if grid else raw.lines)
    typ, reason = raw.type, raw.reason
    if typ in ("experience", "auto"):
        b = build_experience(raw, items, today)
        if b:
            b.confidence.setdefault("", raw.confidence if typ == "experience" else 0.65)
            if typ == "auto":
                has_period = any(j.get("period") for j in b.section["jobs"])
                msg = ("mục có mốc thời gian nên được dựng dạng kinh nghiệm/dự án — kiểm tra lại" if has_period
                       else "mục có tên công ty nên được dựng dạng kinh nghiệm/dự án — kiểm tra lại")
                b.notes.append(("", msg))
            return _with_reason(b, reason)
        if typ == "experience":
            reason = "không thấy mốc thời gian nào nên chưa tách được từng công việc — các dòng để dạng gạch đầu dòng"
            raw.confidence = 0.4
        typ = "auto"
    if typ == "education":
        b = build_education(raw, items, today)
    elif typ == "career_path":
        b = build_career_path(raw, items, today)
    elif typ == "references":
        b = build_references(raw, items, removed)
    elif typ == "tags":
        b = build_tags(raw, items)
    elif typ == "text":
        b = build_bullets(raw, items) if items and sum(i.bullet for i in items) > len(items) / 2 else build_text(raw, items)
    elif has_groups(items):
        b = build_cards(raw, items)
    elif typ == "auto" and items and all(i.words <= 4 for i in items) and len(items) >= 4:
        b = build_tags(raw, items)
    else:
        b = build_bullets(raw, items)
    b.confidence.setdefault("", raw.confidence if raw.type != "auto" else min(raw.confidence, 0.65))
    return _with_reason(b, reason)


# Ghi lý do không chắc (nếu có) thành cảnh báo cho cả mục
def _with_reason(b: Built, reason: str) -> Built:
    if reason:
        b.notes.insert(0, ("", reason))
    return b

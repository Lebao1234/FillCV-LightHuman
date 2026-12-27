# Bộ dựng mục kinh nghiệm làm việc và lộ trình sự nghiệp từ các ý đã gộp.
import dataclasses
import re
from datetime import date

from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.content.items import (
    GROUP_MARKS,
    LONE_POINT,
    Built,
    Item,
    after_label,
    cut_period,
    group_title,
    has_range,
    is_group_title,
    label_in,
    label_of,
    parts_of,
)
from services.extraction.rules.reading.lines import Line, split_tabs
from services.extraction.rules.structure.sections import RawSection

# Regex phát hiện dòng mở đầu bằng chỉ số/ký hiệu (vd: "60%", "+15%", "x2") — loại khỏi anchor phụ
_METRIC_LEAD = re.compile(r"^[\d+\-*/%<>≈~×]\s")


# Ô bắt đầu bằng một mốc thời gian ("T6/2025 - T6/2026", "T9/2025 -", "2023")
_DATE_CELL = re.compile(r"^(?:T|Tháng\s*)?\d{1,2}[/.-]\d{4}\b|^(?:19|20)\d{2}\b", re.IGNORECASE)


# Khoảng thời gian bị ngắt dòng ("Công ty X | 07/2021" rồi "12/2021 Marketing Ads") -> nối mốc cuối lên dòng trên
_POINT_END = re.compile(r"(?<![\d/])(?:\d{1,2}[/.])?(?:19|20)\d{2}(?:\s*[-–—])*\s*$")
_POINT_START = re.compile(r"^\s*[-–—]?\s*((?:\d{1,2}[/.])?(?:19|20)\d{2}|nay|hiện\s+tại|present|now)\b\s*",
                          re.IGNORECASE)


# Hai mốc dính nhau do OCR mất dấu gạch: "20242026", "07/2025 05/2026" (mốc sau không trước mốc đầu)
_GLUED = re.compile(r"(?<![\d/])((?:\d{1,2}/)?((?:19|20)\d{2}))\s*((?:\d{1,2}/)?((?:19|20)\d{2}))(?![\d/])")


# Chèn " - " giữa hai mốc dính nhau thành khoảng thời gian; không có thì trả nguyên chữ
def _unglue_range(text: str) -> str:
    def fix(m: re.Match) -> str:
        a, b = m.group(1), m.group(3)
        glued = m.group(0) == a + b
        if glued and ("/" in a) != ("/" in b):
            return m.group(0)
        if not 0 <= int(m.group(4)) - int(m.group(2)) <= 15 or (m.group(0) == a + " " + b and "/" not in a + b):
            return m.group(0)                                  # "2024 2026" (2 năm cách nhau) giữ nguyên
        return f"{a} - {b}"
    return text if has_range(text) else _GLUED.sub(fix, text, count=1)


# Nối mốc cuối của khoảng thời gian bị ngắt sang dòng sau về dòng trên; không có gì để nối thì trả nguyên danh sách
def join_split_ranges(lines: list[Line]) -> list[Line]:
    out = [ln if (t := _unglue_range(ln.text)) == ln.text else dataclasses.replace(ln, text=t) for ln in lines]
    for i in range(len(out) - 1):
        a, b = out[i], out[i + 1]
        if has_range(a.text) or has_range(b.text) or not _POINT_END.search(a.text) or a.page != b.page:
            continue
        m = _POINT_START.match(b.text)
        if not m:
            continue
        joined = f"{re.sub(r'(?:\s*[-–—])+\s*$', '', a.text)} - {m.group(1)}"
        if not has_range(joined):
            continue
        out[i] = dataclasses.replace(a, text=joined)
        out[i + 1] = dataclasses.replace(b, text=b.text[m.end():])
    return [ln for ln in out if ln.text.strip()]


# Dòng chỉ có một mốc thời gian ("2024", "T6/2025", "03/2023")
_DEPT = re.compile(r"^(?:bộ\s+phận|bo\s+phan|phòng\s+ban|department|dept\.?)\s", re.IGNORECASE)   # phần đầu là phòng ban
# Tên công ty kết thúc bằng viết tắt pháp nhân có dấu chấm ("Transcosmos Co., Ltd."): dấu chấm không phải hết câu
_LEGAL_ABBR_END = re.compile(r"\b(?:ltd|co|inc|corp|jsc|llc|plc|pte)\.$", re.IGNORECASE)
_COMPOUND = re.compile(r"(?:owned|based|funded|invested|oriented|led|run)\b", re.IGNORECASE)
_PAREN_YEAR = re.compile(r"\s*\(((?:\d{1,2}/)?(?:19|20)\d{2})\)\s*$")
# Mốc chỉ ghi thời lượng thay cho năm trên cột mốc thời gian ("Hơn 7 năm", "Over 5 years")
_LONE_DURATION = re.compile(r"^\s*(?:hơn|trên|over|more\s+than)?\s*\d{1,2}\s*\+?\s*(?:năm|years?)\+?\s*$", re.IGNORECASE)


# Bảng cột khoá đã được `_mark_key_table` đánh dấu `_table_row` và `_table_col`:
# chuẩn hoá mỗi hàng thành [dòng ngày, công ty (_head='company'), chức danh (_head='role'), *các ý].
def key_table_lines(lines: list[Line]) -> list[Line] | None:
    if not lines or not any(getattr(ln, "_table_row", None) is not None for ln in lines):
        return None
    role_words = rulebook.rules()["experience"]["role_words"]
    out: list[Line] = []
    rows: dict[tuple[int, int], list[Line]] = {}
    for ln in lines:
        r = getattr(ln, "_table_row", None)
        if r is None:
            out.append(ln)
        else:
            rows.setdefault((ln.page, r), []).append(ln)
    if not rows:
        return None
    left_role_votes = 0
    left_comp_votes = 0
    for r_lines in rows.values():
        left = [l for l in r_lines if getattr(l, "_table_col", -1) == 0]
        p_idx = next((i for i, l in enumerate(left) if has_range(l.text)), None)
        if p_idx is not None:
            if left[:p_idx]:
                left_role_votes += 1
            elif left[p_idx + 1:]:
                left_comp_votes += 1
        if any(rulebook.contains_any(l.text, role_words) for l in left):
            left_role_votes += 1
    left_is_role = left_role_votes > left_comp_votes

    for r_idx in sorted(rows):
        r_lines = rows[r_idx]
        left = [l for l in r_lines if getattr(l, "_table_col", -1) == 0]
        right = [l for l in r_lines if getattr(l, "_table_col", -1) == 1]
        p_idx = next((i for i, l in enumerate(left) if has_range(l.text)), None)
        if p_idx is None:
            out.extend(r_lines)
            continue
        period_ln = left[p_idx]
        other_left = [l for i, l in enumerate(left) if i != p_idx]
        body_lns = list(right)
        head_right = [body_lns.pop(0)] if body_lns and not body_lns[0].bullet and len(body_lns[0].text.split()) <= 12 else []
        comp_lns, role_lns = (head_right, other_left) if left_is_role else (other_left, head_right)

        out.append(period_ln)
        for kind, grp in (("company", comp_lns), ("role", role_lns)):
            if grp:
                text = re.sub(r"\s+", " ", " ".join(c.text.strip() for c in grp)).strip()
                ln = Line(text, [], period_ln.x0, grp[0].y0, max(c.x1 for c in grp), grp[-1].y1,
                          grp[0].page, grp[0].size, period_ln.col, False, period_ln.left, period_ln.right, True)
                ln._head = kind
                out.append(ln)
        out.extend(body_lns)
    return out


# Kinh nghiệm xếp 2 cột con trong cột chính (trái: thời gian + công ty; phải: chức danh + gạch đầu dòng), OCR ghép
# hai cột cùng hàng bằng tab -> đọc từng công việc: thời gian, công ty (gộp dòng ngắt), chức danh, rồi các ý.
# Không phải bố cục này -> None
def sub_column_lines(lines: list[Line]) -> list[Line] | None:

    if not lines or any(getattr(ln, "_table_row", None) is not None for ln in lines):
        return None
    base = min(ln.x0 for ln in lines)
    rows = [split_tabs(ln) for ln in lines]
    # ranh giới cột con: lề trái của các dòng CHỈ nằm ở cột phải (ý tiếp nối / gạch đầu dòng), lệch hẳn lề mục
    right_x = sorted(r[0].x0 for r in rows if len(r) == 1 and r[0].x0 > base + 60)
    if len(right_x) < 3:
        return None
    gut = right_x[len(right_x) // 2]
    if sum(abs(x - gut) <= 12 for x in right_x) < len(right_x) * 0.6:
        return None
    gut = min(x for x in right_x if abs(x - gut) <= 12)

    def left(c: Line) -> bool:
        return c.x0 < gut - 30

    # dòng "T6/2025 - T6/2026 Nhân viên thu ngân" (OCR không chèn tab): cắt sau mốc thời gian
    for k, r in enumerate(rows):
        if len(r) == 1 and left(r[0]) and _DATE_CELL.match(r[0].text):
            p = dates.find_period(r[0].text)
            if p and p.span[0] == 0 and r[0].text[p.span[1]:].strip():
                c = r[0]
                rows[k] = [dataclasses.replace(c, text=c.text[:p.span[1]].strip()),
                           dataclasses.replace(c, text=c.text[p.span[1]:].strip(), x0=gut)]
    starts = [i for i, r in enumerate(rows) if left(r[0]) and _DATE_CELL.match(r[0].text)
              and not (i and left(rows[i - 1][0]) and re.search(r"[-–—]\s*$", rows[i - 1][0].text))]
    if len(starts) < 2:
        return None
    blocks = [rows[s:starts[b + 1] if b + 1 < len(starts) else len(rows)] for b, s in enumerate(starts)]

    # ô đầu ở bên trái là cột trái; ô thứ hai trở đi luôn là cột phải (toạ độ ô OCR có lúc chia đều, không tin được)
    def split_block(block: list[list[Line]]) -> tuple[list[Line], list[Line]]:
        return ([r[0] for r in block if left(r[0])],
                [c for r in block for j, c in enumerate(r) if j or not left(c)])

    parts = [split_block(bl) for bl in blocks]
    if sum(len(lf) > 1 and not re.search(r"[-–—]\s*$", lf[0].text) or len(lf) > 2 for lf, _ in parts) < 2:
        return None                                            # cột trái chỉ có ngày: bố cục "cột ngày", không phải đây
    out = [ln for r in rows[:starts[0]] for ln in r]
    for lefts, rights in parts:
        n_date = 1
        while n_date < len(lefts) and re.search(r"[-–—]\s*$", " ".join(c.text for c in lefts[:n_date])):
            n_date += 1                                        # "T9/2025 -" ngắt dòng trước "T12/2025"
        # chức danh: ô phải đầu tiên + ô nối tiếp khi bị ngắt ("... kinh doanh -" / "marketing"); sau đó là các ý
        first_bullet = 0
        while first_bullet < min(len(rights), 3) and not (rights[first_bullet].bullet
                                                         or rights[first_bullet].text[:1] in "•-–"):
            if first_bullet and not (re.search(r"[-–&,/]\s*$", rights[first_bullet - 1].text)
                                     or rights[first_bullet].text[:1].islower()):
                break
            first_bullet += 1
        for kind, group in (("", lefts[:n_date]), ("company", lefts[n_date:]), ("role", rights[:first_bullet])):
            if group:
                text = re.sub(r"\s+", " ", " ".join(c.text.strip() for c in group)).strip()
                line = Line(text, [], group[0].x0, group[0].y0, max(c.x1 for c in group), group[-1].y1,
                            group[0].page, group[0].size, group[0].col, False, group[0].left, group[0].right, True)
                line._head = kind                              # vị trí cột đã cho biết đây là công ty hay chức danh
                out.append(line)
        for c in rights[first_bullet:]:
            if c.text[:1] in "•-–":
                c = dataclasses.replace(c, text=c.text[1:].strip(), bullet=True)
            elif not c.bullet and c.text[:1].isupper():
                c = dataclasses.replace(c, bullet=True)       # ô sau tab mất dấu "•": chữ hoa đầu ô là ý mới
            out.append(c)
    return out


# Mốc phụ cho dự án/công việc chỉ ghi năm đơn căn phải ("Dự án ... \t 2025") xen trong Kinh nghiệm
def _is_secondary_anchor(it: Item, today: date) -> bool:
    if it.bullet or it.words > 18 or label_of(it.plain) or it.plain.endswith((":", ".", ";")):
        return False
    if rulebook.in_list(it.plain, rulebook.rules()["experience"]["group_labels"]):
        return False
    raw_text = it.first.text if len(it.lines) == 1 else it.plain
    p = dates.find_period(raw_text, today)
    if p and not p.is_range and "\t" in it.first.text:
        rest = cut_period(it.plain, today)[0]
        return 1 <= len(rest.split()) <= 15 and not _METRIC_LEAD.match(rest) and "%" not in rest
    # "II. TỔNG CÔNG TY X (2024)": tên công ty kèm một năm trong ngoặc cuối dòng
    if (m := _PAREN_YEAR.search(raw_text)) and not p:
        rest = raw_text[:m.start()]
        return 1 <= len(rest.split()) <= 15 and rulebook.contains_any(rest, rulebook.rules()["experience"]["company_words"])
    return False


# Dòng mở đầu một công việc: ngắn, có khoảng thời gian "từ – đến" (cho phép bullet nếu là dòng neo công ty/ngày)
def _is_anchor(it: Item) -> bool:
    if it.words > 30 or not has_range(it.plain):
        return False
    if not it.bullet:
        return True
    # Bullet có mốc thời gian: chấp nhận rộng hơn cho CV dùng bullet cho từng job
    rest = cut_period(it.plain, date.today())[0]
    # Nếu có tab (bảng 2 cột) hoặc trông như công ty hoặc phần còn lại hợp lý -> neo
    has_tab = "\t" in it.first.text
    looks_company = _companyish(rest, it.first)
    rest_words = rest.split()
    rest_reasonable = (1 <= len(rest_words) <= 10 and not rest.endswith((".", ":", ";")) and not label_of(rest))
    # Cũng chấp nhận bullet chỉ có mốc thời gian + vài từ (dạng "03/2019 – Nay: Công ty ABC")
    return has_tab or looks_company or rest_reasonable


# Ý items[b] nằm sát ý phía trên hơn hẳn ý ngay dưới (cùng trang): nó là dòng cuối của khối trên, không phải tiêu đề của
# công việc bên dưới ("Phối hợp với frontend..." cách dòng trên 4pt, cách dòng "Công ty Tinasoft | 06/2024" 15pt)
def _closer_to_previous(items: list, b: int) -> bool:
    if b < 1 or b + 1 >= len(items):
        return False
    it, up, down = items[b], items[b - 1], items[b + 1]
    if not (up.lines[-1].page == it.first.page == down.first.page):
        return False
    gap_up = it.first.y0 - up.lines[-1].y1
    gap_down = down.first.y0 - it.lines[-1].y1
    return gap_up >= 0 and gap_down > max(gap_up * 1.5, gap_up + 3)


# Hai dòng cùng căn giữa (tâm ngang trùng nhau): CV thiết kế đặt chức danh căn giữa ngay trên dòng "Công ty | thời gian"
def _centered_on(line: Line, anchor: Line) -> bool:
    return abs((line.x0 + line.x1) / 2 - (anchor.x0 + anchor.x1) / 2) <= max(8.0, anchor.size * 1.5)


# Một dòng đầu công việc ghép "chức danh + công ty" không có dấu ngăn ("Lễ tân Mocskincare spa"): tách khi phần đầu
# TRÙNG một chức danh trong bảng từ khoá và phần còn lại có chữ chỉ công ty (hoặc mở đầu bằng viết tắt "KS") ->
# (chức danh, công ty); không thì None
def _split_role_company(text: str) -> tuple[str, str] | None:
    exp = rulebook.rules()["experience"]
    roles = {rulebook.norm(w) for w in exp["role_words"]}
    words = text.split()
    for n in range(len(words) - 1, 0, -1):
        rest = " ".join(words[n:])
        abbr = len(words) - n >= 2 and rulebook.norm(words[n]) in exp.get("company_abbr", [])
        if (rulebook.norm(" ".join(words[:n])) in roles
                and (abbr or rulebook.contains_any(rest, exp["company_words"]))
                and not rulebook.contains_any(rest, exp["role_words"])):
            return " ".join(words[:n]), rest
    return None


_LEGAL_FORM = re.compile(r"(?:ltd|inc|llc|jsc|corp)\.?", re.IGNORECASE)      # "X CO., LTD": dấu phẩy nằm trong tên công ty


# "Sales Manager, Alpha Bank" -> (chức danh, công ty): đúng một dấu phẩy, vế đầu có từ chức danh, vế sau có từ công ty
def _split_role_comma(text: str) -> tuple[str, str] | None:
    exp = rulebook.rules()["experience"]
    left, sep, right = (x.strip() for x in text.partition(", "))
    ok = (sep and left and right and "," not in right and not _LEGAL_FORM.fullmatch(right) and rulebook.contains_any(left, exp["role_words"])
          and not rulebook.contains_any(left, exp["company_words"]) and rulebook.contains_any(right, exp["company_words"])
          and not rulebook.contains_any(right, exp["role_words"]))
    return (left, right) if ok else None


# Một phần đầu công việc có vẻ là tên công ty không
def _companyish(part: str, line: Line | None) -> bool:
    words = rulebook.rules()["experience"]["company_words"]
    if rulebook.contains_any(part, words):
        return True
    letters = [c for c in part if c.isalpha()]
    return bool(line and letters and (line.bold or all(c.isupper() for c in letters)) and not line.italic)


# Chia các phần đầu công việc thành (công ty, chức danh, phần còn lại)
def assign_head(parts: list[tuple[str, Line]]) -> tuple[str, str, list[str]]:
    exp = rulebook.rules()["experience"]
    kinds = {getattr(ln, "_head", ""): p for p, ln in parts}
    if "company" in kinds or "role" in kinds:                  # bố cục 2 cột con (sub_column_lines) đã định sẵn
        return kinds.get("company", ""), kinds.get("role", ""), [p for p, ln in parts if not getattr(ln, "_head", "")]
    if len(parts) == 1 and (split := _split_role_company(parts[0][0])):
        return split[1], split[0], []
    if len(parts) == 1 and (split := _split_role_comma(parts[0][0])):
        return split[1], split[0], []
    for k, (p, _ln) in enumerate(parts):
        lab = label_of(p)
        if not lab and k + 1 < len(parts) and label_in(p, exp["role_labels"]):
            lab = (p, parts[k + 1][0])                         # ô nhãn bảng "Position (s) ⇥ Data Engineer"
            parts = parts[:k + 1] + parts[k + 2:]
        if lab and lab[1] and label_in(lab[0], exp["role_labels"]):
            comp, sub_role, others = assign_head(parts[:k] + parts[k + 1:])
            if not comp and sub_role:
                comp = sub_role                                # đã có nhãn chức danh: phần đầu còn lại là công ty
            return comp, lab[1], others
    depts = [p for p, _ln in parts if _DEPT.match(p)]
    if depts and len(depts) < len(parts):
        comp, role, others = assign_head([(p, ln) for p, ln in parts if p not in depts])
        if role:                                               # "GIÁM SÁT - BỘ PHẬN DỊCH VỤ" | "NHÀ HÀNG X"
            return comp, " - ".join([role, *depts]), others
        return comp, role, [*depts, *others]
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
        or next((p for p, ln in parts if _companyish(p, ln) and not rulebook.contains_any(p, role_words)
                 and any(rulebook.contains_any(q, role_words) for q, _ in parts)), None)
        or next((p for p, _ in parts if rulebook.contains_any(p, exp["company_words"])), None)
    )
    if comp is None:
        comp = next(
            (p for p, ln in parts if _companyish(p, ln) and not rulebook.contains_any(p, role_words)),
            None,
        )
        if comp is None and not any(rulebook.contains_any(p, role_words) for p, _ in parts):
            comp = next((p for p, ln in parts if _companyish(p, ln)), None)
    rest = [(p, ln) for p, ln in parts if p != comp]
    role = (
        next((p for p, _ln in rest if rulebook.contains_any(p, role_words) and len(p.split()) <= 15), None)
        or next((p for p, ln in rest if ln.italic and ln.bold and len(p.split()) <= 10), None)
        or next((p for p, ln in rest if not ln.italic and len(p.split()) <= 8), None)
    )
    others = [p for p, _ln in rest if p != role]
    if comp is None and role and others:
        cand = next((p for p, ln in rest if p != role and not ln.italic and len(p.split()) <= 10), None)
        if cand:
            comp = cand
            others = [p for p in others if p != cand]
        elif (len(others) == 1 and rulebook.contains_any(role, role_words) and others[0][:1].isupper()
              and len(others[0].split()) <= 10 and not label_of(others[0])
              and not rulebook.contains_any(others[0], role_words)
              and not rulebook.in_list(others[0], exp["non_company_words"])):
            comp, others = others[0], []                       # tên công ty in nghiêng ngay dưới dòng chức danh
    lines_of = {q: ln for q, ln in parts}
    if (comp and role and lines_of.get(comp) is lines_of.get(role) and comp.isupper() and role.isupper()
            and len(role.split()) <= 3 and not rulebook.contains_any(role, role_words)
            and rulebook.contains_any(comp, exp["company_words"])):
        comp, role = f"{comp} – {role}", None              # "CÔNG TY CP X – CONSTREXIM": nửa sau vẫn là tên công ty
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


# Dọn dấu "-" cô độc ở cuối tên dự án (vd: "Tour Booking Website -" -> "Tour Booking Website")
def _clean_project_name(name: str) -> str:
    return re.sub(r"\s*[-–—]\s*$", "", name).strip()


# Tách các phần đầu công việc theo dấu ngăn, giữ nguyên tên trường học có dấu " - "
def _exp_parts(text: str) -> list[str]:
    edu_words = rulebook.rules()["education"]["school_words"]
    exp_rules = rulebook.rules()["experience"]
    role_words = exp_rules["role_words"]
    company_words = exp_rules["company_words"]
    out: list[str] = []
    for chunk in re.split(r"\s*(?:\t+|\s\|\s|\||·)\s*", text or ""):
        chunk = chunk.strip(" ,;:")
        if not chunk:
            continue
        sub = re.split(r"\s+[–—-]\s+", chunk)
        if (
            # "Viện X - Khoa Y" giữ nguyên; "Nhân viên ... - Nhà hàng X" thì tách ("viên" bỏ dấu trùng "viện")
            (len(sub) >= 2 and rulebook.contains_any(sub[0], edu_words) and not rulebook.contains_any(sub[0], role_words)
             and not any(rulebook.contains_any(s, role_words) or label_of(s) for s in sub[1:]))
            or (len(sub) == 2 and all(rulebook.contains_any(s, role_words) for s in sub)
                and not any(rulebook.contains_any(s, company_words) for s in sub))
            # vế sau viết thường là phần tiếp của cùng cụm ("Nhân viên hành chính - pháp lý")
            or any(s[:1].islower() for s in sub[1:])
            # tính từ ghép tiếng Anh bị giãn dấu nối ("Korean - Owned English Center", "Hanoi - based")
            or any(_COMPOUND.match(s) for s in sub[1:])
        ):
            out.append(chunk)
        else:
            out.extend(s.strip(" ,;:") for s in sub if s.strip(" ,;:"))
    return out


# ---------------------------------------------------------------------------
# Dựng mục kinh nghiệm — 4 giai đoạn, mỗi giai đoạn một nhóm hàm:
#   1) _find_anchors      : tìm "dòng neo" (mỗi neo mở đầu một công việc)
#   2) _collect_heads     : gom phần đầu (công ty / chức danh / thời gian) quanh mỗi neo
#   3) _split_head, _is_sub_role, _add_job, _add_sub_role : dựng từng công việc hoặc vị trí con
#   4) _merge_date_only_projects : dọn dự án chỉ có ngày
# ---------------------------------------------------------------------------

# Dòng tiêu đề ngắn có thể mở đầu một công việc/dự án khi mục không ghi ngày (dòng tiêu đề liền nhau chỉ lấy dòng đầu)
def _header_anchors(items: list[Item]) -> list[int]:
    exp = rulebook.rules()["experience"]
    anchors: list[int] = []
    for i, it in enumerate(items):
        is_hdr = (
            not it.bullet
            and 1 <= it.words <= 15
            and not label_of(it.plain)
            and not it.plain.endswith((":", ".", ";"))
            # Không mở anchor mới nếu dòng thuộc group_labels/meta_labels
            and not rulebook.in_list(it.plain, exp.get("group_labels", []))
            and not rulebook.in_list(it.plain, exp.get("meta_labels", []))
        )
        prev_was_hdr = bool(anchors and anchors[-1] == i - 1)
        if is_hdr and not prev_was_hdr:
            anchors.append(i)
    return anchors


# Dòng chức danh KHÔNG ghi ngày nhưng cùng kiểu chữ với mọi dòng mở việc có ngày ("Thực tập sinh Marketing" đậm cỡ 11 giữa
# các dòng "Chức danh<Tab>ngày" đậm cỡ 11, thân bài cỡ 8): cũng mở một công việc
def _undated_twins(items: list[Item], anchors: list[int]) -> set[int]:
    exp = rulebook.rules()["experience"]
    heads = [items[i].first for i in anchors if re.search(r"[^\W\d]{2}", cut_period(items[i].plain, date.today())[0])]
    body = [it.first.size for i, it in enumerate(items) if i not in anchors and it.bullet]
    if len(heads) != len(anchors) or not body or not all(h.bold and h.size >= max(body) * 1.15 for h in heads):
        return set()
    return {i for i, it in enumerate(items)
            if i not in anchors and not it.bullet and it.first.bold and 1 <= it.words <= 12 and i + 1 < len(items)
            and any(abs(it.first.size - h.size) <= 0.3 and abs(it.first.x0 - h.x0) <= 3 and h.upper == it.first.upper for h in heads)
            and rulebook.contains_any(it.plain, exp["role_words"]) and not label_of(it.plain)
            and not (i - 1 in anchors or i + 1 in anchors)}


# Giai đoạn 1: chỉ số các dòng neo + mục có ghi khoảng thời gian không
def _find_anchors(raw: RawSection, items: list[Item], today: date) -> tuple[list[int], bool]:
    """Ưu tiên: khoảng thời gian -> tên công ty -> dòng tiêu đề; sau đó thêm mốc phụ (năm đơn căn phải)."""
    anchors = [i for i, it in enumerate(items) if _is_anchor(it)]
    has_dates = bool(anchors)
    is_projects = raw.key == "projects"
    if not anchors and raw.type == "experience":
        # mỗi công việc chỉ ghi NĂM ĐƠN căn phải ("Nhân viên phục vụ - Nhà hàng X \t 2020"): các dòng đó là neo có ngày
        single = [i for i, it in enumerate(items) if _is_secondary_anchor(it, today)]
        if len(single) >= 2:
            return single, True
    if not anchors:
        has_standout = any(not it.bullet and (it.first.bold or it.first.upper) for it in items)
        comp_anchors = [i for i, it in enumerate(items) if _is_company_anchor(it, has_standout)]
        if raw.type == "experience" and comp_anchors or len(comp_anchors) >= 2:
            anchors = comp_anchors
        # projects dùng nhánh dòng tiêu đề như experience (không cho rơi vào build_cards 3 cột)
        elif (raw.type == "experience" or is_projects) and any(it.bullet for it in items):
            anchors = _header_anchors(items)
    elif is_projects:
        # Dự án có ngày nhưng tên dự án nằm ở dòng riêng -> thêm dòng tiêu đề làm neo để tách từng dự án
        anchors = sorted(set(anchors) | set(_header_anchors(items)))
    if anchors and has_dates:
        # dòng CHỈ ghi một mốc ("2024") cùng lề với các dòng khoảng thời gian: công việc chỉ ghi năm/tháng bắt đầu
        xs = [items[i].first.x0 for i in anchors if not cut_period(items[i].plain, today)[0].strip()]
        # ... hoặc mốc đơn nằm ngay dưới dòng chức danh, cùng lề trái với dòng đó (khối công việc lệch lề vài pt)
        lone = [i for i, it in enumerate(items)
                if i not in anchors and not it.bullet and (LONE_POINT.match(it.plain) or _LONE_DURATION.match(it.plain))
                and (any(abs(it.first.x0 - x) <= 3 for x in xs)
                     or (i > 0 and not items[i - 1].bullet and abs(it.first.x0 - items[i - 1].first.x0) <= 2))]
        anchors = sorted(set(anchors + lone))
        if not is_projects:
            anchors = sorted(set(anchors) | _undated_twins(items, anchors))
    if anchors:
        sec_anchors = [i for i, it in enumerate(items) if i not in anchors and _is_secondary_anchor(it, today)]
        if sec_anchors:
            anchors = sorted(set(anchors + sec_anchors))
    return anchors, has_dates


# Đầu khối tiêu đề xếp chồng ngay trên neo (ảnh OCR không có chữ đậm): 2–3 dòng sát nhau, cùng lề trái với neo,
# không gạch đầu dòng, tách khỏi thân công việc trước bằng khoảng trống lớn
# ("English Teacher & Tutor:" / "International and Public School" / "Students | 2023–2024"); không có -> a
def _stacked_top(items: list[Item], a: int, lo: int) -> int:
    top = a
    while top - 1 >= max(lo, a - 2):
        it, below = items[top - 1], items[top]
        gap = below.first.y0 - it.lines[-1].y1
        if (it.bullet or it.words > (12 if label_of(it.plain) else 8) or abs(it.first.x0 - items[a].first.x0) > 3 or it.first.page != below.first.page
                or not -2 <= gap <= 1.3 * max(it.first.size, below.first.size)):
            break
        top -= 1
    if top == a:
        return a
    up = items[top - 1] if top > 0 else None
    if up is not None and up.lines[-1].page == items[top].first.page:
        inner = max(items[top + 1].first.y0 - items[top].lines[-1].y1, 0.0)
        if items[top].first.y0 - up.lines[-1].y1 <= max(2 * inner, inner + items[top].first.size):
            return a
    return top


# Giai đoạn 2a: quét NGƯỢC từ neo lên các dòng công ty/chức danh đứng trên ngày ("Công ty X" / "Kế toán" / "2020 – 2023")
def _head_above(items: list[Item], a: int, lo: int, used: set[int], has_bold_items: bool, today: date) -> list[int]:
    exp = rulebook.rules()["experience"]
    head = [a]
    stacked = _stacked_top(items, a, lo)
    anchor_has_role = rulebook.contains_any(cut_period(items[a].plain, today)[0], exp["role_words"])
    b = a - 1
    while b >= lo and len(head) < 3:
        it = items[b]
        long_name = it.words > 12 and not (it.words <= 20 and (
            _companyish(it.plain, None)
            or (it.first.bold and rulebook.contains_any(it.plain, exp["role_words"]))))   # chức danh giãn chữ
        is_role_line = it.words <= 12 and rulebook.contains_any(it.plain, exp["role_words"])
        # Chức danh bị gắn dấu đầu dòng ("• Kế toán tổng hợp") ngay trên dòng ngày/công ty vẫn thuộc phần đầu
        bullet_role_font = it.first.bold or (
            (not has_bold_items or (b == a - 1 and not anchor_has_role and it.words <= 10))
            and is_role_line and not any(ch in it.plain for ch in ",.;")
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
        if b >= stacked and b not in used and not _is_anchor(it):
            head.insert(0, b)
            b -= 1
            continue
        if (
            (it.bullet and not bullet_role) or long_name or label_of(it.plain)
            or it.plain.endswith((":", ".", ";")) or b in used or _is_anchor(it) or _closer_to_previous(items, b)
            or (it.first.x0 > items[a].first.x0 + 8 and not (is_role_line and _centered_on(it.first, items[a].first)))
            or not (it.first.bold or it.first.upper or _companyish(it.plain, None) or is_role_line)
        ):
            break
        # Đã có tên công ty trong phần đầu mà gặp tên công ty khác -> đó là công việc phía trên
        known = [items[h].plain for h in head if h != a or not label_of(cut_period(items[a].plain, today)[0])]
        if (not is_role_line and rulebook.contains_any(it.plain, exp["company_words"])
                and any(rulebook.contains_any(k, exp["company_words"]) for k in known)):
            break
        head.insert(0, b)
        b -= 1
    return head


# Dòng có vẻ là tên công ty (có từ chỉ công ty, hoặc đậm/in hoa mà không chứa từ chức danh)
def _company_line(it: Item) -> bool:
    exp = rulebook.rules()["experience"]
    return (rulebook.contains_any(it.plain, exp["company_words"])
            or (_companyish(it.plain, it.first) and not rulebook.contains_any(it.plain, exp["role_words"])))


# Ô đầu (trước tab) của dòng là nhãn bảng thuộc danh sách ("Team size ⇥ 30 members")
def _table_label(it: Item, labels: list[str]) -> bool:
    text = it.first.text
    return "\t" in text and label_in(text.split("\t")[0].strip(" :"), labels)


# Giai đoạn 2b: quét XUÔI từ neo xuống công ty/chức danh đứng dưới ngày ("2020 – 2023" / "Công ty X" / "Kế toán")
def _head_below(items: list[Item], head: list[int], a: int, nxt_anchor: int, has_dates: bool) -> list[int]:
    exp = rulebook.rules()["experience"]
    head = list(head)
    f = a + 1
    while f < nxt_anchor and len(head) < 4:
        if not has_dates and len(head) >= 2:
            break
        it = items[f]
        prev_it = items[f - 1]
        # Đuôi ngắn của tên bị xuống dòng ngay dưới ("Beauty Shop, New" / "Zealand"): sát dòng trên, cùng lề, 1–2 từ
        if (f == max(head) + 1 and it.words <= 2 and not it.bullet and not it.plain.endswith((".", ":", ";"))
                and abs(it.first.x0 - prev_it.first.x0) <= 3 and it.first.page == prev_it.lines[-1].page
                and -2 <= it.first.y0 - prev_it.lines[-1].y1 <= it.first.size * 0.8 and not label_of(it.plain)):
            head.append(f)
            f += 1
            continue
        nxt_after = items[f + 1] if f + 1 < len(items) else None
        # "01/2024-07/2025" / "1. Tiệm bánh X" (số thứ tự bị đọc thành dấu đầu dòng) / "Vị trí: ...": dòng ngắn ngay dưới
        # neo chỉ có ngày, trước dòng nhãn chức danh, là tên công ty
        lab = label_of(nxt_after.plain) if nxt_after else None
        if (head == [a] and f == a + 1 and it.bullet and it.words <= 8 and not it.plain.endswith((".", ":", ";"))
                and not cut_period(items[a].plain, date.today())[0].strip()
                and lab and label_in(lab[0], exp["role_labels"])):
            head.append(f)
            f += 1
            continue
        has_company = any(_company_line(items[h]) for h in head)
        it_is_company = _company_line(it)
        explicit_group = (
            it.plain.startswith(GROUP_MARKS)
            or it.plain.endswith(":")
            or rulebook.in_list(it.plain, exp["group_labels"])
        )
        group_break = explicit_group or (len(head) >= 2 and not (not has_company and it_is_company) and is_group_title(it, nxt_after))
        company_or_bold = it.first.bold or it.first.upper or _companyish(it.plain, None)
        is_role_cand = rulebook.contains_any(it.plain, exp["role_words"])
        # "2024" / chức danh / "Thời trang mỹ phẩm X" / gạch đầu dòng: dòng ngắn cùng lề neo ngay trước thân việc
        before_body = (len(head) == 2 and not it.bullet and it.words <= 8 and not it.plain.endswith((".", ":", ";"))
                       and abs(it.first.x0 - items[a].first.x0) <= 3 and nxt_after is not None and nxt_after.bullet)
        if len(head) >= 3 or (len(head) >= 2 and not company_or_bold and not is_role_cand and not before_body):
            break
        head_x = min(items[h].first.x0 for h in head)
        max_indent = 28 if (len(head) == 1 and company_or_bold) else 8
        same_row_right = abs(it.first.y0 - items[a].first.y0) <= max(items[a].first.size * 0.7, 5.0) and it.first.x0 > items[a].first.x0
        # Tên công ty đầy đủ có thể dài ("Công ty Cổ Phần Phát triển Dịch vụ - Du lịch Bình An" = 13 từ)
        max_words = 16 if it_is_company else 12
        # "<chức danh> tại <nơi làm>" dài 2 dòng: đếm từng vế, mỗi vế vẫn phải ngắn như một phần đầu
        head_words = max(len(x.split()) for x, _ in _split_role_at(" ".join(it.plain.split()), it.first))
        it_lab = label_of(it.plain)
        role_label = bool(it_lab and it_lab[1] and label_in(it_lab[0], exp["role_labels"]))
        if (
            it.bullet or head_words > max_words or (it_lab and not role_label)
            or (it.plain.endswith((":", ".", ";")) and not _LEGAL_ABBR_END.search(it.plain))
            or _table_label(it, exp["meta_labels"] + exp["group_labels"])     # "Project description ⇥ ...": thân việc
            or (not has_dates and (it.words > 12 or it.plain[:1].islower()))
            or (not same_row_right and it.first.x0 > head_x + max_indent)
            or group_break
        ):
            break
        # Dòng đậm ngay trước neo kế tiếp thuộc công việc sau
        if f + 1 == nxt_anchor and not it.bullet and (it.first.bold or it.first.upper) and f + 1 < len(items):
            break
        head.append(f)
        f += 1
    return head


# Giai đoạn 2: phần đầu của từng công việc -> [(neo, các dòng phần đầu)]
def _collect_heads(items: list[Item], anchors: list[int], has_dates: bool, today: date) -> list[tuple[int, list[int]]]:
    used: set[int] = set()
    has_bold_items = any(not it.bullet and it.first.bold for it in items)
    heads: list[tuple[int, list[int]]] = []
    for n, a in enumerate(anchors):
        lo = (heads[-1][0] + 1) if heads else 0
        head = _head_above(items, a, lo, used, has_bold_items, today)
        nxt_anchor = anchors[n + 1] if n + 1 < len(anchors) else len(items)
        head = _head_below(items, head, a, nxt_anchor, has_dates)
        used.update(head)
        heads.append((a, head))
    return heads


# Nối phần tiêu đề bị ngắt sang dòng sau ("& Natural") vào dòng neo có "\t" + năm; trả phần đầu đã bỏ dòng nối
def _join_wrapped_title(items: list[Item], a: int, head: list[int], today: date) -> list[int]:
    """SỬA TẠI CHỖ chữ của dòng neo items[a] (các bước sau đọc lại chữ này)."""
    if not (len(head) > 1 and (a + 1) in head):
        return head
    exp = rulebook.rules()["experience"]
    nxt_item = items[a + 1]
    anchor_text = items[a].first.text
    if not ("\t" in anchor_text and dates.find_period(anchor_text, today)):
        return head
    nxt_text = (nxt_item.first.text if len(nxt_item.lines) == 1 else nxt_item.plain).strip()
    joinable = nxt_text.startswith("&") or (
        nxt_text[:1].islower()
        and len(nxt_text.split()) <= 4
        and not rulebook.contains_any(nxt_text, exp["role_words"])
        and not rulebook.contains_any(nxt_text, exp["company_words"])
        and not label_of(nxt_text)
    )
    if not joinable:
        return head
    # Ghép vào phần chữ trước \t của dòng neo để giữ mốc thời gian ở cuối
    left, right = anchor_text.rsplit("\t", 1)
    if re.search(r"\d{4}", right):
        items[a].first.text = f"{left.rstrip()} {nxt_text}\t{right}"
    else:
        items[a].first.text = anchor_text.rstrip() + " " + nxt_text
    if len(items[a].lines) == 1:
        items[a].plain = items[a].first.text
    else:
        items[a].lines[0].text = items[a].first.text
        items[a].plain = "\n".join(ln.text for ln in items[a].lines)
    return [i for i in head if i != a + 1]


# Từ nối cuối phần tiêu đề cho biết tiêu đề còn tiếp ở dòng sau (đã bỏ dấu)
_WRAP_WORDS = {"of", "the", "and", "for", "at", "in", "by", "with", "va", "cua"}  # không có "a", "an", "tai": trùng tên riêng ("Bình An")


# "Tour Guide at XO tours - Voted ..." / "Thực tập sinh tại Ngân hàng X" -> [chức danh, công ty] khi vế trước có từ chỉ
# chức danh; không thì giữ nguyên
def _split_role_at(text: str, line: Line) -> list[tuple[str, Line]]:
    m = re.match(r"^(.{3,}?)\s+(?:at|tại)\s+(.{2,})$", text)
    if not (m and rulebook.contains_any(m.group(1), rulebook.rules()["experience"]["role_words"])):
        return [(text, line)]
    return [(m.group(1).strip(), line), (m.group(2).strip(), line)]


# Giai đoạn 3a: tách phần đầu thành (công ty, chức danh, dòng phụ, khoảng thời gian)
# Ý gộp 2+ dòng mà dòng đầu là chức danh, các dòng sau là tên công ty (không có từ chức danh)
def _role_then_company(lines: list[Line]) -> bool:
    if len(lines) < 2:
        return False
    exp = rulebook.rules()["experience"]
    tail = " ".join(ln.text for ln in lines[1:])
    return (rulebook.contains_any(lines[0].text, exp["role_words"])
            and not rulebook.contains_any(lines[0].text, exp["company_words"])
            and not rulebook.contains_any(tail, exp["role_words"])
            and (rulebook.contains_any(tail, exp["company_words"])
                 or (len(tail.split()) >= 2 and all(w[:1].isupper() for w in tail.split() if w[:1].isalpha())
                     and not _split_role_company(" ".join(ln.text for ln in lines)))))


# Vế "tại <công ty>" nhắc lại tên riêng của một phần đầu khác ("văn phòng Vitaxel" ~ "VITAXEL OFFICE")
def _names_same_brand(at_company: str, others: list[str]) -> bool:
    generic = {t for w in rulebook.rules()["experience"]["company_words"] for t in rulebook.tokens(w)}
    brand = set(rulebook.tokens(at_company)) - generic
    return any(brand & set(rulebook.tokens(x)) for x in others)


def _split_head(items: list[Item], a: int, head: list[int], has_dates: bool,
                today: date) -> tuple[str, str, list[str], dates.Period | None]:
    parts: list[tuple[str, Line]] = []
    period = None
    for i in head:
        text = items[i].first.text if len(items[i].lines) == 1 else items[i].plain
        lines = items[i].lines
        if i == a and has_dates and len(lines) > 1 and dates.find_period(lines[0].text, today):
            # Neo gộp nhiều dòng ("Roots Cafe  May 2026 - Sep 2026" / "Service Sub-leader"): dòng sau là phần riêng
            rest, p = cut_period(lines[0].text, today)
            rest = "\t".join([rest, *(ln.text for ln in lines[1:])])
        elif i == a and has_dates and LONE_POINT.match(text) and (pt := dates.parse_point(text)):
            rest, p = "", dates.Period(text.strip(), pt, pt, (0, len(text)), False, False)   # neo chỉ ghi "2024"
        elif i == a and has_dates and (m := _PAREN_YEAR.search(text)) and (pt := dates.parse_point(m.group(1))):
            rest, p = text[:m.start()], dates.Period(m.group(1), pt, pt, m.span(1), False, False)   # "CÔNG TY X (2024)"
        else:
            if _role_then_company(lines):
                text = "\t".join(ln.text for ln in lines)       # "Nhân viên Tư vấn" / "Công ty TNHH X": 2 phần riêng
            rest, p = cut_period(text, today) if i == a and has_dates else (text, None)
        period = p or period
        new = [(x, items[i].first) for x in _exp_parts(rest)]
        if parts and new and rulebook.tokens(parts[-1][0])[-1:] and (
                rulebook.tokens(parts[-1][0])[-1] in _WRAP_WORDS):
            # Tiêu đề xuống dòng giữa cụm ("... Voted 1 of the" / "Top 9 food tours ...") -> nối lại
            parts[-1] = (f"{parts[-1][0]} {new[0][0]}", parts[-1][1])
            new = new[1:]
        elif (parts and len(new) == 1 and i == a and len(new[0][0].split()) <= 2 and new[0][0].isupper()
              and parts[-1][0].isupper() and (i - 1) in head
              and rulebook.contains_any(parts[-1][0], rulebook.rules()["experience"]["company_words"])
              and not rulebook.contains_any(new[0][0], rulebook.rules()["experience"]["role_words"])):
            # Đuôi tên công ty xuống dòng cùng mốc ngày ("... NHÀ HÀNG NEO SHABU" / "SUKI (01/2023 - 09/2025)")
            parts[-1] = (f"{parts[-1][0]} {new[0][0]}", parts[-1][1])
            new = []
        parts += new
    labels = rulebook.rules()["labels"]
    # ô "Giới tính: Nữ" / "Ngày sinh" của cột thông tin bên cạnh dính vào dòng công ty (cách bằng tab): bỏ
    parts = [(x, ln) for x, ln in parts
             if not ((lab := label_of(x)) and label_in(lab[0], labels["gender"] + labels["birth"]))]
    split = [_split_role_at(x, ln) for x, ln in parts]
    at_company = next((q[1][0] for q in split if len(q) == 2), None)
    if at_company and _names_same_brand(at_company, [x for qs in split if len(qs) == 1 for x, _ in qs]):
        split, at_company = [[q] for q in parts], None     # "VITAXEL OFFICE" + "Trợ lý tại văn phòng Vitaxel": giữ nguyên
    parts = [q for qs in split for q in qs]
    comp, role, others = assign_head(parts)
    if at_company in others and (not comp or not rulebook.contains_any(comp, rulebook.rules()["experience"]["company_words"])):
        others.remove(at_company)                          # "<chức danh> at/tại <công ty>": vế sau chắc chắn là công ty
        if comp:                                           # "PG - Nhân viên ... tại Aeon": "PG" là phần của chức danh
            role = f"{comp} - {role}" if role else comp
        comp = at_company
    if (
        comp and others and len(others[0].split()) <= 5 and not label_of(others[0])
        and not rulebook.contains_any(others[0], rulebook.rules()["experience"]["role_words"])
        and len(head) > 1
    ):
        # Nối lại 2 nửa tên công ty bị tách tại dấu "-"; giữ dấu "-" nếu bản gốc có ("Dịch vụ - Du lịch")
        tail = others.pop(0)
        head_text = " ".join(items[h].plain for h in head)
        # vế đuôi nằm cùng dòng với chức danh ("Quản lý Cơ sở - Trung tâm Tiếng Anh") là đơn vị trực thuộc -> giữ dấu ngăn
        unit = role and any(role in items[h].plain and tail in items[h].plain for h in head)
        comp = f"{comp} - {tail}" if unit or f"{comp} - {tail}" in re.sub(r"\s+", " ", head_text) else f"{comp} {tail}"
    return comp, role, others, period


# Ô bên phải trông như chức danh: viết hoa đầu, 1-4 từ, có từ >= 2 chữ cái ("grand opening.", "g" chỉ là mảnh câu bị cắt)
def _is_role_cell(text: str) -> bool:
    return text[:1].isupper() and len(text.split()) <= 4 and bool(re.search(r"[^\W\d_]{2}", text))


# Mục dựng từ các dòng "nơi làm (năm)" đã đánh dấu sẵn (sections.headless_jobs): mỗi dòng mở một việc; chức danh là chữ
# cùng hàng bên phải (của dòng mở việc hoặc của một dòng bên dưới), hoặc dòng ngắn không gạch đầu dòng ngay dưới có từ chỉ chức danh
def _build_named_jobs(raw: RawSection, items: list[Item], today: date) -> Built:
    role_words = rulebook.rules()["experience"]["role_words"]
    built = Built({"type": "experience", "title": raw.title, "jobs": []})
    starts = [i for i, it in enumerate(items) if getattr(it.first, "_job", None)]
    for a, end in zip(starts, [*starts[1:], len(items)], strict=True):
        name, years, role = items[a].first._job
        period = dates.find_period(years, today)
        if period is None and (pt := dates.parse_point(years)):
            period = dates.Period(years, pt, pt, (0, len(years)), False, False)
        body = a + 1
        cell = None if role else next((k for k in range(body, end) if "\t" in items[k].text
                                       and _is_role_cell(items[k].text.rsplit("\t", 1)[1].strip())), None)
        if cell is not None:
            # "Doanh số cao nhất<Tab>Chuyên viên kim cương": ô bên phải cùng hàng là chức danh, vế trái là việc đã làm
            left, role = (x.strip() for x in items[cell].text.rsplit("\t", 1))
            items[cell] = dataclasses.replace(items[cell], text=left, plain=left)
        elif (not role and body < end and not items[body].bullet and items[body].words <= 4
                and rulebook.contains_any(items[body].plain, role_words)):
            role, body = items[body].plain, body + 1
        _fill_body(_add_job(built, name, role, [], period), items[body:end])
    return built


# Neo dạng "<thời gian>: <chức danh> - <mảng> - <công ty>" hoặc "...: <chức danh>, <công ty>", đậm, có thể ngắt sang dòng
# đậm ngay dưới -> (công ty, chức danh, thời gian). Vế cuối là công ty, mọi vế trước là chức danh; không chắc -> None
def _dated_title(items: list[Item], a: int, head: list[int], today: date) -> tuple[str, str, dates.Period] | None:
    exp = rulebook.rules()["experience"]
    period = dates.find_period(items[a].plain, today)
    if head not in ([a], [a, a + 1]) or not period or period.span[0] > 2 or not items[a].first.bold:
        return None
    text = items[a].plain[period.span[1]:]
    if not re.match(r"\s*:\s*\S", text):
        return None
    if len(head) == 2:
        last, nxt = items[a].lines[-1], items[a + 1].first
        if not nxt.bold or nxt.page != last.page or nxt.y0 - last.y1 > last.size * 0.3:
            return None
        text = f"{text} {items[a + 1].plain}"
    text = " ".join(text.split()).lstrip(": ")
    m = re.match(r"^(.+),\s+(?!(?:ltd|inc|llc|jsc)\b)([^,]+(?:,\s*(?:ltd|inc|llc|jsc)\b\.?)?)$", text, re.IGNORECASE)
    if not m or not rulebook.contains_any(m.group(2), exp["company_words"]):
        m = re.match(r"^(.+\s[–—-]\s.+)\s[–—-]\s(.+)$", text)
    if (not m or not rulebook.contains_any(re.split(r"\s[–—-]\s|,", m.group(1))[0], exp["role_words"])
            or rulebook.contains_any(m.group(2), exp["role_words"])):
        return None
    return m.group(2).strip(), m.group(1).strip(), period


# Phần đầu chỉ có tên công ty (có thể 2 dòng, có " - ") và ngay dưới là dòng "Chức vụ: X" -> (công ty, chức danh, chỗ bắt
# đầu thân công việc). Mọi dòng đậm từ neo tới nhãn đều là tên công ty: không tách " - " thành chức danh. Không phải -> None
def _labelled_role(items: list[Item], head: list[int], start: int, end: int, today: date) -> tuple[str, str, int] | None:
    exp = rulebook.rules()["experience"]
    k = next((i for i in range(start, min(start + 2, end)) if (lab := label_of(items[i].plain)) and lab[1]
              and label_in(lab[0], exp["role_labels"])), None)
    if k is None:
        return None
    names = [*head, *range(start, k)]
    texts = [cut_period(items[i].plain, today)[0].strip() for i in names]
    if (any(items[i].bullet or label_of(t) for i, t in zip(names, texts, strict=True))
            or not all(items[i].first.bold for i in names[1:])
            or not any(rulebook.contains_any(t, exp["company_words"]) for t in texts)
            or any(rulebook.contains_any(t, exp["role_words"]) for t in texts)):
        return None
    return " ".join(t for t in texts if t), label_of(items[k].plain)[1], k + 1


# Giai đoạn 3b: phần đầu này là vị trí con của công việc trước (thăng chức cùng công ty) hay một công việc mới
def _is_sub_role(job: dict | None, items: list[Item], a: int, head: list[int], comp: str, role: str,
                 others: list[str], period: dates.Period | None, indented: bool, is_projects: bool, has_dates: bool, today: date) -> bool:
    if job is None:
        return False
    marked = items[a].plain.startswith(GROUP_MARKS)
    is_sec_proj = _is_secondary_anchor(items[a], today) and not indented and not marked and not items[a].first.italic
    # Mốc thời gian nằm hẳn trước công việc trước -> công việc riêng, không phải vị trí con
    prior_job_period = (
        job.get("_range") and period and period.is_range
        and period.end is not None and job["_range"][0] is not None
        and period.end < job["_range"][0]
    )
    # Dự án: neo chỉ có ngày ngay sau dòng tên dự án -> gộp sau (giai đoạn 4), không tạo vị trí con
    is_date_only_anchor = has_dates and period and not comp and not role and not others and len(head) == 1
    if is_projects and is_date_only_anchor:
        return False
    # neo mở bằng ô nhãn chức danh ("Position (s) ⇥ Data Engineer ⇥ 10/2025 – Nay"): công việc riêng như các khối trước
    role_cell = _table_label(items[a], rulebook.rules()["experience"]["role_labels"])
    return bool(marked or (not comp and (indented or items[a].first.italic
                                         or (len(head) == 1 and not is_sec_proj and not prior_job_period
                                             and not role_cell))))


# Thêm vị trí con vào công việc đang dựng; trả vị trí con để đổ nội dung
def _add_sub_role(built: Built, job: dict, name: str, period: dates.Period | None) -> dict:
    sub = {"name": name.lstrip("".join(GROUP_MARKS) + " "), "period": period.text if period else None,
           "meta": [], "groups": []}
    job["sub_roles"].append(sub)
    path = f"jobs[{len(built.section['jobs']) - 1}].sub_roles[{len(job['sub_roles']) - 1}]"
    built.confidence[path] = 0.6
    built.notes.append((path, "vị trí con được nhận theo dòng thời gian thụt vào — kiểm tra lại"))
    return sub


# Thêm công việc mới (kèm độ tin cậy và cảnh báo khi thiếu công ty / chức danh / thời gian)
def _add_job(built: Built, comp: str, role: str, others: list[str], period: dates.Period | None) -> dict:
    comp, role = _tidy_head(comp, role)
    job = {"company": comp, "period": period.text if period else None, "role": role or None,
           "meta": [{"label": None, "text": o} for o in others], "groups": [], "sub_roles": [],
           "_range": (period.start, period.end) if (period and period.is_range) else None}
    built.section["jobs"].append(job)
    path = f"jobs[{len(built.section['jobs']) - 1}]"
    missing = [k for k, v in (("tên công ty", comp), ("chức danh", role)) if not v]
    built.confidence[path] = 0.9 if not missing else (0.6 if len(missing) == 1 else 0.4)
    if missing:
        built.notes.append((path, f"chưa tách được {' và '.join(missing)}"))
    if period is None:
        built.confidence[path] = min(built.confidence[path], 0.7)
        built.notes.append((path, "chưa thấy mốc thời gian làm việc — kiểm tra lại"))
    return job


# Làm sạch tên công ty / chức danh: bỏ nhãn "Công ty:", số thứ tự "I." / "2)" đầu dòng và ký hiệu thừa cuối ("… //")
def _tidy_head(comp: str, role: str) -> tuple[str, str]:
    lab = label_of(comp) if comp else None
    if lab and lab[1] and label_in(lab[0], rulebook.rules()["experience"]["company_labels"]):
        comp = lab[1]
    comp = re.sub(r"^\s*(?:[IVX]{1,4}|\d{1,2})[.)]\s+", "", comp or "")
    comp, role = (re.sub(r"[\s/|\\]+$", "", t or "") for t in (comp, role))
    return comp.strip(), role.strip()


# Giai đoạn 4 (dự án): "dự án" chỉ có ngày, không tên -> gộp ngày, dòng phụ, nhóm việc vào dự án trước
def _merge_date_only_projects(jobs: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for job in jobs:
        is_date_only = job.get("period") and not job.get("company") and not job.get("role")
        if not (is_date_only and merged):
            merged.append(job)
            continue
        prev = merged[-1]
        if not prev.get("period"):
            prev["period"] = job["period"]
        for m in job.get("meta", []):
            if m not in prev.get("meta", []):
                prev.setdefault("meta", []).append(m)
        for g in job.get("groups", []):
            if g not in prev.get("groups", []):
                prev.setdefault("groups", []).append(g)
    return merged


# Dựng mục kinh nghiệm: tách công việc, dòng phụ, nhóm việc, vị trí con
def build_experience(raw: RawSection, items: list[Item], today: date) -> Built | None:
    """None nếu không thấy công việc nào (không có khoảng thời gian lẫn tên công ty)."""
    if any(getattr(it.first, "_job", None) for it in items):
        return _build_named_jobs(raw, items, today)
    anchors, has_dates = _find_anchors(raw, items, today)
    if not anchors:
        return None
    is_projects = raw.key == "projects"
    heads = _collect_heads(items, anchors, has_dates, today)
    built = Built({"type": "experience", "title": raw.title, "jobs": []})
    job = None
    job_x = 0.0
    for n, (a, head) in enumerate(heads):
        end = heads[n + 1][1][0] if n + 1 < len(heads) else len(items)
        body_start = max(head) + 1                     # tính TRƯỚC khi bỏ dòng nối tiêu đề (giữ hành vi cũ)
        head = _join_wrapped_title(items, a, head, today)
        labelled = None if is_projects else _labelled_role(items, head, body_start, end, today)
        if labelled:
            comp, role, body_start = labelled
            others, period = [], cut_period(items[a].plain, today)[1] if has_dates else None
        elif has_dates and not is_projects and (titled := _dated_title(items, a, head, today)):
            comp, role, period = titled
            others = []
        else:
            comp, role, others, period = _split_head(items, a, head, has_dates, today)
            if is_projects and role and period is None and LONE_POINT.match(comp) and (pt := dates.parse_point(comp)):
                # "Tên dự án<Tab>2024": năm là thời gian của dự án
                comp, role, period = role, "", dates.Period(comp.strip(), pt, pt, (0, len(comp)), False, False)
        head_x = min(items[h].first.x0 for h in head)
        indented = job is not None and head_x > job_x + 8
        if _is_sub_role(job, items, a, head, comp, role, others, period, indented, is_projects, has_dates, today):
            target = _add_sub_role(built, job, role or comp or (others[0] if others else ""), period)
        else:
            if is_projects:
                comp = _clean_project_name(comp)       # dọn dấu "-" cô độc cuối tên dự án
            job = target = _add_job(built, comp, role, others, period)
            job_x = head_x
        _fill_body(target, items[body_start:end])
    if is_projects and built.section["jobs"]:
        built.section["jobs"] = _merge_date_only_projects(built.section["jobs"])
    return built

# Gạch đầu dòng ngắn kết thúc bằng ':' là tên nhóm việc ("• Công việc phụ trách:", "• **Target (monthly):**")
def _bullet_group(it: Item, nxt: Item | None) -> bool:
    return (it.bullet and nxt is not None and it.plain.endswith(":") and it.words <= 6
            and (it.first.bold or rulebook.in_list(it.plain, rulebook.rules()["experience"]["group_labels"])))


# Đưa các ý thân công việc vào dòng phụ / nhóm việc / gạch đầu dòng
def _fill_body(target: dict, body: list[Item]) -> None:
    exp = rulebook.rules()["experience"]
    group = None
    for k, it in enumerate(body):
        if not re.search(r"[\w]", it.plain):
            continue
        nxt = body[k + 1] if k + 1 < len(body) else None
        lab = label_of(it.plain)
        if lab and it.bullet and not label_in(lab[0], exp["role_labels"] if not target.get("role") else []):
            lab = None                                         # gạch đầu dòng: chỉ xét nhãn chức danh còn thiếu
        if lab and lab[1] and label_in(lab[0], exp["body_labels"]):
            if group is None:
                group = {"title": None, "bullets": []}
                target["groups"].append(group)
            group["bullets"].append(after_label(it.text, lab[1]))
            continue
        if lab and lab[1] and "role" in target and not target["role"] and label_in(lab[0], exp["role_labels"]):
            target["role"] = lab[1]
            continue
        if lab and lab[1] and "role" in target and not target["role"] and label_in(lab[0], exp["progression_labels"]):
            last = re.split(r"\s*(?:→|->|⇒|»|>)\s*", lab[1])[-1]
            last = re.split(r"\s*\.\s+|;\s*", cut_period(last, date.today())[0])[0]
            target["role"] = last.strip(" .") or None
        if lab and lab[1] and (label_in(lab[0], exp["meta_labels"]) or label_in(lab[0], exp["group_labels"])):
            label, value = lab
            target["meta"].append({"label": label, "text": after_label(it.text, value)})
            continue
        if is_group_title(it, nxt) or (lab and not lab[1]) or _bullet_group(it, nxt):
            group = {"title": group_title(it), "bullets": []}
            target["groups"].append(group)
            continue
        # dòng in nghiêng không gạch đầu dòng ngay dưới tên công ty, trước các gạch đầu dòng: mô tả công ty/sản phẩm
        if (group is None and not it.bullet and it.first.italic and it.words <= 15
                and nxt is not None and nxt.bullet and "meta" in target):
            target["meta"].append({"label": None, "text": it.text})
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


# Dựng lộ trình sự nghiệp: thời gian – chức danh – công ty
def build_career_path(raw: RawSection, items: list[Item], today: date) -> Built:
    """Mỗi ý có khoảng thời gian là một dòng; ý không có thời gian bị bỏ qua và ghi cảnh báo."""
    built = Built({"type": "career_path", "title": raw.title, "career_path": []})
    for it in items:
        rest, p = cut_period(it.first.text if len(it.lines) == 1 else it.plain, today)
        if not p:
            built.notes.append(("", "có dòng không có mốc thời gian nên không đưa vào lộ trình"))
            continue
        raw_parts = [x.strip(" ,;:") for x in re.split(r"\t+", rest) if x.strip(" ,;:")] if "\t" in rest else parts_of(rest)
        clean_parts = [re.sub(r"^[●○•▪■◆◇▸▹\-–—]+\s*", "", x).strip(" ,;:") for x in raw_parts]
        clean_parts = [x for x in clean_parts if x]
        exp_rules = rulebook.rules()["experience"]
        if (
            "\t" in rest and len(clean_parts) == 2
            and rulebook.contains_any(clean_parts[0], exp_rules["role_words"])
            and not re.match(r"^(?:công\s+ty|cong\s+ty|cty|tập\s+đoàn|tap\s+doan)\b", clean_parts[0], re.IGNORECASE)
            and not rulebook.contains_any(clean_parts[1], exp_rules["role_words"])
        ):
            role, comp = clean_parts[0], clean_parts[1]
            others = []
        else:
            comp, role, others = assign_head([(x, it.first) for x in clean_parts])
            if not comp and role and others:
                comp = others[0]
        built.section["career_path"].append({
            "period": p.text,
            "title": role or (others[0] if others else ""),
            "company": comp,
            "current": p.present,
        })
    return built


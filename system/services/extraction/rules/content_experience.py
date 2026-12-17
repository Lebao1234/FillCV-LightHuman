# Bộ dựng mục kinh nghiệm làm việc và lộ trình sự nghiệp từ các ý đã gộp.
import re
from datetime import date

from services.extraction.rules import dates, rulebook
from services.extraction.rules.content_base import (
    GROUP_MARKS,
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
from services.extraction.rules.pdf_text import Line
from services.extraction.rules.sections import RawSection

# Regex phát hiện dòng mở đầu bằng chỉ số/ký hiệu (vd: "60%", "+15%", "x2") — loại khỏi anchor phụ
_METRIC_LEAD = re.compile(r"^[\d+\-*/%<>≈~×]\s")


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
    if len(parts) == 1 and (split := _split_role_company(parts[0][0])):
        return split[1], split[0], []
    for k, (p, _ln) in enumerate(parts):
        lab = label_of(p)
        if lab and lab[1] and label_in(lab[0], exp["role_labels"]):
            comp, _, others = assign_head(parts[:k] + parts[k + 1:])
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
        comp = next(
            (p for p, ln in parts if _companyish(p, ln) and not rulebook.contains_any(p, role_words)),
            None,
        )
        if comp is None and not any(rulebook.contains_any(p, role_words) for p, _ in parts):
            comp = next((p for p, ln in parts if _companyish(p, ln)), None)
    rest = [(p, ln) for p, ln in parts if p != comp]
    role = (
        next((p for p, _ln in rest if rulebook.contains_any(p, role_words) and len(p.split()) <= 12), None)
        or next((p for p, ln in rest if ln.italic and ln.bold and len(p.split()) <= 10), None)
        or next((p for p, ln in rest if not ln.italic and len(p.split()) <= 8), None)
    )
    others = [p for p, _ln in rest if p != role]
    if comp is None and role and others:
        cand = next((p for p, ln in rest if p != role and not ln.italic and len(p.split()) <= 10), None)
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
            (len(sub) >= 2 and rulebook.contains_any(sub[0], edu_words)
             and not any(rulebook.contains_any(s, role_words) or label_of(s) for s in sub[1:]))
            or (len(sub) == 2 and all(rulebook.contains_any(s, role_words) for s in sub)
                and not any(rulebook.contains_any(s, company_words) for s in sub))
        ):
            out.append(chunk)
        else:
            out.extend(s.strip(" ,;:") for s in sub if s.strip(" ,;:"))
    return out


# Dựng mục kinh nghiệm: tách công việc, dòng phụ, nhóm việc, vị trí con
def build_experience(raw: RawSection, items: list[Item], today: date) -> Built | None:
    """None nếu không thấy công việc nào (không có khoảng thời gian lẫn tên công ty)."""
    anchors = [i for i, it in enumerate(items) if _is_anchor(it)]
    has_dates = bool(anchors)
    is_projects = raw.key == "projects"
    if not anchors:
        has_standout = any(not it.bullet and (it.first.bold or it.first.upper) for it in items)
        comp_anchors = [i for i, it in enumerate(items) if _is_company_anchor(it, has_standout)]
        if raw.type == "experience" and comp_anchors or len(comp_anchors) >= 2:
            anchors = comp_anchors
        # projects dùng nhánh hdr_anchors như experience (không cho rơi vào build_cards 3 cột)
        elif (raw.type == "experience" or is_projects) and any(it.bullet for it in items):
            hdr_anchors: list[int] = []
            for i, it in enumerate(items):
                is_hdr = (
                    not it.bullet
                    and 1 <= it.words <= 15
                    and not label_of(it.plain)
                    and not it.plain.endswith((":", ".", ";"))
                    # Không mở anchor mới nếu dòng thuộc group_labels/meta_labels
                    and not rulebook.in_list(it.plain, rulebook.rules()["experience"].get("group_labels", []))
                    and not rulebook.in_list(it.plain, rulebook.rules()["experience"].get("meta_labels", []))
                )
                prev_was_hdr = bool(hdr_anchors and hdr_anchors[-1] == i - 1)
                if is_hdr and not prev_was_hdr:
                    hdr_anchors.append(i)
            anchors = hdr_anchors
    # Projects: nếu có date anchors nhưng vẫn còn header-type lines -> gộp hdr_anchors để tách từng project
    elif is_projects and has_dates:
        hdr_anchors: list[int] = []
        for i, it in enumerate(items):
            is_hdr = (
                not it.bullet
                and 1 <= it.words <= 15
                and not label_of(it.plain)
                and not it.plain.endswith((":", ".", ";"))
                and not rulebook.in_list(it.plain, rulebook.rules()["experience"].get("group_labels", []))
                and not rulebook.in_list(it.plain, rulebook.rules()["experience"].get("meta_labels", []))
            )
            prev_was_hdr = bool(hdr_anchors and hdr_anchors[-1] == i - 1)
            if is_hdr and not prev_was_hdr:
                hdr_anchors.append(i)
        # Gộp: giữ date anchors, thêm hdr_anchors chưa có trong anchors
        for h in hdr_anchors:
            if h not in anchors:
                anchors.append(h)
        anchors.sort()
    # Nếu anchors đã có mốc, quét thêm các dòng chưa thuộc anchors đạt _is_secondary_anchor
    if anchors:
        sec_anchors = [i for i, it in enumerate(items) if i not in anchors and _is_secondary_anchor(it, today)]
        if sec_anchors:
            anchors = sorted(set(anchors + sec_anchors))
    if not anchors:
        return None
    built = Built({"type": "experience", "title": raw.title, "jobs": []})
    used: set[int] = set()
    has_bold_items = any(not it.bullet and it.first.bold for it in items)
    starts: list[tuple[int, int, list[int]]] = []
    for n, a in enumerate(anchors):
        head = [a]
        lo = (starts[-1][0] + 1) if starts else 0
        b = a - 1
        while b >= lo and len(head) < 3:
            it = items[b]
            long_name = it.words > 12 and not (it.words <= 20 and _companyish(it.plain, None))
            is_role_line = it.words <= 12 and rulebook.contains_any(it.plain, rulebook.rules()["experience"]["role_words"])
            anchor_has_role = rulebook.contains_any(cut_period(items[a].plain, today)[0], rulebook.rules()["experience"]["role_words"])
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
            if (
                (it.bullet and not bullet_role) or long_name or label_of(it.plain)
                or it.plain.endswith((":", ".", ";")) or b in used or _is_anchor(it) or _closer_to_previous(items, b)
                or (it.first.x0 > items[a].first.x0 + 8 and not (is_role_line and _centered_on(it.first, items[a].first)))
                or not (it.first.bold or it.first.upper or _companyish(it.plain, None) or is_role_line)
            ):
                break
            words = rulebook.rules()["experience"]["company_words"]
            known = [items[h].plain for h in head if h != a or not label_of(cut_period(items[a].plain, today)[0])]
            if not is_role_line and rulebook.contains_any(it.plain, words) and any(rulebook.contains_any(k, words) for k in known):
                break
            head.insert(0, b)
            b -= 1
        nxt_anchor = anchors[n + 1] if n + 1 < len(anchors) else len(items)
        f = a + 1
        exp_rules = rulebook.rules()["experience"]
        while f < nxt_anchor and len(head) < 4:
            if not has_dates and len(head) >= 2:
                break
            it = items[f]
            nxt_after = items[f + 1] if f + 1 < len(items) else None
            has_company = any(
                rulebook.contains_any(items[h].plain, exp_rules["company_words"])
                or (_companyish(items[h].plain, items[h].first) and not rulebook.contains_any(items[h].plain, exp_rules["role_words"]))
                for h in head
            )
            it_is_company = (
                rulebook.contains_any(it.plain, exp_rules["company_words"])
                or (_companyish(it.plain, it.first) and not rulebook.contains_any(it.plain, exp_rules["role_words"]))
            )
            explicit_group = (
                it.plain.startswith(GROUP_MARKS)
                or it.plain.endswith(":")
                or rulebook.in_list(it.plain, exp_rules["group_labels"])
            )
            group_break = explicit_group or (len(head) >= 2 and not (not has_company and it_is_company) and is_group_title(it, nxt_after))
            company_or_bold = it.first.bold or it.first.upper or _companyish(it.plain, None)
            is_role_cand = rulebook.contains_any(it.plain, exp_rules["role_words"])
            if len(head) >= 3 or (len(head) >= 2 and not company_or_bold and not is_role_cand):
                break
            head_x = min(items[h].first.x0 for h in head)
            max_indent = 28 if (len(head) == 1 and company_or_bold) else 8
            same_row_right = abs(it.first.y0 - items[a].first.y0) <= max(items[a].first.size * 0.7, 5.0) and it.first.x0 > items[a].first.x0
            # Tên công ty đầy đủ có thể dài ("Công ty Cổ Phần Phát triển Dịch vụ - Du lịch Bình An" = 13 từ)
            max_words = 16 if it_is_company else 12
            if (
                it.bullet or it.words > max_words or label_of(it.plain) or it.plain.endswith((":", ".", ";"))
                or (not has_dates and (it.words > 12 or it.plain[:1].islower()))
                or (not same_row_right and it.first.x0 > head_x + max_indent)
                or group_break
            ):
                break
            if f + 1 == nxt_anchor and not it.bullet and (it.first.bold or it.first.upper) and f + 1 < len(items):
                break
            head.append(f)
            f += 1
        used.update(head)
        starts.append((a, head[0], head))
    job = None
    built_anchor_x = 0.0
    is_projects = raw.key == "projects"
    for n, (a, _first, head) in enumerate(starts):
        end = starts[n + 1][1] if n + 1 < len(starts) else len(items)
        body_start = max(head) + 1
        # Nối phần tiêu đề bị ngắt sang dòng sau ("& Natural") khi dòng neo có \t + năm
        if len(head) > 1 and (a + 1) in head:
            nxt_idx = a + 1
            nxt_item = items[nxt_idx]
            anchor_text = items[a].first.text
            if "\t" in anchor_text and dates.find_period(anchor_text, today):
                nxt_text = nxt_item.first.text if len(nxt_item.lines) == 1 else nxt_item.plain
                nxt_text_clean = nxt_text.strip()
                if (nxt_text_clean.startswith("&")
                        or (nxt_text_clean[:1].islower()
                            and len(nxt_text_clean.split()) <= 4
                            and not rulebook.contains_any(nxt_text_clean, rulebook.rules()["experience"]["role_words"])
                            and not rulebook.contains_any(nxt_text_clean, rulebook.rules()["experience"]["company_words"])
                            and not label_of(nxt_text_clean))):
                    # Ghép vào phần chữ trước \t của dòng neo để giữ mốc thời gian ở cuối và bỏ dòng nối khỏi head
                    left, right = anchor_text.rsplit("\t", 1)
                    if re.search(r"\d{4}", right):
                        items[a].first.text = f"{left.rstrip()} {nxt_text_clean}\t{right}"
                    else:
                        items[a].first.text = anchor_text.rstrip() + " " + nxt_text_clean
                    # Cập nhật plain text của item neo (dùng khi dựng parts)
                    if len(items[a].lines) == 1:
                        items[a].plain = items[a].first.text
                    else:
                        # plain được tính từ các lines, cần cập nhật line đầu
                        items[a].lines[0].text = items[a].first.text
                        items[a].plain = "\n".join(l.text for l in items[a].lines)
                    head = [i for i in head if i != nxt_idx]
        parts: list[tuple[str, Line]] = []
        period = None
        for i in head:
            text = items[i].first.text if len(items[i].lines) == 1 else items[i].plain
            rest, p = cut_period(text, today) if i == a and has_dates else (text, None)
            period = p or period
            parts += [(x, items[i].first) for x in _exp_parts(rest)]
        comp, role, others = assign_head(parts)
        if (
            comp and others and len(others[0].split()) <= 5 and not label_of(others[0])
            and not rulebook.contains_any(others[0], rulebook.rules()["experience"]["role_words"])
            and any(i == a + 1 for i in head)
        ):
            # Nối lại 2 nửa tên công ty bị tách tại dấu "-"; giữ dấu "-" nếu bản gốc có ("Dịch vụ - Du lịch")
            tail = others.pop(0)
            head_text = " ".join(items[h].plain for h in head)
            comp = f"{comp} - {tail}" if f"{comp} - {tail}" in re.sub(r"\s+", " ", head_text) else f"{comp} {tail}"
        head_x = min(items[h].first.x0 for h in head)
        indented = job is not None and head_x > built_anchor_x + 8
        marked = items[a].plain.startswith(GROUP_MARKS)
        is_sec_proj = _is_secondary_anchor(items[a], today) and not indented and not marked and not items[a].first.italic
        # Nếu chỉ có 1 dòng đầu nhưng mốc thời gian nằm hoàn toàn trước công việc trước đó -> công việc riêng, không phải vị trí con
        prior_job_period = (
            job is not None and job.get("_range") and period and period.is_range
            and period.end is not None and job["_range"][0] is not None
            and period.end < job["_range"][0]
        )
        # Projects: date-only anchor (có period nhưng không comp/role) ngay sau header -> gán period cho job trước, không tạo sub-role
        is_date_only_anchor = has_dates and period and not comp and not role and not others and len(head) == 1
        if job is not None and (marked or (not comp and (indented or items[a].first.italic or (len(head) == 1 and not is_sec_proj and not prior_job_period)))) and not (is_projects and is_date_only_anchor):
            name = role or comp or (others[0] if others else "")
            sub = {"name": name.lstrip("".join(GROUP_MARKS) + " "), "period": period.text if period else None,
                   "meta": [], "groups": []}
            job["sub_roles"].append(sub)
            target = sub
            path = f"jobs[{len(built.section['jobs']) - 1}].sub_roles[{len(job['sub_roles']) - 1}]"
            built.confidence[path] = 0.6
            built.notes.append((path, "vị trí con được nhận theo dòng thời gian thụt vào — kiểm tra lại"))
        else:
            # Dự án: dọn dấu "-" cô độc cuối tên
            if raw.key == "projects":
                comp = _clean_project_name(comp)
            job = {"company": comp, "period": period.text if period else None, "role": role or None,
                   "meta": [{"label": None, "text": o} for o in others], "groups": [], "sub_roles": [],
                   "_range": (period.start, period.end) if (period and period.is_range) else None}
            built.section["jobs"].append(job)
            built_anchor_x = head_x
            target = job
            path = f"jobs[{len(built.section['jobs']) - 1}]"
            missing = [k for k, v in (("tên công ty", comp), ("chức danh", role)) if not v]
            built.confidence[path] = 0.9 if not missing else (0.6 if len(missing) == 1 else 0.4)
            if missing:
                built.notes.append((path, f"chưa tách được {' và '.join(missing)}"))
            if period is None:
                built.confidence[path] = min(built.confidence[path], 0.7)
                built.notes.append((path, "chưa thấy mốc thời gian làm việc — kiểm tra lại"))
        _fill_body(target, items[body_start:end])

    # Projects: gộp date-only job (có period nhưng không comp/role) vào job trước
    if is_projects and built.section["jobs"]:
        merged_jobs = []
        for job in built.section["jobs"]:
            is_date_only = job.get("period") and not job.get("company") and not job.get("role")
            if is_date_only and merged_jobs:
                prev = merged_jobs[-1]
                if not prev.get("period"):
                    prev["period"] = job["period"]
                # Gộp meta từ date-only job vào job trước
                for m in job.get("meta", []):
                    if m not in prev.get("meta", []):
                        prev.setdefault("meta", []).append(m)
                # Gộp groups từ date-only job vào job trước
                for g in job.get("groups", []):
                    if g not in prev.get("groups", []):
                        prev.setdefault("groups", []).append(g)
            else:
                merged_jobs.append(job)
        built.section["jobs"] = merged_jobs

    return built


# Đưa các ý thân công việc vào dòng phụ / nhóm việc / gạch đầu dòng
def _fill_body(target: dict, body: list[Item]) -> None:
    exp = rulebook.rules()["experience"]
    group = None
    for k, it in enumerate(body):
        if not re.search(r"[\w]", it.plain):
            continue
        nxt = body[k + 1] if k + 1 < len(body) else None
        lab = label_of(it.plain) if not it.bullet else None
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
        if is_group_title(it, nxt) or (lab and not lab[1]):
            group = {"title": group_title(it), "bullets": []}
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


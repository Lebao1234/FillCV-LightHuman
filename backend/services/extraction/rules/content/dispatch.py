"""Giai đoạn c) d) e) — điều phối dựng nội dung từng mục theo schema từ các module con trong content/.

Các nhóm phức tạp đã tách riêng:
  - `items.py`: `Item`, `Built`, gộp dòng bị ngắt (`logical_items`), nhãn/mốc thời gian.
  - `tables.py`: tách ô lưới (`split_grid`) và nhận diện bảng 2 cột (`parse_two_col_table`).
  - `experience.py`: dựng kinh nghiệm làm việc (`build_experience`) và lộ trình (`build_career_path`).
  - `education.py`: dựng học vấn / chứng chỉ (`build_education`, `build_education_table`).
"""
import re
from dataclasses import replace
from datetime import date

from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.content.education import build_education, build_education_table
from services.extraction.rules.content.experience import (
    build_career_path,
    build_experience,
    join_split_ranges,
    key_table_lines,
    sub_column_lines,
)
from services.extraction.rules.content.items import (  # noqa: F401
    Built,
    Item,
    cut_period,
    group_title,
    has_range,
    is_group_title,
    label_in,
    label_of,
    logical_items,
    parts_of,
)
from services.extraction.rules.content.tables import long_right, split_grid
from services.extraction.rules.content.tables import parse_two_col_table as _parse_two_col_table
from services.extraction.rules.reading.lines import Line, Span, split_tabs
from services.extraction.rules.structure.sections import RawSection

_PHONE_ONLY_RE = re.compile(r"^(?:\+?84|0)[\d .\-]{7,}$")
_INLINE_DASH_RE = re.compile(r"(?<=[.!?;])\s*[-–]\s*(?=[A-ZÀ-ỸĐ])")   # "năng động.- Tìm kiếm": hai ý dính nhau
_BARE_DOMAIN_RE = re.compile(r"^\s*(?:www\.)?[\w-]+\.(?:com|vn|net|org|io)\w{0,2}\s*$", re.IGNORECASE)   # "Viec3s.com": dấu trang tạo CV
_BARE_YEAR_RE = re.compile(   # "2025", "2019 – 2021", "03/2020 - Nay"
    r"^\s*(?:\d{1,2}/)?(?:19|20)\d{2}(?:\s*[-–]\s*(?:(?:\d{1,2}/)?(?:19|20)\d{2}|nay|hiện\s+tại|present|now))?\s*:?\s*$",
    re.IGNORECASE)
_SKILL_RATING_RE = re.compile(r"^([1-5])(?:\s*[\ue000-\uf8ff★☆⭐·•])?$")


# Chuỗi trông như email/link/SĐT (dùng để lọc email/link khỏi người tham chiếu)
def _contactish(text: str) -> bool:
    return bool(re.search(r"@|https?://|www\.|(?:\+?84|0)[\d .\-]{8,}", text))


# Gộp cột điểm kỹ năng ngắn ("Tin học văn phòng\t3 " -> "Tin học văn phòng (3/5)") để không tách thành thẻ số
def _merge_skill_ratings(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    for ln in lines:
        if "\t" in ln.text:
            left, right = ln.text.rsplit("\t", 1)
            m = _SKILL_RATING_RE.match(right.strip())
            if m and left.strip():
                merged = f"{left.strip()} ({m.group(1)}/5)"
                out.append(Line(merged, [Span(merged, ln.bold, ln.italic)], ln.x0, ln.y0, ln.x1, ln.y1,
                                ln.page, ln.size, ln.col, ln.bullet, ln.left, ln.right, ln.cell))
                continue
        out.append(ln)
    return out


# Người tham chiếu xếp 2 cột cạnh nhau ("Anil Upreti<Tab>Maki Kubozono"): đọc hết cột trái rồi cột phải; không phải -> None
def _column_items(lines: list[Line]) -> list[Item] | None:

    tabbed = [ln for ln in lines if "\t" in ln.text]
    if len(tabbed) < 2 or len(tabbed) * 2 < len(lines):
        return None
    cols: dict[int, list[Line]] = {}
    for ln in lines:
        for k, cell in enumerate(split_tabs(ln)):
            cols.setdefault(k, []).append(cell)
    # mỗi ô một ý: dòng họ tên và dòng chức danh ngay dưới không được nối thành một câu
    return [it for k in sorted(cols) for cell in cols[k] for it in logical_items([cell])]


# Dựng người tham chiếu: giữ họ tên, chức danh, công ty và SĐT người liên hệ (email/link cá nhân vẫn bỏ)
def build_references(raw: RawSection, items: list[Item], removed: set[str]) -> Built:
    """Ý mới ở gạch đầu dòng/dòng đậm/dòng không có nhãn; dòng tiếp nối công ty/chức danh/SĐT gán vào người đang xét."""
    r = rulebook.rules()
    built = Built({"type": "references", "title": raw.title, "references": []})
    if any(rulebook.contains_any(it.plain, r["headings"]["references"]["on_request"]) for it in items):
        return built                         # "Available Upon Request": chưa có người tham chiếu thật
    cur = None
    for it in items:
        lab = label_of(it.plain)
        if lab and rulebook.in_list(lab[0], r["labels"]["remove"]):
            kind = rulebook.rules()["_removed_index"].get(rulebook.norm(lab[0]), "phone")
            if kind == "phone" and cur is not None and _PHONE_ONLY_RE.match(lab[1].strip()):
                cur["phone"] = lab[1].strip()
            else:
                removed.add(kind)
            continue
        if lab and cur is not None:
            key = rulebook.norm(lab[0])
            if key in ("chuc vu", "chuc danh", "vi tri", "position", "title"):
                cur["title"] = lab[1] or None
                continue
            if key in ("cong ty", "don vi", "noi lam viec", "company", "organization"):
                cur["company"] = lab[1] or None
                continue
        if not it.bullet and cur is not None:
            txt = it.plain.strip()
            if _PHONE_ONLY_RE.match(txt) and not cur.get("phone"):
                cur["phone"] = txt
                continue
            if not it.first.bold:
                if rulebook.contains_any(txt, r["experience"]["role_words"]) and not cur.get("title"):
                    cur["title"] = txt
                    continue
                if rulebook.contains_any(txt, r["experience"]["company_words"]) and not cur.get("company"):
                    cur["company"] = txt
                    continue
                if cur.get("company") and not cur.get("title") and not cur.get("phone") and it.words <= 4:
                    cur["company"] = f"{cur['company']} {txt}"
                    continue
        if it.words > 30 or (it.words > 12 and not re.search(r" [–—|-] |,", it.plain)):
            continue
        raw_parts = [x for p in parts_of(it.plain) for x in re.split(r"\s*,\s*", p) if x]
        phone = next((x for x in raw_parts if _PHONE_ONLY_RE.match(x)), None)
        parts = [x for x in raw_parts if not _contactish(x)]
        if lab and rulebook.norm(lab[0]) in ("ho ten", "ho va ten", "name", "full name"):
            parts = [lab[1]]
        if not parts:
            continue
        comp = next((x for x in parts[1:] if rulebook.contains_any(x, r["experience"]["company_words"])), None)
        title = next((x for x in parts[1:] if x != comp), None)
        cur = {"name": parts[0], "title": title, "company": comp, "phone": phone}
        built.section["references"].append(cur)
    return built


# Dựng mục thẻ (kỹ năng, công cụ, phần mềm): tách danh sách ngắn theo dấu phẩy/chấm phẩy/gạch đứng
def build_tags(raw: RawSection, items: list[Item]) -> Built:
    """'Excel, Word; SAP | Misa' -> 4 thẻ. Ý dài (> 6 từ và có vế > 4 từ) giữ nguyên làm một thẻ."""
    tags = []
    for idx, it in enumerate(items):
        if idx == 0 and raw.key == "skills" and it.words <= 4:
            hit = rulebook.match_heading(it.plain)
            if hit and hit[0] == "skills":
                continue
        lab = label_of(it.plain)
        body = (lab[1] if lab and lab[1] else it.plain.rstrip(":")).strip()
        if not body:
            continue
        if it.plain.rstrip().endswith(":") and idx + 1 < len(items):
            continue                       # nhãn nhóm "Các kĩ năng khác:" -> các ý bên dưới mới là thẻ
        parts = [p.strip() for p in re.split(r"\s*[,;|•·]\s*", body) if p.strip()]
        # "Careful, detail-oriented, and highly focused": bỏ "and/và" thừa đầu vế cuối
        parts = [parts[0], *(re.sub(r"^(?:and|or|và|hoặc)\s+", "", p, flags=re.IGNORECASE) for p in parts[1:])] if parts else parts
        split_list = len(parts) > 1 and (len(body.split()) <= 6 or all(len(p.split()) <= 4 for p in parts))
        candidates = parts if split_list else [it.plain.rstrip(":").strip() if lab and lab[1] else body]
        for t in candidates:
            if t not in tags and re.search(r"\w", t):      # bỏ chấm đầu dòng lẻ OCR đọc thành một dòng riêng ("•")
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
    bullets = [b for t in _join_bare_years([it.text for it in items]) for b in _INLINE_DASH_RE.split(t)
               if not _BARE_DOMAIN_RE.match(b.replace("**", "")) and re.search(r"\w", b)]   # "•" lẻ: không phải ý
    return Built({"type": "bullets", "title": raw.title, "bullets": bullets})


# Dòng chỉ có năm / khoảng năm nằm riêng phía trên nội dung ("2025" rồi "Nhân viên ưu tú ...") -> nối vào dòng sau
def _join_bare_years(bullets: list[str]) -> list[str]:
    """Kết quả cùng dạng với CV ghi năm cùng dòng: "2025 Nhân viên ưu tú ...". Năm đứng cuối mục hoặc ngay trước
    một dòng năm khác thì giữ nguyên."""
    out: list[str] = []
    for text in bullets:
        if out and _BARE_YEAR_RE.match(out[-1].replace("**", "")) and not _BARE_YEAR_RE.match(text.replace("**", "")):
            out[-1] = f"{out[-1]} {text}"
        else:
            out.append(text)
    return out


# Dòng ngắn chính là tên một loại kỹ năng ("kỹ năng chuyên môn", "kĩ năng phần mềm", "Tin học") -> tên nhóm chắc chắn
def _skill_group_name(it: Item) -> bool:
    if it.bullet or it.words > 6:
        return False
    hit = rulebook.match_heading(it.plain.rstrip(" :"))
    return bool(hit and hit[0] in ("skills", "tools", "languages"))


# Tiêu đề thẻ: tiêu đề nhóm, dòng kết thúc bằng ':' ngắn trước đoạn nội dung, hoặc dòng đậm ngắn mà dòng sau không đậm
def _is_card_title(it: Item, nxt: Item | None) -> bool:
    if is_group_title(it, nxt):
        return True
    if it.plain.endswith(":") and it.words <= 8 and nxt is not None and not nxt.plain.endswith(":"):
        return True
    if nxt is not None and _skill_group_name(it):
        return True
    return not it.bullet and it.words <= 10 and it.first.bold and nxt is not None and not nxt.first.bold


_BARE_LINK_LABEL = re.compile(r"^(?:link\s+)?(?:github|gitlab|bitbucket|behance|dribbble|portfolio|demo|website)\s*:?$", re.IGNORECASE)


# Dựng mục thẻ năng lực: tiêu đề nhóm + các ý bên dưới
def build_cards(raw: RawSection, items: list[Item]) -> Built:
    cards: list[dict] = []
    skill_open = False
    last: Item | None = None                                # ý vừa thêm vào thẻ cuối (để biết dòng sau có nối tiếp không)
    for k, it in enumerate(items):
        if _BARE_LINK_LABEL.match(it.plain.strip()):
            continue
        nxt = items[k + 1] if k + 1 < len(items) else None
        lab = label_of(it.plain) if not it.bullet else None
        # Ngay sau tên nhóm kỹ năng chưa có ý nào, dòng "…:" (OCR đọc "." thành ":") là ý đầu của nhóm, không phải nhóm mới
        under_skill = bool(cards) and not cards[-1]["items"] and skill_open and not _skill_group_name(it)
        if _is_card_title(it, nxt) and not under_skill:
            title = group_title(it)
            if (cards and cards[-1]["title"] and not cards[-1]["items"] and it.plain.endswith(":")
                    and items[k - 1].first.bold and not it.first.bold):
                above = cards.pop()["title"]                   # "**Ngoại ngữ**" / "Tiếng Anh:": hai cấp của một nhóm
                title = above if rulebook.contains_any(above, [rulebook.norm(title)]) else f"{above} – {title}"
            cards.append({"title": title, "items": []})
            skill_open = _skill_group_name(it)
            last = None
        elif lab and lab[1] and not it.bullet and it.words <= 30 and not under_skill:
            cards.append({"title": lab[0], "items": [x.strip() for x in re.split(r"\s*[,;]\s*", lab[1]) if x.strip()]})
            last = None
        elif (last is not None and cards[-1]["items"] and not it.bullet and it.plain[:1].islower()
              and not cards[-1]["items"][-1].rstrip().endswith((".", ";", ":", "!", "?"))
              and (last.bullet or len(cards[-1]["items"][-1].split()) >= 3)
              and abs(it.first.x0 - last.lines[-1].x0) <= 3 and it.first.y0 >= last.lines[-1].y1 - 1):
            # dòng ngắt giữa câu trong ô thẻ (ô lưới không tự nối dòng): nối vào ý trước — chỉ khi ý trước có gạch đầu dòng
            # hoặc là câu (>= 3 từ), và dòng này nằm ngay dưới cùng lề; ô tên công cụ ("Git" | "npm") là các ý riêng
            cards[-1]["items"][-1] = f"{cards[-1]['items'][-1].rstrip()} {it.text.lstrip()}"
            last = replace(it, bullet=last.bullet)
        elif cards:
            cards[-1]["items"].append(it.text.rstrip(" :") if under_skill else it.text)
            last = it
        else:
            cards.append({"title": "", "items": [it.text]})
            last = it
    # Nhóm chỉ có tên, không có ý nào (CV để trống) -> bỏ khi mục còn nhóm khác có nội dung, tránh ô trống trên PDF
    keep = [c for c in cards if c["items"]] if any(c["items"] for c in cards) else [c for c in cards if c["title"]]
    return Built({"type": "cards", "title": raw.title, "cards": keep})


# Mục có cấu trúc "tiêu đề nhóm + gạch đầu dòng" không (để chọn dạng thẻ)
def has_groups(items: list[Item]) -> bool:
    groups = sum(1 for k, it in enumerate(items) if _is_card_title(it, items[k + 1] if k + 1 < len(items) else None))
    labeled = sum(1 for it in items if not it.bullet and (lab := label_of(it.plain)) and lab[1] and "," in lab[1])
    return groups >= 2 or labeled >= 2


# Ghi lý do không chắc (nếu có) thành cảnh báo cho cả mục
def _with_reason(b: Built, reason: str) -> Built:
    if reason:
        b.notes.insert(0, ("", reason))
    return b


# Kiểm tra xem bảng 2 cột có phù hợp cho mục học vấn không (có cột trái là bằng cấp/chuyên ngành/trường)
def _is_valid_education_table(rows: list[dict]) -> bool:
    if not rows or len(rows) < 2:
        return False
    # Cột phải chỉ toàn mốc thời gian ("Master of X ⇥ 2025 - Present"): danh sách văn bằng có ngày căn phải, không phải
    # bảng — ghép theo bảng sẽ kéo dòng trường của văn bằng trên xuống hàng dưới
    rights = [" ".join(t for t, _ in r["right"]).strip() for r in rows]
    if all(t and (p := dates.find_period(t)) and not t.replace(t[p.span[0]:p.span[1]], "").strip(" ()|-–") for t in rights):
        return False
    edu_words = rulebook.rules()["education"]
    # Ít nhất một hàng có từ khóa bằng cấp/chuyên ngành/trường ở cột trái
    for r in rows:
        left_text = " ".join(t for t, _ in r["left"]).lower()
        if any(rulebook.contains_any(left_text, edu_words[k]) for k in ("degree_words", "major_labels", "school_labels", "school_words")):
            return True
    return False


# Tỉ lệ từ (khác nhau) của mục gốc không còn xuất hiện trong các công việc đã tách: cao = tách sai, rơi nội dung
_SIMPLE_MODE_MISSING = 0.15


# Gom chữ của mọi ô trong danh sách công việc (công ty, chức danh, thời gian, dòng phụ, nhóm, vai trò con)
def _job_text(job: dict) -> str:
    parts = [job.get("company") or "", job.get("role") or "", job.get("period") or "", job.get("name") or ""]
    parts += [m.get("label") or "" for m in job.get("meta") or []] + [m["text"] for m in job.get("meta") or []]
    for g in job.get("groups") or []:
        parts += [g.get("title") or "", *g.get("bullets", [])]
    parts += [_job_text(sub) for sub in job.get("sub_roles") or []]
    return " ".join(parts)


# Dòng ngắn mở đầu bằng loại hình công ty ("Công ty Cổ phần X", "Tập đoàn Y"): tên công ty bị rơi vào gạch đầu dòng
def _starts_with_company(text: str, starts: list[str]) -> bool:
    toks = rulebook.tokens(text)
    if not toks or len(toks) > 16 or text.rstrip().endswith((".", ";", "!")):
        return False
    return any((k := rulebook.tokens(w)) and toks[:len(k)] == k for w in starts)


# Lý do coi kết quả tách công việc là không chắc ("" = dùng được): rơi nhiều chữ hoặc có việc không tên/không mốc
def _experience_unreliable(jobs: list[dict], items: list[Item]) -> str:
    """Từ 2 ký tự trở lên, bỏ dấu; so tập từ để không phạt việc chuẩn hoá ngày tháng hay gộp dòng."""
    source = {t for it in items for t in rulebook.tokens(it.plain) if len(t) >= 2}
    if len(source) < 8:
        return ""
    kept = {t for j in jobs for t in rulebook.tokens(_job_text(j))}
    missing = len(source - kept) / len(source)
    if missing > _SIMPLE_MODE_MISSING:
        return f"{round(missing * 100)}% nội dung chưa xếp được vào công việc nào"
    subs = [sub for j in jobs for sub in j.get("sub_roles") or []]
    if any(not (sub.get("name") or "").strip() for sub in subs):
        return "có vai trò con không tên (thường là một công việc khác bị gộp vào)"
    bullets = [b for j in [*jobs, *subs] for g in j.get("groups") or [] for b in g.get("bullets", [])]
    if any(_starts_with_company(b, rulebook.rules()["experience"]["bullet_company_starts"]) for b in bullets):
        return "có tên công ty nằm lẫn trong gạch đầu dòng"
    # thiếu tên công ty mà CÓ vị trí là bình thường (việc tự do, CV sinh viên chỉ ghi "2023-2025 | Gia sư")
    if any(not (j.get("company") or "").strip() and not (j.get("role") or "").strip() for j in jobs):
        return "có công việc không xác định được tên công ty lẫn vị trí"
    if len(jobs) >= 2 and any(j.get("period") for j in jobs) and any(not j.get("period") and not j.get("role") for j in jobs):
        return "có công việc không xác định được chức danh lẫn thời gian"
    return ""


# Vai trò con không tên thường là nội dung của mục khác (OCR mất tiêu đề) gộp vào một công việc: chỉ gộp các ý của nó
# về công việc đó và cảnh báo riêng công việc ấy, thay vì bỏ cấu trúc của cả mục (các công việc khác vẫn đúng)
def _fold_unnamed_sub_roles(b: Built) -> None:
    for j, job in enumerate(b.section["jobs"]):
        subs = job.get("sub_roles") or []
        if all((sub.get("name") or "").strip() for sub in subs):
            continue
        for sub in subs:
            if not (sub.get("name") or "").strip():
                job["groups"].extend(sub.get("groups") or [])
        job["sub_roles"] = [sub for sub in subs if (sub.get("name") or "").strip()]
        prefix = f"jobs[{j}].sub_roles"
        b.notes[:] = [(p, n) for p, n in b.notes if not p.startswith(prefix)]
        for p in [p for p in b.confidence if p.startswith(prefix)]:
            del b.confidence[p]
        for k in range(len(job["sub_roles"])):
            b.confidence[f"{prefix}[{k}]"] = 0.6
            b.notes.append((f"{prefix}[{k}]", "vị trí con được nhận theo dòng thời gian thụt vào — kiểm tra lại"))
        path = f"jobs[{j}]"
        b.confidence[path] = min(b.confidence.get(path, 0.9), 0.5)
        b.notes.append((path, "kiểm tra lại: có thể đã gộp nội dung của mục khác vào công việc này"))


# Dựng một mục: chọn type theo bảng từ khoá + nội dung, ghi lý do khi không chắc
def build_section(raw: RawSection, today: date, removed: set[str]) -> Built:
    """Trả Built với độ tin cậy "" (cả mục) và các cảnh báo (đường dẫn tương đối trong mục)."""
    raw_lines = _merge_skill_ratings(raw.lines) if raw.key in ("skills", "tools", "languages") else raw.lines
    table_rows = _parse_two_col_table(raw_lines) if raw.type in ("education", "tags", "bullets", "auto") else None
    if table_rows and raw.type == "education" and _is_valid_education_table(table_rows):
        return _with_reason(build_education_table(raw, table_rows, today), raw.reason)
    # Nếu không phải bảng học vấn hợp lệ -> fallback về parse dạng danh sách
    if table_rows and raw.type == "education":
        table_rows = None
    if table_rows and raw.type == "tags" and long_right(table_rows):
        cards = [
            {
                "title": " – ".join(t for t, _ in r["left"] if t).strip(),
                "items": [x for x in [" ".join(t for t, _ in r["right"] if t).strip()] if x],
            }
            for r in table_rows
        ]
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
    if table_rows and raw.type in ("bullets", "auto") and long_right(table_rows):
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

    grid = raw.type in ("bullets", "tags") or (raw.type == "auto" and not any(has_range(ln.text) for ln in raw_lines))
    join_upper = raw.key not in ("skills", "tools", "languages", "competencies")
    if raw.type == "experience":
        raw_lines = key_table_lines(raw_lines) or sub_column_lines(raw_lines) or join_split_ranges(raw_lines)
    items = logical_items(split_grid(raw_lines) if grid else raw_lines, join_upper=join_upper)
    typ, reason = raw.type, raw.reason
    if typ in ("experience", "auto"):
        b = build_experience(raw, items, today)
        if b and typ == "experience":
            _fold_unnamed_sub_roles(b)
        doubt = _experience_unreliable(b.section["jobs"], items) if b and typ == "experience" else ""
        if doubt:
            # Chế độ bóc đơn giản: giữ nguyên thứ tự dòng như CV gốc thay vì gán sai ô công ty/chức danh
            simple = build_bullets(raw, items)
            simple.confidence[""] = 0.4
            note = (f"chưa chắc cách tách từng công việc ({doubt}) — đã giữ nguyên các dòng theo thứ tự CV gốc "
                    "dạng gạch đầu dòng, đối chiếu tab CV gốc")
            simple.notes.append(("", note))
            return _with_reason(simple, reason)
        if b:
            b.confidence.setdefault("", raw.confidence if typ == "experience" else 0.65)
            if typ == "auto":
                has_period = any(j.get("period") for j in b.section["jobs"])
                msg = (
                    "mục có mốc thời gian nên được dựng dạng kinh nghiệm/dự án — kiểm tra lại"
                    if has_period
                    else "mục có tên công ty nên được dựng dạng kinh nghiệm/dự án — kiểm tra lại"
                )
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
        b = build_references(raw, _column_items(raw.lines) or items, removed)
    elif typ == "tags":
        # Nếu mục kỹ năng có cấu trúc "Tiêu đề: + đoạn mô tả" -> giữ dạng cards (thẻ nhóm), không hạ thành bullets
        if has_groups(items):
            b = build_cards(raw, items)
        else:
            # Nếu mục kỹ năng viết thành các câu mô tả dài (kể cả khi OCR mất dấu đầu dòng) -> dựng dạng bullets thay vì thẻ ngắn
            prose_bullets = (
                len(items) >= 2
                and any(it.words >= 8 for it in items)
                and (sum(it.words for it in items) / len(items)) >= 6
            )
            b = build_bullets(raw, items) if prose_bullets else build_tags(raw, items)
    elif typ == "text":
        b = build_bullets(raw, items) if items and sum(i.bullet for i in items) > len(items) / 2 else build_text(raw, items)
    elif has_groups(items):
        b = build_cards(raw, items)
    elif typ == "auto" and items and all(i.words <= 4 for i in items) and len(items) >= 4:
        b = build_tags(raw, items)
    else:
        b = build_bullets(raw, items)
    b.confidence.setdefault("", raw.confidence if typ != "auto" else min(raw.confidence, 0.65))
    return _with_reason(b, reason)

# Bộ dựng mục học vấn / chứng chỉ từ danh sách ý hoặc từ bảng 2 cột.
import re
from datetime import date

from infra.text_utils import tidy_inline
from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.content.items import Built, Item, cut_period, label_in, label_of
from services.extraction.rules.structure.sections import RawSection

# Dòng kết thúc bằng năm ("... 2024", "... (2024)")
_ENDS_YEAR = re.compile(r"(?:19|20)\d{2}\)?\s*$")
_EDU_NOTE_RE = re.compile(
    r"^(?:tot\s+nghiep\s+loai|loai\s+tot\s+nghiep|xep\s+loai|tot\s+nghiep|loai|xep\s+loai\s+tot\s+nghiep|"
    r"gpa|diem|hoc\s+bong|thanh\s+tich|giai\s+thuong|"
    r"hoan\s+thanh|honors?|awards?|scholarship|classification|grade|distinction|merit)\b",
    re.IGNORECASE,
)


# Dòng ghi đang học năm mấy ở trường nào ("Năm 2 ĐH X", "Sinh viên năm cuối Đại học Y")
_STUDYING = re.compile(r"^\s*(?:sinh\s+viên\s+)?năm\s+(?:\d|nhất|hai|ba|tư|cuối)\s+(?:đh|đại\s+học|cđ|cao\s+đẳng|trường|học\s+viện)\b",
                       re.IGNORECASE)
_PIPE_PAREN = re.compile(r"\s*\|\s*(?=\))|\|\s*(?=\()")         # "|( BẢO LƯU|)": gạch đứng sát ngoặc chỉ để trang trí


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


# Tách chuỗi học vấn theo tab/|/·; chỉ tách theo " - " khi không cắt ngang tên trường học
def _edu_parts(text: str) -> list[str]:
    edu = rulebook.rules()["education"]
    out: list[str] = []
    for chunk in re.split(r"\s*(?:\t+|\s\|\s|\||·|•)\s*", _PIPE_PAREN.sub("", text or "")):
        chunk = chunk.strip(" ,;:")
        if not chunk:
            continue
        sub = re.split(r"\s+[–—-]\s+", chunk)
        if (len(sub) >= 2 and rulebook.contains_any(sub[0], edu["school_words"])
                and not any(rulebook.contains_any(s, edu["degree_words"]) or _edu_label(s)
                            or _EDU_NOTE_RE.match(rulebook.norm(s)) for s in sub[1:])):
            out.append(chunk)
        else:
            out.extend(s.strip(" ,;:") for s in sub if s.strip(" ,;:"))
    return out


# Dựng một mục văn bằng từ các phần đã gom: (chữ, nhãn) + khoảng thời gian
def _edu_entry(pieces: list[tuple[str, tuple | None]], period: dates.Period | None) -> dict | None:
    """Tên bằng = phần đầu tiên là nhãn 'Bằng cấp:' có nội dung, hoặc chữ thường không chỉ là tên trường."""
    edu = rulebook.rules()["education"]
    major = next((lab for _, lab in pieces if lab and lab[0] == "major" and lab[2]), None)
    details = [lab[2] for _, lab in pieces if lab and lab[0] == "school" and lab[2]]
    notes: list[str] = []
    title = None
    for text, lab in pieces:
        if _EDU_NOTE_RE.match(rulebook.norm(text)):
            notes.append(text)
            continue
        if lab:
            if lab[0] == "degree" and lab[2] and title is None:
                title = lab[2]
            continue
        head, school = _split_at(re.sub(r"^\d{1,2}[.)]\s+", "", text))
        if _EDU_NOTE_RE.match(rulebook.norm(head)):
            notes.append(head)
            continue
        if title is None:
            parts = _edu_parts(head) or [head]
            deg = next((x for x in parts if rulebook.contains_any(x, edu["degree_words"])), None)
            not_school = next(
                (x for x in parts if not rulebook.contains_any(x, edu["school_words"]) and not _EDU_NOTE_RE.match(rulebook.norm(x))),
                None,
            )
            title = deg or not_school
            for x in parts:
                if x == title:
                    continue
                if _EDU_NOTE_RE.match(rulebook.norm(x)):
                    notes.append(x)
                else:
                    details.append(x)
        else:
            for x in (_edu_parts(head) or [head]):
                if _EDU_NOTE_RE.match(rulebook.norm(x)):
                    notes.append(x)
                else:
                    details.append(x)
        if school:
            details.append(school)
    if major:
        title = f"{title}, {major[1].lower()} {major[2]}" if title else major[2]
    if not title and details:
        title = details.pop(0)
    if not title:
        return None
    return {
        "title": tidy_inline(title),
        "detail": tidy_inline(" – ".join(d for d in details if d)) or None,
        "period": period.text if period else None,
        "note": tidy_inline(" – ".join(n for n in notes if n)) or None,
    }


# Học vấn dạng bảng "nội dung trước, ngày ở ô bên cạnh": ngày đứng riêng gắn vào văn bằng ngay trên
def _education_content_led(infos: list[tuple[Item, str, dates.Period | None]]) -> list[dict]:
    entries: list[dict] = []
    prev_x = None
    prev_mid = 0.0
    prev_raw = ""
    for it, rest, p in infos:
        if not rest.strip(" :"):
            if not p:
                continue
            if entries and entries[-1]["period"] is None:
                entries[-1]["period"] = p
            elif not (entries and entries[-1]["period"].text == p.text):
                entries.append({"pieces": [], "period": p, "bold": None})
            prev_raw = ""
            continue
        lab = _edu_label(rest)
        edu_rules = rulebook.rules()["education"]
        is_note = bool(_EDU_NOTE_RE.match(rulebook.norm(rest)))
        is_deg_cont = bool(
            entries
            and p is None
            and rulebook.contains_any(rest, edu_rules["degree_words"])
            and not any(rulebook.contains_any(pt, edu_rules["degree_words"]) for pt, _ in entries[-1]["pieces"])
        )
        is_hyphen_cont = bool(
            entries
            and entries[-1]["pieces"]
            and p is None
            and not it.bullet
            and prev_raw.rstrip().endswith(("-", "–", "—"))
            and not dates.find_period(prev_raw)
        )
        if is_hyphen_cont:
            prev_t, prev_lab = entries[-1]["pieces"][-1]
            entries[-1]["pieces"][-1] = (f"{prev_t.rstrip(' -–—')} - {rest}", prev_lab)
            prev_x, prev_mid = it.first.x0, (it.first.x0 + it.first.x1) / 2
            prev_raw = it.plain
            continue
        new = not entries or (
            bool(entries[-1]["pieces"]) and not lab and not is_note and not is_deg_cont and (
                it.bullet or it.first.bold
                # lùi lề trái = mục mới, trừ khối chữ căn giữa (tâm dòng thẳng nhau: logo trường + chuyên ngành)
                or (prev_x is not None and it.first.x0 < prev_x - 20
                    and abs((it.first.x0 + it.first.x1) / 2 - prev_mid) > 20)
                or (p is not None and entries[-1]["period"] is not None)
                # dòng chỉ-có-ngày ngay trước đã chốt mục ("Holmesglen Institute" sau "2017-2019")
                # — trừ dòng phụ thường dưới tên trường in đậm ("Điện Tử Viễn Thông" dưới "(2009 - 2012)")
                or (not prev_raw and entries[-1]["period"] is not None
                    and (it.first.bold == entries[-1].get("bold", it.first.bold)
                         or rulebook.contains_any(rest, [w for w in edu_rules["school_words"] + edu_rules["degree_words"]
                                                         if len(w) >= 5])))          # "vien" khớp cả "Viễn Thông"
            )
        )
        if new:
            entries.append({"pieces": [], "period": None, "bold": it.first.bold})
        entries[-1]["pieces"].append((rest, lab))
        if entries[-1].get("bold") is None:
            entries[-1]["bold"] = it.first.bold
        if p and entries[-1]["period"] is None:
            entries[-1]["period"] = p
        prev_x, prev_mid = it.first.x0, (it.first.x0 + it.first.x1) / 2
        prev_raw = it.plain
    return [e for e in (_edu_entry(x["pieces"], x["period"]) for x in entries) if e]


# Ghép các dòng trong một mục học vấn; nối liền khi dòng trước kết thúc bằng dấu gạch nối hoặc từ nối ("... and")
# của tên trường bị ngắt dòng
def _join_edu_group(group: list[Item]) -> str:
    edu = rulebook.rules()["education"]
    wrap_words = set(edu["wrap_end_words"])
    merged: list[str] = []
    for item in group:
        part = (item.first.text if len(item.lines) == 1 else item.plain).strip()
        if not part:
            continue
        last = rulebook.tokens(merged[-1])[-1:] if merged else []
        # "TRƯỜNG CAO ĐẲNG" chưa có tên riêng; dòng sau là tên (không phải trường/văn bằng khác)
        head_only = merged and any(rulebook.norm(merged[-1]).endswith(w) for w in edu["wrap_head_words"]) and not (
            rulebook.contains_any(part, edu["school_words"] + edu["degree_words"]))
        wrapped = merged and (merged[-1].rstrip().endswith(("-", "–", "—", "&", ",")) or (last and last[0] in wrap_words)
                              or head_only)
        if wrapped and not dates.find_period(merged[-1]):
            merged[-1] = f"{merged[-1].rstrip()} {part}"
        else:
            merged.append(part)
    return " | ".join(merged)


# Dòng "địa điểm, thời gian" ngay dưới dòng tên trường ('Bien Hoa, Dong nai, Sep 2015 - Oct 2019')
def _place_of_school(group: list[Item], rest: str) -> bool:
    """Mục đang mở chỉ có MỘT dòng tên trường; phần chữ còn lại (đã bỏ ngày) không có từ chỉ trường/văn bằng."""
    edu = rulebook.rules()["education"]
    return (len(group) == 1 and rulebook.contains_any(group[0].plain, edu["school_words"])
            and not rulebook.contains_any(rest, edu["school_words"] + edu["degree_words"]))


# Câu mô tả (phần lớn từ viết thường: "Studied in an English-speaking academic environment"), khác tên chứng chỉ
# viết hoa từng từ ("Fundamentals of Digital Marketing - Google")
def _sentence_like(text: str) -> bool:
    words = [w for w in text.split() if w[:1].isalpha()]
    return bool(words) and sum(w[:1].isupper() for w in words) <= 0.4 * len(words)


# Dựng mục học vấn: mỗi văn bằng một dòng (tên bằng – nơi cấp, năm, ghi chú thành tích nếu có)
def build_education(raw: RawSection, items: list[Item], today: date) -> Built:
    """Ý mới bắt đầu ở dòng có năm, gạch đầu dòng hoặc dòng đậm; dòng tiếp theo không có năm -> nối chi tiết."""
    infos = [(it, *_cut_dates(it.first.text if len(it.lines) == 1 else it.plain, today)) for it in items]
    # bảng "nội dung trước, ngày ở ô bên cạnh": dòng chỉ có ngày gắn vào văn bằng phía TRÊN nó, nên dòng chữ đầu tiên
    # phải đứng trước dòng chỉ-có-ngày đầu tiên (ngày đứng đầu mục = kiểu "ngày trước, nội dung sau")
    first = next((n for n, x in enumerate(infos) if x[1].strip(" :")), None)
    date_only = next((n for n, (_, r, p) in enumerate(infos) if not r.strip(" :") and p), None)
    if first is not None and infos[first][2] is None and date_only is not None and first < date_only:
        built = Built({"type": "education", "title": raw.title, "education": _education_content_led(infos)})
        for n, e in enumerate(built.section["education"]):
            if not e["period"]:
                built.confidence[f"education[{n}]"] = 0.65
        return built
    entries: list[list[Item]] = []
    # mục "Học vấn" thật (không phải "Chứng chỉ" / "Khoá học" dùng chung khoá education): gạch đầu dòng là mô tả
    degree_heading = not any(w in rulebook.norm(raw.title) for w in ("cert", "chung chi", "chung nhan", "licen",
                                                                       "khoa hoc", "course", "training", "dao tao"))
    notes: dict[int, list[str]] = {}                       # gạch đầu dòng thành tích dưới văn bằng (theo số thứ tự mục)
    edu = rulebook.rules()["education"]
    for it in items:
        # "Tốt nghiệp THPT 2018" / "Năm 2 ĐH X (bảo lưu)": đang học ở trường khác là một mục riêng
        if entries and not it.bullet and _STUDYING.match(it.plain):
            entries.append([it])
            continue
        it_period = dates.find_period(it.plain, today)
        # Gạch đầu dòng thành tích/hoạt động nằm DƯỚI một văn bằng có dòng đầu không gạch ("2021 - 2024" /
        # "Thanh Loc High School" / "• First place - English competition (2022)") là ghi chú của văn bằng đó
        if (entries and it.bullet and not entries[-1][0].bullet and not _edu_label(it.plain)
                and (_EDU_NOTE_RE.match(rulebook.norm(it.plain)) or rulebook.contains_any(it.plain, edu["note_words"])
                     # câu mô tả quá trình học ("• Studied in an English-speaking academic environment")
                     or (degree_heading and it.words >= 4 and not it_period and _sentence_like(it.plain)))
                and not rulebook.contains_any(it.plain, edu["school_words"] + edu["degree_words"])):
            notes.setdefault(len(entries) - 1, []).append(it.plain.strip())
            continue
        # mục Chứng chỉ: mỗi dòng ghi năm ở cuối là một chứng chỉ ("TOEIC 660 - 2024" / "MOS ... 2024")
        cert_row = (not degree_heading and entries and _ENDS_YEAR.search(it.plain)
                    and _ENDS_YEAR.search(entries[-1][-1].plain))
        if not entries or (it.bullet and not _edu_label(it.plain)) or it.first.bold or it_period or cert_row:
            if (
                entries and not it.bullet and not it_period
                and entries[-1][-1].plain.rstrip().endswith(("-", "–", "—"))
                and not dates.find_period(entries[-1][-1].plain, today)
            ):
                entries[-1].append(it)
                continue
            if (
                entries and not it.bullet and not it_period and len(entries[-1]) == 1
                and dates.find_period(entries[-1][0].plain, today)
                and not entries[-1][0].plain.strip(" 0123456789/–-")
            ):
                entries[-1].append(it)
                continue
            prev_has_period = bool(entries and any(dates.find_period(prev.plain, today) for prev in entries[-1]))
            rest_no_date = _cut_dates(it.first.text if len(it.lines) == 1 else it.plain, today)[0].strip(" :") if it_period else ""
            if (
                entries
                and not it.bullet
                and it_period
                and not prev_has_period
                and (not rest_no_date or label_of(rest_no_date) or _edu_label(rest_no_date)
                     or _place_of_school(entries[-1], rest_no_date)
                     or re.match(r"^[^\W\d][\w ]{0,24}:\s*\S", it.plain.strip()))      # "Completed: 2020"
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
                    or _EDU_NOTE_RE.match(rulebook.norm(it.plain))
                    or (
                        rulebook.contains_any(it.plain, rulebook.rules()["education"]["degree_words"])
                        # gạch đầu dòng ghi đủ bằng + trường ("• Bằng cử nhân Luật tại Đại học Luật"): mục riêng
                        and not (it.bullet and rulebook.contains_any(it.plain, edu["school_words"]))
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
        text = _join_edu_group(group)
        rest, p = cut_period(text, today)
        # nhãn của mốc vừa cắt ("Completed: 2020" -> còn "Completed:") không phải tên bằng/trường
        lab = re.search(r"([^|:]{1,25}):\s*$", text[:p.span[0]]) if p else None
        parts = [x for x in _edu_parts(rest) if not (lab and x == lab.group(1).strip())]
        if not parts:
            continue
        deg = next((x for x in parts if rulebook.contains_any(x, edu["degree_words"])), None)
        not_school = next(
            (x for x in parts if not rulebook.contains_any(x, edu["school_words"]) and not _edu_label(x) and not label_of(x)),
            None,
        )
        title = deg or not_school or parts[0]
        rest_parts = [x for x in parts if x != title]
        detail_parts = [x for x in rest_parts if not _EDU_NOTE_RE.match(rulebook.norm(x))]
        note_parts = [x for x in rest_parts if _EDU_NOTE_RE.match(rulebook.norm(x))]
        detail = " – ".join(detail_parts) or None
        note = "; ".join(x for x in [" – ".join(note_parts), *notes.get(n, [])] if x) or None
        built.section["education"].append({"title": title, "detail": detail, "period": p.text if p else None, "note": note})
        if not p:
            built.confidence[f"education[{len(built.section['education']) - 1}]"] = 0.65
    return built


# Dựng mục học vấn từ bảng 2 cột (cột trái: bằng cấp/chuyên ngành/trường; cột phải: mô tả)
def build_education_table(raw: RawSection, rows: list[dict], today: date) -> Built:
    edu_rules = rulebook.rules()["education"]
    entries: list[dict] = []
    confidence: dict[str, float] = {}
    for row in rows:
        left_parts = [t for t, _ in row["left"] if t]
        right_text = " ".join(t for t, _ in row["right"] if t).strip()
        combined = " | ".join(left_parts + ([right_text] if right_text else []))
        _, p = cut_period(combined, today)
        cleaned_left = [c for c in (_cut_dates(part, today)[0] for part in left_parts) if c]
        cleaned_right = _cut_dates(right_text, today)[0] if right_text else ""
        if not cleaned_left and not cleaned_right:
            continue
        deg = next((x for x in cleaned_left if rulebook.contains_any(x, edu_rules["degree_words"])), None)
        not_school = next((x for x in cleaned_left if not rulebook.contains_any(x, edu_rules["school_words"])), None)
        title = deg or not_school or (cleaned_left[0] if cleaned_left else cleaned_right)
        detail_parts = [x for x in cleaned_left if x != title]
        if cleaned_right and cleaned_right != title:
            detail_parts.append(cleaned_right)
        note_parts = [x for x in detail_parts if _EDU_NOTE_RE.match(rulebook.norm(x))]
        detail_parts = [x for x in detail_parts if not _EDU_NOTE_RE.match(rulebook.norm(x))]
        detail = tidy_inline(" – ".join(detail_parts)) or None
        note = tidy_inline(" – ".join(note_parts)) or None
        entries.append({"title": tidy_inline(title), "detail": detail, "period": p.text if p else None, "note": note})
        if not p:
            confidence[f"education[{len(entries) - 1}]"] = 0.65
    built = Built({"type": "education", "title": raw.title, "education": entries}, confidence=confidence)
    built.confidence.setdefault("", raw.confidence)
    return built


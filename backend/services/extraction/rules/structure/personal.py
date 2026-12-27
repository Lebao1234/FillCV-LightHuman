"""Giai đoạn lọc thông tin nhạy cảm + khối nhận diện (thay cho lớp "prompt" khi còn dùng AI).

- Tên, chức danh mục tiêu: dòng chữ to nhất trang 1 và dòng ngay sau.
- Dòng "Nhãn: nội dung" thuộc nhóm nhạy cảm (SĐT, email, địa chỉ, quê quán, hôn nhân, quốc tịch, CCCD...) -> BỎ,
  ghi TÊN LOẠI vào model_notes.removed (không ghi nội dung). Ngày sinh -> chỉ giữ năm. Lương mong muốn ->
  expected_salary (nguyên văn); lương hiện tại -> bỏ. Mong muốn (vị trí/nơi làm/hình thức) -> facts.
- Mọi chuỗi còn lại: cắt SĐT/email/link/mạng xã hội/ngày sinh đầy đủ (dùng chung mẫu với services/privacy/checks.py).
- Địa chỉ viết tự do trong đoạn văn: không xoá được chắc chắn -> chỉ CẢNH BÁO để người duyệt xem.
"""
import itertools
import re
from dataclasses import dataclass, field, replace

from infra.text_utils import collapse_letter_spacing
from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.common import patterns as tp
from services.extraction.rules.common.patterns import ADDRESS
from services.extraction.rules.common.rulebook import norm
from services.extraction.rules.reading.lines import Line, Span
from services.privacy import checks

GENDER_WORDS = {"nam": "Nam", "nu": "Nữ", "male": "Male", "female": "Female"}
NAME_SPLIT_SIZE_RATIO = 0.3   # họ tên IN HOA ngắt 2 dòng (đọc từ ảnh): hai dòng được lệch cỡ chữ tới 30%
_KIND_OF_CHECK = {"Số điện thoại": "phone", "Email": "email", "Đường link": "link", "Mạng xã hội": "social",
                  "Ngày sinh đầy đủ": "birth"}


# Kết quả khối nhận diện + những gì đã bỏ
@dataclass
class Identity:
    full_name: str | None = None
    name_conf: float = 0.0
    target_title: str | None = None
    title_conf: float = 0.0
    birth_year: int | None = None
    gender: str | None = None
    expected_salary: str | None = None
    facts: list[dict] = field(default_factory=list)
    removed: set[str] = field(default_factory=set)
    stats: list[dict] = field(default_factory=list)       # hàng ô số liệu có sẵn trong CV (source="original")
    intro: list[Line] = field(default_factory=list)       # đoạn văn dài ở đầu CV không có tiêu đề
    leftover: int = 0                                      # số dòng đầu CV chưa xếp được vào đâu
    used: set[int] = field(default_factory=set)            # id() các dòng đã dùng (tên, chức danh, nhãn)
    name_ids: set[int] = field(default_factory=set)        # id() các dòng chứa họ tên đã ghép (để che khi gửi AI)
    contacts: dict[str, list[str]] = field(default_factory=dict)   # liên hệ bị cắt: loại -> các giá trị (chỉ dùng khi keep_contact)


# Loại nhãn: name | remove | birth | gender | salary | current_salary | wish | title | ignore | None
def label_kind(label: str) -> str | None:
    """Tra nhãn (bỏ dấu, hạ chữ) trong bảng [labels]. Nhãn song ngữ 'Giới tính/ Sex' -> thử từng phần."""
    lab = rulebook.rules()["labels"]
    kinds = ("name", "birth", "gender", "current_salary", "salary", "title", "wish", "remove", "ignore")
    for part in [label] + [p for p in tp.SLASH_SPLIT.split(label or "") if p.strip()]:
        for kind in kinds:
            if rulebook.in_list(part, lab[kind]):
                return kind
    return None


# Cụm từ không thể là họ tên người (tiêu đề văn bằng, CV, hồ sơ, cơ sở giáo dục)
NOT_NAME_PHRASES = {
    "curriculum vitae", "resume", "cv", "profile", "thong tin", "ho so",
    "bachelor of", "master of", "doctor of", "associate of", "bachelor",
    "cu nhan", "thac si", "tien si", "ky su", "bang tot nghiep",
    "chung chi", "certificate", "diploma", "ho so ung vien", "thong tin ung vien",
    "university", "college", "institute", "academy", "dai hoc", "hoc vien",
    "nhan vien", "chuyen vien", "truong phong", "pho phong", "giam doc", "pho giam doc",
    "truong nhom", "trinh duoc vien", "ke toan", "thuc tap sinh", "cong tac vien",
    "tro ly", "thu ky", "sale", "sales", "marketing", "developer", "engineer",
    "manager", "director", "specialist", "advisor", "consultant", "coordinator",
    "accountant", "assistant", "executive", "officer", "analyst", "designer",
    "intern", "leader", "supervisor", "staff",
}


# Họ tên trông hợp lệ: 2–7 từ, chỉ chữ cái (cho phép tên tiếng Anh trong ngoặc hoặc dấu nối, loại trừ tiêu đề/văn bằng)
def _namelike(text: str) -> bool:
    clean = tp.NAME_BRACKETS.sub(" ", text).strip()
    words = clean.split()
    if not (2 <= len(words) <= 7):
        return False
    # Loại tên trong ngoặc đơn: "(Nguyễn Văn A)" hoặc "Nguyễn Văn A (English Name)" -> không phải họ tên chính
    if "(" in text and ")" in text:
        return False
    norm_text = rulebook.norm(text)
    if norm_text in ("tu kinh doanh", "freelance", "freelancer", "kinh nghiem"):
        return False
    if any(norm_text == bad or norm_text.startswith(bad + " ") or f" {bad} " in f" {norm_text} " for bad in NOT_NAME_PHRASES):
        return False
    if label_kind(text) is not None:
        return False
    if rulebook.contains_any(text, rulebook.rules()["experience"]["company_words"]):
        return False
    # họ tên viết hoa đầu mỗi chữ; câu văn ("Passionate about continuous learning...") thì phần lớn chữ thường
    if sum(not w[:1].isupper() for w in words) > 1:
        return False
    return all(tp.NAME_WORD.fullmatch(w) for w in words)


# Bỏ nửa chữ Hán/chữ không phải Latin sau "/" ("BÙI VĂN A / 裴文胜", "Giáo viên / 中文教师")
def _drop_cjk_half(text: str) -> str:
    return re.sub(r"\s*/\s*[^/A-Za-zÀ-ỹ0-9]*[\u2e80-\u9fff\uac00-\ud7af][^/A-Za-zÀ-ỹ]*$", "", text)


# Chữ đủ 3 chữ cái trở lên và viết hoa toàn bộ
def _all_upper(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and all(c.isupper() for c in letters)


# Tách phần bên trái của dòng có tab (tên/chức danh nằm ngang hàng với khối liên hệ bên phải)
def _left_tab_view(line: Line) -> tuple[str, float, bool, bool]:
    """Trả (chữ vế trái, cỡ chữ vế trái, đậm, viết hoa toàn bộ)."""
    if "\t" not in line.text:
        text = _drop_cjk_half(line.text.strip())
        return text, line.size, line.bold, line.upper or (text != line.text.strip() and _all_upper(text))
    left_text = _drop_cjk_half(line.text.split("\t", 1)[0].strip())
    left_spans = []
    for sp in line.spans:
        if sp.text == "\t":
            break
        left_spans.append(sp)
    parts = [sp for sp in left_spans if sp.text.strip()]
    bold = bool(parts) and all(sp.bold for sp in parts) if parts else line.bold
    letters = [c for c in left_text if c.isalpha()]
    upper = len(letters) >= 3 and all(c.isupper() for c in letters)
    return left_text, line.size, bold, upper


# Tách phần bên PHẢI của dòng có tab (dùng cho CV 2 cột: tên ở cột phải)
def _right_tab_view(line: Line) -> tuple[str, float, bool, bool] | None:
    """Trả (chữ vế phải, cỡ chữ, đậm, viết hoa toàn bộ) hoặc None nếu không có tab/phần phải rỗng."""
    if "\t" not in line.text:
        return None
    parts_text = line.text.split("\t")
    if len(parts_text) < 2:
        return None
    right_text = _drop_cjk_half(parts_text[1].strip())
    if not right_text:
        return None
    # Tìm spans sau tab
    right_spans = []
    past_tab = False
    for sp in line.spans:
        if sp.text == "\t":
            past_tab = True
            continue
        if past_tab:
            right_spans.append(sp)
    right_parts = [sp for sp in right_spans if sp.text.strip()]
    bold = bool(right_parts) and all(sp.bold for sp in right_parts) if right_parts else line.bold
    letters = [c for c in right_text if c.isalpha()]
    upper = len(letters) >= 3 and all(c.isupper() for c in letters)
    return right_text, line.size, bold, upper


# Vế sau tab chỉ là vài ký tự rác OCR đọc từ hình trang trí cạnh họ tên ("HỒ THỊ⇥"Ti") -> coi như dòng không có tab
def _junk_tab(text: str) -> bool:
    if "\t" not in text:
        return False
    rest = text.split("\t", 1)[1]
    return sum(c.isalpha() for c in rest) <= 3 and not any(c.isdigit() for c in rest)


# Đánh dấu đã dùng phần vế trái của dòng (giữ lại phần bên phải dấu tab để strip_personal lọc tiếp SĐT/email)
def _consume_left_segment(line: Line, ident: Identity) -> None:
    if "\t" not in line.text:
        ident.used.add(id(line))
        return
    rest = line.text.split("\t", 1)[1].strip()
    if not rest or _junk_tab(line.text):
        ident.used.add(id(line))
        return
    line.text = rest
    tab_idx = next((idx for idx, sp in enumerate(line.spans) if sp.text == "\t"), None)
    if tab_idx is not None:
        line.spans = line.spans[tab_idx + 1:]
    else:
        line.spans = [Span(rest, line.bold, line.italic)]


# Nửa sau của họ tên IN HOA ngắt 2 dòng đọc từ ảnh ("ĐOÀN THỊ" / "KHÁNH HUYỀN"): OCR đo cỡ chữ theo hộp chữ nên hai
# dòng lệch nhau tới ~20%. Chỉ nhận khi cả hai đều ngắn (dòng đầu <= 3 từ, dòng sau <= 2 từ) và dòng sau không phải
# chức danh — để "NGUYỄN VĂN A" + "KẾ TOÁN TRƯỞNG" không bị ghép thành họ tên
def _upper_name_tail(head: str, head_upper: bool, tail: str, tail_size: float, tail_upper: bool, size: float) -> bool:
    if not (head_upper and tail_upper) or abs(tail_size - size) > NAME_SPLIT_SIZE_RATIO * size:
        return False
    if len(head.split()) > 3 or len(tail.split()) > 2:
        return False
    exp = rulebook.rules()["experience"]
    return not rulebook.contains_any(tail, exp["role_words"] + exp["company_words"])


# Dòng nằm ở phần đầu CV (trên tiêu đề mục đầu tiên của cùng cột/trang), hoặc chữ to hẳn thân bài. Họ tên đọc không ra
# (font trang trí) thì thà để trống còn hơn lấy tên tổ chức/người tham chiếu nằm giữa mục Kinh nghiệm làm họ tên.
def _in_header(line: Line, size: float, lines: list[Line], body: float) -> bool:
    if size >= body * 1.5:
        return True
    tops = [l.y0 for l in lines
            if l.page == line.page and (l.col == line.col or line.col == -1 or l.col == -1)
            and len(l.text.split("\t")[0].split()) <= 6 and rulebook.match_heading(l.text.split("\t")[0])]
    return not tops or line.y0 < min(tops)


# Chỉ số các dòng ứng viên chức danh dưới họ tên: dòng nằm dưới họ tên theo chiều ngang (CV 3 cột: dòng kế tiếp trong
# danh sách có thể là cột trái), cộng ô chữ cùng hàng với dòng liên hệ ở đó (hàng nút "chức danh | SĐT | email", ô
# chức danh có thể nằm ở cột trái nên đứng trước họ tên trong thứ tự đọc)
def _lines_below_name(lines: list[Line], last_idx: int, name_line: Line) -> list[int]:
    rest = range(last_idx + 1, len(lines))
    under = [k for k in rest if lines[k].x0 < name_line.x1 and lines[k].x1 > name_line.x0]
    contact = [lines[k] for k in sorted(under, key=lambda k: (lines[k].page, lines[k].y0))[:3]
               if checks.scan_text(lines[k].text)]
    beside = [k for k in range(len(lines)) if k not in under and k != last_idx and any(
        c.page == lines[k].page and abs((c.y0 + c.y1) / 2 - (lines[k].y0 + lines[k].y1) / 2) < c.size * 0.7
        for c in contact)]
    return sorted(under + beside, key=lambda k: (lines[k].page, lines[k].y0))[:5]


LABEL_ROWS_MIN = 2            # từ 2 dòng "nhãn giá trị" không dấu ':' trở lên mới coi là bảng thông tin cá nhân


# Bảng thông tin cá nhân không có dấu ':' ("Họ và tên  Lê Văn A" / "Ngày sinh  03/1993"): thêm ':' sau nhãn đã biết để
# các bước tìm họ tên và lọc thông tin nhận ra như "Họ và tên: Lê Văn A". SỬA TẠI CHỖ các dòng của khối cá nhân
def add_label_colons(lines: list[Line]) -> None:
    rows: list[tuple[Line, str]] = []
    for ln in lines:
        words = ln.text.split()
        if ":" in ln.text or len(words) < 2 or rulebook.match_heading(ln.text):
            continue
        # nhãn một từ ("Email", "SĐT") chỉ nhận khi đứng riêng một ô, tránh cắt nhầm câu thường
        cell = len(ln.text.split("\t")[0].split()) if "\t" in ln.text else 0
        n = next((k for k in range(min(6, len(words) - 1), 0, -1) if (k >= 2 or k == cell)
                  and label_kind(" ".join(words[:k])) in ("name", "birth", "gender", "remove")), None)
        # hàng nhiều cặp "nhãn⇥giá trị⇥nhãn⇥giá trị" đã có bước tách ô riêng (_segments)
        if n and not any(label_kind(c) for c in ln.text.split("\t")[1:]):
            # "Name⇥Nguyen Van A": tên ở ô riêng đã nhận được theo cỡ chữ (kèm chức danh bên dưới) -> chỉ đếm, không sửa
            keep = n == cell and label_kind(" ".join(words[:n])) == "name"
            rows.append((ln, ln.text if keep else f"{' '.join(words[:n])}: {' '.join(words[n:])}"))
    if len(rows) >= LABEL_ROWS_MIN:
        for ln, text in rows:
            if text != ln.text:
                ln.text, ln.spans = text, [Span(text, ln.bold, ln.italic)]


# Kiểu chữ (cỡ, đậm) dùng cho ít nhất 2 tiêu đề mục đã biết: dòng cùng kiểu là tiêu đề, không phải chức danh
def _heading_styles(lines: list[Line]) -> set[tuple[int, bool]]:
    seen = [(round(l.size), l.bold) for l in lines if not l.bullet and "\t" not in l.text and rulebook.match_heading(l.text)]
    return {s for s in seen if seen.count(s) >= 2}


# Tìm họ tên (chữ to nhất trang 1, hỗ trợ ghép 2 dòng ngắt) và chức danh mục tiêu (dòng ngắn ngay sau tên)
def find_name_and_title(lines: list[Line], body: float, ident: Identity) -> None:
    """Viết hoa toàn bộ -> đổi về dạng 'Nguyễn Văn A' (schema yêu cầu viết hoa đầu chữ). CV ghi họ tên bằng nhãn
    ('Họ và tên: ...') -> lấy theo nhãn, chức danh lấy từ nhãn 'Vị trí/Chức danh' ở giai đoạn lọc."""
    for l in lines:
        if l.page != 0:
            continue
        for seg in _segments(l):
            lab = tp.label_of(seg.text)
            value = re.sub(r"\s+", " ", lab[1]).strip() if lab else ""
            if lab and label_kind(lab[0]) == "name":
                name_val = value if _namelike(value) else next(
                    (p.strip() for p in tp.SLASH_SPLIT.split(value) if _namelike(p.strip())), ""
                )
                if name_val:
                    ident.full_name = tp.name_case(name_val)
                    ident.name_conf = 0.9
                    ident.name_ids.add(id(l))
                    if "\t" not in l.text:
                        ident.used.add(id(l))
                    else:
                        _consume_left_segment(l, ident)
                    return

    # Tìm các ứng viên họ tên: dòng đơn (vế trái OR vế phải trước tab) hoặc cụm dòng ngắt liền nhau cùng cỡ chữ to
    # Candidate: (index, [lines], font_size, is_bold, is_upper, side)  -- side: "left" | "right"
    cands: list[tuple[int, list[Line], float, bool, bool, str]] = []
    for i, l in enumerate(lines):
        if l.page != 0 or l.bullet:
            continue
        # Kiểm tra vế trái
        t_left, sz, is_bold, is_upper = _left_tab_view(l)
        if t_left and not rulebook.match_heading(t_left) and not tp.label_of(t_left) and _namelike(t_left):
            cands.append((i, [l], sz, is_bold, is_upper, "left"))
        # Kiểm tra vế phải (CV 2 cột: tên ở cột phải)
        right_view = _right_tab_view(l)
        if right_view:
            t_right, _, right_bold, right_upper = right_view
            if not rulebook.match_heading(t_right) and not tp.label_of(t_right) and _namelike(t_right):
                cands.append((i, [l], sz, right_bold, right_upper, "right"))
        # Thử ghép với dòng tiếp theo nếu tên bị ngắt 2 dòng (vd: 'CAO QUANG' ... 'TOÀN')
        # Chỉ ghép khi KHÔNG có tab (tab tách cột, không tách dòng tên)
        if "\t" in l.text and not _junk_tab(l.text):
            continue
        group = [l]
        t_curr = t_left
        for j in range(i + 1, min(i + 3, len(lines))):
            nxt = lines[j]
            nxt_t, nxt_sz, nxt_bold, nxt_upper = _left_tab_view(nxt)
            if (nxt.page == 0 and not nxt.bullet and not rulebook.match_heading(nxt_t)
                    and not tp.label_of(nxt_t)
                    and (abs(nxt_sz - sz) <= 1.5 or _upper_name_tail(t_curr, is_upper, nxt_t, nxt_sz, nxt_upper, sz))
                    and nxt_bold == is_bold and nxt.y0 >= lines[j - 1].y0
                    and nxt.y0 - lines[j - 1].y1 <= sz * 1.5):
                t_curr = f"{t_curr} {nxt_t}"
                group.append(nxt)
                if _namelike(t_curr):
                    # họ tên IN HOA 2 dòng: cỡ của cụm = dòng to nhất, để nửa sau to hơn ("HỒ THỊ" / "THANH TÂM")
                    # đứng riêng không thắng cả cụm; dòng thường giữ cỡ dòng đầu
                    both_upper = is_upper and nxt_upper
                    cands.append((i, list(group), max(sz, nxt_sz) if both_upper else sz, is_bold, both_upper, "left"))
                if "\t" in nxt.text and not _junk_tab(nxt.text):
                    break
            else:
                break

    cands = [c for c in cands if _in_header(c[1][0], c[2], lines, body)]
    if not cands:
        return

    # Ưu tiên ứng viên có cỡ chữ to nhất, in đậm, nhiều dòng hơn (nếu cùng cỡ chữ), và ở trên cao hơn
    i, group, win_sz, _, win_upper, win_side = max(cands, key=lambda c: (c[2], c[3], len(c[1]), -c[1][0].y0))
    # Trích text từ vế thắng (left/right) cho từng dòng trong group
    def _extract_side_text(line: Line, side: str) -> str:
        if side == "right":
            rv = _right_tab_view(line)
            return rv[0] if rv else ""
        return _left_tab_view(line)[0]

    text = re.sub(r"\s+", " ", " ".join(_extract_side_text(l, win_side) for l in group)).strip()
    ident.full_name = text.title() if win_upper else text
    ident.name_conf = 0.9 if win_sz >= body * 1.3 else 0.6
    for l in group:
        # Nếu là cột phải hoặc dòng không có tab/cột phải rỗng, giữ id(l) trong name_ids để che khi gửi AI
        if win_side == "right" or "\t" not in l.text or not l.text.split("\t", 1)[1].strip() or _junk_tab(l.text):
            ident.name_ids.add(id(l))
        _consume_left_segment(l, ident)

    # Tìm chức danh mục tiêu ở dòng ngay sau họ tên (bỏ qua các dòng liên hệ xen kẽ theo y0 ở cột bên phải)
    last_name_idx = i + len(group) - 1
    last_name_line = group[-1]
    below = _lines_below_name(lines, last_name_idx, last_name_line)
    head_styles = _heading_styles(lines)
    role_words = rulebook.rules()["experience"]["role_words"]
    for idx in below:
        nxt = lines[idx]
        if nxt.page != 0 or nxt.y0 - last_name_line.y1 > max(win_sz * 3.0, 45.0):
            break
        t, nxt_sz, nxt_bold, nxt_upper = _left_tab_view(nxt)
        if not t:
            continue
        if rulebook.match_heading(t):
            break
        if (nxt.bold and nxt_sz >= body * 1.3 and (round(nxt_sz), True) in head_styles
                and not rulebook.contains_any(t, role_words)):
            break                                             # tiêu đề mục lạ ("Đôi nét về bản thân"), không phải chức danh
        if (nxt.bullet or tp.label_of(t) or len(t.split()) > 20
                or checks.scan_text(t) or dates.find_period(t) or ADDRESS.search(t)):
            continue
        # Không để find_name_and_title ăn mất dòng đầu đoạn văn giới thiệu (Mục tiêu nghề nghiệp):
        # kiểm tra trước khi đánh dấu dòng đã dùng, nếu không dòng đó biến mất khỏi CV
        if _looks_like_prose_start(lines, idx, nxt, t, body):
            break
        title_parts = [t]
        _consume_left_segment(nxt, ident)
        # Chức danh bị ngắt 2 dòng cùng cột/cỡ chữ (vd: "Nhân Viên Chăm Sóc Khách" / "Hàng", hoặc nhiều vai trò ngăn bằng '/')
        if "\t" not in nxt.text and idx + 1 < len(lines):
            nxt2 = lines[idx + 1]
            t2, sz2, bold2, upper2 = _left_tab_view(nxt2)
            max_tail_words = 10 if t.rstrip().endswith(("/", "-", "–")) else 6
            if (nxt2.page == 0 and not nxt2.bullet and t2 and len(t2.split()) <= max_tail_words
                    and (abs(sz2 - nxt_sz) <= 1.0
                         # OCR đo chữ HOA không dấu ("DOANH") thấp hơn dòng HOA có dấu phía trên -> chấp nhận nếu thẳng lề
                         or (nxt_upper and upper2 and sz2 >= nxt_sz * 0.7 and abs(nxt2.x0 - nxt.x0) <= nxt_sz))
                    and bold2 == nxt_bold
                    and -nxt_sz * 0.3 <= nxt2.y0 - nxt.y1 <= nxt_sz * 1.3
                    and nxt2.col == nxt.col
                    and not rulebook.match_heading(t2) and not tp.label_of(t2)
                    and not checks.scan_text(t2) and not dates.find_period(t2) and not ADDRESS.search(t2)):
                title_parts.append(t2)
                nxt_upper = nxt_upper and upper2
                _consume_left_segment(nxt2, ident)

        full_t = collapse_letter_spacing(" ".join(title_parts))
        ident.target_title = full_t.title() if nxt_upper and len(full_t) > 3 else full_t
        ident.title_conf = 0.75
        break


# Bỏ khối chữ ký cuối mục ("Ứng viên" / "Người viết đơn" + họ tên): không phải nội dung của mục chứa nó (Kỹ năng...)
def strip_signature(lines: list[Line], full_name: str) -> list[Line]:
    """Chỉ xét 3 dòng cuối mục: dòng đúng bằng họ tên bị bỏ, kèm nhãn chữ ký ngay trên nó nếu có."""
    name = rulebook.norm(full_name or "")
    if not name or len(name.split()) < 2:
        return lines
    sig = set(rulebook.rules()["labels"]["signature"])
    for k in range(len(lines) - 1, max(len(lines) - 4, -1), -1):
        if rulebook.norm(lines[k].text.strip(" .,:()")) == name:
            start = k - 1 if k > 0 and rulebook.norm(lines[k - 1].text.strip(" .,:")) in sig else k
            return lines[:start] + lines[k + 1:]
    return lines


TOP_EDGE = 60   # điểm: dải đầu trang (A4 cao 842) nơi CV nhiều trang lặp lại tên/liên hệ


# Bỏ dòng do ngắt trang sinh ra: đầu trang 2+ nhắc lại họ tên/liên hệ ("Họ Tên · Chức danh · email · SĐT") và dòng
# "(tiếp theo)" báo công việc trang trước còn tiếp — để lại thì bộ luật coi là gạch đầu dòng chứa tên công ty
def strip_page_break_lines(lines: list[Line], full_name: str | None) -> list[Line]:
    """Chỉ xét dòng sát mép trên (y0 < TOP_EDGE điểm) từ trang thứ 2; dòng "(tiếp theo)" xét mọi nơi."""
    name = rulebook.norm(full_name or "")
    cont = set(rulebook.rules()["labels"].get("continued", []))

    # Dòng có phải phần nhắc lại đầu trang / ghi chú tiếp theo không
    def page_break(l: Line) -> bool:
        m = re.search(r"\(([^()]{1,20})\)\s*$", l.text)
        if m and rulebook.norm(m.group(1)).strip(" .'") in cont and len(l.text.split()) <= 10:
            return True
        if l.page < 1 or l.y0 > TOP_EDGE:
            return False
        if name and len(name.split()) >= 2 and name in rulebook.norm(l.text):
            return True
        rest = l.text
        for _kind, value in checks.scan_text(l.text):
            rest = rest.replace(value, "")
        return rest != l.text and not re.search(r"\w", rest)

    return [l for l in lines if not page_break(l)]


# Hàng ô số liệu có sẵn ở đầu CV: dòng >= 2 ô ngắn (đa số có số) + dòng ngay sau cùng số ô làm chú thích
def find_original_stats(pre: list[Line], ident: Identity) -> None:
    """'14 năm | 6+ năm | Thạc sĩ' + 'Kinh nghiệm | Quản lý | Học vấn' -> 3 ô source="original" (tối đa 4)."""
    for a, b in itertools.pairwise(pre):
        va = [c.strip() for c in a.text.split("\t") if c.strip()]
        lb = [c.strip() for c in b.text.split("\t") if c.strip()]
        # chú thích nằm NGAY dưới hàng số (không cách cả khối: "56 Tô | Tân Phú" ... "FACE BOOK | ZALO" là địa chỉ + nhãn mã QR)
        if (2 <= len(va) <= 6 and len(va) == len(lb) and all(len(v.split()) <= 3 for v in va)
                and b.page == a.page and b.y0 - a.y1 <= max(a.size, b.size) * 2.5
                and sum(any(ch.isdigit() for ch in v) for v in va) * 2 >= len(va)
                and all(len(x.split()) <= 9 for x in lb) and b.size <= a.size and not checks.scan_text(a.text)):
            ident.stats = [{"value": v, "label": l, "source": "original"} for v, l in zip(va, lb)][:4]
            ident.used.update({id(a), id(b)})
            return


# Tách dòng có nhiều cặp "Nhãn: nội dung" cách nhau bằng khoảng trống lớn/gạch đứng thành từng phần
def _segments(line: Line, personal: bool = True) -> list[Line]:
    """'Năm sinh: 1987 <tab> Giới tính: Nữ' -> 2 dòng ảo; dòng không có nhãn nào thì giữ nguyên.
    Ngoài khối cá nhân (`personal` False) chỉ tách vì nhãn nhạy cảm/liên hệ: nhãn "bỏ qua"/mong muốn ở đó vẫn được giữ,
    tách ra chỉ làm vỡ hàng bảng nhãn của mục ("Ngoại ngữ⇥Tiếng Việt · Tiếng Anh")."""
    parts = [p.strip() for p in tp.CELL_SPLIT.split(line.text) if p.strip()]
    kept_kinds = () if personal else ("wish", "title", "name", "ignore")

    # Ô mang nhãn cần xử lý ở bước lọc
    def labelled(p: str) -> bool:
        kind = ((lab := tp.label_of(p)) and label_kind(lab[0])) or label_kind(p.rstrip(":"))
        return bool(kind) and kind not in kept_kinds

    # tách khi có ô mang nhãn, hoặc có ô là thông tin liên hệ không nhãn (ô cạnh icon: "27/04/2001 <tab> fb ...")
    if len(parts) >= 2 and any(labelled(p) or _found(p) for p in parts):
        return [replace(line, text=p, spans=[Span(p, line.bold, line.italic)]) for p in parts]
    # Dòng có nhiều nhãn liên hệ ngăn bằng dấu chấm tròn •/· (vd: "Phone: 091... • Email: ... • Dia chi: ...")
    bullet_parts = [p.strip() for p in tp.DOT_SPLIT.split(line.text) if p.strip()]
    if len(bullet_parts) >= 2 and sum(bool(tp.label_of(p) or label_kind(p.rstrip(":"))) for p in bullet_parts) >= 2:
        return [replace(line, text=p, spans=[Span(p, line.bold, line.italic)]) for p in bullet_parts]
    return [line]


# Ghi nhận các mẩu liên hệ tìm thấy trong một chuỗi: loại đã ẩn, giá trị để giữ lại, năm sinh nếu có ngày sinh đầy đủ
def _note_found(text: str, found: list[tuple[str, str]], ident: Identity) -> None:
    kinds = [_KIND_OF_CHECK.get(k, "phone") for k, _ in found]
    ident.removed.update(kinds)
    for kind, (_, value) in zip(kinds, found):
        _capture(ident.contacts, kind, value)
    if "birth" in kinds and ident.birth_year is None:      # ngày sinh lẫn trong dòng liên hệ: chỉ giữ lại năm
        ident.birth_year = tp.birth_year(text)


# Nhãn liên hệ/địa chỉ/giấy tờ: ẩn khỏi hồ sơ, lưu giá trị để dùng khi người dùng chọn giữ liên hệ
def _on_remove(label: str, value: str, ident: Identity) -> None:
    kind = rulebook.rules()["_removed_index"].get(rulebook.norm(label), "address")
    ident.removed.add(kind)
    found = _found(value)
    if not found:
        _capture(ident.contacts, kind, value)
        return
    _note_found(value, found, ident)
    rest = tp.join_separators(_scrub(value, set()))        # phần chữ còn lại sau khi cắt SĐT/email/link
    if rest and tp.letter_count(rest) >= 3:
        _capture(ident.contacts, kind, rest)


# Nhãn "Ngày sinh": giữ năm sinh; có ngày/tháng (hoặc không đọc được năm) thì ghi là đã ẩn ngày sinh
def _on_birth(label: str, value: str, ident: Identity) -> None:
    year = tp.birth_year(value)
    if year:
        ident.birth_year = year
    if tp.has_day_month(value) or not year:
        ident.removed.add("birth")


# Nhãn "Giới tính": đổi về cách ghi chuẩn (Nam/Nữ/Male/Female), chữ lạ giữ nguyên
def _on_gender(label: str, value: str, ident: Identity) -> None:
    ident.gender = GENDER_WORDS.get(rulebook.norm(value), value or None)


# Nhãn "Lương mong muốn": giữ nguyên văn (chỉ dùng nội bộ, không vào PDF)
def _on_salary(label: str, value: str, ident: Identity) -> None:
    ident.expected_salary = value or ident.expected_salary


# Nhãn "Lương hiện tại": luôn ẩn
def _on_current_salary(label: str, value: str, ident: Identity) -> None:
    ident.removed.add("current_salary")


# Nhãn "Vị trí/Chức danh" ở khối cá nhân: làm chức danh mục tiêu; trong mục "Công việc mong muốn" còn vào dòng Mong muốn
def _on_title(value: str, ident: Identity, wish: list[str], desired: bool) -> None:
    value = tp.sentence_case(value)
    ident.target_title = ident.target_title or value or None
    if desired and value:
        wish.append(value)


# Nhãn mong muốn (nơi làm, hình thức...): gom vào dòng thông tin "Mong muốn"
def _on_wish(value: str, ident: Identity, wish: list[str], desired: bool) -> None:
    if value:
        wish.append(tp.sentence_case(value))


# Loại nhãn -> hàm xử lý. Nhóm đầu áp dụng ở mọi mục; nhóm sau chỉ ở khối thông tin cá nhân (allow_wish)
_ON_LABEL = {"remove": _on_remove, "birth": _on_birth, "gender": _on_gender, "salary": _on_salary,
             "current_salary": _on_current_salary}
_ON_PERSONAL_LABEL = {"title": _on_title, "wish": _on_wish}


# Xử lý một dòng "Nhãn: nội dung" thuộc nhóm thông tin cá nhân; trả True nếu đã dùng/bỏ dòng
def _apply_label(label: str, value: str, kind: str, ident: Identity, wish: list[str], allow_wish: bool,
                 desired: bool = False) -> bool:
    if kind == "ignore":
        return allow_wish
    if kind == "name":
        if allow_wish and _namelike(value) and not ident.full_name:
            ident.full_name, ident.name_conf = tp.name_case(value), 0.9
        return allow_wish
    if kind in _ON_LABEL:
        _ON_LABEL[kind](label, value, ident)
        return True
    if kind in _ON_PERSONAL_LABEL and allow_wish:
        _ON_PERSONAL_LABEL[kind](value, ident, wish, desired)
        return True
    return False


# Dòng có vẻ là mở đầu một đoạn văn bản thân bài (cỡ chữ thường, dài hoặc kết thúc bằng từ nối, dòng sau nối tiếp cùng lề)
def _looks_like_prose_start(lines: list[Line], idx: int, line: Line, text: str, body: float) -> bool:
    stripped = text.strip()
    words = stripped.split()
    ends_connector = bool(words and words[-1].lower().strip(",;:") in (
        "về", "và", "của", "trong", "cho", "để", "với", "tại", "từ", "đến", "trên", "như", "hoặc",
        "and", "or", "of", "in", "for", "to", "with", "at", "from", "by", "on", "the",
    ))
    # Dòng bắt đầu bằng chữ thường, kết thúc bằng dấu chấm như một câu dài, hoặc kết thúc bằng giới từ nối -> luôn là văn xuôi
    if stripped and stripped[0].islower():
        return True
    if ends_connector:
        return True
    if stripped.endswith(".") and len(words) >= 5:
        return True
    if "," in stripped and len(words) >= 7:
        return True
    if len(words) >= 10 and idx + 1 < len(lines):
        below = lines[idx + 1]                                    # câu dài còn tiếp ở dòng dưới bằng chữ thường
        if (below.page == line.page and below.col == line.col and below.text[:1].islower() and abs(below.x0 - line.x0) <= 15
                and 0 <= below.y0 - line.y0 <= line.size * 3):
            return True
    if line.size > body * 1.1 or line.bold:
        return False
    if len(words) < 7:
        return False
    if idx + 1 < len(lines):
        nxt2 = lines[idx + 1]
        if (nxt2.page == line.page and nxt2.col == line.col and not nxt2.bullet and not nxt2.bold
                and abs(nxt2.size - line.size) <= 0.5 and abs(nxt2.x0 - line.x0) <= 15
                and 0 <= nxt2.y0 - line.y1 <= line.size * 1.2):
            return True
    return ends_connector


# Dòng văn xuôi nhắc tên thành phố ("TP.HCM, có trải nghiệm thực tế trong lĩnh vực kinh"): không có số nhà,
# dài và phần lớn các từ viết thường — không phải địa chỉ
def _prose_not_address(text: str) -> bool:
    words = text.split()
    if re.search(r"\d", text) or len(words) < 8:
        return False
    return sum(1 for w in words if w[:1].islower()) >= len(words) * 0.7


# Kiểm tra một dòng ở khối đầu CV có thuộc đoạn văn giới thiệu (kể cả các dòng ngắt hàng < 12 từ bên dưới) không
def _is_intro_line(expanded: list[tuple[Line, bool, bool]], idx: int, line: Line, text: str, ident: Identity) -> bool:
    words = text.split()
    if line.bullet:
        # Đoạn giới thiệu mở bằng "•" và nhãn kiểu mục văn bản ("• Mục tiêu ngắn hạn: ...") vẫn là câu văn;
        # gạch đầu dòng thường (việc làm chưa nhận ra mục) thì không
        lab = tp.label_of(text)
        head = lab[0].split() if lab and len(words) >= 12 else []
        return any((hit := rulebook.match_heading(" ".join(head[:k]))) and hit[1] == "text"
                   for k in range(1, min(len(head), 3) + 1))
    if len(words) >= 12:
        return True
    if ident.intro:
        prev = ident.intro[-1]
        # Dòng cuối đoạn văn rộng cả trang có thể bị xếp vào cột trái (col -1 = toàn trang): vẫn là cùng đoạn
        same_col = line.col == prev.col or -1 in (line.col, prev.col)
        if (line.page == prev.page and same_col
                and -prev.size * 0.4 <= line.y0 - prev.y1 <= max(prev.size * 1.8, 24)
                and abs(line.x0 - prev.x0) <= 35 and not line.bold
                # 1 từ kết câu ("nghiệp.") vẫn là dòng cuối của đoạn nếu dòng trên chưa hết câu
                and (len(words) >= 2 or (text.endswith((".", "!", "?"))
                                         and not prev.text.rstrip().endswith((".", "!", "?", ":"))))):
            return True
    if len(words) >= 6 and any(w[:1].islower() for w in words[1:]):
        total_words = len(words)
        anchor = line
        for nxt_l, nxt_p, _ in expanded[idx + 1:]:
            if not nxt_p or nxt_l.bullet or nxt_l.bold:
                break
            if nxt_l.page != anchor.page or nxt_l.col != anchor.col:
                break
            if (nxt_l.y0 - anchor.y1 < -anchor.size * 0.4
                    or nxt_l.y0 - anchor.y1 > max(anchor.size * 1.8, 24)
                    or abs(nxt_l.x0 - line.x0) > 35):
                break
            nxt_t = nxt_l.text.replace("\t", " ").strip()
            if (_found(nxt_t) or (ADDRESS.search(nxt_t) and not _prose_not_address(nxt_t)) or tp.label_of(nxt_t) or rulebook.match_heading(nxt_t)):
                break
            total_words += len(nxt_t.split())
            anchor = nxt_l
            if total_words >= 14:
                return True
    return False


# Lọc khối thông tin cá nhân trên MỌI dòng: dòng nhạy cảm bị bỏ khỏi danh sách (trả danh sách dòng còn lại)
def strip_personal(lines: list[Line], personal_ids: set[int], ident: Identity,
                   desired_ids: frozenset[int] = frozenset()) -> list[Line]:
    """`personal_ids`: id() các dòng ở đầu CV / mục "Thông tin cá nhân" — ở đó còn nhận mong muốn, chức danh,
    giới tính viết trơn, địa chỉ không nhãn. Ở các mục khác chỉ bỏ dòng có nhãn nhạy cảm (an toàn trước).
    `desired_ids`: dòng của mục "Công việc mong muốn" (vị trí ở đó cũng đưa vào dòng Mong muốn)."""
    keep: list[Line] = []
    wish: list[str] = []
    pending: tuple[str, str, Line] | None = None                 # (loại, nhãn, dòng nhãn) chờ nội dung ở dòng sau
    expanded = [(seg, id(l) in personal_ids, id(l) in desired_ids) for l in lines if id(l) not in ident.used
                for seg in _segments(l, id(l) in personal_ids)]
    # Ghép email bị ngắt dòng tại dấu '@' hoặc '.' (vd "ten@gmail." + "com")
    merged_exp: list[tuple[Line, bool, bool]] = []
    idx_e = 0
    while idx_e < len(expanded):
        seg, p_flag, d_flag = expanded[idx_e]
        t_cur = seg.text.strip()
        if (idx_e + 1 < len(expanded) and "@" in t_cur and t_cur.endswith((".", "@"))
                and tp.EMAIL_TAIL.fullmatch(expanded[idx_e + 1][0].text.strip())):
            nxt_seg = expanded[idx_e + 1][0]
            seg = replace(seg, text=t_cur + nxt_seg.text.strip(), spans=seg.spans + nxt_seg.spans)
            idx_e += 2
        else:
            idx_e += 1
        merged_exp.append((seg, p_flag, d_flag))
    expanded = merged_exp
    for i, (l, personal, desired) in enumerate(expanded):
        text = l.text.replace("\t", " ").strip()
        has_next = i + 1 < len(expanded)
        if pending:                                               # dòng này là nội dung của nhãn đứng ở dòng trước
            kind, label, prev_l = pending
            pending = None
            rem_k = rulebook.rules()["_removed_index"].get(rulebook.norm(label), "") if kind == "remove" else ""
            # Cho phép cross-page: nhãn ở cuối trang, giá trị ở đầu trang sau (cùng cột, label gần đáy, value gần đầu)
            cross_page_ok = (
                l.page == prev_l.page + 1
                and l.col == prev_l.col
                and prev_l.y1 > prev_l.page * 792 - 80  # prev_l gần đáy trang (A4 ~792pt)
                and l.y0 < l.page * 792 + 80            # l gần đầu trang sau
            )
            bad_col_or_gap = (
                (l.page != prev_l.page and not cross_page_ok)
                or l.col != prev_l.col
                or (not cross_page_ok and l.y0 - prev_l.y1 > max(prev_l.size * 3.0, 45.0))
            )
            prose_for_contact = (
                kind == "birth" or rem_k in ("link", "phone", "email", "birth")
            ) and len(text.split()) >= 8 and not _found(text)
            is_next_label = bool(
                bad_col_or_gap
                or prose_for_contact
                or (lab_next := tp.label_of(text)) and label_kind(lab_next[0])
                or rulebook.match_heading(text)
                or (personal and label_kind(text) and len(text.split()) <= 5 and not l.bullet)
            )
            if not is_next_label and _apply_label(label, text, kind, ident, wish, personal, desired):
                continue
        lab = tp.label_of(text)
        if (not lab or not label_kind(lab[0])) and personal:
            # OCR hay đọc biểu tượng trước nhãn thành ký tự rác ("^1 Năm sinh: 1992", "Õ Địa chỉ: ...")
            m_icon = tp.ICON_PREFIX.match(text)
            if m_icon:
                cand = tp.label_of(m_icon.group(1))
                if cand and label_kind(cand[0]):
                    lab = cand
        if not lab and personal:
            # OCR đôi khi mất dấu ':' sau nhãn liên hệ ("Email chaunguyen19x@gmailcom")
            m_email = tp.EMAIL_NO_COLON.match(text)
            if m_email:
                lab = ("Email", m_email.group(1))
        if lab:
            kind = label_kind(lab[0])
            rem_k = rulebook.rules()["_removed_index"].get(rulebook.norm(lab[0]), "") if kind == "remove" else ""
            if kind and (kind not in ("wish", "title", "name", "ignore") or personal) and not (not personal and rem_k == "link"):
                if not lab[1] and has_next:                       # nhãn một dòng, nội dung ở dòng sau
                    pending = (kind, lab[0], l)
                else:
                    _apply_label(lab[0], lab[1], kind, ident, wish, personal, desired)
                continue
        elif personal and label_kind(text) and len(text.split()) <= 5 and has_next and not l.bullet:
            pending = (label_kind(text), text, l)                 # nhãn không có dấu ':' đứng riêng một dòng
            continue
        if personal and id(l) not in ident.used:
            if rulebook.norm(text) in GENDER_WORDS and ident.gender is None:
                ident.gender = GENDER_WORDS[rulebook.norm(text)]
                continue
            found = _found(text)
            if found:
                # ngày sinh đứng riêng cạnh icon (không nhãn) ở khối đầu CV: vẫn giữ lại năm sinh như ngày sinh có nhãn
                _note_found(text, found, ident)
                # Phần còn lại của dòng sau khi bỏ SĐT/email/link: kiểm tra địa chỉ đi kèm
                cleaned = tp.join_separators(tp.ADDRESS_LABEL.sub("", _scrub(text, set())))
                if cleaned and (ADDRESS.search(cleaned) or "," in cleaned) and tp.letter_count(cleaned) >= 3:
                    ident.removed.add("address")
                    _capture(ident.contacts, "address", cleaned)
                    _maybe_add_city_fact(cleaned, ident)
                continue                                          # dòng có SĐT/email/link/ngày sinh (và địa chỉ nếu dính chung)
            if ADDRESS.search(text) and (re.search(r"\d", text) or "," in text) and not _prose_not_address(text):
                ident.removed.add("address")
                _capture(ident.contacts, "address", text)
                _maybe_add_city_fact(text, ident)
                continue
            if _is_intro_line(expanded, i, l, text, ident):
                ident.intro.append(l)
            else:
                ident.leftover += 1
            continue
        keep.append(l)
    if wish:
        old = next((f for f in ident.facts if f["label"] == "Mong muốn"), None)
        values = (old["value"].split(" · ") if old else []) + wish
        if old:
            ident.facts.remove(old)
        ident.facts.append({"label": "Mong muốn", "value": " · ".join(dict.fromkeys(values))})
    return keep


# Thông tin liên hệ tìm thấy trong chuỗi (mẫu của checks.py), bỏ "đường link" chỉ là tên miền nằm trong email
def _found(text: str) -> list[tuple[str, str]]:
    found = checks.scan_text(text)
    emails = [v for k, v in found if k == "Email"]
    return [(k, v) for k, v in found if not (k == "Đường link" and any(v in e for e in emails))]


# Các nhãn liên hệ thường gặp (khi cắt PII xong chỉ còn nhãn -> xoá luôn dòng)
_EMPTY_LINK_LABELS = {
    "link github", "github link", "github", "gitlab link", "bitbucket link", "portfolio link",
    "website", "web", "url", "link", "link web", "link website",
    "backend", "back end", "front end", "frontend", "front-end", "back-end",
    "database", "db", "api", "api link", "swagger",
}

def _is_empty_link_label(text: str) -> bool:
    """Kiểm tra chuỗi sau khi cắt PII chỉ còn nhãn liên hệ rỗng (vd: 'Link Github:', 'BackEnd:', 'Website:')."""
    t = norm(text).strip()
    # Loại bỏ dấu ':' và khoảng trắng ở cuối
    t = t.rstrip(":").strip()
    return t in _EMPTY_LINK_LABELS


# Cắt SĐT/email/link/mạng xã hội/ngày sinh đầy đủ khỏi một chuỗi; ghi loại đã cắt vào `removed`
def _scrub(text: str, removed: set[str], allow_birth: bool = True, captured: dict[str, list[str]] | None = None,
           strip_links: bool = True) -> str:
    out = text
    had_contact = False
    for kind, value in _found(text):
        mapped = _KIND_OF_CHECK.get(kind, "phone")
        if kind == "Ngày sinh đầy đủ" and not allow_birth:
            continue
        if not strip_links and mapped in ("link", "social"):
            continue
        had_contact = True
        removed.add(mapped)
        if captured is not None:
            _capture(captured, mapped, value)
        out = out.replace(value, "")
    out = tp.tidy_after_cut(out)
    # Nếu trước có liên hệ, sau cắt chỉ còn nhãn rỗng -> trả chuỗi rỗng để caller xoá dòng
    if had_contact and _is_empty_link_label(out):
        return ""
    return out


# Cắt thông tin liên hệ khỏi MỌI chuỗi nội dung của hồ sơ (trừ lương và ghi chú); cảnh báo địa chỉ tự do
def scrub_cv(cv: dict, removed: set[str], captured: dict[str, list[str]] | None = None,
             keep_project_links: bool = False) -> list[tuple[str, str]]:
    """Trả cảnh báo [(đường dẫn, câu)] cho chuỗi có dạng địa chỉ (không tự xoá vì dễ xoá nhầm)."""
    notes: list[tuple[str, str]] = []

    def _is_project_section(sec: dict) -> bool:
        if sec.get("type") in ("experience", "education", "career_path", "cards"):
            return True
        hit = rulebook.match_heading(sec.get("title") or "")
        return bool(hit and hit[0] == "projects")

    def walk(node, path: str, key: str = "", in_projects: bool = False):
        if isinstance(node, dict):
            sec_projects = in_projects or (path.startswith("sections[") and _is_project_section(node))
            for k, v in list(node.items()):
                if path == "" and k in checks.SKIP_FIELDS:
                    continue
                node[k] = walk(v, f"{path}.{k}" if path else k, k, sec_projects)
            return node
        if isinstance(node, list):
            vals = [walk(v, f"{path}[{i}]", key, in_projects) for i, v in enumerate(node)]
            return [v for v in vals if v not in ("", None)] if all(isinstance(v, (str, type(None))) for v in vals) \
                else vals
        if isinstance(node, str):
            # Giữ SĐT của người tham chiếu/liên hệ (không coi là SĐT cá nhân của ứng viên)
            if key == "phone" and ".references[" in path:
                return node
            s = _scrub(node, removed, allow_birth=key not in ("period",), captured=captured,
                       strip_links=not (keep_project_links and in_projects))
            if key in ("bullets", "paragraphs", "tags", "items", "text") and (not in_projects or key == "items") and (
                    m := tp.HOME_ADDRESS.search(s)):
                removed.add("address")                            # địa chỉ nhà dính cùng dòng với nội dung khác
                if captured is not None:
                    _capture(captured, "address", m.group(0))
                s = tp.tidy_after_cut(s.replace(m.group(0), ""))
                notes.append((path, "đã bỏ địa chỉ nhà khỏi dòng này — kiểm tra phần chữ còn lại"))
            if ADDRESS.search(s) and re.search(r"\d", s) and key not in ("period", "company", "title", "detail"):
                notes.append((path, "có thể chứa địa chỉ — kiểm tra và xoá nếu là địa chỉ nhà"))
            return s
        return node

    walk(cv, "")
    return notes


# Loại liên hệ có thể giữ lại thành dòng thông tin, theo thứ tự hiển thị, kèm nhãn tiếng Việt / tiếng Anh
CONTACT_FACTS = (("phone", "Điện thoại", "Phone"), ("email", "Email", "Email"), ("address", "Địa chỉ", "Address"),
                 ("link", "Website", "Website"), ("social", "Mạng xã hội", "Social"))


_CONTACT_ICON_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\uFE0F]+")
_CITY_FROM_ADDRESS_RE = re.compile(
    r"\b(TP\.?\s*Hồ\s*Chí\s*Minh|TP\.?\s*HCM|Hồ\s*Chí\s*Minh|Hà\s*Nội|Đà\s*Nẵng|Hải\s*Phòng|Cần\s*Thơ|"
    r"Ho\s*Chi\s*Minh\s*City|Hanoi|Da\s*Nang)\b",
    re.IGNORECASE,
)


# Giữ lại tên thành phố từ dòng địa chỉ đã ẩn (theo SKILL.md 3.2: xoá số nhà/quận/phường, giữ thành phố làm việc)
def _maybe_add_city_fact(text: str, ident: Identity) -> None:
    m = _CITY_FROM_ADDRESS_RE.search(_CONTACT_ICON_RE.sub("", text or ""))
    if not m:
        return
    city = re.sub(r"\s+", " ", m.group(1)).strip()
    if not any(f.get("label") in ("Địa điểm", "Location") for f in ident.facts):
        ident.facts.append({"label": "Địa điểm", "value": city})


# Ghi một giá trị liên hệ đã cắt (bỏ trùng); chỉ nhận các loại trong CONTACT_FACTS
def _capture(store: dict[str, list[str]], kind: str, value: str) -> None:
    cleaned = _CONTACT_ICON_RE.sub("", value or "")
    value = re.sub(r"\s+", " ", cleaned).strip(tp.EDGE_CHARS)
    if kind == "address":
        value = tp.join_separators(value)
    if value and kind in {k for k, _, _ in CONTACT_FACTS} and value not in store.setdefault(kind, []):
        store[kind].append(value)


# Dựng các dòng thông tin liên hệ (nhãn + giá trị) từ liên hệ đã ghi; trả (danh sách dòng, các loại đã giữ)
def contact_facts(store: dict[str, list[str]], lang: str) -> tuple[list[dict], set[str]]:
    facts, kept = [], set()
    for kind, vi, en in CONTACT_FACTS:
        values = store.get(kind) or []
        if values:
            facts.append({"label": en if lang == "en" else vi, "value": " · ".join(values)})
            kept.add(kind)
    return facts, kept


# Tên hiển thị của các loại thông tin đã bỏ (model_notes.removed)
def removed_names(kinds: set[str]) -> list[str]:
    """Theo thứ tự cố định, tên lấy từ bảng [removed_names]."""
    names = rulebook.rules()["removed_names"]
    order = ["phone", "email", "social", "link", "address", "hometown", "birth", "marital", "nationality", "id",
             "body", "current_salary"]
    return [names[k] for k in order if k in kinds]

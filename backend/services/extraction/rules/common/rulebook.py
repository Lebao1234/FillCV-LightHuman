# Nạp bảng luật config/extraction_rules.toml (từ khoá không dấu) dùng chung cho mọi thư mục con của services/extraction/rules/.
"""Bảng từ khoá (config/extraction_rules.toml) + hàm chuẩn hoá chữ để so khớp.

So khớp luôn trên chữ đã bỏ dấu, hạ chữ, gọn khoảng trắng -> "KINH NGHIỆM LÀM VIỆC:" == "kinh nghiem lam viec".
"""
import hashlib
import re
import tomllib
from functools import lru_cache

from infra.settings import PROJECT_ROOT
from infra.text_utils import norm_match

RULES_FILE = PROJECT_ROOT / "config" / "extraction_rules.toml"


# Bỏ dấu tiếng Việt, hạ chữ, gộp khoảng trắng, bỏ dấu câu ở hai đầu (khai báo tập trung tại infra.text_utils)
def norm(text: str) -> str:
    """'  KINH NGHIỆM LÀM VIỆC: ' -> 'kinh nghiem lam viec'."""
    return norm_match(text)


# Đọc bảng từ khoá (cache; đổi file thì phải khởi động lại app)
@lru_cache(maxsize=1)
def rules() -> dict:
    """Nội dung config/extraction_rules.toml, đã dựng sẵn các bảng tra theo chữ chuẩn hoá."""
    data = tomllib.loads(RULES_FILE.read_text(encoding="utf-8"))
    heading_index = {}
    for key, h in data["headings"].items():
        for lang in ("vi", "en"):
            for w in h.get(lang, []):
                heading_index[norm(w)] = (key, h["type"], lang)
    data["_heading_index"] = heading_index
    # Bảng tra bỏ hết dấu cách: tiêu đề chữ giãn cách bị tách lẻ từng chữ ("Kỹ n ă n g", "Cô n g V iệc")
    data["_heading_compact"] = {k.replace(" ", ""): v for k, v in heading_index.items()}
    data["_heading_spelled"] = {k.replace(" ", ""): k for k in heading_index}
    data["_removed_index"] = {norm(w): kind for kind, ws in data["removed_kind"].items() for w in ws}
    return data


# Mã băm của bảng từ khoá -> ghép vào phiên bản bộ đọc (đổi luật là đổi phiên bản)
@lru_cache(maxsize=1)
def rules_hash() -> str:
    """8 ký tự đầu sha256 của file luật."""
    return hashlib.sha256(RULES_FILE.read_bytes()).hexdigest()[:8]


# Tra một tiêu đề mục: (khoá, loại, ngôn ngữ) hoặc None
def match_heading(text: str) -> tuple[str, str, str] | None:
    """Khớp nguyên dòng (sau chuẩn hoá); bỏ số thứ tự đầu dòng ('1.', 'II.', 'A)') và ghi chú ngoặc cuối."""
    cleaned = re.sub(r"^\s*[\ue000-\uf8ff\u2600-\u27bf\ufe0f\U0001f000-\U0001faff\U000f0000-\U0010ffff]+\s*", "", text or "")
    cleaned = re.sub(r"^\s*(?:[0-9]{1,2}|[ivxIVX]{1,4}|[a-zA-Z])[.)]\s+", "", cleaned)
    cleaned = re.sub(r"^\s*[0-9]{1,2}[.)](?=[^\W\d_])", "", cleaned)             # số dính liền chữ: "4.WORK EXPERIENCE"
    cleaned = re.sub(r"\s+(?:[^\w\s()]|[\u02b0-\u02ff]){1,2}\s*$", "", cleaned)       # ký hiệu rác OCR cuối dòng ("... làm việc ˆ")
    index = rules()["_heading_index"]

    def _lookup(raw: str) -> tuple[str, str, str] | None:
        key = norm(raw)
        return (
            index.get(key)
            or index.get(re.sub(r"\s*&\s*", " & ", key))
            or index.get(re.sub(r"\s*&\s*", " va ", key))
            or index.get(re.sub(r"\s*&\s*", " and ", key))
        )

    hit = _lookup(cleaned)
    if hit:
        return hit
    # Chữ giãn cách bị tách/gộp sai dấu cách ("Kỹ n ă n g", "Cô n g V iệc", "Kỹnăng"): so khớp sau khi bỏ hết dấu
    # cách — vẫn phải trùng NGUYÊN dòng với một tiêu đề nên không bắt nhầm câu thường
    compact = norm(cleaned).replace(" ", "")
    if compact and len(compact) <= 30:
        hit = rules()["_heading_compact"].get(compact)
        if hit:
            return hit
        fixed = _ocr_heading_chars(cleaned)
        if fixed:
            return rules()["_heading_compact"][_compact(fixed)]
    # Biểu tượng trước tiêu đề bị OCR đọc thành chữ rác ("fỂÖ._ KINH NGHIỆM LÀM VIỆC"): từ đầu ngắn có ký hiệu lạ,
    # phần sau viết HOA, >= 2 từ, trùng nguyên một tiêu đề
    m = re.match(r"^\s*(\S{1,6})\s+(.+)$", cleaned)
    if m and re.search(r"[^\w\s&()]", m.group(1)) and m.group(2).isupper() and len(m.group(2).split()) >= 2:
        hit = _lookup(m.group(2))
        if hit:
            return hit
    # Tiêu đề song ngữ Trung - Việt ("工作经验 (KINH NGHIỆM)", "技能 / KỸ NĂNG"): bỏ chữ Hán, tra phần còn lại
    no_cjk = re.sub(r"[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]+", " ", cleaned)
    if no_cjk != cleaned:
        rest = re.sub(r"^[\s/|\-–(]+|[\s/|\-–)]+$", "", no_cjk)
        hit = _lookup(rest) if rest else None
        if hit:
            return hit
    # Tiêu đề song ngữ "Employment history/ Kinh nghiệm làm việc": hai nửa cùng một mục -> lấy nửa tiếng Việt
    halves = [h for h in re.split(r"\s*/\s*", cleaned) if h.strip()]
    if len(halves) == 2 and all(hits := [_lookup(h) for h in halves]) and hits[0][0] == hits[1][0]:
        return next((h for h in hits if h[2] == "vi"), hits[0])
    without_paren = re.sub(r"\s*\([^)]{1,30}\)\s*$", "", cleaned).strip()
    if without_paren and without_paren != cleaned:
        return _lookup(without_paren)
    return None


# Tiêu đề đã biết có thêm từ đi kèm ("KỸ NĂNG BẢN THÂN") -> phần tiêu đề gốc đã khớp; không có thì None
def known_heading_part(text: str) -> str | None:
    """Chỉ dùng cho dòng có kiểu chữ tiêu đề: trong thân bài "mục tiêu của tôi" có thể là một cụm từ thường."""
    key, extra = norm(text), rules()["heading_extra"]
    cuts = [key.removesuffix(" " + w) for w in extra["after"]] + [key.removeprefix(w + " ") for w in extra["before"]]
    return next((c for c in cuts if c != key and c in rules()["_heading_index"]), None)


# Chữ chuẩn hoá bỏ hết dấu cách để so khớp tiêu đề giãn chữ
def _compact(text: str) -> str:
    return norm(text).replace(" ", "")


# Tiêu đề đọc từ ảnh (OCR): số "0" thay chữ "O" ("EDUCATI0N"); dòng chữ giãn cách còn dính thêm một chữ cái đầu do
# biểu tượng đứng trước ("FE D U C ATI 0 N"). Trả chữ đã sửa (bỏ dấu cách) khi trùng NGUYÊN dòng với một tiêu đề, không thì None
def _ocr_heading_chars(text: str) -> str | None:
    raw = text.replace(" ", "")
    if not raw or len(raw) > 30:
        return None
    chars = re.sub(r"(?<=[^\W\d_])0|0(?=[^\W\d_])", "o" if any(c.islower() for c in raw) else "O", raw)
    index = rules()["_heading_compact"]
    if chars != raw and _compact(chars) in index:
        return chars
    tokens = text.split()
    glued = len(tokens[0]) >= 2 and tokens[0][0].isalpha()      # "FE": chữ do biểu tượng dính liền chữ thật ("4 Kỹ" thì không)
    spaced = len(tokens) >= 4 and sum(len(t) <= 3 for t in tokens) * 3 >= len(tokens) * 2
    if glued and spaced and _compact(chars[1:]) in index:
        return chars[1:]
    return None


# Đặt lại dấu cách cho tiêu đề chữ giãn cách theo từ khoá đã khớp: "Cô n g V iệc" -> "Công Việc", "Kỹnăng" -> "Kỹ năng"
def respace_heading(text: str) -> str:
    """Giữ nguyên chữ (dấu, hoa/thường), chỉ sửa dấu cách; không khớp từ khoá nào khi bỏ dấu cách thì trả nguyên."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t or rules()["_heading_index"].get(norm(t)):
        return t
    chars = t.replace(" ", "")
    spelled = rules()["_heading_spelled"].get(_compact(t))
    if not spelled:
        chars = _ocr_heading_chars(t)                              # lỗi OCR: hiện tên tiêu đề đã sửa ("EDUCATION")
        if not chars:
            return t
        spelled = rules()["_heading_spelled"][_compact(chars)]
    out, pos = [], 0
    for ch in chars:
        base = norm(ch) if ch.isalnum() else ""
        if base and pos < len(spelled) and spelled[pos] == " ":
            out.append(" ")
            pos += 1
        out.append(ch)
        pos += len(base)
    return "".join(out)


# Chữ chuẩn hoá có nằm trong danh sách từ khoá không (khớp nguyên cụm)
def in_list(text: str, words: list[str]) -> bool:
    """norm(text) trùng hẳn một từ khoá trong `words`."""
    t = norm(text)
    return any(t == norm(w) for w in words)


# Tách chữ chuẩn hoá thành các từ (chữ/số)
def tokens(text: str) -> list[str]:
    """'Sr. Accountant (ABC)' -> ['sr', 'accountant', 'abc']."""
    return re.findall(r"[a-z0-9]+", norm(text))


# Chữ có CHỨA một từ khoá nào không (khớp theo nguyên từ, không khớp giữa từ)
def contains_any(text: str, words: list[str]) -> bool:
    """'Công ty CP ABC' chứa 'cong ty'; 'Có kinh nghiệm' KHÔNG chứa 'co phan'."""
    t = tokens(text)
    for w in words:
        k = tokens(w)
        if k and any(t[i:i + len(k)] == k for i in range(len(t) - len(k) + 1)):
            return True
    return False

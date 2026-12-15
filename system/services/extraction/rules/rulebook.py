# Gói services/extraction/rules/: bộ đọc CV dạng PDF theo luật (không AI, không mạng) — mỗi giai đoạn một module.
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
    without_paren = re.sub(r"\s*\([^)]{1,30}\)\s*$", "", cleaned).strip()
    if without_paren and without_paren != cleaned:
        return _lookup(without_paren)
    return None


# Đặt lại dấu cách cho tiêu đề chữ giãn cách theo từ khoá đã khớp: "Cô n g V iệc" -> "Công Việc", "Kỹnăng" -> "Kỹ năng"
def respace_heading(text: str) -> str:
    """Giữ nguyên chữ (dấu, hoa/thường), chỉ sửa dấu cách; không khớp từ khoá nào khi bỏ dấu cách thì trả nguyên."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t or rules()["_heading_index"].get(norm(t)):
        return t
    spelled = rules()["_heading_spelled"].get(norm(t).replace(" ", ""))
    if not spelled:
        return t
    out, pos = [], 0
    for ch in t.replace(" ", ""):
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

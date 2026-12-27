"""Tiện ích định dạng, làm sạch và chuẩn hoá ký tự dùng chung cho toàn hệ thống.

NGUỒN DUY NHẤT cho các phép xử lý chuỗi thuần túy (không phụ thuộc nghiệp vụ CV hay cấu hình TOML):
  - Bỏ dấu / chuẩn hoá so khớp: strip_accents, norm_match, term_key, collapse_spaces, sanitize_filename_part
  - Dọn dấu câu & khoảng trắng: trim_edges, join_separators, tidy_after_cut, tidy_inline
  - Đổi kiểu chữ HOA/thường: sentence_case, name_case
"""
import re
import unicodedata

# ---------------------------------------------------------------------------
# Mẫu ký tự dùng chung
# ---------------------------------------------------------------------------
EDGE_CHARS = " ,;|:–-"                                         # ký tự thừa ở hai đầu sau khi cắt bớt nội dung
NORM_EDGE_CHARS = " :;,.-–—|•*#/\\()[]"                         # ký tự hai đầu khi chuẩn hoá chuỗi để so khớp
FILENAME_BAD_CHARS = re.compile(r'[\\/:*?"<>|]')                # ký tự cấm trong tên file trên Windows/Linux

SPACES = re.compile(r"\s{2,}")
ANY_SPACES = re.compile(r"\s+")
DOT_SEPARATOR = re.compile(r"\s*[•·●▪|]\s*")                  # dấu ngăn giữa các mẩu nội dung trên một dòng
EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")                # ngoặc rỗng còn lại sau khi cắt nội dung
DANGLING_PUNCT = re.compile(r"\s*([:,;|–-])\s*(?=[:,;|–-]|$)") # dấu câu treo ("Email: , ĐT:" -> bỏ dấu thừa)
OPEN_PAREN_SPACE = re.compile(r"\(\s+")
CLOSE_PAREN_SPACE = re.compile(r"\s+\)")


# ---------------------------------------------------------------------------
# Chuẩn hoá dấu & khoá tra cứu
# ---------------------------------------------------------------------------

# Bỏ dấu tiếng Việt: 'Đặng Thị Lan' -> 'Dang Thi Lan'
def strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt và chuyển đ/Đ -> d/D, giữ nguyên hoa/thường các chữ cái còn lại."""
    s = (text or "").replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


# Gộp mọi chuỗi khoảng trắng liên tiếp thành một dấu cách và cắt hai đầu
def collapse_spaces(text: str) -> str:
    """'  a   b\\n c  ' -> 'a b c'."""
    return ANY_SPACES.sub(" ", text or "").strip()


# Chuẩn hoá chuỗi để so khớp từ khoá: bỏ dấu, hạ chữ, gộp khoảng trắng, cắt dấu câu hai đầu
def norm_match(text: str) -> str:
    """'  KINH NGHIỆM LÀM VIỆC: ' -> 'kinh nghiem lam viec'."""
    s = collapse_spaces(strip_accents(text).lower())
    return s.strip(NORM_EDGE_CHARS)


# Khoá tra bảng thuật ngữ (GIỮ dấu tiếng Việt, bỏ hoa/thường, gọn khoảng trắng, bỏ dấu kết thúc)
def term_key(text: str, strip_chars: str = ":") -> str:
    """'  Kế toán trưởng: ' -> 'kế toán trưởng'."""
    return collapse_spaces(text).rstrip(strip_chars).strip().casefold()


# Làm sạch một phần tên file xuất ra (bỏ dấu, thay ký tự cấm bằng khoảng trắng, gọn dấu cách)
def sanitize_filename_part(text: str) -> str:
    """Làm sạch tên vị trí / họ tên trước khi ghép thành tên file PDF."""
    cleaned = FILENAME_BAD_CHARS.sub(" ", strip_accents(text))
    return collapse_spaces(cleaned)


# ---------------------------------------------------------------------------
# Làm sạch dấu câu & khoảng trắng
# ---------------------------------------------------------------------------

# Gộp khoảng trắng thừa (>= 2 dấu cách) và bỏ ký tự thừa ở hai đầu
def trim_edges(text: str, chars: str = EDGE_CHARS) -> str:
    return SPACES.sub(" ", text or "").strip(chars)


# Đổi dấu ngăn •/·/| thành dấu phẩy rồi dọn hai đầu ('Q.1 • TP.HCM |' -> 'Q.1, TP.HCM')
def join_separators(text: str) -> str:
    return trim_edges(DOT_SEPARATOR.sub(", ", text or ""))


# Dọn chỗ trống sau khi đã cắt nội dung khỏi chuỗi: ngoặc rỗng, dấu câu treo, khoảng trắng thừa
def tidy_after_cut(text: str) -> str:
    out = EMPTY_BRACKETS.sub("", text or "")
    out = DANGLING_PUNCT.sub("", out)
    return trim_edges(out)


# Chữ bị giãn cách từng ký tự ("C H U Y Ê N  V I Ê N", "L ÀM", "N G Ữ") -> gộp lại thành từ chuẩn
def collapse_letter_spacing(text: str) -> str:
    """Gộp chữ giãn cách: 'L I Ê N  H Ệ' -> 'LIÊN HỆ', 'KINH NGHIỆM L ÀM VIỆC' -> 'KINH NGHIỆM LÀM VIỆC'."""
    if not text:
        return text
    # Tách theo khoảng trống >= 2 dấu cách để giữ ranh giới từ khi có sẵn ("C H U Y Ê N  V I Ê N")
    groups = re.split(r" {2,}", text.strip())
    out_groups: list[str] = []
    for g in groups:
        tokens = g.split(" ")
        # Nếu một cụm gồm >= 3 chữ cái đơn liên tiếp -> gộp toàn bộ thành một từ
        if len(tokens) >= 3 and sum(1 for t in tokens if len(t) == 1 and t.isalpha()) >= max(3, len(tokens) - 1):
            out_groups.append("".join(tokens))
        else:
            # Gộp chữ đơn viết hoa bị tách khỏi phần còn lại trong chuỗi viết hoa ("L ÀM" -> "LÀM", "Đ Ộ NG" -> "ĐỘNG")
            s = g
            letters = [c for c in s if c.isalpha()]
            if len(letters) >= 4 and all(c.isupper() for c in letters):
                # Gộp chuỗi >= 2 chữ cái đơn liên tiếp ("H Ệ" -> "HỆ") trước, rồi mới gộp chữ đơn đứng trước từ ("L ÀM" -> "LÀM")
                s = re.sub(r"\b([A-ZÀ-Ỹ])(?:\s+([A-ZÀ-Ỹ]))+\b", lambda m: m.group(0).replace(" ", ""), s)
                s = re.sub(r"\b([B-HJ-ZÀ-Ỹ])\s+([A-ZÀ-Ỹ]{2,})\b", r"\1\2", s)
            out_groups.append(s)
    return " ".join(out_groups)


# Thêm khoảng trắng sau dấu phẩy/hai chấm bị dính vào chữ cái ("bị,vật" -> "bị, vật"), giữ nguyên số, URL và " ,"
def fix_glued_punct(text: str) -> str:
    """'bị,vật tư' -> 'bị, vật tư'; ':Du' -> ': Du'; không đụng số thập phân, URL hay ' ,barista'."""
    if not text:
        return text
    out = re.sub(r"(\S),([A-Za-zÀ-ỹ])", r"\1, \2", text)
    return re.sub(r"(?<!http)(?<!https):([A-Za-zÀ-ỹ])", r": \1", out)


# Dọn khoảng trắng thừa trong ngoặc và dấu chấm/phẩy ở hai đầu: '( Đại học )' -> '(Đại học)'
def tidy_inline(text: str | None) -> str | None:
    if not text:
        return text
    out = CLOSE_PAREN_SPACE.sub(")", OPEN_PAREN_SPACE.sub("(", text))
    return SPACES.sub(" ", out).strip(" .;,")


# ---------------------------------------------------------------------------
# Định dạng kiểu chữ hoa / thường
# ---------------------------------------------------------------------------

# Chữ viết HOA toàn bộ -> viết hoa chữ đầu ('KẾ TOÁN TRƯỞNG' -> 'Kế toán trưởng'); chữ khác giữ nguyên
def sentence_case(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if len(letters) > 3 and all(c.isupper() for c in letters):
        return text[:1] + text[1:].lower()
    return text


# Họ tên viết HOA toàn bộ -> viết hoa đầu mỗi chữ ('NGUYỄN VĂN A' -> 'Nguyễn Văn A'); chữ khác giữ nguyên
def name_case(text: str) -> str:
    return text.title() if text.isupper() else text


# Dấu định dạng nhân viên chèn bằng thanh công cụ soạn thảo (frontend/src/components/profile/richText.js):
# **đậm**, *nghiêng*, ++gạch chân++. Dấu mở/đóng phải sát chữ; "C++", "5*" không bị hiểu nhầm (đứng sau chữ/số)
BOLD_RE = re.compile(r"\*\*(.+?)\*\*(?!\*)")   # "***chữ***" = đậm bọc nghiêng, không cắt lệch thẻ
UNDERLINE_RE = re.compile(r"(?<![\w+])\+\+(?=\S)(.+?)(?<=\S)\+\+(?![\w+])")
ITALIC_RE = re.compile(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])")


# Bỏ mọi dấu định dạng, giữ chữ (dùng trước khi dịch máy)
def strip_marks(text: str) -> str:
    text = BOLD_RE.sub(r"\1", text or "")
    text = UNDERLINE_RE.sub(r"\1", text)
    return ITALIC_RE.sub(r"\1", text)

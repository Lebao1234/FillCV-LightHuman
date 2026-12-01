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


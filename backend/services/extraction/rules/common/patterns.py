"""Mẫu ký tự (regex) và hàm chuẩn hoá chữ dùng khi lọc thông tin cá nhân — tách riêng khỏi structure/personal.py; có cả `label_of` (nhãn "X: nội dung") dùng chung cho structure/ và content/.

Module này CHỈ làm việc với chuỗi: không biết `Identity`, không đọc bảng luật, không ghi log. Các hàm định dạng
ký tự dùng chung (trim_edges, join_separators, tidy_after_cut, sentence_case, name_case) khai báo tập trung tại
`infra.text_utils` và được re-export ở đây để giữ nguyên giao diện gọi cũ.
"""
import re

from infra.text_utils import (  # noqa: F401
    DANGLING_PUNCT,
    DOT_SEPARATOR,
    EDGE_CHARS,
    EMPTY_BRACKETS,
    SPACES,
    join_separators,
    name_case,
    sentence_case,
    tidy_after_cut,
    trim_edges,
)

# ---------------------------------------------------------------------------------------------- Mẫu ký tự
# Dòng trông như địa chỉ VN (số nhà/đường/phường/quận/thành phố) hoặc địa chỉ tiếng Anh
ADDRESS = re.compile(
    r"(?:\b(?:số|so)\s*\d+|\d+[a-z]?/\d+|\bkp\s*\d+|\bp\.\s*\d|\bq\.\s*\d|\b(?:phường|phuong|quận|quan|huyện|huyen|"
    r"xã|thị trấn|thị xã|đường|duong|ngõ|ngách|hẻm|kiệt|tổ dân phố|khu phố|ấp|thôn|tỉnh|tp\.?|thành phố|"
    r"ward|district|street|st\.|road|province|city)\b)", re.IGNORECASE)
# Địa chỉ nhà viết đủ: số nhà + tên đường viết hoa + ... + tỉnh/thành ("12/3 Lê Lợi, Quận 1, TP.HCM")
HOME_ADDRESS = re.compile(
    r"(?<![\w/.,])\d{1,4}[A-Za-z]?(?:/\d{1,4}[A-Za-z]?)*\s+(?:(?:Đường|đường)\s+)?(?:[A-ZÀ-ỸĐ][\w.]*\s+){1,5}?[A-ZÀ-ỸĐ][\w.]*,"
    r"(?:\s*[\w.\s]{1,30},){0,4}\s*(?:TP\.?\s*|Thành\s+phố\s+|Tỉnh\s+)?(?:Hồ\s+Chí\s+Minh|Ho\s+Chi\s+Minh|HCM|Hà\s+Nội|Ha\s*noi|"
    r"Đà\s+Nẵng|Da\s+Nang|Hải\s+Phòng|Hai\s+Phong|Cần\s+Thơ|Can\s+Tho|Đồng\s+Nai|Bình\s+Dương)(?:\s+City)?\b")
ADDRESS_LABEL = re.compile(r"^(?:address|dia\s*chi|địa\s*chỉ)\s*:\s*", re.IGNORECASE)   # nhãn "Địa chỉ:" đầu chuỗi
BIRTH_YEAR = re.compile(r"(19[4-9]\d|20[01]\d)")          # năm sinh hợp lệ (khớp VALID_BIRTH_YEAR_* của schema)
DAY_MONTH = re.compile(r"\d{1,2}\s*[/.\-]\s*\d{1,2}")     # có ngày/tháng ("27/04", "27.04.2001") -> ngày sinh đầy đủ
NAME_WORD = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*\.?")  # một từ của họ tên: chỉ chữ cái, cho phép nối '-' hoặc "'"
NAME_BRACKETS = re.compile(r"[\(\)\[\]\"']")               # ngoặc/nháy quanh tên tiếng Anh: "Nguyễn Văn A (Andy)"

DOT_SPLIT = re.compile(r"\s*[•·●▪]\s*")                   # tách dòng nhiều nhãn ngăn bằng chấm tròn
CELL_SPLIT = re.compile(r"\t+|\s*\|\s+|\s*[✦◆♦]\s*")      # tách dòng nhiều ô (khoảng trống lớn, gạch đứng, hình thoi)
SLASH_SPLIT = re.compile(r"\s*/\s*")                       # nhãn song ngữ "Giới tính/ Sex"

# OCR hay đọc biểu tượng trước nhãn thành ký tự rác ("^1 Năm sinh: 1992", "Õ Địa chỉ: ...") -> phần chữ sau ký tự rác
ICON_PREFIX = re.compile(r"^(?:[^\w\s]\S{0,2}|[A-ZÀ-Ỹ]\s+(?=[A-ZÀ-Ỹa-zà-ỹ]{2,}))\s*(.+)$")
# OCR đôi khi mất dấu ':' sau nhãn liên hệ ("Email chaunguyen19x@gmailcom")
EMAIL_NO_COLON = re.compile(r"^(?:email|e-mail)\s+(\S+@\S+)$", re.IGNORECASE)
# Phần đuôi email bị ngắt xuống dòng ("ten@gmail." + "com")
EMAIL_TAIL = re.compile(r"[a-z0-9\-]+(?:\.[a-z0-9\-]+)*", re.IGNORECASE)


# ---------------------------------------------------------------------------------------------- Hàm đặc thù trích xuất
# Năm sinh hợp lệ đầu tiên trong chuỗi (không có -> None)
def birth_year(text: str) -> int | None:
    """'27/04/2001' -> 2001; 'Năm sinh: 1992' -> 1992; '0912345678' -> None."""
    m = BIRTH_YEAR.search(text or "")
    return int(m.group(1)) if m else None


# Chuỗi có ghi ngày/tháng (ngày sinh đầy đủ, phải ẩn) hay chỉ có năm
def has_day_month(text: str) -> bool:
    return bool(DAY_MONTH.search(text or ""))


# Số chữ cái trong chuỗi (bỏ số, dấu câu, khoảng trắng) — để biết phần còn lại có đáng giữ không
def letter_count(text: str) -> int:
    return len(re.sub(r"[\W\d_]", "", text or ""))


# Dòng "Nhãn: nội dung" (nhãn ngắn trước dấu hai chấm)
_LABEL = re.compile(r"^\s*([^:：\t]{1,40}?)\s*[:：]\s*(.*)$")


# Dòng dạng "Nhãn: nội dung" -> (nhãn, nội dung) nếu nhãn ngắn
def label_of(text: str) -> tuple[str, str] | None:
    """'Lĩnh vực: Bán lẻ' -> ('Lĩnh vực', 'Bán lẻ'). Bỏ qua link 'https://...' và giờ '10:30'."""
    m = _LABEL.match(text or "")
    if not m or re.search(r"https?$|\d$", m.group(1)):
        return None
    words = [w for w in m.group(1).split() if w not in ("/", "&", "|")]
    if len(words) > 6:
        return None
    return m.group(1).strip(), m.group(2).strip()

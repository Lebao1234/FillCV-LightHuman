"""Mô hình dòng chữ (Line, Span) và các hàm dùng chung cho mọi bộ đọc: PDF có lớp chữ, OCR, tách mục, dựng nội dung.

Chỉ phụ thuộc bảng luật (common/rulebook). pdf_text.py đọc PDF thành các Line này; ocr/, structure/, content/ dùng lại.
"""
import re
from dataclasses import dataclass, field

from services.extraction.rules.common import rulebook

BULLET_CHARS = "•●▪■◦○◆◇►▶➢➤➣✓✔✗✦★☐❖·‣⁃−–—-+*"
PUA_RE = re.compile(r"[\ue000-\uf8ff]")                       # ký hiệu font Symbol/Wingdings của Word (vd \uf0b7)
BULLET_RE = re.compile(rf"^\s*(?:[{re.escape(BULLET_CHARS)}]|[-]|o(?=\s))\s*")
NUMBERED_RE = re.compile(r"^\s*(?:\d{1,2}|[a-z])[.)]\s+(?=\S)")
HEADING_MAX_WORDS = 8          # dòng dài hơn thì không xét là tiêu đề mục khi kiểm tra 2 cột
DATE_RANGE_RE = re.compile(r"^\s*(?:\d{1,2}\s*[/.]\s*){0,2}(?:19|20)\d{2}\s*[-–—]\s*"
                         r"(?:(?:\d{1,2}\s*[/.]\s*){0,2}(?:19|20)\d{2}|nay|hiện\s*tại|present|now)\s*$", re.IGNORECASE)


# PDF không đọc tự động được (không có lớp chữ / chữ lỗi)
class TextQualityError(Exception):
    """Thông điệp là câu tiếng Việt cho người dùng."""


# PDF dài quá số trang cho phép (không đọc tự động để khỏi giữ lượt đọc quá lâu)
class TooManyPagesError(TextQualityError):
    """Thông điệp là câu tiếng Việt cho người dùng."""


# Một đoạn chữ cùng định dạng trong dòng
@dataclass
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    x0: float = 0.0
    x1: float = 0.0


# Một dòng chữ trên trang (đã gộp các mảnh cùng hàng)
@dataclass
class Line:
    text: str
    spans: list[Span] = field(default_factory=list)
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    page: int = 0
    size: float = 11.0
    col: int = -1              # -1: toàn chiều ngang; 0/1: cột trái/phải
    bullet: bool = False       # dòng bắt đầu bằng ký hiệu đầu dòng (đã bỏ ký hiệu khỏi text)
    left: float = 0.0          # lề trái/phải của cột chứa dòng (tính trên cả trang) — để biết dòng có bị ngắt không
    right: float = 0.0
    cell: bool = False         # một ô tách ra từ bố cục dạng lưới (không bao giờ gộp với dòng khác)
    accent: bool = False       # OCR: chữ có màu nổi bật so với thân bài (tiêu đề màu của CV thiết kế) — như chữ đậm

    @property
    def bold(self) -> bool:
        """Cả dòng in đậm (bỏ qua khoảng trắng)."""
        parts = [s for s in self.spans if s.text.strip()]
        return bool(parts) and all(s.bold for s in parts)

    @property
    def italic(self) -> bool:
        """Cả dòng in nghiêng."""
        parts = [s for s in self.spans if s.text.strip()]
        return bool(parts) and all(s.italic for s in parts)

    @property
    def upper(self) -> bool:
        """Dòng viết HOA toàn bộ (có ít nhất 3 chữ cái)."""
        letters = [c for c in self.text if c.isalpha()]
        return len(letters) >= 3 and all(c.isupper() for c in letters)


# Tách dấu câu/ký hiệu bị dính sát chữ khi PDF căn đều hoặc tách span ("CV,dao", "Sở thích:Du lịch", "Tham mưu&Phối hợp", "cơ sở(Hà Nội")
def tidy_punct_spacing(text: str) -> str:
    text = re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ0-9]),(?=[A-Za-zÀ-Ỹà-ỹ])", ", ", text)
    text = re.sub(r"(?<!https)(?<!http):(?=[A-Za-zÀ-Ỹà-ỹ])", ": ", text)
    text = re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ]{2})&(?=[A-Za-zÀ-Ỹà-ỹ]{2})", " & ", text)
    return re.sub(r"(?<=[A-Za-zÀ-Ỹà-ỹ0-9])\((?=[A-Za-zÀ-Ỹà-ỹ])", " (", text)


# Dòng chỉ gồm ký hiệu đầu dòng (tách riêng một hộp chữ ở lề trái trong Canva/Word)
def is_bullet_only(text: str) -> bool:
    return bool(text.strip()) and all(c in BULLET_CHARS or PUA_RE.match(c) or c.isspace() for c in text)


# Dòng ngắn khớp bảng tiêu đề mục
def is_heading_line(ln: Line) -> bool:
    return len(ln.text.split()) <= HEADING_MAX_WORDS and bool(rulebook.match_heading(ln.text))


# Bỏ ký hiệu đầu dòng / số thứ tự, đánh dấu dòng là gạch đầu dòng
def strip_bullet(ln: Line) -> None:
    m = BULLET_RE.match(ln.text) or NUMBERED_RE.match(ln.text)
    if not m or not ln.text[m.end():].strip():
        return
    lead = m.group(0).strip()
    if lead in ("-", "–", "—") and re.match(r"\s*[-–—]\s*\d", ln.text):
        return                                                     # "- 2019" không phải gạch đầu dòng
    if lead == "+" and re.match(r"\s*\+\d[\d\s.\-]{5,}", ln.text):
        return                                                     # "+84 912...", "+945 033 001": SĐT; "+ 3 năm..." vẫn là gạch đầu dòng
    # icon font (PUA) đứng trước tiêu đề mục ("\uf0c0 Employment history/ ..."): chỉ bỏ icon, không phải gạch đầu dòng
    ln.bullet = not (PUA_RE.match(lead) and rulebook.match_heading(ln.text[m.end():].split("\t")[0]))
    cut = m.end()
    ln.text = ln.text[cut:]
    rest = []
    for s in ln.spans:                                             # cắt đúng số ký tự khỏi các mảnh đầu
        if cut <= 0:
            rest.append(s)
        elif len(s.text) <= cut:
            cut -= len(s.text)
        else:
            rest.append(Span(s.text[cut:], s.bold, s.italic))
            cut = 0
    ln.spans = rest


# Tách dòng chứa "\t" thành các ô (ưu tiên toạ độ từng đoạn từ OCR nếu có, không thì chia đều)
def split_tabs(ln: Line) -> list[Line]:
    if "\t" not in ln.text or ln.x1 <= ln.x0:
        return [ln]
    parts = [p.strip() for p in ln.text.split("\t") if p.strip()]
    if len(parts) < 2:
        return [ln]
    tab_xs = getattr(ln, "_tab_xs", None)
    if tab_xs and len(tab_xs) == len(parts):
        # ô từ OCR mang (x0, x1[, cỡ chữ, y0, y1]) riêng; thiếu thì lấy của cả dòng
        accents = getattr(ln, "_tab_accent", None) or [ln.accent] * len(parts)
        return [Line(p, [Span(p, ln.bold, ln.italic, t[0], t[1])], t[0], t[3] if len(t) > 3 else ln.y0, t[1],
                     t[4] if len(t) > 3 else ln.y1, ln.page, t[2] if len(t) > 3 else ln.size, ln.col, ln.bullet,
                     accent=acc)
                for p, t, acc in zip(parts, tab_xs, accents)]
    groups: list[list[Span]] = [[]]
    for sp in ln.spans:
        if sp.text == "\t":
            if groups[-1]:
                groups.append([])
        elif sp.text.strip():
            groups[-1].append(sp)
    groups = [g for g in groups if g]
    if len(groups) == len(parts) and all(any(s.x1 > s.x0 for s in g) for g in groups):
        out_parts: list[Line] = []
        for p, g in zip(parts, groups):
            xs0 = [s.x0 for s in g if s.x1 > s.x0]
            xs1 = [s.x1 for s in g if s.x1 > s.x0]
            out_parts.append(Line(p, g, min(xs0), ln.y0, max(xs1), ln.y1, ln.page, ln.size, ln.col, ln.bullet))
        return out_parts
    span_w = ln.x1 - ln.x0
    step = span_w / len(parts)
    return [Line(p, [Span(p, ln.bold, ln.italic)],
                 ln.x0 + i * step + (2 if i > 0 else 0), ln.y0,
                 ln.x0 + (i + 1) * step - (2 if i + 1 < len(parts) else 0), ln.y1,
                 ln.page, ln.size, ln.col, ln.bullet)
            for i, p in enumerate(parts)]


# Chữ của dòng có giữ cụm in đậm dạng **...** (quy ước schema), dùng cho nội dung
def marked_text(ln: Line) -> str:
    """Chỉ đánh dấu khi dòng có CẢ chữ thường lẫn chữ đậm (cả dòng đậm thì không đánh dấu)."""
    parts = [s for s in ln.spans if s.text]
    if not any(s.bold and s.text.strip() for s in parts) or ln.bold:
        return ln.text
    out, buf, cur = [], "", None
    for s in parts:
        b = s.bold and bool(s.text.strip())
        if cur is None or b == cur or not s.text.strip():
            buf += s.text
            cur = b if cur is None or s.text.strip() else cur
        else:
            out.append((buf, cur))
            buf, cur = s.text, b
    out.append((buf, cur))
    text = ""
    for chunk, b in out:
        core = chunk.strip()
        if b and len(core) >= 2:
            lead, trail = chunk[:len(chunk) - len(chunk.lstrip())], chunk[len(chunk.rstrip()):]
            text += f"{lead}**{core}**{trail}"
        else:
            text += chunk
    return tidy_punct_spacing(re.sub(r"[ ]{2,}", " ", text.replace("\t", " ")).strip())

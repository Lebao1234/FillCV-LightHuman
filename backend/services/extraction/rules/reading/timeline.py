"""Cột mốc thời gian của CV thiết kế: ngày tháng/năm xếp dọc thành cột hẹp bên trái nội dung công việc.

Dùng chung cho PDF (mỗi mảnh ngày là một dòng riêng) và OCR (Tesseract đọc mảnh năm dính cùng hàng với nội dung,
ngăn bằng tab — `split_timeline_cells` tách ra trước). Mỗi cụm mảnh được gộp thành một dòng ngày tháng đặt ngay trên
tên công việc, để bộ dựng kinh nghiệm thấy "2023 – 2025" chứ không phải "2023<Tab>Tên công việc".
"""
import re
from statistics import median

from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.reading.lines import (
    BULLET_RE,
    DATE_RANGE_RE,
    Line,
    Span,
    is_bullet_only,
    is_heading_line,
)

# Mảnh ngày tháng của cột mốc thời gian ("Tháng 8", "2025 -", "Đ ầ u", "08/2025 –", "Nay")
_DATE_PIECE = re.compile(r"^(?:(?:tháng|thang|thg|t)\s*\.?\s*\d{1,2}(?:\s*[/.\-]\s*(?:19|20)\d{2})?|(?:19|20)\d{2}"
                         r"|\d{1,2}\s*/\s*(?:19|20)\d{2}|đầu|giữa|cuối|dau|giua|cuoi|nay|hiện\s*(?:tại|nay)|present|now)?\s*[-–—]?$",
                         re.IGNORECASE)
# Mảnh thời lượng thay cho năm ("HƠN" / "7 NĂM", "Over" / "5 years")
_DURATION_PIECE = re.compile(r"^(?:hơn|hon|trên|tren|over|more\s+than|\d{1,2}\s*\+?\s*(?:năm|nam|years?|yrs?)\+?)$",
                             re.IGNORECASE)
_NOW = re.compile(r"^(?:nay|hiện\s*(?:tại|nay)|present|now)$", re.IGNORECASE)
_BARE_YEAR = re.compile(r"^(?:19|20)\d{2}$")
REVERSED_COL_SLACK = 15   # điểm: các mốc của cột ngày ngược lệch nhau tối đa chừng này theo chiều ngang
MIN_PIECES = 4            # cột mốc thật có từ 4 mảnh trở lên trong cùng cột


# Một dòng có phải mảnh ngày tháng không (bỏ dấu cách để nhận cả chữ giãn cách "Đ ầ u")
def is_date_piece(text: str) -> bool:
    t = text.strip()
    return bool(t) and bool(_DATE_PIECE.match(t) or (len(t) <= 9 and _DATE_PIECE.match(t.replace(" ", ""))))


# Mảnh ngày tháng, mảnh thời lượng, hoặc cả khoảng trọn trong một ô ("09/2021-06/2024")
def _is_piece(text: str) -> bool:
    return is_date_piece(text) or bool(_DURATION_PIECE.match(text.strip()) or DATE_RANGE_RE.match(text))


# Ô đầu của dòng OCR, bỏ ký tự rác Tesseract đọc từ chấm tròn của dòng thời gian ("2018 @" -> "2018")
def _first_cell(line: Line) -> str:
    return re.sub(r"[^\w\s/.\-–—+]", "", line.text.split("\t", 1)[0]).strip()


# Dòng OCR có ô đầu là mảnh năm/thời lượng nằm hẳn bên trái phần còn lại ("2023<Tab>VẬN HÀNH CÔNG TY A")
def _splittable(line: Line) -> bool:
    boxes = getattr(line, "_tab_xs", None)
    if "\t" not in line.text or not boxes or len(boxes) < 2 or len(boxes[0]) < 5:
        return False
    return _is_piece(_first_cell(line)) and boxes[0][1] < boxes[1][0]


# Tách ô năm khỏi dòng OCR thành dòng riêng (chỉ khi cùng cột có đủ mảnh để chắc là cột mốc thời gian)
def split_timeline_cells(raw: list[Line]) -> list[Line]:
    out = list(raw)
    for col in sorted({ln.col for ln in raw}):
        col_lines = [ln for ln in out if ln.col == col]
        cand = [ln for ln in col_lines if _splittable(ln)]
        if not cand or len(cand) + sum(1 for ln in col_lines if _is_piece(ln.text)) < MIN_PIECES:
            continue
        for ln in cand:
            (px0, px1, psize, py0, py1), boxes = ln._tab_xs[0], ln._tab_xs[1:]
            piece_text = _first_cell(ln)
            accents = getattr(ln, "_tab_accent", None) or [ln.accent] * len(ln._tab_xs)
            piece = Line(piece_text, [Span(piece_text, False, False, px0, px1)], px0, py0, px1, py1, ln.page, psize,
                         ln.col, left=ln.left, right=ln.right, accent=accents[0])
            piece._split_piece = True
            rest_text = ln.text.split("\t", 1)[1]
            rest = Line(rest_text, [Span(rest_text)], boxes[0][0], ln.y0, ln.x1, ln.y1, ln.page,
                        boxes[0][2] if len(boxes[0]) >= 5 else ln.size, ln.col, left=ln.left, right=ln.right,
                        accent=all(accents[1:]))
            if len(boxes) >= 2:
                rest._tab_xs = boxes
                rest._tab_accent = accents[1:]
            k = next(i for i, x in enumerate(out) if x is ln)
            out[k:k + 1] = [piece, rest]
    return out


# Chữ của một cụm mảnh: 2 năm trơn -> khoảng "2023 – 2025"; chữ giãn cách "Đ ầ u" -> "Đầu"
def _block_text(block: list[Line]) -> str:
    texts = [p.text.strip().replace(" ", "") if all(len(w) == 1 for w in p.text.split()) else p.text.strip()
             for p in block]
    if len(texts) == 2 and all(_BARE_YEAR.match(t) for t in texts):
        return f"{texts[0]} – {texts[1]}"
    return " ".join(texts)


# Cụm chỉ gồm mảnh thời lượng ("HƠN" + "7 NĂM") -> "Hơn 7 năm"; không phải thì trả rỗng
def _duration_text(block: list[Line]) -> str:
    if not all(_DURATION_PIECE.match(p.text.strip()) for p in block):
        return ""
    text = " ".join(p.text.strip() for p in block).lower()
    return text[:1].upper() + text[1:]


# Tên công việc không in đậm (cỡ như nội dung): dòng gần nhất phía trên mảnh ngày, không gạch đầu dòng, mở đầu một khối
# (sau tiêu đề mục hoặc cách dòng trên một khoảng trống) — dòng nối của ý hay dòng 2 của tên ngắt dòng thì sát dòng trên
def _plain_title(others: list[Line], block: list[Line], size: float) -> Line | None:
    top = block[0].y0
    col = sorted((ln for ln in others if ln.x0 >= block[0].x1 and not is_bullet_only(ln.text)), key=lambda ln: ln.y0)
    for i in range(len(col) - 1, -1, -1):
        ln = col[i]
        if ln.y0 > top + size * 0.5:
            continue
        if ln.y0 < top - size * 3:
            return None
        if ln.bullet or BULLET_RE.match(ln.text) or is_heading_line(ln):     # cờ đầu dòng chưa gắn ở bước này
            continue
        prev = col[i - 1] if i else None
        if prev is None or is_heading_line(prev) or ln.y0 - prev.y1 >= ln.size * 0.6:
            return ln
    return None


# Mốc của một mảnh ngày để so trước/sau: (năm, tháng); "Hiện nay" là muộn nhất; không đủ một mốc -> None
def _point(text: str) -> tuple[int, int] | None:
    t = text.strip(" -–—")
    return (9999, 12) if _NOW.match(t) else dates.parse_point(t)


# Cột mốc thời gian xếp NGƯỢC: mốc kết thúc ở trên, mốc bắt đầu ở dưới, mỗi công việc một cặp nằm rải bên trái nội dung
# ("Hiện nay" ... "03/2023" / "05/2023" ... "05/2020") -> mỗi cặp thành một dòng "03/2023 – Hiện nay" trên tên công ty
def lift_reversed_dates(raw: list[Line], info: dict) -> list[Line]:
    """Chỉ làm khi MỌI cặp trên trang đều ngược và cặp nào cũng có tên công ty in đậm phía trên. Cặp đầu trang không có
    tên công ty là nhắc lại cặp cuối trang trước (`info["_last_reversed"]`) -> bỏ."""
    pieces = sorted((ln for ln in raw if is_date_piece(ln.text) and _point(ln.text)), key=lambda ln: ln.y0)
    if len(pieces) < MIN_PIECES:
        return raw
    col_x = median(p.x0 for p in pieces)                      # ngày sinh ở cột thông tin bên cạnh không thuộc cột mốc
    pieces = [p for p in pieces if abs(p.x0 - col_x) <= REVERSED_COL_SLACK]
    if len(pieces) < MIN_PIECES or len(pieces) % 2:
        return raw
    edge = max(p.x1 for p in pieces)
    words = rulebook.rules()["experience"]["company_words"]
    names = [ln for ln in raw if ln.bold and ln.x0 >= edge - 2 and rulebook.contains_any(ln.text, words)
             and not is_heading_line(ln)]
    pairs = list(zip(pieces[::2], pieces[1::2], strict=True))
    if any(_point(end.text) <= _point(start.text) for end, start in pairs):
        return raw
    lifted, used = [], []
    for end, start in pairs:
        text = f"{start.text.strip()} – {end.text.strip()}"
        above = [ln for ln in names if ln.y0 <= end.y0 and not any(ln is u for u in used)]
        if not above:
            if text != info.get("_last_reversed"):
                return raw
            continue
        name = max(above, key=lambda ln: ln.y0)
        used += [ln for ln in names if ln.y0 <= name.y0]
        y1, x0 = name.y0 - 1, name.x0
        x1 = x0 + end.x1 - end.x0
        lifted.append(Line(text, [Span(text, False, False, x0, x1)], x0, y1 - 2, x1, y1, name.page, end.size, name.col))
    info["_last_reversed"] = f"{pairs[-1][1].text.strip()} – {pairs[-1][0].text.strip()}"
    return [ln for ln in raw if not any(ln is p for p in pieces)] + lifted


# Gộp mỗi cụm mảnh của cột mốc thời gian thành một dòng ngày tháng đặt ngay trên tên công việc
def lift_timeline_dates(raw: list[Line]) -> list[Line]:
    out = split_timeline_cells(raw)
    for col in sorted({ln.col for ln in raw}):
        col_lines = [ln for ln in out if ln.col == col]
        pieces = sorted((ln for ln in col_lines if _is_piece(ln.text)), key=lambda ln: ln.y0)
        others = [ln for ln in col_lines if not _is_piece(ln.text)]
        if len(pieces) < MIN_PIECES or not others:
            continue
        lo, hi = pieces[0].y0, pieces[-1].y1
        beside = [ln for ln in others if lo - 40 <= ln.y0 <= hi + 40]
        if not beside:
            continue
        content_x = median(ln.x0 for ln in beside)
        if any(p.x1 > content_x - 8 for p in pieces):
            continue                                   # mảnh không nằm hẳn bên trái nội dung -> không phải cột mốc
        blocks: list[list[Line]] = [[pieces[0]]]
        for p in pieces[1:]:
            prev = blocks[-1][-1]
            if p.y0 - prev.y1 > max(p.size, prev.size) * 1.5:
                blocks.append([p])
            else:
                blocks[-1].append(p)
        for block in blocks:
            text = _block_text(block)
            # một năm trơn ("2026" — việc hiện tại) vẫn là mốc của công việc kế bên
            if not dates.find_period(text) and not (len(block) == 1 and _BARE_YEAR.match(text)):
                text = _duration_text(block)
                if not text:
                    continue
            size = max(p.size for p in block)
            top = block[0].y0
            # OCR không có cờ đậm: tên công việc là dòng IN HOA to hơn mảnh năm
            ocr = any(getattr(p, "_split_piece", False) for p in block)
            titles = [ln for ln in others if (ln.bold or (ocr and ln.upper)) and ln.size >= size * 1.2
                      and top - ln.size * 3 <= ln.y0 <= top + size * 0.5 and ln.x0 >= block[0].x1
                      and not is_heading_line(ln)]
            anchor = min(titles, key=lambda ln: ln.y0) if titles else _plain_title(others, block, size)
            x0 = anchor.x0 if anchor else content_x
            y1 = (anchor.y0 if anchor else top) - 1
            out = [ln for ln in out if not any(ln is p for p in block)]
            # dòng mỏng, giữ bề rộng thật của mảnh ngày: không bị gộp cùng hàng với tiêu đề mục/dòng phía trên
            x1 = x0 + max(p.x1 for p in block) - min(p.x0 for p in block)
            out.append(Line(text, [Span(text, False, False, x0, x1)], x0, y1 - 2, x1, y1, block[0].page, size, col))
    return out

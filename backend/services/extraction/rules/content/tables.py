# Xử lý bố cục bảng 2 cột và lưới nhiều ô khi đọc nội dung mục từ CV.
import itertools
from dataclasses import replace
from statistics import median

from services.extraction.rules.common import rulebook
from services.extraction.rules.reading.lines import BULLET_RE, Line, Span, strip_bullet


def _table_config() -> dict:
    return rulebook.rules().get("table_detection", {})


# Bố cục dạng lưới (2+ thẻ/ô nằm cạnh nhau): tách ô, đọc theo từng cột
def split_grid(lines: list[Line]) -> list[Line]:
    """Chỉ áp dụng khi phần lớn dòng có nhiều ô; hàng tiêu đề đậm mở một khối mới đọc theo từng cột."""
    if not lines or sum("\t" in ln.text for ln in lines) * 2 < len(lines):
        return lines
    blocks: list[list[list[Line]]] = []
    for ln in lines:
        cells, cur = [], []
        for s in ln.spans + [Span("\t")]:
            if s.text == "\t":
                t = "".join(x.text for x in cur).strip()
                if t:
                    cell = replace(ln, text=t, spans=cur, bullet=ln.bullet, cell=True)
                    strip_bullet(cell)                    # ô sau của lưới gạch đầu dòng ('A\t• B') còn ký hiệu
                    cell.text = cell.text.strip()
                    cells.append(cell)
                cur = []
            else:
                cur.append(s)
        if not cells:
            continue
        title_row = all(c.bold for c in cells) and len(cells) > 1
        if title_row or not blocks:
            blocks.append([])
        blocks[-1].append(cells)
    out: list[Line] = []
    if not any(len(rows[0]) > 1 and all(c.bold for c in rows[0]) for rows in blocks):
        return [c for rows in blocks for r in rows for c in r]
    for rows in blocks:
        for c in range(max(len(r) for r in rows)):
            out += [r[c] for r in rows if c < len(r)]
    return out


# Tách các mảnh chữ của một dòng KHÔNG có tab tại vạch chia cột của bảng
def _split_spans_at(ln: Line, split_x: float) -> tuple[list[Span], list[Span]] | None:
    """Ô trái dài sát ô phải khiến không có tab: dựa vào toạ độ span bắt đầu quanh vạch chia để tách đôi."""
    tol = _table_config().get("non_tab_x_tolerance", 15)
    cut = next((i for i, sp in enumerate(ln.spans) if sp.text.strip() and sp.x1 > sp.x0 and abs(sp.x0 - split_x) <= tol), None)
    if cut is None or not any(sp.text.strip() for sp in ln.spans[:cut]):
        return None
    return ln.spans[:cut], ln.spans[cut:]


# Nối các dòng của ô trái bị xuống hàng vì hết chỗ thành một dòng logic
def _join_wrapped_left(rows: list[dict], min_left: float, split_x: float) -> None:
    edges = [x for r in rows for x in r["left_x1"]]
    full = max(edges) - 0.15 * max(max(edges) - min_left, 1.0) if edges else split_x
    for r in rows:
        merged: list[tuple[str, bool]] = []
        prev_x1 = 0.0
        for (text, bold), x1 in zip(r["left"], r["left_x1"]):
            if merged and prev_x1 >= full and merged[-1][1] == bold and not merged[-1][0].rstrip().endswith((".", ":")):
                merged[-1] = (f"{merged[-1][0]} {text}", bold)
            else:
                merged.append((text, bold))
            prev_x1 = x1
        r["left"] = merged
        del r["left_x1"]


# Nhận diện và gom dòng cho bảng 2 cột (cột trái: nhãn/tên; cột phải: mô tả nhiều dòng)
def parse_two_col_table(lines: list[Line]) -> list[dict] | None:
    """Trả danh sách hàng [{'left': [(text, bold)], 'right': [(text, bold)]}] nếu là bảng 2 cột; ngược lại None."""
    if len(lines) < 2:
        return None
    tab_entries: list[tuple[Line, float]] = []
    for ln in lines:
        if ln.text.count("\t") != 1:
            continue
        tab_idx = next((idx for idx, sp in enumerate(ln.spans) if sp.text == "\t"), None)
        if tab_idx is None:
            continue
        rx0 = next((sp.x0 for sp in ln.spans[tab_idx + 1:] if sp.x0 > 0), 0.0)
        if rx0 > 0:
            tab_entries.append((ln, rx0))
    if len(tab_entries) < 2:
        return None
    # Lưới gạch đầu dòng nhiều cột ('• A\t• B'): cả ô trái lẫn ô phải là ý -> không phải bảng "Nhãn | Nội dung"
    if sum(ln.bullet and bool(BULLET_RE.match(ln.text.split("\t", 1)[1])) for ln, _ in tab_entries) * 2 > len(tab_entries):
        return None
    split_x = median(rx0 for _, rx0 in tab_entries)
    cfg = _table_config()
    tab_tol = cfg.get("tab_x_tolerance", 25)
    tab_ratio = cfg.get("tab_align_ratio", 0.8)
    if sum(abs(rx0 - split_x) <= tab_tol for _, rx0 in tab_entries) < tab_ratio * len(tab_entries):
        return None
    min_left = min(ln.x0 for ln in lines)
    min_split = cfg.get("min_split_x_from_left", 40)
    if split_x <= min_left + min_split:
        return None
    non_tab = [ln for ln in lines if "\t" not in ln.text]
    if non_tab:
        non_tab_tol = cfg.get("non_tab_x_tolerance", 15)
        non_tab_ratio = cfg.get("non_tab_align_ratio", 0.85)
        aligned = sum(
            1 for ln in non_tab
            if ln.x0 >= split_x - non_tab_tol or ln.x1 <= split_x - 2 or _split_spans_at(ln, split_x) is not None
        )
        if aligned < non_tab_ratio * len(non_tab):
            return None

    gaps = [b.y0 - a.y1 for a, b in itertools.pairwise(lines) if b.page == a.page and b.y0 - a.y1 > 0]
    line_gap = median(gaps) if gaps else 4.0

    rows: list[dict] = []
    prev_ln: Line | None = None
    prev_has_left = False
    for ln in lines:
        glued = _split_spans_at(ln, split_x) if "\t" not in ln.text and ln.x0 < split_x - 15 else None
        left_x1 = ln.x1
        if glued is not None:
            lsp, rsp = glued
            left_text = "".join(s.text for s in lsp).strip()
            right_text = "".join(s.text for s in rsp).strip()
            left_bold = all(s.bold for s in lsp if s.text.strip())
            right_bold = all(s.bold for s in rsp if s.text.strip())
            left_x1 = max((s.x1 for s in lsp if s.x1 > s.x0), default=split_x)
        elif ln.text.count("\t") == 1:
            tab_idx = next((idx for idx, sp in enumerate(ln.spans) if sp.text == "\t"), None)
            lsp = ln.spans[:tab_idx] if tab_idx is not None else []
            rsp = ln.spans[tab_idx + 1:] if tab_idx is not None else []
            left_text = "".join(s.text for s in lsp).strip()
            right_text = "".join(s.text for s in rsp).strip()
            left_bold = bool([s for s in lsp if s.text.strip()]) and all(s.bold for s in lsp if s.text.strip())
            right_bold = bool([s for s in rsp if s.text.strip()]) and all(s.bold for s in rsp if s.text.strip())
            left_x1 = max((s.x1 for s in lsp if s.x1 > s.x0), default=split_x)
        elif ln.x0 >= split_x - 15:
            left_text, left_bold = "", False
            right_text, right_bold = ln.text.strip(), ln.bold
        else:
            left_text, left_bold = ln.text.strip(), ln.bold
            right_text, right_bold = "", False

        gap = (ln.y0 - prev_ln.y1) if (prev_ln is not None and ln.page == prev_ln.page) else 999.0
        large_gap = prev_ln is not None and gap > max(ln.size * 0.85, line_gap * 1.45)
        prev_right_done = bool(rows and rows[-1]["right"] and rows[-1]["right"][-1][0].rstrip().endswith((".", "!", "?")))
        prev_is_bold_header = (
            len(rows) == 1
            and bool(rows[0]["left"] and rows[0]["right"])
            and all(b for _, b in rows[0]["left"] + rows[0]["right"])
            and bool(left_text)
            and not right_bold
        )
        new_row = (
            not rows
            or large_gap
            or prev_is_bold_header
            or (bool(left_text) and (
                not prev_has_left
                or prev_right_done
                or (bool(right_text) and bool(rows[-1]["right"]) and left_text[:1].isupper() and right_text[:1].isupper())
            ))
        )
        if new_row:
            rows.append({"left": [], "right": [], "left_x1": []})
        if left_text:
            rows[-1]["left"].append((left_text, left_bold))
            rows[-1]["left_x1"].append(left_x1)
        if right_text:
            rows[-1]["right"].append((right_text, right_bold))
        prev_ln = ln
        prev_has_left = bool(left_text)

    if len(rows) >= 2:
        r0 = rows[0]
        l_words = sum(len(t.split()) for t, _ in r0["left"])
        r_words = sum(len(t.split()) for t, _ in r0["right"])
        header_bold = bool(r0["left"] and r0["right"]) and all(b for _, b in r0["left"] + r0["right"])
        body_non_bold = any(not b for r in rows[1:] for _, b in r["right"])
        if header_bold and l_words <= 6 and r_words <= 6 and body_non_bold:
            rows = rows[1:]
    _join_wrapped_left(rows, min_left, split_x)
    # Lưới thẻ 2 cột (cả cột trái lẫn cột phải đều có tiêu đề đậm + dòng mô tả không đậm) -> không phải bảng 2 cột "Nhãn | Nội dung"
    if rows and sum(len(r["left"]) >= 2 and r["left"][0][1] and not r["left"][1][1] for r in rows) >= 2:
        return None
    return rows or None


# Cột phải của bảng là câu mô tả (trung bình trên 6 từ mỗi hàng) chứ không phải giá trị ngắn
def long_right(rows: list[dict]) -> bool:
    return sum(len(" ".join(t for t, _ in r["right"]).split()) for r in rows) / len(rows) > 6


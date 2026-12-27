# AI dựng lại các mục bộ luật chia sai: AI chỉ chỉ ra dòng nào vào đâu hoặc chép chữ từ CV gốc, app soát lại từng từ
"""Dùng trong bộ "hybrid" (ai_assist.py), cùng lượt gọi AI với lệnh sửa nhỏ.

Nguyên tắc (docs/data-privacy-policy.md, mục 3a):
- Trong lệnh rebuild, mỗi trường có thể trỏ tham chiếu dòng (số dòng, vài dòng liền nhau, hoặc đoạn cắt từ dòng) HOẶC
  ghi thẳng bằng chữ chép từ chính mục đó của CV gốc (có thể trộn hai cách trong cùng một mục). Dấu định dạng **đậm**
  trong chữ AI viết bị bỏ; chữ đậm chỉ giữ được khi trỏ số dòng.
- Chỉ sắp xếp lại trong ĐÚNG mục bộ luật đã chia (không thêm/bớt mục, giữ tiêu đề), loại mục nằm trong allowed_types.
- Một mục chỉ được nhận khi không bịa từ (giữ dấu tiếng Việt), không nhân đôi từ quá số lần trong mục gốc, dùng hết mọi
  dòng của mục (mỗi dòng phủ >= COVER_MIN số từ, đủ 100% con số); được bỏ duy nhất dòng toàn ký hiệu/hình trang trí.
  Sai một điều kiện -> giữ cả mục của bộ luật và ghi mã lý do vào log.
"""
import copy
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise

from pydantic import ValidationError

from infra import text_utils as tp
from infra.logging_setup import log_error
from services.ai.models import Section
from services.extraction.rules.common import dates, rulebook
from services.extraction.rules.common.patterns import label_of
from services.extraction.rules.reading.lines import marked_text, strip_bullet
from services.extraction.rules.structure import personal

log = logging.getLogger("app")

REBUILD_TYPES = ("text", "bullets", "tags", "cards", "experience", "education")   # loại mục AI được dựng lại
LIST_KEY = {"text": "paragraphs", "bullets": "bullets", "tags": "tags"}  # loại mục danh sách -> khoá chứa
MAX_REBUILD = 8          # số mục tối đa nhận dựng lại cho một CV
COVER_MIN = 0.9          # mỗi dòng của mục phải có >= 90% số từ nằm trong các trường trỏ tới nó
LINK_WORDS = frozenset({"tại", "at"})   # từ nối "<chức danh> tại <nơi làm>" (so CÓ dấu: "tài/tải" không phải từ nối)
NEGATIONS = frozenset({"khong", "chua", "chang", "no", "not", "never", "without"})   # từ phủ định (bỏ dấu): không được mất
PROJECT_TYPES = ("experience", "education", "career_path", "cards")   # như scrub_cv: mục được giữ link dự án
NOTE_REBUILT = "AI dựng lại mục này từ các dòng CV gốc — đối chiếu tab CV gốc"
NOTE_REATTACHED = "AI bỏ sót {n} dòng, app đã gắn lại theo thứ tự gốc — đối chiếu tab CV gốc"


# Một dòng gửi AI: thuộc mục nào (None = phần đầu CV), dòng gốc, chữ đã che, và cờ free (đầu CV chưa dùng -> được lấy)
@dataclass
class SourceLine:
    section: int | None
    line: object
    masked: str
    free: bool = False


# Kết quả dựng lại mục (kèm số liệu cho log và các mục bị lấy hết dòng để xoá)
@dataclass
class RebuildResult:
    done: dict[int, dict] = field(default_factory=dict)
    removed: set[int] = field(default_factory=set)
    rejected: Counter = field(default_factory=Counter)
    notes: list[tuple[str, str]] = field(default_factory=list)
    taken: int = 0
    snapped: int = 0
    reattached: int = 0


# Lỗi tham chiếu của một mục dựng lại; mã lý do ngắn do code đặt để đếm trong log (không chứa nội dung CV)
class _Reject(Exception):
    pass


# Một dòng gửi AI: "số|vị trí| chữ"
def line_row(n: int, ln, text: str, free: bool = False) -> str:
    flags = (" B" if ln.bold else "") + (" •" if ln.bullet else "") + (" free" if free else "")
    return f"{n}|p{ln.page} c{ln.col} x{ln.x0:.0f} y{ln.y0:.0f} s{ln.size:.1f}{flags}| {text}"


# Các loại mục AI được dựng lại cho một mục: theo loại bộ luật nhận từ tiêu đề + loại hiện tại + dạng danh sách
def allowed_types(raw_type: str | None, cur_type: str) -> tuple[str, ...]:
    if cur_type not in REBUILD_TYPES:
        return ()
    if raw_type not in REBUILD_TYPES:                       # "auto" / tiêu đề lạ: bộ luật tự đoán -> cho mọi loại
        return REBUILD_TYPES
    more = {"cards"} if raw_type == "tags" else set()       # mục kỹ năng: chia nhóm "tên nhóm + các ý" cũng hợp lệ
    return tuple(t for t in REBUILD_TYPES if t in {raw_type, cur_type, "text", "bullets"} | more)


# Dựng phần "CV GỐC" theo mục bộ luật đã chia; trả (chữ gửi AI, bảng số dòng -> SourceLine)
def render(header: list[tuple[object, str]], blocks: list[tuple[int, str, tuple[str, ...], list[tuple[object, str]]]]
           ) -> tuple[str, dict[int, SourceLine]]:
    """`header`: dòng đầu CV đã che. `blocks`: [(chỉ số mục, loại hiện tại, loại được dựng lại, dòng đã che)]."""
    rows: list[str] = []
    table: dict[int, SourceLine] = {}
    groups = [("== ĐẦU CV ==", None, header)]
    for i, cur, allowed, masked in blocks:
        can = "|".join(allowed) if allowed else "không"
        groups.append((f"== MỤC {i} (bộ đọc dựng: {cur}; dựng lại được: {can}) ==", i, masked))
    for title, sec, masked in groups:
        if not masked:
            continue
        rows.append(title)
        for item in masked:
            ln, text, free = item if len(item) == 3 else (item[0], item[1], False)
            n = len(table)
            table[n] = SourceLine(sec, ln, text, free=free)
            rows.append(line_row(n, ln, text, free=free))
    return "\n".join(rows), table


# Chữ của dòng như bộ luật dựng gạch đầu dòng: bỏ ký hiệu đầu dòng, giữ đánh dấu **đậm**, tab -> dấu cách
def _whole_text(ln) -> str:
    c = copy.copy(ln)
    strip_bullet(c)
    text = marked_text(c)
    if tp.strip_marks(text).strip() != c.text.strip():     # đánh dấu đậm lệch chữ (span còn ký hiệu đầu dòng)
        text = c.text
    return tp.collapse_spaces(text.replace("\t", " "))


# Chữ thường của dòng (không đánh dấu) để cắt đoạn con; tab -> " | " như bản gửi AI
def _plain_text(ln) -> str:
    c = copy.copy(ln)
    strip_bullet(c)
    return tp.collapse_spaces(c.text.replace("\t", " | "))


# Tìm đúng đoạn AI chép từ dòng gốc (không phân biệt hoa/thường, khoảng trắng mềm, không cắt giữa từ); không có -> None
def _cut(plain: str, piece: str) -> re.Match | None:
    words = piece.split()
    if not words:
        return None
    pat = r"\s+".join(re.escape(w) for w in words)
    pat = (r"(?<!\w)" if re.match(r"\w", words[0]) else "") + pat + (r"(?!\w)" if re.search(r"\w$", words[-1]) else "")
    m = re.search(pat, plain, re.IGNORECASE)
    return m if m and m.group(0).strip(" |") else None


# Các từ (giữ dấu tiếng Việt, chữ thường) để kiểm chống bịa và chống nhân đôi khi AI tự viết chữ
def _accented_words(text: str) -> list[str]:
    return re.findall(r"\w+", tp.strip_marks(text).lower())


# Các từ (bỏ dấu, chữ thường) để đo độ phủ
def _words(text: str) -> list[str]:
    return re.findall(r"\w+", tp.norm_match(tp.strip_marks(text)))


# Từ bắt buộc phải có trong các trường trỏ tới dòng: bỏ từ nối và nhãn trường ("Chức vụ: Kế toán" -> chỉ "Kế toán")
def _need_words(plain: str) -> list[str]:
    lab = label_of(plain)
    text = tp.strip_marks(lab[1] if lab else plain)
    links = LINK_WORDS | ({"tai"} if text.isascii() else set())   # CV viết không dấu: "tai" chỉ có thể là "tại"
    return [x for w in re.findall(r"\w+", text) if w.lower() not in links for x in _words(w)]


# Thời gian của công việc/học vấn: chỉ được là mốc thời gian (bỏ nhãn); còn chữ khác thì bước chuẩn hoá ngày sẽ làm mất
def _period(text: str | None) -> str | None:
    if not text:
        return text
    plain = tp.strip_marks(text)
    lab = label_of(plain)
    value = lab[1] if lab else plain
    p = dates.find_period(value)
    if not p or not p.is_range:
        return text                                         # không phải khoảng ngày: giữ nguyên, không bị chuẩn hoá
    if re.search(r"\w", value[:p.span[0]] + value[p.span[1]:]):
        raise _Reject("period_not_date")
    return value.strip()


# Dựng một mục từ tham chiếu dòng hoặc chữ AI viết, kiểm không dùng dòng ngoài mục, không bịa/nhân đôi, phủ đủ mọi dòng
class _Builder:
    # Nhận bảng dòng và tập số dòng của mục
    def __init__(self, table: dict[int, SourceLine], nums: set[int]):
        self.table, self.nums = table, nums
        self.whole: set[int] = set()                       # dòng đã dùng nguyên dòng
        self.parts: dict[int, list[tuple[int, int]]] = {}  # dòng đã cắt đoạn con -> vị trí các đoạn trong dòng
        self.cover: dict[int, list[str]] = {}              # chữ đã lấy từ mỗi dòng (đo độ phủ)
        self.written_texts: list[str] = []                 # chữ AI viết thẳng (dùng kiểm độ phủ)
        self.source_counts: Counter[str] = Counter()       # số lần xuất hiện của từng từ (có dấu) trong mục gốc
        for n in nums:
            self.source_counts.update(_accented_words(_plain_text(table[n].line)))
        self.used_counts: Counter[str] = Counter()         # số lần từ đã dùng (cả trỏ dòng lẫn viết thẳng)
        self.glued_used: Counter[str] = Counter()          # từ bị dính trong PDF đã được AI tách khoảng trắng
        self.snapped = 0                                   # số chuỗi chép lệch nhẹ đã nắn lại đúng chữ gốc
        self._recent_lines: list[int] = []                 # các dòng vừa dùng trong trường gần nhất (để neo gắn dòng sót)

    # Lấy và xoá danh sách dòng vừa dùng cho phần tử hiện tại
    def pop_recent_lines(self) -> list[int]:
        lines = list(self._recent_lines)
        self._recent_lines.clear()
        return lines

    # Ghi nhận từ đã dùng từ một đoạn trỏ dòng; AI đã chép chữ của dòng này vào trường khác rồi lại trỏ dòng -> nhân đôi
    def _record_used(self, text: str) -> str:
        counts = Counter(_accented_words(text))
        if any(self.used_counts[w] + cnt > self.source_counts[w] for w, cnt in counts.items()):
            raise _Reject("text_repeated")
        self.used_counts.update(counts)
        return text

    # Thử nắn chuỗi chép lệch nhẹ (khác dấu hoặc lệch <= 1 từ ở cụm >= 4 từ) về đúng đoạn gốc trong mục
    def _find_snap(self, clean: str) -> str | None:
        w_clean = _words(clean)
        if not w_clean:
            return None
        nums_clean = re.findall(r"\d+", clean)
        lengths = [len(w_clean)] + ([len(w_clean) - 1, len(w_clean) + 1] if len(w_clean) >= 4 else [])
        for n in sorted(self.nums):
            plain = _plain_text(self.table[n].line)
            spans = [m for m in re.finditer(r"\w+", plain) if tp.norm_match(m.group(0))]
            w_line = [tp.norm_match(m.group(0)) for m in spans]
            for k in lengths:
                if k <= 0 or k > len(w_line):
                    continue
                for s in range(len(w_line) - k + 1):
                    cand_w = w_line[s:s + k]
                    orig = plain[spans[s].start():spans[s + k - 1].end()]
                    if re.findall(r"\d+", orig) != nums_clean:
                        continue
                    if cand_w == w_clean:
                        self._recent_lines.append(n)
                        return orig
                    if len(w_clean) >= 4 and k >= 4 and _word_diff(w_clean, cand_w) <= 1:
                        self._recent_lines.append(n)
                        return orig
        return None

    # Kiểm tra một chuỗi AI tự viết thẳng: bỏ định dạng **đậm**, không chứa chỗ đã che, mọi từ có trong mục (hoặc nắn về chữ gốc) và không nhân đôi
    def _accept_written(self, raw: str, optional: bool) -> str | None:
        if "[HỌ TÊN]" in raw or "[ĐÃ CHE]" in raw:
            raise _Reject("text_ungrounded")
        clean = tp.collapse_spaces(tp.strip_marks(raw))
        if not clean:
            if optional:
                return None
            raise _Reject("missing_field")
        words = _accented_words(clean)
        matched_source: list[str] = []
        i = 0
        ungrounded = False
        while i < len(words):
            w = words[i]
            if w in self.source_counts:
                matched_source.append(w)
                i += 1
                continue
            # Cho phép tách từ bị dính khoảng trắng trong PDF (vd "BIDashboard" -> "BI Dashboard")
            span = next(
                (k for k in (2, 3) if i + k <= len(words) and "".join(words[i:i + k]) in self.source_counts),
                None,
            )
            if span:
                glued = "".join(words[i:i + span])
                matched_source.append(glued)
                self.glued_used[glued] += 1
                i += span
                continue
            ungrounded = True
            break
        if ungrounded:
            snapped = self._find_snap(clean)
            if not snapped:
                raise _Reject("text_ungrounded")
            clean = snapped
            matched_source = _accented_words(clean)
            self.snapped += 1
        counts = Counter(matched_source)
        for w, cnt in counts.items():
            if self.used_counts[w] + cnt > self.source_counts[w]:
                raise _Reject("text_repeated")
        self.used_counts.update(counts)
        self.written_texts.append(clean)
        # Ghi nhận dòng nguồn nếu khớp gần đúng một dòng (hỗ trợ neo vị trí gắn dòng sót)
        if not ungrounded:
            w_clean = _words(clean)
            for n in sorted(self.nums):
                if w_clean and all(w in _words(_plain_text(self.table[n].line)) for w in w_clean[:3]):
                    self._recent_lines.append(n)
                    break
        return clean

    # Đổi một tham chiếu dòng hoặc chuỗi chữ AI viết thành chữ; None khi trường được phép trống
    def text(self, ref, optional: bool = False) -> str | None:
        if ref is None:
            if optional:
                return None
            raise _Reject("missing_field")
        if isinstance(ref, str):
            return self._accept_written(ref, optional)
        if isinstance(ref, int) and not isinstance(ref, bool):
            ref = [ref]
        if isinstance(ref, list):
            if not ref or not all(isinstance(n, int) and not isinstance(n, bool) for n in ref) \
                    or any(b <= a for a, b in pairwise(ref)):
                raise _Reject("bad_ref")
            for n in ref:
                if n not in self.nums:
                    raise _Reject("line_outside")
                if n in self.whole or n in self.parts:
                    raise _Reject("line_reused")
            texts = [_whole_text(self.table[n].line) for n in ref]
            for n, t in zip(ref, texts):
                self.whole.add(n)
                self.cover.setdefault(n, []).append(t)
                self._recent_lines.append(n)
            return self._record_used(tp.collapse_spaces(" ".join(texts)))
        if isinstance(ref, dict) and len(ref) == 1 and ("ref" in ref or "line" in ref):
            inner = next(iter(ref.values()))
            if not isinstance(inner, str):
                return self.text(inner, optional)              # AI bọc thêm một lớp: {"ref": n} / {"line": [n, n+1]}
        if isinstance(ref, dict):
            n, piece = ref.get("line"), ref.get("text")
            if isinstance(n, list) and isinstance(piece, str):
                # {"line": [n, n+1], "text": ...}: chỉ nhận khi đoạn chép đủ trọn các dòng đó -> như [n, n+1];
                # AI hay ghi khoảng [đầu, cuối] ("[50, 55]" = dòng 50..55): chữ khớp trọn khoảng thì hiểu là khoảng
                if (len(n) == 2 and all(isinstance(k, int) and not isinstance(k, bool) for k in n)
                        and n[0] + 1 < n[1] <= n[0] + 30):
                    span = list(range(n[0], n[1] + 1))
                    if _words(piece) == _words(" ".join(_plain_text(self.table[k].line) for k in span if k in self.table)):
                        n = span
                joined = " ".join(_plain_text(self.table[k].line) for k in n if k in self.table)
                if _words(piece) != _words(joined):
                    raise _Reject("not_in_line")
                return self.text(n, optional)
            if not isinstance(n, int) or isinstance(n, bool) or not isinstance(piece, str):
                raise _Reject("bad_ref")
            if n not in self.nums:
                raise _Reject("line_outside")
            m = _cut(_plain_text(self.table[n].line), piece)
            if not m:
                raise _Reject("not_in_line")
            if n in self.whole or any(m.start() < e and s < m.end() for s, e in self.parts.get(n, [])):
                raise _Reject("line_reused")                # hai đoạn chồng lên nhau = chép một chữ vào hai trường
            cut = m.group(0).strip(" |")
            self.parts.setdefault(n, []).append(m.span())
            self.cover.setdefault(n, []).append(cut)
            self._recent_lines.append(n)
            return self._record_used(cut)
        raise _Reject("bad_ref")

    # Danh sách tham chiếu -> danh sách chữ (bỏ phần tử rỗng)
    def texts(self, refs) -> list[str]:
        if refs is None:
            return []
        if not isinstance(refs, list):
            raise _Reject("bad_ref")
        return [t for t in (self.text(r, optional=isinstance(r, str)) for r in refs) if t]

    # Mọi dòng của mục đều được dùng (trừ dòng ký hiệu được bỏ); dòng bị quên trọn (hoặc bị đưa nhầm vào drop)
    # trả về để app tự gắn lại; dòng chỉ dùng một phần hoặc mất con số vẫn bị loại
    def check_cover(self, drop) -> list[int]:
        drop = drop if isinstance(drop, list) else []
        symbol_drops: set[int] = set()
        for n in drop:
            if not isinstance(n, int) or isinstance(n, bool) or n not in self.nums or n in self.cover:
                raise _Reject("bad_drop")
            if not any(ch.isalnum() for ch in self.table[n].line.text):
                symbol_drops.add(n)
        written_pool: Counter[str] = Counter(_words(" ".join(self.written_texts)))
        forgotten: list[int] = []
        for n in sorted(self.nums - symbol_drops):
            got = self.cover.get(n)
            need = _need_words(_plain_text(self.table[n].line))
            line_pool: Counter[str] = Counter(_words(" ".join(got or [])))
            matched = 0
            missing_num = False
            missing_neg = False
            for w in need:
                if line_pool[w] > 0:
                    line_pool[w] -= 1
                    matched += 1
                elif written_pool[w] > 0:
                    written_pool[w] -= 1
                    matched += 1
                elif self.glued_used[w] > 0:
                    self.glued_used[w] -= 1
                    matched += 1
                elif any(c.isdigit() for c in w):
                    missing_num = True
                elif w in NEGATIONS:
                    missing_neg = True                      # mất "không/chưa/not" là đảo nghĩa, dù vẫn đủ 90% số từ
            if missing_neg and matched:
                raise _Reject("missing_negation")
            if got:
                # Dòng đã được dùng một phần -> mất số hoặc thiếu chữ giữa dòng là lỗi thật, vẫn bỏ cả mục
                if missing_num:
                    raise _Reject("missing_number")
                if need and matched / len(need) < COVER_MIN:
                    raise _Reject("missing_words")
            elif matched == 0 and need:
                # AI quên trọn dòng (hoặc đưa nhầm vào drop): gắn lại theo thứ tự gốc
                forgotten.append(n)
            elif need and (missing_num or matched / len(need) < COVER_MIN):
                if missing_num:
                    raise _Reject("missing_number")
                raise _Reject("missing_words")
        return forgotten


# Số từ khác biệt tối đa theo LCS giữa hai danh sách từ
def _word_diff(a: list[str], b: list[str]) -> int:
    m, n = len(a), len(b)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(m):
        for j in range(n):
            dp[i + 1][j + 1] = dp[i][j] + 1 if a[i] == b[j] else max(dp[i + 1][j], dp[i][j + 1])
    return max(m, n) - dp[m][n]


# Dựng nội dung một mục theo loại AI chọn và ghi lại neo dòng cho từng phần tử để gắn dòng sót
def _build(spec: dict, kind: str, b: _Builder) -> tuple[dict, list[tuple[int, tuple]]]:
    anchors: list[tuple[int, tuple]] = []
    if kind in LIST_KEY:
        key = LIST_KEY[kind]
        raw_items = spec.get(key)
        if raw_items is None:
            raise _Reject("empty")
        if not isinstance(raw_items, list):
            raise _Reject("bad_ref")
        items: list[str] = []
        for r in raw_items:
            b.pop_recent_lines()
            t = b.text(r, optional=isinstance(r, str))
            if t:
                idx = len(items)
                items.append(t)
                for ln_num in b.pop_recent_lines():
                    anchors.append((ln_num, ("list", key, idx)))
        if not items:
            raise _Reject("empty")
        return {key: items}, anchors
    if kind == "experience":
        jobs = []
        for job in spec.get("jobs") if isinstance(spec.get("jobs"), list) else []:
            if not isinstance(job, dict):
                raise _Reject("bad_ref")
            j_idx = len(jobs)
            b.pop_recent_lines()
            role, company = b.text(job.get("role"), True), b.text(job.get("company"), True)
            period = _period(b.text(job.get("period"), True))
            if not (role or company):
                raise _Reject("job_without_name")
            for ln_num in b.pop_recent_lines():
                anchors.append((ln_num, ("job", j_idx, 0, -1)))
            meta = []
            for r in (job.get("meta") if isinstance(job.get("meta"), list) else []):
                t = b.text(r, optional=isinstance(r, str))
                if t:
                    meta.append({"label": None, "text": t})
                for ln_num in b.pop_recent_lines():
                    anchors.append((ln_num, ("job", j_idx, 0, -1)))
            if job.get("meta") is not None and not isinstance(job.get("meta"), list):
                raise _Reject("bad_ref")
            groups = []
            for grp in job.get("groups") if isinstance(job.get("groups"), list) else []:
                if not isinstance(grp, dict):
                    raise _Reject("bad_ref")
                g_idx = len(groups)
                b.pop_recent_lines()
                title = b.text(grp.get("title"), True)
                for ln_num in b.pop_recent_lines():
                    anchors.append((ln_num, ("job", j_idx, g_idx, -1)))
                raw_bullets = grp.get("bullets")
                if raw_bullets is not None and not isinstance(raw_bullets, list):
                    raise _Reject("bad_ref")
                bullets: list[str] = []
                for r in (raw_bullets or []):
                    b.pop_recent_lines()
                    t = b.text(r, optional=isinstance(r, str))
                    if t:
                        b_idx = len(bullets)
                        bullets.append(t)
                        for ln_num in b.pop_recent_lines():
                            anchors.append((ln_num, ("job", j_idx, g_idx, b_idx)))
                if title or bullets:
                    groups.append({"title": title, "bullets": bullets})
            jobs.append({"company": company or "", "role": role, "period": period, "meta": meta, "groups": groups})
        if not jobs:
            raise _Reject("empty")
        return {"jobs": jobs}, anchors
    if kind == "cards":
        return _build_cards(spec, b, anchors), anchors
    items = []                                              # education
    for edu in spec.get("education") if isinstance(spec.get("education"), list) else []:
        if not isinstance(edu, dict):
            raise _Reject("bad_ref")
        e_idx = len(items)
        b.pop_recent_lines()
        title, detail = b.text(edu.get("title"), True), b.text(edu.get("detail"), True)
        if not title:                                       # chỉ ghi trường (không tên bằng): tên trường làm tiêu đề
            title, detail = detail, None
        if not title:
            raise _Reject("missing_field")
        period = _period(b.text(edu.get("period"), True))
        note = b.text(edu.get("note"), True)
        items.append({"title": title, "detail": detail, "period": period, "note": note})
        for ln_num in b.pop_recent_lines():
            anchors.append((ln_num, ("edu", e_idx)))
    if not items:
        raise _Reject("empty")
    return {"education": items}, anchors


# Dựng mục thẻ (tên nhóm + các ý) theo tham chiếu của AI, ghi neo dòng vào `anchors`
def _build_cards(spec: dict, b: _Builder, anchors: list[tuple[int, tuple]]) -> dict:
    cards: list[dict] = []
    for card in spec.get("cards") if isinstance(spec.get("cards"), list) else []:
        if not isinstance(card, dict) or not isinstance(card.get("items") or [], list):
            raise _Reject("bad_ref")
        c_idx = len(cards)
        b.pop_recent_lines()
        title = b.text(card.get("title"), True)
        anchors += [(n, ("card", c_idx, -1)) for n in b.pop_recent_lines()]
        items: list[str] = []
        for r in card.get("items") or []:
            t = b.text(r, optional=isinstance(r, str))
            used = b.pop_recent_lines()
            if t:
                anchors += [(n, ("card", c_idx, len(items))) for n in used]
                items.append(t)
        if title or items:
            cards.append({"title": (title or "").rstrip(" :"), "items": items})
    if not cards:
        raise _Reject("empty")
    return {"cards": cards}


# Chèn các dòng (vị trí trong danh sách gốc, chữ) theo thứ tự ngược để không lệch chỗ nhau; cùng chỗ thì giữ thứ tự gốc
def _insert_all(items: list[str], adds: list[tuple[int, str]]) -> None:
    for pos, text in sorted(adds, key=lambda a: a[0])[::-1]:
        items.insert(min(pos, len(items)), text)


# Gắn các dòng AI bỏ sót vào đúng vị trí theo thứ tự gốc dựa vào dòng đã dùng đứng ngay trước nó
def _reattach_lines(sec: dict, kind: str, forgotten: list[int], b: _Builder,
                    anchors: list[tuple[int, tuple]]) -> int:
    if not forgotten:
        return 0
    anchors_sorted = sorted(anchors, key=lambda x: x[0])
    if kind in LIST_KEY:
        adds = []
        for n in sorted(forgotten):
            text = _whole_text(b.table[n].line)
            if not text:
                continue
            prev = max((a for a in anchors_sorted if a[0] < n), key=lambda a: a[0], default=None)
            adds.append((prev[1][2] + 1 if prev else 0, text))
        _insert_all(sec[LIST_KEY[kind]], adds)
        return len(forgotten)
    if kind == "experience":
        by_group: dict[tuple[int, int], list[tuple[int, str]]] = {}
        for n in sorted(forgotten):
            text = _whole_text(b.table[n].line)
            if not text:
                continue
            prev = max((a for a in anchors_sorted if a[0] < n), key=lambda a: a[0], default=None)
            j_idx, g_idx, b_idx = (prev[1][1], prev[1][2], prev[1][3]) if prev else (0, 0, -1)
            j_idx = min(j_idx, len(sec["jobs"]) - 1)
            job = sec["jobs"][j_idx]
            if not job["groups"]:
                job["groups"].append({"title": None, "bullets": []})
                g_idx = 0
            g_idx = min(g_idx, len(job["groups"]) - 1)
            # b_idx = -1: dòng đứng ngay sau chức danh/công ty/tên nhóm -> đầu danh sách
            by_group.setdefault((j_idx, g_idx), []).append((b_idx + 1, text))
        for (j_idx, g_idx), adds in by_group.items():
            _insert_all(sec["jobs"][j_idx]["groups"][g_idx]["bullets"], adds)
        return len(forgotten)
    if kind == "cards":
        by_card: dict[int, list[tuple[int, str]]] = {}
        for n in sorted(forgotten):
            text = _whole_text(b.table[n].line)
            if text:
                prev = max((a for a in anchors_sorted if a[0] < n), key=lambda a: a[0], default=None)
                c_idx, i_idx = (prev[1][1], prev[1][2]) if prev else (0, -1)
                by_card.setdefault(c_idx, []).append((i_idx + 1, text))
        for c_idx, adds in by_card.items():
            _insert_all(sec["cards"][c_idx]["items"], adds)
        return len(forgotten)
    for n in forgotten:                                     # education
        text = _whole_text(b.table[n].line)
        if not text:
            continue
        prev = max((a for a in anchors_sorted if a[0] < n), key=lambda a: a[0], default=None)
        e_idx = min(prev[1][1], len(sec["education"]) - 1) if prev else 0
        edu = sec["education"][e_idx]
        edu["note"] = f"{edu['note']}; {text}" if edu.get("note") else text
    return len(forgotten)


# Bộ luật có giữ link trong mục này không (mục dự án/kinh nghiệm/học vấn); AI đổi loại mục không được nới cách lọc link
def _keeps_links(old: dict) -> bool:
    hit = rulebook.match_heading(old.get("title") or "")
    return old.get("type") in PROJECT_TYPES or bool(hit and hit[0] == "projects")


# AI lấy HẾT dòng của một mục mà quên ghi {"remove": true} cho mục đó -> tự thêm (không mất dòng nào vì đã sang mục khác)
def _drop_emptied_sections(specs: dict[int, dict], table: dict[int, SourceLine]) -> None:
    taken = {n for i, s in specs.items() if isinstance(s.get("take"), list) for n in s["take"]
             if isinstance(n, int) and n in table and table[n].section not in (None, i)}
    for j in {table[n].section for n in taken} - set(specs):
        if all(n in taken for n, sl in table.items() if sl.section == j):
            specs[j] = {"section": j, "remove": True}


# Kiểm và dựng lại các mục (hỗ trợ chuyển dòng giữa các mục qua take/remove và gắn lại dòng sót)
def rebuild_all(cv: dict, rebuild, table: dict[int, SourceLine], allowed: dict[int, tuple[str, ...]]
                ) -> RebuildResult:
    """Kiểm theo từng nhóm mục liên quan nhau bởi `take`; một mục trong nhóm lỗi -> bỏ cả nhóm."""
    res = RebuildResult()
    if rebuild is None:
        return res
    if not isinstance(rebuild, list):
        res.rejected["bad_spec"] += 1
        return res

    # Bước 1: phân tích các spec theo số mục và kiểm hợp lệ cơ bản
    specs_by_sec: dict[int, dict] = {}
    for spec in rebuild:
        if not isinstance(spec, dict):
            res.rejected["bad_spec"] += 1
            continue
        i = spec.get("section")
        if not isinstance(i, int) or isinstance(i, bool) or i in specs_by_sec or not (0 <= i < len(cv.get("sections") or [])):
            res.rejected["bad_section"] += 1
            continue
        if spec.get("remove") is True:
            specs_by_sec[i] = spec
            continue
        if i not in allowed:
            res.rejected["bad_section"] += 1
            continue
        if spec.get("type") not in allowed[i]:
            res.rejected["type_not_allowed"] += 1
            continue
        specs_by_sec[i] = spec

    _drop_emptied_sections(specs_by_sec, table)

    # Bước 2: phân tích `take` (dòng lấy từ mục khác hoặc từ đầu CV có cờ free)
    taken_by: dict[int, int] = {}                           # số dòng -> chỉ số mục lấy
    takes_of: dict[int, set[int]] = {}                      # chỉ số mục -> tập số dòng nó lấy
    given_away: dict[int, set[int]] = {}                    # chỉ số mục nguồn -> tập số dòng bị lấy đi
    edges: dict[int, set[int]] = {i: set() for i in specs_by_sec}
    bad_sec_reasons: dict[int, str] = {}

    for i, spec in specs_by_sec.items():
        if spec.get("remove") is True:
            continue
        raw_take = spec.get("take")
        if raw_take is None:
            takes_of[i] = set()
            continue
        if not isinstance(raw_take, list):
            bad_sec_reasons[i] = "take_not_allowed"
            continue
        tset: set[int] = set()
        for n in raw_take:
            if not isinstance(n, int) or isinstance(n, bool) or n not in table:
                bad_sec_reasons[i] = "take_not_allowed"
                break
            sl = table[n]
            if sl.section == i:
                continue                                    # dòng vốn thuộc mục này: AI ghi thừa, không sai gì
            if sl.section is None and not sl.free:
                bad_sec_reasons[i] = "take_not_allowed"
                break
            if sl.section is not None and cv["sections"][sl.section].get("type") == "references":
                bad_sec_reasons[i] = "take_not_allowed"
                break
            if n in taken_by:
                bad_sec_reasons[i] = "take_twice"
                bad_sec_reasons[taken_by[n]] = "take_twice"
                edges.setdefault(i, set()).add(taken_by[n])
                edges.setdefault(taken_by[n], set()).add(i)
                break
            taken_by[n] = i
            tset.add(n)
            if sl.section is not None:
                if sl.section not in specs_by_sec:
                    bad_sec_reasons[i] = "take_orphan"
                else:
                    given_away.setdefault(sl.section, set()).add(n)
                    edges.setdefault(i, set()).add(sl.section)
                    edges.setdefault(sl.section, set()).add(i)
        takes_of[i] = tset

    # Bước 3: gom các mục thành từng nhóm liên thông để nhận hoặc bỏ cùng nhau
    visited: set[int] = set()
    for start in specs_by_sec:
        if start in visited:
            continue
        comp: list[int] = []
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in visited or cur not in specs_by_sec:
                continue
            visited.add(cur)
            comp.append(cur)
            stack.extend(edges.get(cur, ()))

        # Nếu bất kỳ mục nào trong nhóm đã lỗi ở bước take -> bỏ cả nhóm
        err = next((bad_sec_reasons[idx] for idx in comp if idx in bad_sec_reasons), None)
        if err:
            res.rejected[err] += len(comp)
            continue

        comp_done: dict[int, dict] = {}
        comp_removed: set[int] = set()
        comp_notes: list[tuple[str, str]] = []
        comp_taken = comp_snapped = comp_reattached = 0
        try:
            for i in comp:
                spec = specs_by_sec[i]
                sec_nums = {n for n, sl in table.items() if sl.section == i}
                remaining = (sec_nums - given_away.get(i, set())) | takes_of.get(i, set())
                if spec.get("remove") is True:
                    if not sec_nums:
                        # mục không có dòng nào gửi AI (Người tham chiếu, thông tin cá nhân...): không được bỏ
                        raise _Reject("remove_not_allowed")
                    if remaining:
                        raise _Reject("missing_line")
                    comp_removed.add(i)
                    continue
                if not remaining:
                    raise _Reject("source_left_empty")
                if len(res.done) + len(comp_done) >= MAX_REBUILD:
                    raise _Reject("over_limit")
                kind = spec["type"]
                b = _Builder(table, remaining)
                old = cv["sections"][i]
                built_body, anchors = _build(spec, kind, b)
                sec = {"type": kind, "title": old.get("title") or "", **built_body}
                forgotten = b.check_cover(spec.get("drop"))
                reatt = _reattach_lines(sec, kind, forgotten, b, anchors)
                found = personal.scrub_cv({"sections": [sec]}, set(), captured=None, keep_project_links=_keeps_links(old))
                sec = Section.model_validate(sec).model_dump()
                if sec == Section.model_validate(old).model_dump() and not takes_of.get(i) and not given_away.get(i):
                    raise _Reject("same")
                comp_done[i] = sec
                comp_taken += len(takes_of.get(i, set()))
                comp_snapped += b.snapped
                comp_reattached += reatt
                if reatt:
                    comp_notes.append((f"sections[{i}]", NOTE_REATTACHED.format(n=reatt)))
                comp_notes += [(f"sections[{i}]" + path.removeprefix("sections[0]"), msg) for path, msg in found]
        except _Reject as e:        # mục AI dựng không đạt kiểm tra: đếm mã lý do, ghi chung ở dòng log AI_REVIEW
            res.rejected[str(e)] += 1
            continue
        except ValidationError:
            log_error(log, "AI_REBUILD_INVALID", "Mục AI dựng lại sai cấu trúc hồ sơ — giữ mục của bộ luật",
                      exc_info=False, level=logging.WARNING)
            res.rejected["invalid"] += 1
            continue

        res.done.update(comp_done)
        res.removed.update(comp_removed)
        res.notes.extend(comp_notes)
        res.taken += comp_taken
        res.snapped += comp_snapped
        res.reattached += comp_reattached
    return res


# Giữ chữ ký 3-tuple cho các test cũ gọi trực tiếp rebuild_sections
def rebuild_sections(cv: dict, rebuild, table: dict[int, SourceLine], allowed: dict[int, tuple[str, ...]]
                     ) -> tuple[dict[int, dict], Counter, list[tuple[str, str]]]:
    res = rebuild_all(cv, rebuild, table, allowed)
    return res.done, res.rejected, res.notes

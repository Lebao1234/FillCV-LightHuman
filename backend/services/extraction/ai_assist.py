# Bộ trích xuất "hybrid": bộ luật bóc CV, rồi AI rà soát lần cuối: trả lệnh sửa nhỏ hoặc dựng lại mục chia sai — CHỈ DÙNG THỬ
"""Luồng: RulesExtractor -> che thông tin cá nhân -> gửi AI chữ CV (chia theo mục bộ luật) + kết quả bộ luật dạng gọn
-> AI trả {"ok": true} (không sửa gì), danh sách lệnh sửa (set / join / move) và/hoặc các mục dựng lại theo số dòng
("rebuild", kiểm trong ai_rewrite.py) -> app kiểm TỪNG lệnh / TỪNG mục rồi mới áp dụng.

Nguyên tắc (docs/data-privacy-policy.md, mục 3a):
- Mặc định TẮT: chỉ chạy khi CV_EXTRACTOR=hybrid và có AI_API_KEY. Đây là chỗ DUY NHẤT trong app gửi dữ liệu ra ngoài.
- Chỉ gửi CHỮ đã che: họ tên -> [HỌ TÊN]; SĐT, email, link, ngày/năm sinh -> [ĐÃ CHE]; dòng địa chỉ, mục thông tin
  cá nhân và người tham chiếu bị bỏ. Không tìm ra họ tên thì không gọi AI. Không gửi ảnh, không gửi file gốc.
- KHÔNG ghi prompt hay câu trả lời của AI vào log; log chỉ có mã lỗi và con số.
- AI không gõ chữ mới, không xoá được nội dung: chỉ thay một trường bằng chữ CÓ trong CV gốc, nối các dòng liền nhau,
  chuyển một dòng sang trường khác, hoặc sắp xếp lại các dòng của một mục có sẵn (app chép chữ từ dòng gốc, mục phải dùng
  hết mọi dòng; chỉ được bỏ dòng toàn ký hiệu). Lệnh/mục sai bị bỏ riêng; phần đúng vẫn áp dụng.
- Lỗi mạng / hết giờ / quá hạn mức / trả sai khuôn -> giữ nguyên kết quả bộ luật.
"""
import copy
import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from difflib import SequenceMatcher

from infra import settings
from infra import text_utils as tp
from infra.logging_setup import log_error
from services.extraction import ai_rewrite, base
from services.extraction.rules import analysis
from services.extraction.rules.common import dates
from services.extraction.rules.common.patterns import ADDRESS, HOME_ADDRESS
from services.extraction.rules.extractor import RulesExtractor
from services.extraction.rules.structure import personal
from services.privacy import checks

log = logging.getLogger("app")

MASK_NAME, MASK_PII = "[HỌ TÊN]", "[ĐÃ CHE]"
BIRTH_YEAR_RE = re.compile(
    r"(?:\b(?:năm\s*sinh|nam\s*sinh|sinh\s*năm|sinh\s*nam|ngày\s*sinh|ngay\s*sinh|birth\s*year|yob|dob"
    r"|date\s*of\s*birth)\b|\bns\s*[:：])\s*[:：\-]?\s*(?:\d{1,2}\s*[/.\-]\s*){0,2}(?:19|20)\d{2}\b",
    re.IGNORECASE,
)
MIN_TOKEN_SHARE = 0.85        # tỉ lệ từ của chuỗi AI đưa vào phải có trong CV gốc (so không dấu)
MAX_PATCHES = 20              # số lệnh sửa tối đa nhận cho một CV; thừa thì bỏ phần sau
SET_MAX_DROPPED = 1           # lệnh set được bỏ tối đa 1 từ của chữ cũ (sửa chữ OCR đọc sai) mà trường bên cạnh không giữ
REVIEW_TYPES = ("text", "bullets", "tags", "cards", "experience", "education")   # loại mục gửi AI rà soát
REVIEW_CONFIDENCE = 0.6       # mục AI đã sửa -> nhãn "Cần xem" trên giao diện
NOTE_AI = "AI ({model}) đã sửa {n} chỗ bộ đọc bóc sai — đối chiếu các mục đánh dấu với tab CV gốc"

PROMPT = """Bạn rà soát kết quả bóc tách CV của một bộ đọc tự động. Bạn nhận:
1) CV GỐC: các dòng chữ `số|p<trang> c<cột> x<lề trái> y<toạ độ dọc> s<cỡ chữ> [B=đậm] [•=gạch đầu dòng]| chữ`
   (thứ tự dòng là ước đoán; CV nhiều cột/timeline có thể đặt cột ngày cạnh khối công việc cùng hàng dọc).
   Các dòng được nhóm theo mục bộ đọc đã chia: `== MỤC i (bộ đọc dựng: <loại>; dựng lại được: <các loại>) ==`.
2) KẾT QUẢ BỘ ĐỌC: mỗi dòng `đường_dẫn = "giá trị"`.
3) CHỖ BỘ ĐỌC NGHI SAI (nếu có): các mục/công việc bộ đọc tự thấy không chắc — xem kỹ các chỗ này trước.
Thông tin cá nhân đã được che ([HỌ TÊN], [ĐÃ CHE]) — bỏ qua chúng.

Chỉ sửa LỖI BÓC TÁCH RÕ RÀNG, ví dụ: chức danh/công ty/tên trường bị cắt hoặc lẫn sang trường khác (vd tên công ty
dính phần chức danh ở cuối "CÔNG TY A - ĐIỀU HÀNH" thì tách "- Điều hành" về role); một câu bị ngắt thành nhiều
gạch đầu dòng; ngày tháng nằm sai chỗ; ngành và trường bị gộp; lỗi chính tả rõ ràng do nhận dạng ảnh (OCR) như
"mỗn học" -> "môn học", "Vâm việc" -> "Làm việc", "nhối hợp" -> "phối hợp", hoặc ký tự rác do biểu tượng ở cuối
dòng ("Chứng chỉ Tiếng Anh B2 – Ñ" -> "Chứng chỉ Tiếng Anh B2"). KHÔNG viết lại câu, KHÔNG dịch, KHÔNG sửa văn phong,
KHÔNG thêm thông tin. Chữ đưa vào phải chép từ CV GỐC (chỉ sửa chữ bị sai chính tả OCR).

Trả về DUY NHẤT một JSON. Không có lỗi: {"ok": true}
Có lỗi: {"ok": false, "patches": [ ... ], "rebuild": [ ... ]} (có thể chỉ một trong hai).
"patches": tối đa 20 lệnh sửa nhỏ, mỗi lệnh là một trong:
- {"op": "set", "path": "<đường dẫn một trường chữ có sẵn>", "value": "<chữ đúng, chép từ CV gốc>"}
- {"op": "join", "path": "<đường dẫn danh sách bullets/paragraphs, vd sections[0].jobs[1].groups[0].bullets>", "from": i, "to": j}
  (nối các phần tử i..j liền nhau thành một; app tự ghép chữ)
- {"op": "move", "from": "<đường dẫn một phần tử danh sách hoặc một dòng meta[k].text>", "to": "<đường dẫn trường chữ đang trống>"}
  (vd chuyển "09/2021-06/2024" đang nằm trong thẻ kỹ năng sang sections[0].jobs[0].period)
Quy ước:
- Đường dẫn chỉ dùng các đường dẫn có trong KẾT QUẢ BỘ ĐỌC; chỉ số tính theo KẾT QUẢ BỘ ĐỌC ban đầu — đối chiếu đúng
  chỉ số [i] in sẵn ở đầu mỗi dòng trước khi trả.
- join chỉ dùng khi phần tử sau là phần tiếp của cùng một câu (thường mở đầu bằng chữ thường hoặc dấu ngoặc).
- Kinh nghiệm: "<chức danh> tại <nơi làm>" -> role = chức danh đầy đủ, company = nơi làm.
- Công việc trống company/role mà tên công ty/chức danh nằm ở meta hoặc gạch đầu dòng của CHÍNH công việc đó -> move.
  KHÔNG lấy tên công ty, chức danh, thời gian của công việc khác để điền vào chỗ trống; không tìm thấy thì để trống.
- Sửa chính tả chỉ khi chữ đúng gần giống chữ sai (khác dấu hoặc 1 chữ cái); không chắc từ đúng là gì thì để nguyên.
- Học vấn: title = ngành/bằng cấp, detail = tên trường; nếu bộ đọc gộp cả hai vào title thì dùng hai lệnh set
  (title = ngành, detail = tên trường).

"rebuild": dựng lại cả một MỤC khi bộ đọc chia sai cấu trúc — công việc bị gộp hoặc bị tách sai, gạch đầu dòng nằm nhầm
công việc, cả mục kinh nghiệm/học vấn thành gạch đầu dòng hoặc thành thẻ (cards), ngành và trường lẫn nhau, thẻ kỹ năng bị cắt vụn, hoặc có
dòng nằm nhầm mục / dòng ở `== ĐẦU CV ==` có cờ `free` chưa xếp mục... Khi đó KHÔNG vá bằng nhiều lệnh nhỏ và KHÔNG
gửi patch nào cho mục đó. Mỗi phần tử:
{"section": i, "type": "<một loại trong 'dựng lại được' của MỤC i>", "take": [n, ...], ...nội dung, "drop": [n]}
- "take" (tuỳ chọn): danh sách số dòng lấy thêm từ mục khác hoặc từ `== ĐẦU CV ==` có cờ `free` để đưa vào MỤC i.
  Nếu lấy dòng từ MỤC j, thì MỤC j CŨNG phải nằm trong "rebuild": dựng lại với các dòng còn lại, hoặc ghi
  {"section": j, "remove": true} nếu MỤC j bị lấy hết dòng. Không lấy dòng ở `== ĐẦU CV ==` không có cờ `free`
  và không lấy dòng mục Người tham chiếu.
- Giá trị mỗi trường (val) có thể là:
  1) Chuỗi chữ chép NGUYÊN VĂN (đúng dấu tiếng Việt, đúng chính tả) từ các dòng thuộc MỤC i hoặc từ "take" (khi tách nhiều trường từ một dòng, vd "Kế toán | Công ty ABC");
  2) Tham chiếu dòng: n (cả dòng n, giữ được chữ in đậm) | [n, n+1] (các dòng ghép thành một câu).
  Có thể trộn cả hai cách trong cùng một mục.
- Nội dung theo loại:
  experience: "jobs": [{"role": val|null, "company": val|null, "period": val|null, "meta": [val],
                        "groups": [{"title": val|null, "bullets": [val]}]}]
  education: "education": [{"title": val, "detail": val|null, "period": val|null, "note": val|null}]
  cards: "cards": [{"title": val|null, "items": [val]}]   (nhóm kỹ năng: tên nhóm + các ý của nhóm)
  bullets: "bullets": [val]   text: "paragraphs": [val]   tags: "tags": [val]
- Bắt buộc: chỉ dùng chữ/dòng thuộc MỤC i (cộng "take", trừ dòng đã chuyển sang mục khác); dùng HẾT mọi chữ và con số
  (không bịa từ, không lặp lại); không lấy chữ từ mục khác nếu không đưa số dòng vào "take";
  giữ thứ tự gốc của gạch đầu dòng; không thêm mục mới.
- "period" chỉ chứa phần mốc thời gian.
- "drop" chỉ dành cho dòng toàn ký hiệu/hình trang trí (không có chữ, không có số).
- Kinh nghiệm: mỗi công việc phải có role hoặc company; dòng mô tả công ty, địa điểm, quy mô -> "meta"."""

_sem_lock = threading.Lock()
_sem: threading.BoundedSemaphore | None = None
_last_usage = threading.local()


# Số token của lượt gọi AI gần nhất trong luồng này (chỉ số liệu, để ghi log)
def last_usage() -> dict:
    return getattr(_last_usage, "value", {}) or {}


# Lỗi khi gọi AI (mạng, hết giờ, hạn mức, câu trả lời sai khuôn) — thông điệp do code soạn, không chứa nội dung CV
class AIError(Exception):
    pass


# Semaphore giới hạn số lượt gọi AI cùng lúc (tạo một lần theo AI_MAX_CONCURRENT)
def _semaphore() -> threading.BoundedSemaphore:
    global _sem
    with _sem_lock:
        if _sem is None:
            _sem = threading.BoundedSemaphore(settings.ai_max_concurrent())
        return _sem


# Che năm sinh, địa chỉ nhà viết đủ và liên hệ trong một chuỗi trước khi gửi AI
def _mask_pii(text: str) -> str:
    text = HOME_ADDRESS.sub(MASK_PII, BIRTH_YEAR_RE.sub(MASK_PII, text))
    for _kind, value in checks.scan_text(text):
        text = text.replace(value, MASK_PII)
    return text


# Che thông tin cá nhân trong các dòng chữ trước khi gửi ra ngoài; trả các dòng đã che (bỏ dòng không được gửi)
def mask_lines(lines: list, personal_ids: set[int], full_name: str | None,
               header_ids: frozenset[int] | set[int] = frozenset(),
               name_ids: frozenset[int] | set[int] = frozenset()) -> list[tuple[object, str]]:
    """Dòng địa chỉ chỉ bị bỏ ở phần đầu CV (trước tiêu đề mục đầu tiên) — trong thân bài, dòng có số + tên tỉnh
    thường là dòng công việc ("03/2025-04/2025 Trường THCS Hoà Bình"), bỏ là mất nội dung."""
    name_key = tp.norm_match(full_name or "")
    out = []
    for ln in lines:
        text = tp.collapse_spaces(ln.text.replace("\t", " | "))
        if not text or id(ln) in personal_ids:
            continue
        if (id(ln) in header_ids and ADDRESS.search(text) and (re.search(r"\d", text) or "," in text)
                and not personal._prose_not_address(text)):
            continue                                            # dòng địa chỉ: bỏ hẳn
        if id(ln) in name_ids or (name_key and tp.norm_match(text) == name_key):
            text = MASK_NAME
        elif full_name:
            text = re.sub(re.escape(full_name), MASK_NAME, text, flags=re.IGNORECASE)
        out.append((ln, _mask_pii(text)))
    return out


# Dựng danh sách dòng gửi cho AI: "số|vị trí| chữ"
def _render_lines(masked: list[tuple[object, str]]) -> str:
    return "\n".join(ai_rewrite.line_row(i, ln, text) for i, (ln, text) in enumerate(masked))


# Chữ CV gửi AI, chia theo mục bộ luật (để AI dựng lại được mục); trả (chữ, bảng dòng, loại được dựng lại theo mục)
def _render_by_sections(src: dict, cv: dict) -> tuple[str, dict, dict[int, tuple[str, ...]]] | None:
    """Không có dòng theo mục (hoặc lệch số mục với hồ sơ) -> None, dùng cách gửi cũ. Mục người tham chiếu không gửi."""
    secs = src.get("sections")
    if not isinstance(secs, list) or len(secs) != len(cv.get("sections") or []):
        return None
    used_hdr = src.get("header_used", set()) | src.get("name_ids", set()) | src.get("personal", set())
    raw_header = mask_lines([ln for ln in src["lines"] if id(ln) in src.get("header", set())], src["personal"],
                            src["name"], src.get("header", set()), src.get("name_ids", set()))
    header = [(ln, t, id(ln) not in used_hdr and MASK_NAME not in t and MASK_PII not in t) for ln, t in raw_header]
    blocks, allowed = [], {}
    for i, ((raw_type, lines), sec) in enumerate(zip(secs, cv["sections"])):
        if sec.get("type") == "references" or raw_type in ("references", "personal"):
            continue
        can = ai_rewrite.allowed_types(raw_type, sec.get("type"))
        if can:
            allowed[i] = can
        blocks.append((i, sec.get("type"), can, mask_lines(lines, set(), src["name"])))
    text, table = ai_rewrite.render(header, blocks)
    return text, table, allowed


# Lệnh sửa nhỏ có trỏ vào mục đã được dựng lại không (khi đó bỏ lệnh, mục mới thay cả mục)
def _hits_rebuilt(pt, rebuilt: dict) -> bool:
    if not isinstance(pt, dict):
        return False
    for key in ("path", "from", "to"):
        steps = _parse_path(pt.get(key))
        if steps and len(steps) >= 2 and steps[0] == "sections" and steps[1] in rebuilt:
            return True
    return False


# Tách đối tượng JSON từ câu trả lời AI (hỗ trợ cả trường hợp có câu dẫn hoặc khối ```json ... ```)
def _extract_json_object(content: str) -> dict:
    text = content.strip()
    if not text:
        raise AIError("câu trả lời của AI rỗng")
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    for cand in candidates:
        try:
            data = json.loads(cand)
            if isinstance(data, dict):
                return data
        except ValueError:      # thử ứng viên kế; hết ứng viên -> AIError, nơi gọi ghi log_error
            pass
    # Thử tìm dấu '{' đầu tiên nếu AI viết câu dẫn trước JSON
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            data, _end = decoder.raw_decode(text, m.start())
            if isinstance(data, dict):
                return data
        except ValueError:      # thử dấu '{' kế; hết -> AIError, nơi gọi ghi log_error
            continue
    raise AIError("câu trả lời của AI không phải JSON đúng khuôn")


# Địa chỉ dịch vụ AI có được phép gửi không: bắt buộc https (http chỉ cho máy này, vd mô hình chạy local)
def _safe_base_url(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"})


# Gọi API chat completions (chuẩn OpenAI) và trả JSON AI soạn; lỗi -> AIError. Cổng DUY NHẤT gọi AI bên ngoài của app
def call_model(lines_text: str, system: str = PROMPT, timeout: float | None = None) -> dict:
    if not _safe_base_url(settings.ai_base_url()):
        raise AIError("AI_BASE_URL phải dùng https")
    req_body = {
        "model": settings.ai_model(),
        "temperature": 0,
        "max_tokens": settings.ai_max_tokens(),
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": lines_text}],
    }
    if settings.ai_reasoning_effort():
        req_body["reasoning_effort"] = settings.ai_reasoning_effort()
    body = json.dumps(req_body).encode("utf-8")
    req = urllib.request.Request(f"{settings.ai_base_url()}/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    # Không kèm khoá khi dịch vụ chuyển hướng sang địa chỉ khác
    req.add_unredirected_header("Authorization", f"Bearer {settings.ai_api_key()}")
    total_timeout = settings.ai_timeout() if timeout is None else min(settings.ai_timeout(), timeout)
    if total_timeout <= 0:
        raise AIError("quá thời gian chờ tổng cho lượt gọi AI")
    deadline = time.monotonic() + total_timeout
    sem = _semaphore()
    if not sem.acquire(timeout=total_timeout):
        raise AIError("đang có quá nhiều lượt gọi AI")
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AIError("quá thời gian chờ tổng cho lượt gọi AI")
        with urllib.request.urlopen(req, timeout=remaining) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            raise AIError("dịch vụ AI đang giới hạn số yêu cầu (429)" if e.code == 429 else f"dịch vụ AI trả lỗi {e.code}") from e
        finally:
            e.close()                                       # luôn đóng kết nối khi dịch vụ trả lỗi HTTP
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
        # HTTPException: mạng đứt giữa chừng khi đọc câu trả lời (IncompleteRead, RemoteDisconnected...)
        raise AIError("không kết nối được dịch vụ AI hoặc quá thời gian chờ") from e
    except ValueError as e:
        raise AIError("dịch vụ AI trả dữ liệu không đọc được") from e
    finally:
        sem.release()
    if not isinstance(payload, dict):
        raise AIError("câu trả lời của AI không phải JSON đúng khuôn")
    _last_usage.value = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    try:
        choice = (payload.get("choices") or [{}])[0]
        if not isinstance(choice, dict):
            raise AIError("câu trả lời của AI không phải JSON đúng khuôn")
        if choice.get("finish_reason") == "length":
            raise AIError("AI trả lời bị cắt (vượt giới hạn token)")
        content = (choice.get("message") or {}).get("content") or ""
        if isinstance(content, list):                       # dạng "content parts": ghép các phần chữ
            content = "".join(p.get("text") or "" for p in content if isinstance(p, dict))
        if not isinstance(content, str):
            raise AIError("câu trả lời của AI không phải JSON đúng khuôn")
    except AIError:
        raise
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise AIError("câu trả lời của AI không phải JSON đúng khuôn") from e
    return _extract_json_object(content)


# Các từ (bỏ dấu, chữ thường) của một chuỗi để so khớp với CV gốc
def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"\w+", tp.norm_match(text)) if len(t) >= 2 or t.isdigit()]


# Kiểm tra chống bịa cho một chuỗi: đủ từ có trong CV gốc, mọi con số đều có trong CV gốc, không chứa chỗ đã che
class _Grounder:
    # Gom từ và con số của CV gốc (đã che) để tra nhanh
    def __init__(self, source_texts: list[str]):
        joined = " ".join(source_texts)
        self.tokens = set(_tokens(joined))
        self.numbers = set(re.findall(r"\d+", joined))
        self.words = _accented(joined)                          # dãy từ giữ dấu, để biết chữ có chép y nguyên không

    # Chuỗi có bám CV gốc không
    def ok(self, text) -> bool:
        if not isinstance(text, str) or not text.strip():
            return False
        toks = _tokens(text)
        return (MASK_NAME not in text and MASK_PII not in text
                and all(n in self.numbers for n in re.findall(r"\d+", text))
                and bool(toks) and sum(t in self.tokens for t in toks) / len(toks) >= MIN_TOKEN_SHARE)


# Che một chuỗi của kết quả bộ luật trước khi gửi AI (phòng khi chuỗi còn sót tên/liên hệ)
def _mask_text(text: str, full_name: str | None) -> str:
    if full_name:
        text = re.sub(re.escape(full_name), MASK_NAME, text, flags=re.IGNORECASE)
    return _mask_pii(text)


# Liệt kê các trường chữ AI được xem/sửa của hồ sơ: [(đường dẫn, giá trị)] — chỉ các mục thuộc REVIEW_TYPES
def _review_fields(cv: dict) -> list[tuple[str, str]]:
    out = [("target_title", cv.get("target_title") or "")]
    for i, sec in enumerate(cv.get("sections") or []):
        if sec.get("type") not in REVIEW_TYPES:
            continue
        sp = f"sections[{i}]"
        out.append((f"{sp}.title", sec.get("title") or ""))
        for key in ("paragraphs", "bullets", "tags"):
            out += [(f"{sp}.{key}[{m}]", v) for m, v in enumerate(sec.get(key) or [])]
        for j, job in enumerate(sec.get("jobs") or []):
            jp = f"{sp}.jobs[{j}]"
            out += [(f"{jp}.{k}", job.get(k) or "") for k in ("role", "company", "period")]
            out += [(f"{jp}.meta[{k}].text", mt.get("text") or "") for k, mt in enumerate(job.get("meta") or [])]
            for k, grp in enumerate(job.get("groups") or []):
                gp = f"{jp}.groups[{k}]"
                if grp.get("title"):
                    out.append((f"{gp}.title", grp["title"]))
                out += [(f"{gp}.bullets[{m}]", v) for m, v in enumerate(grp.get("bullets") or [])]
        for j, card in enumerate(sec.get("cards") or []):
            out.append((f"{sp}.cards[{j}].title", card.get("title") or ""))
            out += [(f"{sp}.cards[{j}].items[{m}]", v) for m, v in enumerate(card.get("items") or [])]
        for j, edu in enumerate(sec.get("education") or []):
            out += [(f"{sp}.education[{j}].{k}", edu.get(k) or "") for k in ("title", "detail", "period")]
    return out


# Dựng phần "KẾT QUẢ BỘ ĐỌC" gửi AI: mỗi dòng `đường_dẫn = "giá trị"` (đã che)
def _render_fields(cv: dict, full_name: str | None) -> str:
    return "\n".join(f"{p} = {json.dumps(_mask_text(v, full_name), ensure_ascii=False)}"
                      for p, v in _review_fields(cv))


# Dựng phần "CHỖ BỘ ĐỌC NGHI SAI": cảnh báo do bộ luật soạn cho từng mục/công việc (đã che); không có -> chuỗi rỗng
def _render_doubts(warnings: list, full_name: str | None) -> str:
    rows = [f"{w.path}: {_mask_text(w.message, full_name)}" for w in warnings if (w.path or "").startswith("sections[")]
    return "\n\nCHỖ BỘ ĐỌC NGHI SAI:\n" + "\n".join(rows) if rows else ""


# Dòng có phải phần nối tiếp của câu phía trên không: mở đầu bằng chữ thường, số, hoặc dấu ngoặc/dấu câu
def _continues(text: str) -> bool:
    """Chặn AI nối nhầm hai ý riêng ("Soạn giáo án..." + "Hỗ trợ học sinh..."): ý mới luôn mở đầu bằng chữ hoa."""
    first = text.lstrip()[:1]
    return bool(first) and not first.isupper()


_PATH_RE = re.compile(r"[A-Za-z_]+|\[\d+\]")
_JOIN_KEYS = {"paragraphs", "bullets", "items"}   # chỉ nối câu bị ngắt dòng; thẻ (tags) là các mục ngắn riêng, không nối


# Tách đường dẫn "sections[0].jobs[1].role" thành các bước ["sections", 0, "jobs", 1, "role"]; sai cú pháp -> None
def _parse_path(path) -> list | None:
    if not isinstance(path, str) or not re.fullmatch(r"[A-Za-z_]+(\[\d+\])*(\.[A-Za-z_]+(\[\d+\])*)*", path):
        return None
    return [int(t[1:-1]) if t.startswith("[") else t for t in _PATH_RE.findall(path)]


# Tìm (vật chứa, khoá) của một đường dẫn trong hồ sơ; đường dẫn không tồn tại -> None
def _resolve(cv: dict, steps: list):
    cur = cv
    for st in steps[:-1]:
        if isinstance(st, int):
            if not isinstance(cur, list) or not 0 <= st < len(cur):
                return None
        elif not isinstance(cur, dict) or st not in cur:
            return None
        cur = cur[st]
    last = steps[-1]
    if isinstance(last, int):
        return (cur, last) if isinstance(cur, list) and 0 <= last < len(cur) else None
    return (cur, last) if isinstance(cur, dict) and last in cur else None


# Mục (sections[i]) mà một đường dẫn thuộc về — dùng để đánh dấu "Cần xem"; trường chung (target_title) -> chính nó
def _section_key(steps: list) -> str:
    return f"sections[{steps[1]}]" if len(steps) >= 2 and steps[0] == "sections" else ".".join(map(str, steps))


# Giữ nguyên chuỗi; kiểu khác (list/dict AI gửi nhầm) -> None để tra tập hợp không lỗi
def _is_str(value) -> str | None:
    return value if isinstance(value, str) else None


# Chữ AI đưa giống chữ hiện có, chỉ khác dấu định dạng
def _same_text(value: str, current) -> bool:
    """Chỉ khác dấu định dạng (**đậm**, *nghiêng*, ++gạch chân++) là không sửa gì: giữ định dạng của bộ luật."""
    return tp.strip_marks(value).strip() == tp.strip_marks(current or "").strip()


# Lệnh set làm mất ý của chữ cũ không: bỏ từ phủ định, hoặc bỏ quá SET_MAX_DROPPED từ mà các trường cùng chỗ không giữ
def _loses_words(cv: dict, steps: list, value, patches: list) -> bool:
    """Tách "Ngành, Trường" thành title + detail hay "CÔNG TY A - ĐIỀU HÀNH" thành company + role vẫn được: từ bị bỏ
    còn ở trường bên cạnh (giá trị hiện có hoặc lệnh set khác cùng chỗ). Bỏ hẳn tên trường, "Không" -> chặn."""
    hit = _resolve(cv, steps)
    old = hit[0][hit[1]] if hit else None
    if not isinstance(old, str) or not isinstance(value, str):
        return False
    dropped = set(_tokens(old)) - set(_tokens(value))
    if dropped & ai_rewrite.NEGATIONS:
        return True
    if len(dropped) <= SET_MAX_DROPPED:
        return False
    parent = hit[0]
    kept = [v for k, v in (parent.items() if isinstance(parent, dict) else enumerate(parent)) if k != hit[1]]
    for pt in patches:
        other = _parse_path(pt.get("path")) if isinstance(pt, dict) and pt.get("op") == "set" else None
        if other and other[:-1] == steps[:-1] and other[-1] != steps[-1] and isinstance(pt.get("value"), str):
            kept.append(pt["value"])
    have = {t for v in kept for s in (v if isinstance(v, list) else [v]) if isinstance(s, str) for t in _tokens(s)}
    return not dropped <= have


# Các từ GIỮ dấu tiếng Việt (chữ thường) của một chuỗi, bỏ dấu định dạng
def _accented(text: str) -> list[str]:
    return re.findall(r"\w+", tp.strip_marks(text).lower())


# Số lần dãy từ `part` xuất hiện liền nhau trong `whole`
def _count_seq(part: list[str], whole: list[str]) -> int:
    n = len(part)
    return sum(whole[k:k + n] == part for k in range(len(whole) - n + 1)) if n else 0


# Số chữ cái phải sửa để đổi từ a thành từ b (khoảng cách Levenshtein, bỏ dấu tiếng Việt)
def _letters_off(a: str, b: str) -> int:
    a, b = tp.norm_match(a), tp.norm_match(b)
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


# Lệnh set đổi một từ thành TỪ KHÁC nghĩa ("tùng" -> "tuyển") chứ không phải sửa chính tả ("mỗn" -> "môn")
def _swaps_word(old, value, source: list[str]) -> bool:
    """Chữ chép y nguyên từ CV gốc thì luôn được. Còn lại: từ bị thay 1-1 chỉ được lệch dấu hoặc 1 chữ cái."""
    if not isinstance(old, str) or not isinstance(value, str):
        return False
    a, b = _accented(old), _accented(value)
    if _count_seq(b, source):
        return False
    return any(tag == "replace" and i2 - i1 == j2 - j1
               and any(_letters_off(x, y) > 1 for x, y in zip(a[i1:i2], b[j1:j2]))
               for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes())


# Lệnh set điền tên công ty / chức danh / thời gian đang thuộc CÔNG VIỆC KHÁC, hoặc chép công ty của chính việc đó vào
# chức danh (và ngược lại), mà CV gốc không ghi đủ số lần
def _from_other_job(cv: dict, steps: list, value, patches: list, source: list[str]) -> bool:
    if len(steps) != 5 or steps[2] != "jobs" or steps[4] not in ("company", "role", "period") or not isinstance(value, str):
        return False
    words, field = _accented(value), steps[4]
    moved = {tuple(p) for pt in patches if isinstance(pt, dict) and pt.get("op") == "set"
             and isinstance(pt.get("value"), str) and _accented(pt["value"]) not in ([], words)
             and (p := _parse_path(pt.get("path")))}                # công việc kia cũng đang được sửa lại trường này
    holders = sum(_accented(job.get(field) or "") == words
                  for i, sec in enumerate(cv.get("sections") or []) for j, job in enumerate(sec.get("jobs") or [])
                  if (i, j) != (steps[1], steps[3]) and ("sections", i, "jobs", j, field) not in moved)
    twin = {"company": "role", "role": "company"}.get(field)        # ô còn lại của chính công việc này
    hit = _resolve(cv, [*steps[:4], twin]) if twin else None
    if hit and (*steps[:4], twin) not in moved:
        holders += _accented(hit[0][hit[1]] or "") == words
    return holders > 0 and holders + 1 > _count_seq(words, source)


# Mã lý do (không chứa nội dung CV) của một lệnh sửa bị bỏ — chỉ để đếm trong log
def _why_rejected(pt, allowed: set[str], g: _Grounder, rules_cv: dict, patches: list | None = None) -> str:
    if not isinstance(pt, dict):
        return "bad_patch"
    op = pt.get("op")
    if op == "set":
        if _is_str(pt.get("path")) not in allowed:
            return "set_not_allowed"                        # trường AI không được sửa (meta, sub_roles...) hoặc sai đường dẫn
        if not g.ok(pt.get("value")):
            return "set_ungrounded"                         # chữ không có trong CV gốc / có số lạ / chứa chỗ che
        steps = _parse_path(pt["path"])
        hit = _resolve(rules_cv, steps) if steps else None
        if hit and isinstance(pt.get("value"), str) and _same_text(pt["value"], hit[0][hit[1]]):
            return "set_same"
        if hit and _loses_words(rules_cv, steps, pt.get("value"), patches or []):
            return "set_drops_words"                        # bỏ từ phủ định / bỏ hẳn nhiều từ của chữ cũ
        if hit and _swaps_word(hit[0][hit[1]], pt.get("value"), g.words):
            return "set_swaps_word"                         # đổi thành từ khác nghĩa, không phải sửa chính tả
        if hit and _from_other_job(rules_cv, steps, pt.get("value"), patches or [], g.words):
            return "set_other_job"                          # chữ đang thuộc công việc khác
        return "set_clash"                                  # đụng chỗ lệnh trước đã sửa
    if op == "join":
        return "join_bad"
    if op == "move":
        return "move_not_allowed" if not (_is_str(pt.get("from")) in allowed and _is_str(pt.get("to")) in allowed) \
            else "move_bad"
    return "bad_op"


# Áp dụng các lệnh sửa của AI lên bản sao hồ sơ bộ luật; trả (hồ sơ, các mục đã sửa, số lệnh áp dụng, số lệnh bỏ)
def apply_patches(rules_cv: dict, patches, source_texts: list[str],
                  reasons: Counter | None = None) -> tuple[dict, set[str], int, int]:
    """Chỉ số trong lệnh tính theo hồ sơ bộ luật BAN ĐẦU: phần tử bị nối/chuyển đi được đánh dấu xoá rồi mới gọn danh
    sách ở cuối, nên các lệnh không làm lệch chỉ số của nhau. Lệnh đụng phần tử đã bị lệnh trước sửa -> bỏ.
    `reasons` (nếu có) nhận mã lý do của từng lệnh bị bỏ để ghi log."""
    g = _Grounder(source_texts)
    cv = copy.deepcopy(rules_cv)
    allowed = {p for p, _v in _review_fields(rules_cv)}
    gone = object()                                         # dấu "phần tử đã bị nối/chuyển đi"
    touched: set[str] = set()                               # đường dẫn đã bị sửa (chặn hai lệnh cùng một chỗ)
    changed: set[str] = set()
    applied = rejected = 0
    for pt in (patches if isinstance(patches, list) else [])[:MAX_PATCHES]:
        ok = False
        if isinstance(pt, dict):
            op = pt.get("op")
            if op == "set" and _is_str(pt.get("path")) in allowed and pt["path"] not in touched:  # thay một trường chữ
                steps, value = _parse_path(pt["path"]), pt.get("value")
                hit = _resolve(cv, steps) if steps else None
                if (hit and hit[0][hit[1]] is not gone and g.ok(value) and not _same_text(value, hit[0][hit[1]])
                        and not _loses_words(cv, steps, value, patches)
                        and not _swaps_word(hit[0][hit[1]], value, g.words)
                        and not _from_other_job(cv, steps, value, patches, g.words)):
                    hit[0][hit[1]] = value.strip()
                    touched.add(pt["path"])
                    changed.add(_section_key(steps))
                    ok = True
            elif op == "join":
                steps = _parse_path(pt.get("path"))
                hit = _resolve(cv, steps) if steps and steps[-1] in _JOIN_KEYS else None
                lst = hit[0][hit[1]] if hit else None
                base_path = pt.get("path")

                # Khoảng i..j nối được: trong danh sách, chưa bị lệnh khác đụng, các dòng sau đều là phần tiếp của câu
                def joinable(i, j, lst=lst, base_path=base_path) -> bool:
                    return (isinstance(lst, list) and isinstance(i, int) and isinstance(j, int) and 0 <= i < j < len(lst)
                            and all(f"{base_path}[{m}]" in allowed and f"{base_path}[{m}]" not in touched
                                    and isinstance(lst[m], str) for m in range(i, j + 1))
                            and all(_continues(lst[m]) for m in range(i + 1, j + 1)))
                i, j = pt.get("from"), pt.get("to")
                clash = isinstance(i, int) and isinstance(j, int) and any(
                    f"{base_path}[{m}]" in touched for m in range(i, j + 1))   # đụng chỗ đã sửa: bỏ, không dịch
                if isinstance(i, int) and isinstance(j, int) and not clash and not joinable(i, j):
                    # AI hay đếm lệch một dòng: thử dịch cả khoảng lên/xuống 1, chỉ nhận khi đúng một cách khớp
                    shifts = [d for d in (1, -1) if joinable(i + d, j + d)]
                    if len(shifts) == 1:
                        i, j = i + shifts[0], j + shifts[0]
                if not clash and joinable(i, j):
                    lst[i] = tp.collapse_spaces(" ".join(lst[m] for m in range(i, j + 1)))
                    for m in range(i + 1, j + 1):
                        lst[m] = gone
                    touched.update(f"{pt['path']}[{m}]" for m in range(i, j + 1))
                    changed.add(_section_key(steps))
                    ok = True
            elif op == "move" and _is_str(pt.get("from")) in allowed and _is_str(pt.get("to")) in allowed:
                src, dst = _parse_path(pt["from"]), _parse_path(pt["to"])
                from_meta = bool(src) and len(src) >= 3 and src[-3] == "meta" and src[-1] == "text"
                if from_meta and (box := _resolve(cv, src)) and box[0].get("label"):
                    from_meta = False                       # dòng phụ có nhãn ("Địa điểm: ..."): chuyển đi là mất nhãn
                s_hit = _resolve(cv, src) if src and (from_meta or isinstance(src[-1], int)) else None
                d_hit = _resolve(cv, dst) if dst and isinstance(dst[-1], str) else None
                if (s_hit and d_hit and pt["from"] not in touched and pt["to"] not in touched
                        and isinstance(s_hit[0][s_hit[1]], str) and not (d_hit[0][d_hit[1]] or "").strip()):
                    d_hit[0][d_hit[1]] = s_hit[0][s_hit[1]]
                    if from_meta:                       # dòng phụ là {"label", "text"}: bỏ cả dòng
                        s_hit = _resolve(cv, src[:-1])
                    s_hit[0][s_hit[1]] = gone
                    touched.update((pt["from"], pt["to"]))
                    changed.update((_section_key(src), _section_key(dst)))
                    ok = True
        applied, rejected = applied + ok, rejected + (not ok)
        if not ok and reasons is not None:
            reasons[_why_rejected(pt, allowed, g, rules_cv, patches)] += 1
    rejected += max(0, len(patches) - MAX_PATCHES) if isinstance(patches, list) else 1   # "patches" sai kiểu: 1 lệnh hỏng

    # Gọn các danh sách: bỏ phần tử đã nối/chuyển đi; nhóm gạch đầu dòng rỗng thì bỏ nhóm
    for sec in cv.get("sections") or []:
        for key in ("paragraphs", "bullets", "tags"):
            sec[key] = [x for x in sec.get(key) or [] if x is not gone]
        for card in sec.get("cards") or []:
            card["items"] = [x for x in card.get("items") or [] if x is not gone]
        if sec.get("cards"):
            sec["cards"] = [c for c in sec["cards"] if c["items"] or c.get("title")]
        for job in sec.get("jobs") or []:
            job["meta"] = [x for x in job.get("meta") or [] if x is not gone]
            for grp in job.get("groups") or []:
                grp["bullets"] = [x for x in grp.get("bullets") or [] if x is not gone]
            job["groups"] = [grp for grp in job.get("groups") or [] if grp["bullets"] or grp.get("title")]
    return cv, changed, applied, rejected


_JOB_NOTE_RE = re.compile(r"^sections\[(\d+)\]\.jobs\[(\d+)\]$")
_SEC_PREFIX_RE = re.compile(r"^sections\[(\d+)\](.*)$")


# Đổi chỉ số mục trong đường dẫn cảnh báo/độ tin cậy khi có mục bị lấy hết dòng và xoá đi
def _remap_sec_path(path: str | None, idx_map: dict[int, int]) -> str | None:
    if not path:
        return path
    m = _SEC_PREFIX_RE.match(path)
    if not m:
        return path
    old_i = int(m.group(1))
    return f"sections[{idx_map[old_i]}]{m.group(2)}" if old_i in idx_map else path


# Đường dẫn có nằm trong một trong các mục cho trước không ("sections[2]" chứa "sections[2].jobs[0].role")
def _under(path: str | None, prefixes: list[str]) -> bool:
    return bool(path) and any(path == p or path.startswith(p + ".") for p in prefixes)


# Cảnh báo công việc của bộ luật đã lỗi thời sau khi AI sửa (đã có công ty + chức danh, hoặc đã có thời gian)?
def _stale_note(cv: dict, note: base.ReviewNote) -> bool:
    m = _JOB_NOTE_RE.match(note.path or "")
    if not m:
        return False
    i, j = int(m.group(1)), int(m.group(2))
    jobs = cv["sections"][i].get("jobs", []) if i < len(cv["sections"]) else []
    if j >= len(jobs):
        return False
    job = jobs[j]
    if note.message.startswith("chưa tách được"):
        return bool(job.get("company")) and bool(job.get("role"))
    if note.message.startswith("chưa thấy mốc thời gian"):
        return bool(job.get("period"))
    return False


# Sau khi áp lệnh sửa: chuẩn hoá ngày theo cách viết của bộ luật, tính lại ô số liệu (nếu do máy lập) và lưu ý tuyển dụng
def _refresh_derived(cv: dict, today: date) -> dict:
    for sec in cv["sections"]:
        for job in sec.get("jobs") or []:
            p = dates.find_period(job.get("period") or "", today)
            if p and p.is_range:
                job["period"], job["_range"] = p.text, (p.start, p.end)
        for edu in sec.get("education") or []:
            p = dates.find_period(edu.get("period") or "", today)
            if p and p.is_range:
                edu["period"] = p.text
    if all(s.get("source") == "generated" for s in cv.get("stats") or []):
        had_stats = bool(cv.get("stats"))
        cv["stats"], created = analysis.build_stats(cv, today, cv["language"])
        if cv["stats"] and not had_stats:                   # ô số liệu mới có nhờ AI bổ sung thời gian: ghi là máy lập
            cv["model_notes"]["self_created"] = [*cv["model_notes"].get("self_created", []), *created]
    has_edu = any(s["type"] == "education" for s in cv["sections"])
    cv["model_notes"]["recruiting_flags"] = analysis.recruiting_flags(cv, today, has_edu, cv["language"])
    for sec in cv["sections"]:
        for job in sec.get("jobs") or []:
            job.pop("_range", None)
    return base.validate(cv)


# Bộ trích xuất luật + AI rà soát cuối (CV_EXTRACTOR=hybrid)
class HybridExtractor:
    name = "hybrid"
    stages = RulesExtractor.stages + (base.Stage("ai", "AI rà soát và sửa lỗi bóc tách"),)

    # Phiên bản bộ luật + tên mô hình AI (ghi vào metadata PDF)
    @property
    def version(self) -> str:
        """Phiên bản bộ luật + tên mô hình AI."""
        return f"{RulesExtractor().version}+ai:{settings.ai_model()}"

    # Chạy bộ luật, rồi nhờ AI rà soát; AI thấy ổn -> giữ nguyên; có lệnh sửa -> kiểm từng lệnh rồi áp dụng
    def extract(self, doc: base.SourceDoc, progress: base.Progress) -> base.ExtractionResult:
        rules = RulesExtractor()
        res = rules.extract(doc, progress)
        src = getattr(rules, "ai_source", None)
        with base.stage_run(res.stages, self.stages[-1], progress) as run:
            if not settings.ai_api_key():
                run.status, run.detail = "skip", "chưa cấu hình khoá AI"
                return res
            if not src or not src.get("name"):
                run.status, run.detail = "skip", ("không có chữ để gửi" if not src
                                                  else "chưa nhận diện được họ tên nên không gửi AI")
                return res
            t0 = time.monotonic()
            _last_usage.value = {}
            rw = ai_rewrite.RebuildResult()
            patch_rejected: Counter = Counter()
            try:
                by_sec = _render_by_sections(src, res.cv)
                if by_sec:
                    lines_text, table, allowed = by_sec
                    source_texts = [sl.masked for sl in table.values()]
                else:
                    masked = mask_lines(src["lines"], src["personal"], src["name"],
                                        src.get("header", set()), src.get("name_ids", set()))
                    lines_text, table, allowed = _render_lines(masked), {}, {}
                    source_texts = [t for _ln, t in masked]
                prompt = "CV GỐC:\n" + lines_text + "\n\nKẾT QUẢ BỘ ĐỌC:\n" + _render_fields(res.cv, src["name"])
                prompt += _render_doubts(res.warnings, src["name"])
                reply = call_model(prompt)
                ok_flag = reply.get("ok") is True and not reply.get("patches") and not reply.get("rebuild")
                if not ok_flag and reply.get("rebuild") is not None:
                    rw = ai_rewrite.rebuild_all(res.cv, reply.get("rebuild"), table, allowed)
                rebuilt, removed_secs = rw.done, rw.removed
                patches = reply.get("patches")
                touched = {**rebuilt, **{i: None for i in removed_secs}}
                if touched and isinstance(patches, list):
                    rw.rejected["patch_in_rebuilt"] += sum(_hits_rebuilt(pt, touched) for pt in patches)
                    patches = [pt for pt in patches if not _hits_rebuilt(pt, touched)]
                cv, changed, applied, rejected = (res.cv, set(), 0, 0) if ok_flag or patches is None else apply_patches(
                    res.cv, patches, source_texts, patch_rejected)
                if rebuilt or removed_secs:
                    cv = copy.deepcopy(cv) if cv is res.cv else cv
                    for i, sec in rebuilt.items():
                        cv["sections"][i] = sec
                    if removed_secs:
                        cv["sections"] = [s for i, s in enumerate(cv["sections"]) if i not in removed_secs]
                if applied or rebuilt or removed_secs:
                    cv = _refresh_derived(cv, doc.today or date.today())
            except AIError as e:
                error_id = log_error(log, "AI_ASSIST_FAILED", "Gọi AI rà soát CV thất bại: %s", str(e), exc_info=False)
                run.status, run.detail = "warn", f"AI lỗi, giữ kết quả bộ luật (mã {error_id})"
                res.warnings.append(base.ReviewNote(None, f"Không dùng được AI ({e}) — hồ sơ do bộ đọc theo luật dựng"))
                return res
            except Exception as e:
                error_id = log_error(log, "AI_ASSIST_FAILED", "Lỗi bất ngờ khi xử lý AI (%s)", type(e).__name__,
                                     exc_info=False)
                run.status, run.detail = "warn", f"AI lỗi, giữ kết quả bộ luật (mã {error_id})"
                res.warnings.append(base.ReviewNote(None, "AI gặp lỗi bất ngờ — hồ sơ do bộ đọc theo luật dựng"))
                return res
            usage = getattr(_last_usage, "value", {}) or {}
            log.info("AI_REVIEW ok=%s applied=%d rejected=%d patch_rejected=%s rebuilt=%d rebuild_rejected=%s "
                     "taken=%d removed=%d snapped=%d reattached=%d tokens=%s+%s neurons=%s %.1fs",
                     ok_flag, applied, rejected, dict(patch_rejected) or "-", len(rebuilt),
                     {k: v for k, v in rw.rejected.items() if v} or "-", rw.taken, len(removed_secs), rw.snapped,
                     rw.reattached, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                     usage.get("neurons", "-"), time.monotonic() - t0)
            if not applied and not rebuilt and not removed_secs:
                run.detail = "AI thấy kết quả ổn" if ok_flag else (
                    f"AI không có lệnh sửa hợp lệ (bỏ {rejected + sum(rw.rejected.values())})")
                return res
            res.cv = cv
            gone = [f"sections[{i}]" for i in set(rebuilt) | removed_secs]
            res.warnings = [w for w in res.warnings if not _under(w.path, gone)]
            res.confidence = {k: v for k, v in res.confidence.items() if not _under(k, gone)}
            if removed_secs:
                idx_map = {}
                new_i = 0
                for old_i in range(len(res.cv["sections"]) + len(removed_secs)):
                    if old_i not in removed_secs:
                        idx_map[old_i] = new_i
                        new_i += 1
                res.warnings = [base.ReviewNote(_remap_sec_path(w.path, idx_map), w.message) for w in res.warnings]
                res.confidence = {_remap_sec_path(k, idx_map): v for k, v in res.confidence.items()}
                changed = {_remap_sec_path(k, idx_map) for k in changed}
                rebuilt_mapped = {idx_map[i] for i in rebuilt if i in idx_map}
                notes_mapped = [(_remap_sec_path(p, idx_map), m) for p, m in rw.notes]
            else:
                rebuilt_mapped = set(rebuilt)
                notes_mapped = rw.notes
            # Xét cảnh báo lỗi thời SAU khi đổi đường dẫn: `cv` đã bỏ các mục rỗng nên phải tra bằng số mục mới
            res.warnings = [w for w in res.warnings if not _stale_note(cv, w)]
            for i in sorted(rebuilt_mapped):
                key = f"sections[{i}]"
                res.warnings.append(base.ReviewNote(key, ai_rewrite.NOTE_REBUILT))
                changed.add(key)
            res.warnings += [base.ReviewNote(path, msg) for path, msg in notes_mapped]
            note = NOTE_AI.format(model=settings.ai_model(), n=applied + len(rebuilt) + len(removed_secs))
            res.cv["model_notes"]["other"] = [*res.cv["model_notes"].get("other", []), note]
            res.warnings.append(base.ReviewNote(None, note))
            for key in changed:
                res.confidence[key] = min(res.confidence.get(key, 1.0), REVIEW_CONFIDENCE)
            if cv.get("stats") and "stats" not in res.confidence:
                res.confidence["stats"] = REVIEW_CONFIDENCE
            res.backend = f"{self.name}-{self.version}"
            run.detail = (f"AI sửa {applied} chỗ" + (f", dựng lại {len(rebuilt)} mục" if rebuilt else "")
                          + (f", chuyển {rw.taken} dòng giữa các mục" if rw.taken else "")
                          + (f", bỏ {rejected + sum(rw.rejected.values())} lệnh sai"
                             if rejected or rw.rejected else ""))
        return res

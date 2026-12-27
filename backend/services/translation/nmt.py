# Dịch nội dung hồ sơ CV giữa tiếng Việt và tiếng Anh (AI bên ngoài khi bật thử, hoặc dịch máy EnViT5 trên máy chủ)
"""Dịch phần chữ tự do của hồ sơ (gạch đầu dòng, đoạn văn, chức danh, dòng phụ...) sang ngôn ngữ đích ("en" | "vi").

Bộ dịch (TRANSLATE_ENGINE): "mt" (mặc định) = EnViT5 chạy trên máy chủ, một mô hình dịch cả hai chiều;
"ai" = gửi các đoạn cần dịch tới AI qua cổng duy nhất services/extraction/ai_assist.call_model — tên ứng viên và thông tin
liên hệ được thay bằng chỗ giữ [[n]] trước khi gửi và trả lại sau; AI lỗi thì dùng EnViT5 nếu có (_run_engine).

Nguyên tắc (xem docs/dich-may-offline.md):
- Dịch máy chạy hoàn toàn trên máy chủ; dịch AI chỉ gửi đoạn đã che, không gửi người tham chiếu, không ghi log nội dung.
- KHÔNG đưa vào dịch máy: họ tên, tên công ty, tên trường, người tham chiếu, thời gian, thông tin liên hệ,
  tên công cụ/viết tắt kỹ thuật.
- Thẻ kỹ năng, tiêu đề mục, dòng thông tin, giá trị ô số liệu: tra bảng trước; không có trong bảng và còn ở ngôn ngữ
  nguồn thì mới dịch máy (_machine_ok) để PDF không lẫn hai thứ tiếng.
- Thứ tự: bảng thuật ngữ cố định (config/translation_glossary.toml, labels.translate_term) -> dịch máy cho phần còn lại.
- Mỗi đoạn dịch xong phải qua kiểm tra (số liệu giữ nguyên, độ dài hợp lý); không đạt thì GIỮ tiếng Việt và báo lại.
- Không bao giờ ghi nội dung CV vào log; báo cáo chỉ có đường dẫn trường + lý do.
"""
import copy
import hashlib
import importlib.util
import json
import logging
import re
import threading
import time
import tomllib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from infra import logging_setup, settings
from infra.text_utils import strip_marks, term_key
from services.extraction import ai_assist
from services.extraction.rules.common import rulebook
from services.extraction.rules.language.bilingual import has_vi
from services.pdf import labels
from services.privacy import checks

# Giữ tên logger "app" như các module khác -> dòng log vẫn dạng "[run_id] app: ..."
log = logging.getLogger("app")

MAX_SEGMENTS = 600            # số đoạn tối đa một lượt dịch (CV bình thường vài chục đến vài trăm đoạn)
MAX_SEGMENT_CHARS = 400       # đoạn dài hơn thì tách theo câu trước khi dịch (mô hình giới hạn độ dài câu)
LENGTH_RATIO_MIN, LENGTH_RATIO_MAX = 0.3, 3.0   # tỉ lệ độ dài bản dịch / bản gốc, ngoài khoảng này coi là dịch hỏng
CACHE_MAX = 2000              # số đoạn nhớ trong bộ nhớ tiến trình (không ghi ra đĩa)
AI_TOTAL_SECONDS = 150        # tổng thời gian dịch AI một CV (nginx chờ 300s; chừa thời gian cho EnViT5 dự phòng)
AI_CHUNK_CHARS = 3000         # số ký tự tối đa một lần gửi AI dịch (bản dịch + phần suy luận phải lọt AI_MAX_TOKENS)

AI_LANG = {"en": "tiếng Anh (English)", "vi": "tiếng Việt"}
AI_PROMPT = """Bạn dịch nội dung hồ sơ ứng viên (CV) sang {lang} cho công ty tuyển dụng.
Đầu vào là một đối tượng JSON {{"số thứ tự": "đoạn cần dịch"}}. Trả về DUY NHẤT một đối tượng JSON có ĐÚNG các khoá đó,
giá trị là bản dịch của đoạn tương ứng. Không giải thích, không thêm khoá.

Quy tắc:
- Dịch đủ ý từng đoạn, không thêm, không bớt, không gộp hay tách đoạn.
- Giữ nguyên mọi con số, phần trăm, số tiền, ngày tháng và đơn vị; không đổi tiền tệ.
- Giữ nguyên tên riêng: tên công ty, sản phẩm, dự án, công cụ, phần mềm, chứng chỉ và viết tắt kỹ thuật (SAP, Excel, KPI, ERP...).
- Giữ nguyên các chỗ giữ dạng [[1]], [[2]] đúng như trong đoạn gốc.
- Văn phong CV: ngắn gọn, chuyên nghiệp; gạch đầu dòng mở đầu bằng động từ, không thêm chủ ngữ ("Tôi", "I").
- Chức danh dịch theo tên chức danh thông dụng trong ngành tuyển dụng.
- Đoạn đã ở {lang} thì trả lại nguyên văn."""

GLOSSARY_FILE = settings.PROJECT_ROOT / "config" / "translation_glossary.toml"

LANG_NAMES = {"vi": "tiếng Việt", "en": "tiếng Anh"}
# Loại hình doanh nghiệp Việt -> Anh (tiền tố tiếng Việt, hậu tố tiếng Anh); thứ tự: cụm dài trước cụm ngắn
_COMPANY_FORMS = [
    (r"công\s*ty\s+(?:tnhh|trách\s+nhiệm\s+hữu\s+hạn)\s+(?:mtv|một\s+thành\s+viên)", "One Member Co., Ltd."),
    (r"công\s*ty\s+(?:tnhh|trách\s+nhiệm\s+hữu\s+hạn)", "Co., Ltd."),
    (r"công\s*ty\s+(?:cp|cổ\s+phần)", "Joint Stock Company"),
    (r"cty\s+(?:tnhh)", "Co., Ltd."),
    (r"cty\s+(?:cp|cổ\s+phần)", "Joint Stock Company"),
    (r"ngân\s+hàng\s+(?:tmcp|thương\s+mại\s+cổ\s+phần)", "Joint Stock Commercial Bank"),
    (r"tổng\s+công\s+ty", "Corporation"),
    (r"tập\s+đoàn", "Group"),
    (r"doanh\s+nghiệp\s+tư\s+nhân", "Private Enterprise"),
    (r"công\s*ty|cty", "Company"),
]
_COMPANY_VI = [(re.compile(rf"^\s*(?:{pat})\b[\s.,:\-–]*(?P<name>.+?)\s*$", re.IGNORECASE), en) for pat, en in _COMPANY_FORMS]
# Chiều ngược Anh -> Việt: hậu tố tiếng Anh -> tiền tố tiếng Việt (cụm dài trước)
_COMPANY_EN = [
    (r"one\s+member\s+(?:co\.?,?\s*ltd\.?|company\s+limited|limited\s+liability\s+company)", "Công ty TNHH MTV"),
    (r"(?:co\.?,?\s*ltd\.?|company\s+limited|limited\s+liability\s+company|llc)", "Công ty TNHH"),
    (r"joint\s+stock\s+commercial\s+bank", "Ngân hàng TMCP"),
    (r"(?:joint\s+stock\s+company|jsc)", "Công ty Cổ phần"),
    (r"corporation|corp\.?", "Tổng công ty"),
    (r"group", "Tập đoàn"),
    (r"private\s+enterprise", "Doanh nghiệp tư nhân"),
    (r"company|co\.?", "Công ty"),
]
_COMPANY_EN_RE = [(re.compile(rf"^\s*(?P<name>.+?)[\s,]+(?:{pat})\s*$", re.IGNORECASE), vi) for pat, vi in _COMPANY_EN]

_PERIOD_PRESENT = re.compile(r"\b(?:Present|Now|Current|Currently|Today)\b", re.IGNORECASE)   # "Aug 2022 – Present" -> "Aug 2022 – Nay"
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")                                                      # có chữ để dịch (không chỉ số/ký hiệu)
_VI_WORD_RATIO = 0.55  # từ trông như tiếng Việt chiếm từ ngần này trở lên số từ thì đoạn coi là tiếng Việt (khi dịch sang vi)
_EN_FUNCTION_WORDS = re.compile(r"\b(?:the|and|for|with|of|at|by|from|using)\b", re.IGNORECASE)   # từ chức năng chỉ tiếng Anh có
# Âm tiết tiếng Việt viết không dấu ("kinh", "doanh", "cho"): phụ âm đầu + vần + phụ âm cuối hợp lệ. Từ không khớp
# ("Led", "team", "Managed") là từ tiếng Anh rõ ràng — không dùng "2 từ không dấu liền nhau" vì "kinh doanh" cũng vậy.
_VI_SYLLABLE = re.compile(
    r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?"
    r"(?:oai|oay|uay|uoi|ieu|uya|uye|yeu|uou|oeo|uai|uyu|ai|ao|au|ay|eo|eu|ia|ie|iu|oa|oe|oi|oo|ua|ue|ui|uy|uo|uu|ye|[aeiouy])"
    r"(?:ch|ng|nh|[cmnpt])?", re.IGNORECASE)
_PERIOD_NOW = re.compile(r"\b(?:Hiện\s+nay|Hiện\s+tại|Nay|Đến\s+nay)\b", re.IGNORECASE)   # "03/2020 – Nay" -> "03/2020 – Present"

_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_VN_MONEY = re.compile(r"đồng|vnd|vnđ|₫", re.IGNORECASE)          # tiền Việt trong bản gốc
_FOREIGN_MONEY = re.compile(r"\$|usd|dollar|€|£|euro", re.IGNORECASE)  # mô hình hay đổi "800 tỷ đồng" thành "$800 billion"
# Số mô hình viết thành chữ tiếng Anh ("3 năm" -> "three years", "tháng 2" -> "February", "1 năm" -> "a year")
_NUM_WORDS = {w: str(i) for i, w in enumerate(
    ["two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"], start=2)}
_MONTHS = {w: str(i) for i, w in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
     "december"], start=1)}
_NUM_WORD = re.compile(r"\b(" + "|".join(_NUM_WORDS) + r")\b", re.IGNORECASE)
_MONTH_WORD = re.compile(r"\b(" + "|".join(m for m in _MONTHS if m != "may") + r"|May(?=\s+\d)|(?<=\d\s)May)\b",
                         re.IGNORECASE)   # "May" chỉ tính khi đứng cạnh số (tránh động từ "may")
_ORDINALS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5"}
_ORDINAL_WORD = re.compile(r"\b(first|second|third|fourth|fifth)\b", re.IGNORECASE)   # "kỳ 1" -> "first semester"
_RATING_TAIL = re.compile(r"\s*\(\s*\d+(?:[.,]\d+)?\s*/\s*\d+\s*\)\s*$")   # "Tiếng Anh (3/5)"
_HEAD_PERIOD = re.compile(r"^\s*(?:\d{1,2}/)?\d{4}\s*[-–]\s*(?:(?:\d{1,2}/)?\d{4}|nay|hiện\s+tại|present)\s*[,:]\s*",
                          re.IGNORECASE)                                  # "03/2023 - 05/2026, THÀNH TÍCH"
_BRAND = re.compile(r"\b[A-Z][A-Z0-9&]+\b")   # thương hiệu viết HOA không dấu trong tên đơn vị ("GOHOME")
_ONE_WORD = re.compile(r"\b(?:a|an|one|single)\b|\b(?:last|past)\s+(?:year|month|week|day)\b", re.IGNORECASE)


# Lỗi: chưa cài hoặc chưa bật dịch máy
class TranslatorUnavailable(RuntimeError):
    """Dịch máy chưa sẵn sàng (thiếu mô hình/thư viện hoặc bị tắt); thông điệp là câu tiếng Việt hiển thị cho người dùng."""


# Lỗi: chờ quá lâu tới lượt dịch
class TranslateQueueTimeout(RuntimeError):
    """Chờ quá lâu tới lượt dịch; thông điệp là câu tiếng Việt hiển thị cho người dùng."""


# Giao diện của một bộ dịch (để test thay bằng bản giả)
class Engine(Protocol):
    name: str

    # Dịch một danh sách câu sang ngôn ngữ đích "en" | "vi" (cùng thứ tự)
    def translate(self, texts: list[str], target: str = "en") -> list[str]: ...


# Bộ dịch EnViT5 (VietAI/envit5-translation, T5-base, OpenRAIL): MỘT mô hình dịch cả hai chiều Anh <-> Việt
class T5Engine:
    """Nạp mô hình đã chuyển sang CTranslate2 (model.bin + spiece.model). Câu nguồn thêm tiền tố "en: " / "vi: ";
    bản dịch có thể mở đầu bằng tiền tố ngôn ngữ đích -> bỏ. Xử lý thêm (đã đo trên CV thật, docs/dich-may-offline.md):
    - đoạn nhiều câu phải dịch TỪNG câu: đưa cả đoạn thì mô hình hay bỏ mất câu đầu;
    - chữ IN HOA ("PAYROLL DEPARTMENT STAFF") đổi sang Hoa Đầu Từ trước khi dịch: để nguyên thì dịch sai và vẫn IN HOA;
    - "Hãy ..." mô hình tự thêm vào câu mệnh lệnh của CV ("Work closely with" -> "Hãy làm việc") -> bỏ."""

    online = False
    targets = ("en", "vi")

    # Nạp mô hình và bộ tách từ
    def __init__(self, model_dir, threads: int) -> None:
        import ctranslate2
        import sentencepiece

        self.name = f"{model_dir.name} (CTranslate2 int8)"
        self._translator = ctranslate2.Translator(
            str(model_dir), device="cpu", compute_type="int8", inter_threads=1, intra_threads=threads
        )
        self._sp = sentencepiece.SentencePieceProcessor(model_file=str(model_dir / "spiece.model"))

    # Dịch một lô đoạn sang ngôn ngữ đích; mỗi đoạn tách thành câu, dịch cả lô một lượt rồi ghép lại
    def translate(self, texts: list[str], target: str = "en") -> list[str]:
        if target not in self.targets:
            raise TranslatorUnavailable("Mô hình dịch này không dịch theo chiều được yêu cầu.")
        src = "en" if target == "vi" else "vi"
        pieces = [_t5_sentences(t) for t in texts]
        orig = [p for ps in pieces for p in ps]
        flat = [_t5_source(_t5_case(p, target)) if target == "en" else _t5_case(p) for p in orig]
        sources = [self._sp.encode(f"{src}: {t}", out_type=str) + ["</s>"] for t in flat]
        outs = self._decode(sources)
        # Câu ngắn dịch chung lô với câu dài (giới hạn độ dài lớn) có lúc ra chữ HOA vô nghĩa ("FIFTY-FIRST-YEARS"):
        # dịch lại riêng câu đó với giới hạn độ dài của chính nó
        for k, (out, src_text) in enumerate(zip(outs, flat)):
            if target == "en" and len(sources) > 1 and _shouting_output(out, src_text):
                outs[k] = self._decode([sources[k]])[0]
        it = iter(_t5_clean(o, s, target) for o, s in zip(outs, orig))
        return [" ".join(next(it) for _ in ps) for ps in pieces]

    # Chạy mô hình trên các câu đã mã hoá; giới hạn độ dài theo câu dài nhất của lô
    def _decode(self, sources: list[list[str]]) -> list[str]:
        if not sources:
            return []
        max_len = min(256, 3 * max(len(x) for x in sources) + 10)
        results = self._translator.translate_batch(
            sources, beam_size=4, max_decoding_length=max_len, no_repeat_ngram_size=4
        )
        return [self._sp.decode(r.hypotheses[0]) for r in results]


# Bản dịch viết HOA toàn bộ (từ 4 chữ cái) trong khi câu nguồn không viết HOA -> kết quả hỏng của beam search
def _shouting_output(out: str, source: str) -> bool:
    letters = [c for c in _T5_PREFIX.sub("", out) if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters) and not source.isupper()


_VI_ABBREV = [(re.compile(rf"\b{a}\b"), full) for a, full in (
    ("BVĐK", "Bệnh viện Đa khoa"), ("BVDH", "Bệnh viện Đại học"), ("BVĐH", "Bệnh viện Đại học"),
    ("PKĐK", "Phòng khám Đa khoa"), ("BV", "Bệnh viện"), ("TBYT", "thiết bị y tế"))]
_WISH_START = re.compile(r"^Mong muốn\b")
_SELF_EM = re.compile(r"(?<!anh )(?<!chị )(?<!Anh )(?<!Chị )\b[Ee]m\b")   # "em" tự xưng, trừ "anh em", "chị em"
_TERM_NO = re.compile(r"(?<!học )(?<!Học )\b(kỳ|kì)\s+(\d)")
_FIRST_YEAR = re.compile(r"\b([Nn]ăm)\s+nhất\b")
_ACRONYM = re.compile(r"\b[A-Z]{2,5}\b")
_LEAD_DASH = re.compile(r"^\s*[-–•]\s+")
_T5_PREFIX = re.compile(r"^\s*(?:vi|en)\s*:\s*", re.IGNORECASE)
_GLUED_SENTENCE = re.compile(r"(?<=[a-zà-ỹ]{2})\.(?=[A-ZÀ-Ỹ][a-zà-ỹ])")   # "environments.With" (thiếu cách sau dấu chấm)


# Tách đoạn thành các câu cho EnViT5 (kể cả câu dính nhau do thiếu dấu cách sau dấu chấm); bỏ câu rỗng
def _t5_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(_GLUED_SENTENCE.sub(". ", text.strip()))]
    return [p for p in parts if p] or [text]


# Viết lại câu tiếng Việt cho rõ nghĩa trước khi đưa vào EnViT5 (chỉ chữ đưa vào mô hình, chữ gốc giữ nguyên):
# "em" tự xưng -> "tôi" (không thì ra "he"), "kỳ 1" -> "học kỳ 1", "năm nhất" -> "năm thứ nhất" (không thì mất ý),
# chữ viết tắt ngành y "BV"/"PKĐK" -> đầy đủ (không thì "BV Da Liễu" -> "Dermacentor"), câu mở đầu "Mong muốn" thêm "Tôi"
def _t5_source(text: str) -> str:
    for pat, full in _VI_ABBREV:
        text = pat.sub(full, text)
    text = _WISH_START.sub("Tôi mong muốn", text)
    text = _SELF_EM.sub(lambda m: "Tôi" if m.group(0) == "Em" else "tôi", text)
    text = _TERM_NO.sub(r"học \1 \2", text)
    return _FIRST_YEAR.sub(lambda m: m.group(1) + " thứ nhất", text)


# Đổi kiểu chữ trước khi dịch để mô hình hiểu đúng nghĩa
def _t5_case(text: str, target: str = "vi") -> str:
    """Tiếng Anh IN HOA ("PAYROLL DEPARTMENT STAFF") -> Hoa Đầu Từ. Tiếng Việt IN HOA hoặc Hoa Đầu Từ từ 3 từ
    ("Cử Nhân Kinh Doanh Xuất Bản Phẩm" -> "BASES OF PROBABILITY") -> viết thường kiểu câu, giữ chữ viết tắt ("KPI")."""
    letters = [w for w in text.split() if any(c.isalpha() for c in w)]
    if target != "en":
        return text.title() if len(letters) >= 2 and text.isupper() else text
    if not _shouted(text):
        return text
    words = [w if _is_acronym(w) else w.lower() for w in text.split()]
    out = " ".join(words).replace(" & ", " và ")
    return out[:1].upper() + out[1:]


# Câu tiếng Việt viết IN HOA (từ 2 từ) hoặc Hoa Đầu Mọi Từ (từ 3 từ) — kiểu chữ làm EnViT5 dịch sai
def _shouted(text: str) -> bool:
    letters = [w for w in text.split() if any(c.isalpha() for c in w)]
    if len(letters) >= 2 and text.isupper():
        return True
    return len(letters) >= 3 and all(w[:1].isupper() or not w[:1].isalpha() for w in letters)


# Bản dịch của cụm ngắn kiểu chức danh -> Hoa Đầu Từ ("Talent acquisition lead" -> "Talent Acquisition Lead")
def _title_words(text: str) -> str:
    small = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}

    # Viết hoa chữ đầu một từ (sau dấu cách, "/" hoặc "-"), trừ từ nối nhỏ không đứng đầu
    def up(m: re.Match) -> str:
        word = m.group(2)
        return m.group(0) if (m.start() and word in small) else m.group(1) + word[:1].upper() + word[1:]

    return re.sub(r"(^|[\s/-])([a-z][\w']*)", up, text)


# Chữ viết tắt/thương hiệu cần giữ HOA: 2-8 chữ Latin không dấu, không phải âm tiết tiếng Việt ("KPI", "HCDC"; "BAN" thì không)
def _is_acronym(word: str) -> bool:
    core = word.strip(".,;:()[]/")
    return (2 <= len(core) <= 8 and core.isascii() and core.isalnum() and core.isupper()
            and sum(c.isalpha() for c in core) >= 2 and not _VI_SYLLABLE.fullmatch(core.lower()))


# Làm sạch bản dịch EnViT5: bỏ tiền tố ngôn ngữ, bỏ dấu gạch đầu câu mô hình tự thêm, bỏ "Hãy" mô hình tự thêm khi câu nguồn không phải lời mời
def _t5_clean(out: str, source: str, target: str) -> str:
    out = _T5_PREFIX.sub("", out.strip())
    if "\u2047" not in source:                                   # "⁇" = token lạ của sentencepiece, không phải chữ
        out = re.sub(r"\s*\u2047+\s*", " ", out).strip()
    if _LEAD_DASH.match(out) and not _LEAD_DASH.match(source):   # mô hình tự thêm "- " đầu câu
        out = _LEAD_DASH.sub("", out, count=1)
    if target == "en" and _shouted(source) and len(out.split()) <= 10 and not out.rstrip().endswith("."):
        out = _title_words(out)                                    # gốc là chức danh/tiêu đề viết hoa -> giữ kiểu tiêu đề
    for acr in set(_ACRONYM.findall(source)):                   # câu IN HOA đổi Hoa Đầu Từ làm "KPI" thành "Kpi"
        out = re.sub(rf"\b{acr}\b", acr, out, flags=re.IGNORECASE)
    if target == "en" and "-" not in source:                    # "First - year" -> "First-year" (gạch nối do mô hình tự tạo)
        out = re.sub(r"(?<=\w) - (?=\w)", "-", out)
    if target == "vi" and out.startswith("Hãy ") and not re.match(r"(?:please|let)\b", source, re.IGNORECASE):
        out = out[4:5].upper() + out[5:]
    # từ tiếng Anh dính liền sau chữ thường mà nguồn không có ("Traveling" -> "Du lịchName"): rác của mô hình
    out = re.sub(r"(?<=[^\W\d_])[A-Z][a-z]{2,}\b", lambda m: m.group(0) if m.group(0) in source else "", out)
    return out


# Bộ dịch qua AI bên ngoài (OpenAI-compatible, cùng cấu hình AI_* với bộ bóc "hybrid") — CHỈ DÙNG THỬ
class AiEngine:
    """Gửi cả lô đoạn dưới dạng JSON {"số": "đoạn"} (chia lô theo AI_CHUNK_CHARS), nhận lại JSON cùng khoá.
    Đoạn AI bỏ sót hoặc trả sai kiểu -> chuỗi rỗng (về sau không qua kiểm tra, giữ bản gốc). Không lô nào khớp khoá -> AIError.
    Chữ gửi đi đã được _run_engine che tên/liên hệ; lớp này không tự ghi log nội dung."""

    online = True
    targets = ("en", "vi")

    # Tên hiển thị gồm mô hình AI đang dùng
    def __init__(self) -> None:
        self.name = f"AI ({settings.ai_model()})"

    # Dịch một lô đoạn sang ngôn ngữ đích, giữ đúng thứ tự
    def translate(self, texts: list[str], target: str = "en") -> list[str]:
        if target not in self.targets:
            raise TranslatorUnavailable("Bộ dịch AI không dịch theo chiều được yêu cầu.")
        out = [""] * len(texts)
        system = AI_PROMPT.format(lang=AI_LANG[target])
        deadline = time.monotonic() + AI_TOTAL_SECONDS          # hạn tổng cho mọi lô: quá hạn -> AIError -> EnViT5
        for chunk in _ai_chunks(texts):
            payload = {str(n): texts[i] for n, i in enumerate(chunk, 1)}
            reply = ai_assist.call_model(json.dumps(payload, ensure_ascii=False), system=system,
                                         timeout=deadline - time.monotonic())
            if len(reply) == 1 and isinstance(next(iter(reply.values())), dict):   # {"translations": {...}}
                reply = next(iter(reply.values()))
            hits = 0
            for n, i in enumerate(chunk, 1):
                val = reply.get(str(n))
                if isinstance(val, str) and val.strip():
                    out[i] = val.strip()
                    hits += 1
            if not hits:
                raise ai_assist.AIError("câu trả lời dịch của AI không khớp khoá nào")
        return out


# Chia các đoạn thành các lô (danh sách chỉ số) để mỗi lần gọi AI không quá dài
def _ai_chunks(texts: list[str]) -> list[list[int]]:
    chunks: list[list[int]] = []
    size = 0
    for i, t in enumerate(texts):
        if chunks and size + len(t) <= AI_CHUNK_CHARS:
            chunks[-1].append(i)
            size += len(t)
        else:
            chunks.append([i])
            size = len(t)
    return chunks


# Thay tên ứng viên và thông tin liên hệ trong một đoạn bằng chỗ giữ [[1]], [[2]]... trước khi gửi AI
def _mask_for_ai(text: str, names: tuple[str, ...]) -> tuple[str, dict[str, str]]:
    """Trả (đoạn đã che, {chỗ giữ: chữ gốc}). Tên so không phân biệt hoa/thường; liên hệ dò bằng privacy.checks.scan_text."""
    values = [m.group(0) for n in names if n and n.strip() for m in re.finditer(re.escape(n.strip()), text, re.IGNORECASE)]
    values += [v for _, v in checks.scan_text(text)]
    mapping: dict[str, str] = {}
    for v in sorted(set(values), key=len, reverse=True):
        if v in text:
            token = f"[[{len(mapping) + 1}]]"
            text = text.replace(v, token)
            mapping[token] = v
    return text, mapping


# Trả chữ gốc vào các chỗ giữ; bản dịch làm mất chỗ giữ nào -> chuỗi rỗng (không dùng được)
def _unmask_from_ai(text: str, mapping: dict[str, str]) -> str:
    for token, value in mapping.items():
        if token not in text:
            return ""
        text = text.replace(token, value)
    return text


# Thư mục EnViT5 dùng được (có mô hình T5) hay None -> khi đó không có dịch máy
def model_kind(model_dir) -> str | None:
    """"t5" khi thư mục có model.bin + spiece.model (EnViT5 đã chuyển sang CTranslate2), không thì None."""
    if (model_dir / "model.bin").is_file() and (model_dir / "spiece.model").is_file():
        return "t5"
    return None


# Thư mục EnViT5 dùng được hay None
def _t5_dir():
    d = settings.translate_t5_model_dir()
    return d if d is not None and model_kind(d) == "t5" else None


_engine: Engine | None = None
_engine_lock = threading.Lock()
_mt: Engine | None = None                     # EnViT5 đã nạp (bộ chính khi TRANSLATE_ENGINE=mt, dự phòng khi =ai)
_mt_lock = threading.Lock()
_slots = threading.BoundedSemaphore(settings.translate_max_concurrent())
_cache: dict[str, str] = {}
_cache_lock = threading.Lock()


# Gắn bộ dịch (dùng cho test); None = quay về nạp bộ dịch thật
def set_engine(engine: Engine | None) -> None:
    global _engine
    with _engine_lock:
        _engine = engine
    with _cache_lock:
        _cache.clear()


# Có dịch máy EnViT5 dùng được không (có mô hình + thư viện; chưa nạp)
def _mt_ready() -> bool:
    return _t5_dir() is not None and all(importlib.util.find_spec(m) is not None for m in ("ctranslate2", "sentencepiece"))


# Đang chọn dịch bằng AI và đã có khoá API
def _ai_ready() -> bool:
    return settings.translate_engine() == "ai" and bool(settings.ai_api_key())


# Dịch đã sẵn sàng chưa (kiểm tra nhẹ, chưa nạp mô hình)
def is_available() -> bool:
    """True khi dịch được bật và (đã gắn bộ dịch HOẶC bật AI có khoá HOẶC có mô hình EnViT5 + thư viện)."""
    if settings.translator_name() == "none":
        return False
    return _engine is not None or _ai_ready() or _mt_ready()


# Các ngôn ngữ đích dịch được (AI và EnViT5 đều dịch hai chiều)
def supported_targets() -> tuple[str, ...]:
    if not is_available():
        return ()
    if _engine is not None:
        return tuple(getattr(_engine, "targets", ("en",)))
    return ("en", "vi")


# Bộ dịch hiện tại có gửi nội dung ra ngoài máy chủ không (True khi dịch bằng AI)
def is_online() -> bool:
    if _engine is not None:
        return bool(getattr(_engine, "online", False))
    return _ai_ready()


# Tên bộ dịch đang dùng (để báo trên giao diện)
def engine_name() -> str:
    if _engine is not None:
        return _engine.name
    if _ai_ready():
        return f"AI ({settings.ai_model()})" + (" — dự phòng EnViT5" if _mt_ready() else "")
    d = _t5_dir()
    return d.name if d is not None else ""


# Nạp EnViT5 một lần cho cả tiến trình; không có mô hình/thư viện hoặc nạp lỗi -> TranslatorUnavailable
def _load_mt() -> Engine:
    global _mt
    with _mt_lock:
        if _mt is None:
            if not _mt_ready():
                raise TranslatorUnavailable(
                    "Chưa có mô hình dịch máy EnViT5 trên máy chủ. Xem docs/dich-may-offline.md để cài."
                )
            try:
                _mt = T5Engine(_t5_dir(), settings.translate_threads())
            except Exception as e:   # DLL bị chặn (Application Control), mô hình hỏng, thiếu RAM...
                logging_setup.log_error(log, "TRANSLATE_MODEL_LOAD_FAILED", "Không nạp được mô hình dịch máy (%s)",
                                        type(e).__name__)
                raise TranslatorUnavailable(
                    "Không nạp được mô hình dịch máy trên máy chủ (thư viện bị chặn hoặc mô hình hỏng). Hãy báo quản trị viên."
                ) from e
            log.info("Đã nạp mô hình dịch máy: %s", _mt.name)
        return _mt


# Bộ dịch dự phòng khi AI lỗi: EnViT5 nếu có, không thì None
def _fallback_engine() -> Engine | None:
    return _load_mt() if _mt_ready() else None


# Lấy bộ dịch chính: AI (TRANSLATE_ENGINE=ai và có khoá) hoặc EnViT5
def _get_engine() -> Engine:
    with _engine_lock:
        if _engine is not None:
            return _engine
    if not is_available():
        raise TranslatorUnavailable(
            "Chưa bật dịch trên máy chủ (thiếu mô hình EnViT5 hoặc khoá AI). Xem docs/dich-may-offline.md để cài."
        )
    if _ai_ready():
        return AiEngine()
    return _load_mt()


# Gọi bộ dịch; bộ dịch gửi ra ngoài (AI) thì che tên/liên hệ trước và trả lại sau; AI lỗi -> EnViT5 dự phòng
def _run_engine(engine: Engine, texts: list[str], target: str, names: tuple[str, ...]) -> tuple[list[str], Engine]:
    """Trả (bản dịch cùng thứ tự, bộ dịch đã thực sự dùng). Chỉ ghi log số liệu, không ghi nội dung."""
    if not getattr(engine, "online", False):
        return engine.translate(texts, target=target), engine
    masked = [_mask_for_ai(t, names) for t in texts]
    started = time.monotonic()
    try:
        outs = engine.translate([m for m, _ in masked], target=target)
    except ai_assist.AIError as e:
        logging_setup.log_error(log, "TRANSLATE_AI_FAILED", "Dịch bằng AI lỗi (%s) — chuyển sang dịch máy nếu có", e,
                                exc_info=False)
        fallback = _fallback_engine()
        if fallback is None:
            raise TranslatorUnavailable(
                "Dịch bằng AI đang lỗi và máy chủ chưa có mô hình dịch máy dự phòng. Hồ sơ giữ nguyên ngôn ngữ gốc; "
                "vui lòng thử lại sau ít phút."
            ) from e
        return fallback.translate(texts, target=target), fallback
    usage = ai_assist.last_usage()
    log.info("Dịch AI xong: %d đoạn, %d ký tự, %.1f giây, token vào/ra %s/%s", len(texts), sum(len(t) for t in texts),
             time.monotonic() - started, usage.get("prompt_tokens", "?"), usage.get("completion_tokens", "?"))
    return [_unmask_from_ai(o, mp) for o, (_, mp) in zip(outs, masked)], engine


# Khoá tra bảng thuật ngữ: bỏ hoa/thường, khoảng trắng thừa, dấu ":" "." cuối; GIỮ dấu tiếng Việt
def _gkey(text: str) -> str:
    key = term_key(_GKEY_DASH.sub(" - ", text), ":.")
    return _GKEY_IY.sub(lambda m: _GKEY_IY_MAP[m.group(0)], key)


# Cách viết i/y cũ và mới là một ("kĩ năng" = "kỹ năng"); "Tài chính-Ngân hàng" = "Tài chính - Ngân hàng"
_GKEY_IY_MAP = {"kĩ": "kỹ", "lí": "lý", "mĩ": "mỹ", "kí": "ký", "quí": "quý"}
_GKEY_IY = re.compile(r"(?<!\w)(?:" + "|".join(_GKEY_IY_MAP) + r")(?!\w)")
_GKEY_DASH = re.compile(r"(?<=\w)\s*-\s*(?=\w)")


# Đọc bảng thuật ngữ cố định (cache; đổi file thì phải khởi động lại app)
@lru_cache(maxsize=1)
def _glossary() -> dict[str, str]:
    data = tomllib.loads(GLOSSARY_FILE.read_text(encoding="utf-8"))
    return {_gkey(k): v for k, v in data.get("phrases", {}).items()}


# Tra bảng thuật ngữ cho nguyên đoạn; không có trả None
def glossary_lookup(text: str) -> str | None:
    """'Kế toán trưởng' -> 'Chief Accountant'; 'KẾ TOÁN TRƯỞNG' -> 'CHIEF ACCOUNTANT'; cụm lạ -> None."""
    hit = _glossary().get(_gkey(text))
    if hit and text.strip().isupper():
        return hit.upper()
    return hit


# Bảng thuật ngữ tra ngược en -> vi (cụm tiếng Anh trùng nhau thì lấy cụm tiếng Việt khai báo trước)
@lru_cache(maxsize=1)
def _glossary_reverse() -> dict[str, str]:
    data = tomllib.loads(GLOSSARY_FILE.read_text(encoding="utf-8"))
    table: dict[str, str] = {}
    for vi, en in data.get("phrases", {}).items():
        table.setdefault(_gkey(en), vi)
    return table


# Tra bảng thuật ngữ theo chiều dịch; không có trả None
def glossary_lookup_to(text: str, target: str) -> str | None:
    """target="en": như glossary_lookup. target="vi": 'Chief Accountant' -> 'Kế toán trưởng' (viết hoa chữ đầu)."""
    if target == "en":
        return glossary_lookup(text)
    hit = _glossary_reverse().get(_gkey(text))
    if not hit:
        return None
    return hit.upper() if text.strip().isupper() else hit[:1].upper() + hit[1:]


_CERTS = re.compile(r"(?<!\w)(ielts|toeic|toefl|ic3|vstep|jlpt|topik|hsk)(?!\w)", re.IGNORECASE)
_MS_APPS = {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint", "access": "Access", "outlook": "Outlook",
            "office": "Office", "project": "Project", "visio": "Visio", "teams": "Teams"}
_MS_APP = re.compile(r"\bMS\s+(" + "|".join(_MS_APPS) + r")\b", re.IGNORECASE)
_LABELED = re.compile(r"^(?P<b1>\*\*)?(?P<label>[^:*]{1,40}?)(?P<b2>\*\*)?\s*:\s*(?P<value>[^:]+?)(?P<end>[.;]?)$")


# Tên chứng chỉ / phần mềm viết đúng chuẩn ("Ielts" -> "IELTS", "MS powerpoint" -> "MS PowerPoint"): mô hình đọc
# "Ielts" như một từ lạ và dịch bừa ("ISP"), và hay hạ chữ thường tên phần mềm
def _fix_terms(text: str) -> str:
    text = _CERTS.sub(lambda m: m.group(1).upper(), text)
    return _MS_APP.sub(lambda m: "MS " + _MS_APPS[m.group(1).lower()], text)


# "Nhãn: giá trị" mà CẢ HAI vế đều có trong bảng thuật ngữ ("**Tiếng hàn**: Sơ cấp.") -> ghép bản dịch; không thì None
def _labeled_terms(text: str, target: str) -> str | None:
    m = _LABELED.match(text.strip())
    if not m:
        return None
    label = glossary_lookup_to(m["label"], target) or labels.translate_term(m["label"], target)
    value = glossary_lookup_to(m["value"], target)
    if not value or not label or label == m["label"].strip():
        return None
    return f"{m['b1'] or ''}{label}{m['b2'] or ''}: {value}{m['end']}"


# Tách "Nhãn: phần sau." khi nhãn có trong bảng thuật ngữ -> ("**Bản dịch nhãn**: ", "phần sau", "."); không thì
# ("", text, "") — dấu câu cuối để riêng vì tra bảng thuật ngữ bỏ dấu "." cuối
def _split_known_label(text: str, target: str) -> tuple[str, str, str]:
    m = _LABELED.match(text.strip())
    if not m:
        return "", text, ""
    label = glossary_lookup_to(m["label"], target)
    if not label:
        return "", text, ""
    return f"{m['b1'] or ''}{label}{m['b2'] or ''}: ", m["value"], m["end"]


_BOLD_LABEL = re.compile(r"^\*\*[^*:]+\*\*\s*:")


# Mô hình làm mất dấu in đậm (đã bỏ "**" trước khi dịch): nguồn mở đầu "**Nhãn**:" -> in đậm lại phần trước ":" đầu tiên
def _restore_bold_label(source: str, out: str) -> str:
    if not _BOLD_LABEL.match(source.strip()) or "**" in out or ":" not in out:
        return out
    label, rest = out.split(":", 1)
    return f"**{label.strip()}**:{rest}" if label.strip() else out


_SCHOOL_CITY = re.compile(r"(?:tp\.?\s*hcm|tp\.?\s*hồ\s*chí\s*minh|thành\s*phố\s*hồ\s*chí\s*minh|hcmc)\b")


# Khoá tra tên trường: hoa/thường, bỏ "Trường" đầu, "ĐH" = "Đại học", mọi cách viết TP.HCM là một, bỏ dấu câu/khoảng trắng thừa
def _school_key(text: str) -> str:
    t = _gkey(text)
    t = re.sub(r"^trường\s+", "", t)
    t = re.sub(r"^đh\.?\s+", "đại học ", t)
    t = _SCHOOL_CITY.sub("tp.hcm", t)
    t = re.sub(r"[\s,–-]+", " ", t)
    return t.strip()


# Bảng tên trường (vi -> en chính thức) và chiều ngược lại
@lru_cache(maxsize=1)
def _schools() -> tuple[dict[str, str], dict[str, str]]:
    data = tomllib.loads(GLOSSARY_FILE.read_text(encoding="utf-8")).get("schools", {})
    return {_school_key(k): v for k, v in data.items()}, {_school_key(v): k for k, v in data.items()}


# Tên trường theo ngôn ngữ đích: chỉ tên chính thức trong bảng [schools]; không có -> None (giữ nguyên tên gốc)
def school_lookup_to(text: str, target: str) -> str | None:
    """'ĐẠI HỌC KINH TẾ TP. HCM' -> 'UNIVERSITY OF ECONOMICS HO CHI MINH CITY' (giữ kiểu viết HOA của bản gốc)."""
    to_en, to_vi = _schools()
    hit = (to_en if target == "en" else to_vi).get(_school_key(text))
    if hit and text.strip().isupper():
        return hit.upper()
    return hit


# Một đoạn chữ trong hồ sơ cần xét dịch: vị trí + nơi giữ giá trị
@dataclass
class Slot:
    path: str
    holder: dict | list
    key: str | int
    kind: str = "text"            # "text": dịch máy được | "project": tên dự án (như "text", ưu tiên vế ngoặc đã đúng
    #                               ngôn ngữ) | "term": tra bảng trước | "title": tiêu đề mục chuẩn | "company" | "period"
    split: str | None = None      # chuỗi nhiều phần ngăn bằng ký tự này (vd " · "): tra bảng từng phần

    # Giá trị chữ hiện tại của đoạn
    @property
    def text(self) -> str:
        return self.holder[self.key]

    # Ghi bản dịch vào hồ sơ
    def set(self, value: str) -> None:
        self.holder[self.key] = value


_MONTHS_EN = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_MON_EN = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_EN_MDY = re.compile(_MON_EN + r"\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(\d{4})\b", re.IGNORECASE)              # June 16, 2021
_EN_DMY = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON_EN + r"\s*,?\s*(\d{4})\b", re.IGNORECASE)  # 16 June 2021
_EN_MY = re.compile(_MON_EN + r"\s*,?\s*(\d{4})\b", re.IGNORECASE)                                            # Jan 2019


_VI_MONTH_DATE = re.compile(r"(?:(đầu|giữa|cuối)\s+)?(?<!\w)(?:tháng|thg|t)\.?\s*(\d{1,2})(?:\s*(?:/|-|\.|năm)\s*|\s+)((?:19|20)\d{2})",
                            re.IGNORECASE)
_VI_DATE_QUAL = {"đầu": "Early ", "giữa": "Mid ", "cuối": "Late "}


# Ngày tiếng Việt trong khoảng thời gian -> dạng số: "Tháng 8 2025" -> "08/2025", "Đầu tháng 9 2026" -> "Early 09/2026"
def _vi_dates_to_en(text: str) -> str:
    return _VI_MONTH_DATE.sub(lambda m: f"{_VI_DATE_QUAL.get((m.group(1) or '').lower(), '')}"
                                        f"{int(m.group(2)):02d}/{m.group(3)}", text)


# Ngày tiếng Anh trong khoảng thời gian -> dạng số kiểu Việt: "June 16, 2021" -> "16/06/2021", "Jan 2019" -> "01/2019"
def _english_dates_to_vi(text: str) -> str:
    def mon(name: str) -> int:
        return _MONTHS_EN[name[:3].lower()]

    text = _EN_MDY.sub(lambda m: f"{int(m.group(2)):02d}/{mon(m.group(1)):02d}/{m.group(3)}", text)
    text = _EN_DMY.sub(lambda m: f"{int(m.group(1)):02d}/{mon(m.group(2)):02d}/{m.group(3)}", text)
    return _EN_MY.sub(lambda m: f"{mon(m.group(1)):02d}/{m.group(2)}", text)


# Loại văn bằng tiếng Anh -> tiếng Việt (mẫu ở ĐẦU tên bằng; cụm dài trước cụm ngắn)
_DEGREE_EN = [
    (r"(?:master\s+of\s+business\s+administration|mba)\b", "Thạc sĩ Quản trị kinh doanh"),
    (r"(?:doctor\s+of\s+philosophy|ph\.?\s?d\.?)(?:\s+(?:in|of))?\b", "Tiến sĩ"),
    (r"(?:master(?:'s)?(?:\s+degree)?(?:\s+of\s+(?:science|arts))?|m\.?sc\.?|m\.?a\.?)(?:\s+(?:in|of))?\b", "Thạc sĩ"),
    (r"bachelor\s+of\s+engineering(?:\s+in)?\b", "Kỹ sư"),
    (r"(?:bachelor(?:'s)?(?:\s+degree)?(?:\s+of\s+(?:science|arts))?|b\.?sc\.?|b\.?a\.?)(?:\s+(?:in|of))?\b", "Cử nhân"),
    (r"(?:associate(?:'s)?\s+degree)(?:\s+(?:in|of))?\b", "Cao đẳng"),
    (r"(?:certificate|certification)(?:\s+(?:in|of|on))?\b", "Chứng chỉ"),
    (r"diploma(?:\s+(?:in|of))?\b", "Văn bằng"),
]
_DEGREE_EN_RE = [(re.compile(rf"^\s*{pat}\s*(?P<field>.*?)\s*$", re.IGNORECASE), vi) for pat, vi in _DEGREE_EN]
# Ngành học thường gặp (tiếng Anh -> tiếng Việt); không có trong bảng thì giữ nguyên tiếng Anh
_FIELDS_EN = {
    "business administration": "Quản trị kinh doanh", "accounting": "Kế toán", "finance": "Tài chính",
    "finance and banking": "Tài chính – Ngân hàng", "banking and finance": "Tài chính – Ngân hàng",
    "economics": "Kinh tế", "marketing": "Marketing", "human resources": "Quản trị nhân lực",
    "human resource management": "Quản trị nhân lực", "computer science": "Khoa học máy tính",
    "information technology": "Công nghệ thông tin", "law": "Luật", "english": "Ngôn ngữ Anh",
    "english language": "Ngôn ngữ Anh", "international business": "Kinh doanh quốc tế",
    "international relations": "Quan hệ quốc tế", "hospitality management": "Quản trị khách sạn",
    "tourism": "Du lịch", "logistics and supply chain management": "Logistics và Quản lý chuỗi cung ứng",
    "supply chain management": "Quản lý chuỗi cung ứng", "mechanical engineering": "Kỹ thuật cơ khí",
    "electrical engineering": "Kỹ thuật điện", "civil engineering": "Kỹ thuật xây dựng", "auditing": "Kiểm toán",
    "public relations": "Quan hệ công chúng", "psychology": "Tâm lý học", "education": "Giáo dục",
}


# Tên văn bằng tiếng Anh -> tiếng Việt: "Bachelor of Business Administration" -> "Cử nhân Quản trị kinh doanh";
# ngành không có trong bảng thì giữ nguyên ("Certificate in Internal Communication" -> "Chứng chỉ Internal Communication")
def degree_to_vi(text: str) -> str | None:
    src = (text or "").strip()
    for pat, vi in _DEGREE_EN_RE:
        m = pat.match(src)
        if m:
            field = m.group("field").strip(" ,–-:")
            field_vi = _FIELDS_EN.get(_gkey(field)) or glossary_lookup_to(field, "vi") or field
            return f"{vi} {field_vi}".strip()
    return None


# Dịch tên công ty theo luật cố định: chỉ đổi loại hình doanh nghiệp, giữ nguyên tên riêng (không qua dịch máy)
def translate_company(text: str, target: str = "en") -> str:
    """'CÔNG TY CỔ PHẦN MISA' -> 'MISA JOINT STOCK COMPANY'; 'Công ty TNHH Nhựa Thanh Khê' -> 'Nhựa Thanh Khê Co., Ltd.'.
    target='vi': 'MISA Joint Stock Company' -> 'Công ty Cổ phần MISA'. Không khớp mẫu nào -> giữ nguyên."""
    src = (text or "").strip()
    if not src:
        return text
    upper = src.isupper()
    if target == "en":
        for pat, form in _COMPANY_VI:
            m = pat.match(src)
            if m and m.group("name").strip(" .,-–"):
                out = f"{m.group('name').strip(' .,-–')} {form}"
                return out.upper() if upper else out
        return text
    for pat, form in _COMPANY_EN_RE:
        m = pat.match(src)
        if m and m.group("name").strip(" .,-–"):
            out = f"{form} {m.group('name').strip(' .,-–')}"
            return out.upper() if upper else out
    return text


# Mọi đoạn chữ trong danh sách chuỗi của một đối tượng
def _list_slots(obj: dict, field_name: str, path: str) -> Iterator[Slot]:
    items = obj.get(field_name)
    if isinstance(items, list):
        for i, v in enumerate(items):
            if isinstance(v, str):
                yield Slot(f"{path}.{field_name}[{i}]", items, i)


# Đoạn chữ của một trường chuỗi đơn
def _field_slot(obj: dict, field_name: str, path: str, kind: str = "text", split: str | None = None) -> Iterator[Slot]:
    if isinstance(obj.get(field_name), str):
        yield Slot(f"{path}.{field_name}" if path else field_name, obj, field_name, kind, split)


# Các dòng phụ (nhãn + nội dung) của công việc / vị trí con
def _meta_slots(meta, path: str) -> Iterator[Slot]:
    for i, m in enumerate(meta or []):
        yield from _field_slot(m, "label", f"{path}[{i}]")
        yield from _field_slot(m, "text", f"{path}[{i}]")


# Các nhóm việc (tiêu đề nhóm + gạch đầu dòng)
def _group_slots(groups, path: str) -> Iterator[Slot]:
    for i, g in enumerate(groups or []):
        yield from _field_slot(g, "title", f"{path}[{i}]")
        yield from _list_slots(g, "bullets", f"{path}[{i}]")


# Mọi đoạn chữ ĐƯỢC PHÉP xét dịch của hồ sơ (không gồm họ tên, tên trường; công ty/thời gian chỉ đổi theo luật cố định)
def collect_slots(cv: dict) -> list[Slot]:
    """Danh sách đoạn chữ cần xét dịch, theo thứ tự xuất hiện trong hồ sơ (sửa trực tiếp `cv` truyền vào)."""
    slots: list[Slot] = list(_field_slot(cv, "target_title", ""))
    # Giới tính, nhãn + giá trị dòng thông tin, ô số liệu, thẻ kỹ năng: tra bảng thuật ngữ trước; không có thì _machine_ok quyết định dịch máy
    slots += _field_slot(cv, "gender", "", "term")
    for fi, f in enumerate(cv.get("facts") or []):
        slots += _field_slot(f, "label", f"facts[{fi}]", "term")
        slots += _field_slot(f, "value", f"facts[{fi}]", "term", " · ")
    for si, s in enumerate(cv.get("stats") or []):
        slots += _field_slot(s, "value", f"stats[{si}]", "term")
        slots += _field_slot(s, "label", f"stats[{si}]")          # nhãn ô số liệu là câu ngắn: cho dịch máy (có kiểm tra số)
    for si, sec in enumerate(cv.get("sections") or []):
        sp = f"sections[{si}]"
        slots += _field_slot(sec, "title", sp, "title")
        for ti in range(len(sec.get("tags") or [])):
            if isinstance(sec["tags"][ti], str):
                slots.append(Slot(f"{sp}.tags[{ti}]", sec["tags"], ti, "term"))
        slots += _list_slots(sec, "paragraphs", sp)
        slots += _list_slots(sec, "bullets", sp)
        for ci, c in enumerate(sec.get("cards") or []):
            slots += _field_slot(c, "title", f"{sp}.cards[{ci}]")
            slots += _list_slots(c, "items", f"{sp}.cards[{ci}]")
        for ci, c in enumerate(sec.get("career_path") or []):
            slots += _field_slot(c, "title", f"{sp}.career_path[{ci}]")
            slots += _field_slot(c, "company", f"{sp}.career_path[{ci}]", "company")
            slots += _field_slot(c, "period", f"{sp}.career_path[{ci}]", "period")
        for ei, e in enumerate(sec.get("education") or []):
            slots += _field_slot(e, "title", f"{sp}.education[{ei}]")
            slots += _field_slot(e, "detail", f"{sp}.education[{ei}]", "school")
            slots += _field_slot(e, "period", f"{sp}.education[{ei}]", "period")
            slots += _field_slot(e, "note", f"{sp}.education[{ei}]")
        for ri, r in enumerate(sec.get("references") or []):
            slots += _field_slot(r, "title", f"{sp}.references[{ri}]")
            slots += _field_slot(r, "company", f"{sp}.references[{ri}]", "company")
        # Mục DỰ ÁN dựng như kinh nghiệm: trường "company" là TÊN DỰ ÁN ("Website bán bánh ngọt") -> dịch như chữ thường
        heading = rulebook.match_heading(sec.get("title") or "")
        name_kind = "project" if heading and heading[0] == "projects" else "company"
        for ji, job in enumerate(sec.get("jobs") or []):
            jp = f"{sp}.jobs[{ji}]"
            slots += _field_slot(job, "role", jp)
            slots += _field_slot(job, "company", jp, name_kind)
            slots += _field_slot(job, "period", jp, "period")
            slots += _meta_slots(job.get("meta"), f"{jp}.meta")
            slots += _group_slots(job.get("groups"), f"{jp}.groups")
            for ri, sub in enumerate(job.get("sub_roles") or []):
                rp = f"{jp}.sub_roles[{ri}]"
                slots += _field_slot(sub, "name", rp)
                slots += _field_slot(sub, "period", rp, "period")
                slots += _meta_slots(sub.get("meta"), f"{rp}.meta")
                slots += _group_slots(sub.get("groups"), f"{rp}.groups")
    return slots


# Các dãy số trong đoạn chữ (bỏ dấu chấm/phẩy phân cách để "1.000" và "1,000" coi như nhau)
def _numbers(text: str) -> list[str]:
    return sorted(re.sub(r"[.,]", "", n) for n in _NUMBER.findall(text))


# Các số mà bản tiếng Anh viết bằng chữ: "three" -> 3, "February" -> 2, "first" -> 1, "a"/"last year" -> 1 (đếm theo lần xuất hiện)
def _spelled_numbers(text: str) -> Counter:
    found = Counter(_NUM_WORDS[m.lower()] for m in _NUM_WORD.findall(text))
    found.update(_MONTHS[m.lower()] for m in _MONTH_WORD.findall(text))
    found["1"] += len(_ONE_WORD.findall(text))
    found.update(_ORDINALS[m.lower()] for m in _ORDINAL_WORD.findall(text))
    return found


# Số liệu hai bản có khớp không: số chỉ được thiếu ở bản tiếng Anh khi bản đó có chữ thay đúng số ấy
def _numbers_match(source: str, target: str, target_lang: str = "en") -> bool:
    """Mô hình hay viết số thành chữ ("trong 3 năm" -> "in three years", "tháng 2 năm 2025" -> "February 2025").
    Chữ số thừa ở bản tiếng Anh (số bịa thêm) hoặc số bị đổi giá trị vẫn không đạt."""
    src, tgt = Counter(_numbers(source)), Counter(_numbers(target))
    english = target if target_lang == "en" else source
    extra, missing = (tgt - src, src - tgt) if target_lang == "en" else (src - tgt, tgt - src)
    if extra:
        return False
    spelled = _spelled_numbers(english)
    return all(spelled[k] >= n for k, n in missing.items())


# Bản tiếng Anh: đổi số viết bằng chữ về chữ số khi bản gốc có đúng số đó ("three years" -> "3 years")
def _digits_back(out: str, source: str) -> str:
    missing = Counter(_numbers(source)) - Counter(_numbers(out))

    # Thay một từ chỉ số nếu bản gốc còn thiếu số ấy
    def swap(m: re.Match) -> str:
        digit = _NUM_WORDS[m.group(1).lower()]
        if missing[digit] <= 0:
            return m.group(0)
        missing[digit] -= 1
        return digit

    return _NUM_WORD.sub(swap, out) if missing else out


# Bản dịch có đạt kiểm tra không; trả (đạt, lý do nếu không đạt)
def check_translation(source: str, target: str, target_lang: str = "en") -> tuple[bool, str]:
    """Số liệu phải giữ nguyên (không mất/đổi/thêm số), bản dịch không rỗng, độ dài hợp lý, không chép nguyên bản gốc."""
    if not target.strip():
        return False, "bản dịch rỗng"
    if target.strip() == source.strip():
        return False, "mô hình không dịch được"
    if not _numbers_match(source, target, target_lang):
        return False, "số liệu không khớp bản gốc"
    if target_lang == "en" and _VN_MONEY.search(source) and _FOREIGN_MONEY.search(target):
        return False, "đổi đơn vị tiền tệ (đồng thành ngoại tệ)"
    ratio = len(target) / max(1, len(source))
    if not (LENGTH_RATIO_MIN <= ratio <= LENGTH_RATIO_MAX):
        return False, "độ dài bản dịch bất thường"
    return True, ""


# Tách đoạn dài thành các câu để mô hình dịch được
def _split_long(text: str) -> list[str]:
    if len(text) <= MAX_SEGMENT_CHARS:
        return [text]
    parts, cur = [], ""
    for sentence in _SENTENCE_END.split(text):
        if cur and len(cur) + len(sentence) + 1 > MAX_SEGMENT_CHARS:
            parts.append(cur)
            cur = sentence
        else:
            cur = f"{cur} {sentence}".strip()
    if cur:
        parts.append(cur)
    return parts


# Mã băm của đoạn chữ làm khoá nhớ tạm
def _key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Chuẩn hoá một số viết tắt/thuật ngữ tiếng Việt hay bị Opus-MT dịch lệch nghĩa trước khi đưa vào bộ dịch vi -> en
_VI_EN_PRE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bBan\s+(?:tổng\s+)?GĐ\b|\bBGĐ\b"), "Board of Directors"),
    (re.compile(r"\bcty\b", re.IGNORECASE), "company"),
    (re.compile(r"\bBP\b"), "department"),
    (re.compile(r"\bTNCN\b"), "personal income tax"),
    (re.compile(r"\bTNDN\b"), "corporate income tax"),
    (re.compile(r"\bThu\s*[–-]\s*Chi\b", re.IGNORECASE), "revenue and expenditure"),
    (re.compile(r"\bbộ máy kế toán\b", re.IGNORECASE), "accounting system"),
    (re.compile(r"\bkế toán tổng hợp\b", re.IGNORECASE), "general accounting"),
    (re.compile(r"\bkế toán quản trị\b", re.IGNORECASE), "management accounting"),
    (re.compile(r"\bkế toán kho\b", re.IGNORECASE), "warehouse accounting"),
    (re.compile(r"\bcác công việc phát sinh(?:\s+khác)?\b", re.IGNORECASE), "other ad-hoc tasks"),
    (re.compile(r"\bchuyên ngành\b", re.IGNORECASE), "major"),
    (re.compile(r"\bcân đối\b", re.IGNORECASE), "balance"),
)


# Thay các viết tắt/thuật ngữ nội bộ tiếng Việt trước khi dịch máy sang tiếng Anh
def _pre_normalize_vi(text: str) -> str:
    out = text
    for pat, repl in _VI_EN_PRE_RULES:
        out = pat.sub(repl, out)
    return out


# Dịch danh sách đoạn (đã khử trùng, có nhớ tạm) bằng bộ dịch; trả (bản dịch theo đoạn, bộ dịch đã thực sự dùng)
def _translate_texts(engine: Engine, texts: list[str], target: str = "en",
                     names: tuple[str, ...] = ()) -> tuple[dict[str, str], Engine]:
    out: dict[str, str] = {}
    pending: list[str] = []

    # Khoá nhớ tạm gồm tên bộ dịch: bản dịch máy dự phòng không bị dùng lại (và ghi nhãn "AI") ở lần dịch bằng AI sau
    def cache_key(eng: Engine, text: str) -> str:
        return _key(f"{eng.name}:{target}:{text}")

    with _cache_lock:
        for t in dict.fromkeys(texts):
            hit = _cache.get(cache_key(engine, t))
            if hit is not None:
                out[t] = hit
            else:
                pending.append(t)
    used = engine
    if pending:
        whole = getattr(engine, "online", False)            # AI dịch được đoạn dài, không cần tách câu
        pieces = [(t, [s] if whole else _split_long(s)) for t in pending
                  for s in [_pre_normalize_vi(t) if target == "en" else t]]
        flat = [p for _, ps in pieces for p in ps]
        translated, used = _run_engine(engine, flat, target, names)
        if len(translated) != len(flat):
            raise RuntimeError("Bộ dịch trả số câu không khớp")
        it = iter(translated)
        with _cache_lock:
            if len(_cache) > CACHE_MAX:
                _cache.clear()
            for t, ps in pieces:
                parts = [next(it) for _ in ps]
                out[t] = "" if not all(p.strip() for p in parts) else " ".join(parts)
                if out[t]:                                   # đoạn dịch hỏng (rỗng) không nhớ, lần sau dịch lại
                    _cache[cache_key(used, t)] = out[t]
    return out, used


# Kết quả dịch một hồ sơ
@dataclass
class TranslateResult:
    cv: dict
    engine: str
    items: list[dict] = field(default_factory=list)   # [{path, status, reason}] — KHÔNG chứa nội dung CV
    online: bool = False                               # đã dịch bằng AI bên ngoài
    fallback: bool = False                             # AI lỗi, đã dùng dịch máy dự phòng

    # Đếm số đoạn theo trạng thái
    def count(self, status: str) -> int:
        return sum(1 for i in self.items if i["status"] == status)

    # Tóm tắt số lượng để trả cho giao diện
    def summary(self) -> dict:
        return {
            "translated": self.count("translated"),
            "glossary": self.count("glossary"),
            "kept": self.count("kept"),
            "skipped": self.count("skipped"),
        }


# Ghi chú vào model_notes để nhân viên biết phải đọc lại (ô "Đã kiểm tra các mục hệ thống tự lập")
def _add_notes(cv: dict, result: TranslateResult, target: str = "en") -> None:
    notes = cv.setdefault("model_notes", {})
    src_name, tgt_name = LANG_NAMES["vi" if target == "en" else "en"], LANG_NAMES[target]
    done = result.count("translated")
    kept = result.count("kept")
    if done:
        how = "Dịch bằng AI" if result.online else "Dịch máy"
        where = "" if result.online else " (offline)"
        msg = f"{how} {src_name} sang {tgt_name} {done} đoạn nội dung{where} — cần đọc lại toàn bộ trước khi gửi khách"
        notes.setdefault("self_created", [])
        if msg not in notes["self_created"]:
            notes["self_created"].append(msg)
    if result.fallback:
        msg = "Dịch bằng AI bị lỗi nên đã dùng dịch máy offline (EnViT5) — chất lượng thấp hơn, cần đọc kỹ"
        notes.setdefault("other", [])
        if msg not in notes["other"]:
            notes["other"].append(msg)
    if kept:
        msg = f"{kept} đoạn giữ nguyên {src_name} vì bản dịch không đạt kiểm tra (số liệu/độ dài) — cần tự dịch"
        notes.setdefault("other", [])
        if msg not in notes["other"]:
            notes["other"].append(msg)


# Dịch một đoạn chỉ bằng bảng thuật ngữ / bảng nhãn / tiêu đề chuẩn; không có trong bảng -> None
def _term_only(slot: Slot, text: str, target: str = "en") -> str | None:
    def one(t: str) -> str:
        t = t.strip()
        if slot.kind == "company":    # chỉ đổi loại hình doanh nghiệp, tên riêng giữ nguyên
            return translate_company(t, target)
        if slot.kind == "school":     # chỉ tên chính thức trong bảng [schools]; không có thì giữ nguyên
            return school_lookup_to(t, target) or t
        if slot.kind == "period":     # chỉ đổi chữ chỉ "đến nay"; ngày tháng giữ nguyên
            return _vi_dates_to_en(_PERIOD_NOW.sub("Present", t)) if target == "en" else _english_dates_to_vi(_PERIOD_PRESENT.sub("Nay", t))
        if slot.kind == "title":
            translated_title = labels.translate_title(t, target)
            if translated_title != t:
                return translated_title
            hit = glossary_lookup_to(t, target)
            return hit if hit else None
        res = glossary_lookup_to(t, target) or labels.translate_term(t, target) or t
        if target == "vi" and res == t and ".stats[" in slot.path and slot.path.endswith(".value"):
            res = re.sub(r"\byears?\b", "năm", res, flags=re.IGNORECASE)
            res = re.sub(r"\bmonths?\b", "tháng", res, flags=re.IGNORECASE)
        return res

    if slot.split:
        parts = [one(p) for p in text.split(slot.split)]
        return slot.split.join(parts)
    return one(text)


# Nạp sẵn mô hình (gọi lúc khởi động, chạy nền): lỗi chỉ ghi log, lần dịch đầu sẽ báo lại
def preload() -> bool:
    if not is_available():
        return False
    try:
        _get_engine()
        return True
    except TranslatorUnavailable:      # _load_mt đã ghi log_error lúc nạp hỏng
        return False


# Đoạn chữ đã ở ngôn ngữ đích (không cần dịch) hay chưa
def _already_in(text: str, target: str) -> bool:
    """target="en": đoạn không có dấu tiếng Việt coi là đã tiếng Anh (hoặc gõ không dấu).
    target="vi": đoạn có dấu tiếng Việt coi là đã tiếng Việt; đoạn không có chữ Latin (chỉ số/ký hiệu) cũng bỏ qua."""
    if target == "en":
        return not has_vi(text)
    words = [w for w in text.split() if _LATIN_WORD.search(w) or has_vi(w)]
    if not words or not _LATIN_WORD.search(text):
        return True
    # Từ có dấu hoặc là âm tiết Việt không dấu ("kinh doanh") tính là từ tiếng Việt; còn lại là từ tiếng Anh rõ ràng
    plain = [w.strip(".,;:!?()\"'") for w in words]
    vi_like = [has_vi(w) or bool(_VI_SYLLABLE.fullmatch(w)) for w in plain]
    if not any(has_vi(w) for w in words):
        return False
    english = vi_like.count(False)
    vi_lower = sum(1 for w, v in zip(plain, vi_like) if v and w[:1].islower())   # không tính tên riêng viết hoa (Hà Nội)
    # Câu tiếng Anh chèn tên riêng/từ Việt ("Led team tại Hà Nội", "... for Tập đoàn Hòa Phát") chưa phải tiếng Việt;
    # câu Việt có vài từ mượn ("Marketing online cho doanh nghiệp") thì đã là tiếng Việt
    if _EN_FUNCTION_WORDS.search(text) or (english >= 2 and english > vi_lower):
        return False
    return sum(vi_like) / len(words) >= _VI_WORD_RATIO


_CONTACT = re.compile(r"@|https?://|www\.|\d{6,}")   # email, đường link, số điện thoại: không bao giờ đưa vào dịch máy


# Từ là tên công cụ / viết tắt kỹ thuật (có số, ký hiệu hoặc toàn chữ HOA): giữ nguyên, không dịch máy.
# Dấu câu bám ở hai đầu từ không tính ("teamwork." là chữ thường, khác "Node.js")
def _tech_word(word: str) -> bool:
    word = word.strip(".,;:!?()\"'")
    return any(ch.isdigit() or ch in "+#./" for ch in word) or (len(word) >= 2 and word.isupper())


# Đoạn "chỉ tra bảng" (thẻ kỹ năng, tiêu đề mục, dòng thông tin, giá trị ô số liệu) có được chuyển sang dịch máy không
def _machine_ok(slot: Slot, text: str, target: str) -> bool:
    """Dùng khi bảng thuật ngữ không có: đoạn còn ở ngôn ngữ nguồn thì dịch máy để PDF không lẫn hai thứ tiếng.
    Không bao giờ: thời gian, thông tin liên hệ, tên công ty (trừ tên mô tả kèm thương hiệu, xem _descriptive_company). Sang tiếng Việt: thẻ 1 từ và tên công cụ kỹ thuật
    ("Python", "MS Office") giữ nguyên vì mô hình en-vi hay dịch sai hẳn nghĩa từ đơn lẻ."""
    if slot.kind == "company":
        return target == "en" and _descriptive_company(text)
    if slot.kind == "school":
        return False
    if slot.kind == "period" or _CONTACT.search(text) or _already_in(text, target):
        return False
    if slot.kind == "title" or target == "en":
        return True
    words = text.split()
    return len(words) >= 2 and not any(_tech_word(w) for w in words)


# Tên đơn vị kiểu mô tả + thương hiệu viết HOA ("Hệ thống cho thuê phòng GOHOME") -> được dịch máy phần mô tả
def _descriptive_company(text: str) -> bool:
    """Không có loại hình doanh nghiệp (translate_company đã xử lý), còn chữ tiếng Việt có dấu, không viết HOA toàn bộ
    và có ít nhất một thương hiệu viết HOA không dấu. Tên riêng thuần Việt ("Nhà hàng Hương Sen") giữ nguyên."""
    return has_vi(text) and not text.isupper() and not _CONTACT.search(text) and bool(_BRAND.findall(text))


# Ký hiệu ngăn các phần trong một đoạn: " · " của dòng thông tin, " & " của tiêu đề ghép; không có -> ""
def _separator(slot: Slot) -> str:
    if slot.split:
        return slot.split
    if slot.kind == "title" and " & " in slot.text:
        return " & "
    # Chức danh ghép "Sinh viên năm nhất - Quản trị kinh doanh": dịch từng vế, giữ dấu ngăn
    return " - " if slot.path == "target_title" and " - " in slot.text else ""


# Kế hoạch dịch một đoạn: danh sách (chữ giữ nguyên, chữ đưa vào mô hình hoặc "" nếu phần đó không cần dịch máy)
def _plan(slot: Slot, target: str) -> list[tuple[str, str]]:
    """Tiêu đề ghép: từng vế tra bảng tiêu đề chuẩn trước. Tiêu đề viết HOA: đưa bản viết thường vào mô hình (mô hình
    đọc chữ HOA có dấu kém), dịch xong viết HOA lại. Bỏ dấu in đậm **...** (mô hình làm hỏng ký hiệu này)."""
    sep = _separator(slot)
    text = slot.text.strip()
    plan = []
    for part in (text.split(sep) if sep else [text]):
        part = part.strip()
        if sep and slot.kind == "title":
            known = labels.translate_title(part, target)
            if known != part:
                plan.append((known, ""))
                continue
        if sep and not _machine_ok(slot, part, target):
            plan.append((part, ""))
            continue
        src = part.capitalize() if slot.kind == "title" and part.isupper() else strip_marks(part)
        plan.append((part, src))
    return plan


_PAREN_TAIL = re.compile(r"^(?P<head>.+?)\s*\((?P<tail>[^()]+)\)\s*$")


# Tên song ngữ "A (B)": một vế đã ở ngôn ngữ đích, vế kia chưa -> trả vế đúng ngôn ngữ; không phải song ngữ -> None
def _bilingual_pick(text: str, target: str) -> str | None:
    m = _PAREN_TAIL.match(text)
    if not m:
        return None
    head, tail = m["head"].strip(), m["tail"].strip()
    head_ok, tail_ok = _already_in(head, target), _already_in(tail, target)
    picked = tail if tail_ok else head
    words = picked.split()
    # vế chọn phải là MỘT cụm tên (>= 2 từ, không phải tên/danh sách công nghệ): "Website bán bánh (ReactJS)" hay
    # "(Spring Boot, MySQL)" không được lấy
    if (head_ok == tail_ok or len(words) < 2 or "," in picked or any(_tech_word(w) for w in words)
            or not _LATIN_WORD.search(picked)):
        return None
    return picked


# Tách phần không được dịch ở hai đầu đoạn: (mốc thời gian đầu đoạn, phần cần dịch, thang điểm cuối đoạn)
def _protect_edges(text: str) -> tuple[str, str, str]:
    """Mô hình đổi "3/5" thành "May 3" và "03/2023" thành "March 2023" -> hai phần này giữ nguyên chữ gốc."""
    if not isinstance(text, str):
        return "", text, ""
    head = _HEAD_PERIOD.match(text)
    tail = _RATING_TAIL.search(text)
    h = head.group(0) if head else ""
    t = tail.group(0) if tail else ""
    core = text[len(h):len(text) - len(t)]
    return (h, core, t) if core.strip() else ("", text, "")


# Dịch toàn bộ nội dung tự do của hồ sơ sang ngôn ngữ đích ("en": vi -> en, "vi": en -> vi)
def translate_cv(cv: dict, target: str = "en") -> TranslateResult:
    """Trả bản sao hồ sơ đã dịch + báo cáo từng đoạn. `cv` truyền vào giữ nguyên.

    `target` phải nằm trong supported_targets() nếu có đoạn cần dịch máy (bộ offline chỉ dịch sang "en").

    Chờ tới lượt (TRANSLATE_MAX_CONCURRENT); quá TRANSLATE_QUEUE_TIMEOUT giây -> TranslateQueueTimeout.
    """
    work = copy.deepcopy(cv)
    slots = collect_slots(work)
    if len(slots) > MAX_SEGMENTS:
        raise TranslatorUnavailable(f"Hồ sơ có {len(slots)} đoạn chữ, vượt giới hạn dịch {MAX_SEGMENTS} đoạn.")
    result = TranslateResult(cv=work, engine=engine_name())
    # "Tiếng Anh (3/5)" -> dịch "Tiếng Anh", giữ "(3/5)"; "03/2023 - 05/2026, THÀNH TÍCH" -> giữ mốc thời gian
    wrapped = []
    originals: dict[str, str] = {}                       # đoạn đã tách nhãn: bản gốc để trả lại nếu phần sau không dịch được
    for slot in slots:
        if target == "en" and slot.kind == "text":
            slot.set(_fix_terms(slot.text))
        head, core, tail = _protect_edges(slot.text)
        # "**Tin học văn phòng**: MS Word..." -> nhãn tra bảng thuật ngữ, chỉ phần sau đưa vào mô hình (giữ in đậm)
        label_head, rest, end = _split_known_label(core, target) if slot.kind == "text" else ("", core, "")
        if label_head:
            originals[slot.path] = slot.text
            head, core, tail = head + label_head, rest, end + tail
        if head or tail:
            wrapped.append((slot, head, tail))
            slot.set(core)

    # 1) Phân loại: bỏ qua / bảng thuật ngữ / cần dịch máy
    to_translate: list[Slot] = []
    for slot in slots:
        text = slot.text.strip()
        if not text:
            continue
        if slot.kind == "project":
            picked = _bilingual_pick(text, target)
            if picked:
                # "Hệ thống thi trực tuyến (Online Exam System)" -> lấy luôn vế đã đúng ngôn ngữ, không dịch máy
                slot.set(picked)
                result.items.append({"path": slot.path, "status": "glossary", "reason": ""})
                continue
        elif slot.kind != "text":
            # Tra bảng / luật cố định trước (tên công ty, thời gian chỉ đổi theo luật, không bao giờ dịch máy)
            new = _term_only(slot, text, target)
            changed = new is not None and new != text
            if changed:
                slot.set(new)
            # Bảng không có (hoặc mới đổi được một phần) và đoạn vẫn ở ngôn ngữ nguồn -> dịch máy để không sót
            sep = _separator(slot)
            if any(_machine_ok(slot, part.strip(), target) for part in (slot.text.split(sep) if sep else [slot.text])):
                to_translate.append(slot)
            elif changed:
                result.items.append({"path": slot.path, "status": "glossary", "reason": ""})
            continue
        if target == "vi" and ".education[" in slot.path and slot.path.endswith(".title"):
            # Tên văn bằng tiếng Anh: dịch máy hay sai hẳn nghĩa ("Bachelor of ..." -> "Một phần của thế giới") -> luật cố định
            degree = degree_to_vi(text)
            if degree:
                slot.set(degree)
                result.items.append({"path": slot.path, "status": "glossary", "reason": ""})
                continue
        if _already_in(text, target):
            reason = ("không có dấu tiếng Việt (đã là tiếng Anh hoặc gõ không dấu)" if target == "en"
                      else "đã là tiếng Việt hoặc không có chữ để dịch")
            result.items.append({"path": slot.path, "status": "skipped", "reason": reason})
            continue
        # labels.translate_term trả lại chính chữ khi không có trong bảng -> phải xét sau cùng
        term = (glossary_lookup_to(text, target) or _labeled_terms(text, target)
                or labels.translate_term(text, target))
        if term and term != text:
            slot.set(term)
            result.items.append({"path": slot.path, "status": "glossary", "reason": ""})
            continue
        to_translate.append(slot)

    # 2) Dịch máy phần còn lại (cần bộ dịch; không có đoạn nào cần dịch thì khỏi nạp mô hình)
    if to_translate:
        if not _slots.acquire(timeout=settings.translate_queue_timeout()):
            raise TranslateQueueTimeout(
                f"Đang có người khác dịch, đã chờ quá {settings.translate_queue_timeout()} giây. Vui lòng bấm dịch lại sau ít phút."
            )
        try:
            engine = _get_engine()
            result.engine = engine.name
            if target not in getattr(engine, "targets", ("en",)):
                raise TranslatorUnavailable(
                    f"Bộ dịch hiện tại ({engine.name}) chưa dịch được sang {LANG_NAMES.get(target, target)}."
                )
            # Mỗi đoạn tách thành các phần (dòng thông tin "a · b", tiêu đề ghép "A & B"); phần nào còn ở ngôn ngữ
            # nguồn mới đưa vào mô hình, phần đã ở ngôn ngữ đích / thông tin liên hệ giữ nguyên
            plans = {s.path: _plan(s, target) for s in to_translate}
            names = (str(cv.get("full_name") or ""),)          # tên ứng viên: che trước khi gửi AI
            translated, used = _translate_texts(engine, [src for plan in plans.values() for _, src in plan if src],
                                                target, names)
            result.engine = used.name
            result.online = bool(getattr(used, "online", False))
            result.fallback = used is not engine
        finally:
            _slots.release()
        for slot in to_translate:
            plan = plans[slot.path]
            sep = _separator(slot)
            src = strip_marks(slot.text.strip())
            out = sep.join(translated[part].strip() if part else shown for shown, part in plan)
            if not any(part for _, part in plan):                # mọi vế đều tra được bảng tiêu đề chuẩn, không cần mô hình
                if out != src:
                    slot.set(out.upper() if slot.kind == "title" and src.isupper() else out)
                    result.items.append({"path": slot.path, "status": "glossary", "reason": ""})
                continue
            if target == "vi" and out == src:
                # Sang tiếng Việt: tên riêng/thuật ngữ thường được giữ nguyên, không coi là lỗi
                result.items.append({"path": slot.path, "status": "skipped", "reason": "giữ nguyên (tên riêng hoặc thuật ngữ)"})
                continue
            if any(part and not translated[part].strip() for _, part in plan):
                result.items.append({"path": slot.path, "status": "kept", "reason": "bản dịch rỗng hoặc mất chỗ giữ tên/liên hệ"})
                continue
            if target == "en":
                out = _fix_terms(_digits_back(out, src))
            out = _restore_bold_label(slot.text, out)
            ok, reason = check_translation(src, out, target)
            if ok and slot.kind == "company" and not all(b in out for b in _BRAND.findall(src)):
                ok, reason = False, "mất tên thương hiệu"
            if ok:
                if slot.kind == "title" and slot.text.strip().isupper():
                    out = out.upper()
                slot.set(out)
                result.items.append({"path": slot.path, "status": "translated", "reason": ""})
            else:
                result.items.append({"path": slot.path, "status": "kept", "reason": reason})

    kept = {it["path"] for it in result.items if it["status"] == "kept"}
    for slot, head, tail in wrapped:
        if slot.path in originals and slot.path in kept:
            slot.set(originals[slot.path])               # nhãn đã dịch + phần sau còn tiếng gốc = PDF lẫn 2 thứ tiếng
        else:
            slot.set(f"{head}{slot.text}{tail}")
    _add_notes(work, result, target)
    log.info("Dịch máy xong (sang %s): %s", target, result.summary())
    return result

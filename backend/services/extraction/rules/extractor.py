"""Bộ trích xuất theo luật cho CV dạng PDF có lớp chữ, ảnh (PNG/JPG) và PDF scan qua OCR offline (không AI, không mạng).
Đăng ký tên "rules".

Giai đoạn (mỗi giai đoạn = một bước thật trên màn hình chờ):
  read     đọc chữ + vị trí/cỡ chữ/đậm/nghiêng, nhận 2 cột     (reading/pdf_text.py; ảnh/PDF scan: ocr/tesseract.py)
  sections tách mục theo tiêu đề, tìm họ tên + chức danh       (structure/sections.py, structure/personal.py)
  privacy  bỏ thông tin nhạy cảm theo nhãn, lấy năm sinh/giới tính/mong muốn/lương (structure/personal.py)
  content  tách công việc, học vấn, kỹ năng... + chọn loại mục (content/dispatch.py)
  check    ô số liệu, lưu ý tuyển dụng, ngôn ngữ, quét thông tin liên hệ lần cuối (analysis.py, structure/personal.py)
Không đọc được (không phải PDF, PDF scan, chữ lỗi, không thấy mục nào) -> trả khung nhập tay kèm lý do.
"""
import copy
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path

from infra import settings
from infra.logging_setup import log_error, mask_filename, tag_error
from services.extraction import base, docx_convert, manual
from services.extraction.rules import analysis
from services.extraction.rules.common import rulebook
from services.extraction.rules.content import dispatch as content
from services.extraction.rules.language import bilingual
from services.extraction.rules.ocr import tesseract as ocr
from services.extraction.rules.reading.lines import Line, TextQualityError, TooManyPagesError
from services.extraction.rules.reading.pdf_text import read_lines
from services.extraction.rules.structure import personal, sections

_MERGE_PATH_RE = re.compile(r"^sections\[(\d+)\](?:\.jobs\[(\d+)\])?(.*)$")
_LABEL_BULLET_RE = re.compile(r"^([^:\n]{2,35}:)\s*[•●▪▸▹◦◆◇]+\s*")


# Dọn ký hiệu đầu dòng bị dính ngay sau nhãn ("Trách nhiệm: ● Xử lý..." -> "Trách nhiệm: Xử lý...")
def _clean_experience_bullets(sections_list: list[dict]) -> None:
    for sec in sections_list:
        for job in sec.get("jobs") or []:
            for grp in job.get("groups") or []:
                grp["bullets"] = [_LABEL_BULLET_RE.sub(r"\1 ", b) for b in grp.get("bullets") or []]
            for sub in job.get("sub_roles") or []:
                for grp in sub.get("groups") or []:
                    grp["bullets"] = [_LABEL_BULLET_RE.sub(r"\1 ", b) for b in grp.get("bullets") or []]


# Nếu CV có một bảng tóm tắt kinh nghiệm (chỉ có công ty + chức danh + thời gian) và một mục chi tiết thiếu tên công ty:
# ghép tên công ty sang mục chi tiết và giữ công việc chưa có chi tiết vào cùng một mục.
# Trả hàm đổi đường dẫn cảnh báo/độ tin cậy ("sections[i].jobs[k]...") theo vị trí mới; không gộp -> None
def _merge_summary_experience(sections_list: list[dict], ai_source: dict | None) -> Callable[[str], str | None] | None:
    exp_indices = [i for i, s in enumerate(sections_list) if s.get("type") == "experience" and s.get("jobs")]
    if len(exp_indices) < 2:
        return None

    # Mục bảng tóm tắt: mọi công việc chỉ có công ty + thời gian, không có gạch đầu dòng
    def _is_summary(sec: dict) -> bool:
        return all(
            (j.get("company") or "").strip() and (j.get("period") or "").strip()
            and not j.get("groups") and not j.get("meta") and not j.get("sub_roles")
            for j in sec["jobs"]
        )

    # Mục chi tiết: có gạch đầu dòng/mô tả và có công việc thiếu tên công ty
    def _is_detail(sec: dict) -> bool:
        jobs = sec["jobs"]
        return any(j.get("groups") or j.get("meta") for j in jobs) and any(not (j.get("company") or "").strip() for j in jobs)

    sum_idx = next((i for i in exp_indices if _is_summary(sections_list[i])), None)
    det_idx = next((i for i in exp_indices if i != sum_idx and _is_detail(sections_list[i])), None)
    if sum_idx is None or det_idx is None:
        return None

    # Khoá so sánh: chữ thường, gọn khoảng trắng, gạch dài -> gạch ngắn
    def _key(val: str | None) -> str:
        return re.sub(r"\s+", " ", (val or "").strip().lower()).replace("–", "-").replace("—", "-")

    sum_jobs = sections_list[sum_idx]["jobs"]
    det_jobs = sections_list[det_idx]["jobs"]
    used_sum: set[int] = set()
    for dj in det_jobs:
        if (dj.get("company") or "").strip():
            continue
        dp, dr = _key(dj.get("period")), _key(dj.get("role"))
        match_i = next(
            (k for k, sj in enumerate(sum_jobs) if k not in used_sum and _key(sj.get("period")) == dp and _key(sj.get("role")) == dr),
            None,
        )
        if match_i is None and dp:
            # Chỉ khớp theo thời gian khi chức danh hai bên không khác hẳn (rỗng hoặc chứa nhau): hai việc song song cùng
            # thời gian thì không gán nhầm công ty, công việc trong bảng giữ riêng (chức danh không mất)
            match_i = next((k for k, sj in enumerate(sum_jobs) if k not in used_sum and _key(sj.get("period")) == dp
                            and (not (sr := _key(sj.get("role"))) or not dr or sr in dr or dr in sr)), None)
        if match_i is not None:
            used_sum.add(match_i)
            dj["company"] = sum_jobs[match_i]["company"]

    # Giữ lại các công việc trong bảng tóm tắt chưa có phần chi tiết (vd "Công ty Mẫu" chỉ có trong bảng)
    extra_k = [k for k in range(len(sum_jobs)) if k not in used_sum]
    extra = [sum_jobs[k] for k in extra_k]
    sections_list[det_idx]["jobs"] = extra + det_jobs if sum_idx < det_idx else det_jobs + extra
    sections_list.pop(sum_idx)
    det_new = det_idx - 1 if sum_idx < det_idx else det_idx
    shift = len(extra) if sum_idx < det_idx else 0          # công việc của mục chi tiết lùi xuống sau phần bảng
    extra_at = {k: (p if sum_idx < det_idx else len(det_jobs) + p) for p, k in enumerate(extra_k)}

    # Đường dẫn theo vị trí mới; thuộc mục bảng đã bỏ (hoặc công việc bảng đã ghép vào việc chi tiết) -> None
    def remap(path: str) -> str | None:
        m = _MERGE_PATH_RE.match(path or "")
        if not m:
            return path
        i, job, rest = int(m.group(1)), m.group(2), m.group(3)
        if i == sum_idx:
            if job is None or int(job) not in extra_at:
                return None
            return f"sections[{det_new}].jobs[{extra_at[int(job)]}]{rest}"
        if i == det_idx and job is not None:
            return f"sections[{det_new}].jobs[{int(job) + shift}]{rest}"
        new_i = i - 1 if i > sum_idx else i
        return f"sections[{new_i}]" + (f".jobs[{job}]" if job is not None else "") + rest
    if ai_source and isinstance(ai_source.get("sections"), list) and len(ai_source["sections"]) > max(sum_idx, det_idx):
        _t, sum_lines = ai_source["sections"][sum_idx]
        det_type, det_lines = ai_source["sections"][det_idx]
        ai_source["sections"][det_idx] = (det_type, (sum_lines + det_lines) if sum_idx < det_idx else (det_lines + sum_lines))
        ai_source["sections"].pop(sum_idx)
    return remap


log = logging.getLogger("app")

# Nhóm mục dùng để gộp/sắp xếp: khoá trong bảng tiêu đề (extraction_rules.toml) -> nhóm
SECTION_GROUP_BY_KEY = {"summary": "summary", "objective": "objective", "experience": "experience", "career_path": "experience",
                        "education": "education", "skills": "skills", "tools": "skills", "competencies": "skills",
                        "languages": "skills"}
# Từ khoá đoán nhóm CHỈ cho tiêu đề lạ (không có trong bảng, key None) — mục đã khớp bảng thì tin key/type,
# để "Người giới thiệu" (references) không bị nhận nhầm thành "giới thiệu" (summary)
SECTION_GROUP_HINTS = (
    ("objective", ("muc tieu", "career objective", "objective", "career goal", "dinh huong nghe nghiep")),
    ("summary", ("gioi thieu", "about me", "summary", "profile", "tom tat")),
    ("experience", ("kinh nghiem", "work experience", "employment", "qua trinh lam viec", "lich su lam viec",
                    "lo trinh su nghiep")),
    ("education", ("hoc van", "education", "trinh do", "dao tao", "bang cap")),
    ("skills", ("ky nang", "skill", "cong cu", "tool", "nang luc", "ngoai ngu", "language", "tin hoc")),
)
# Thứ tự mục trong hồ sơ: giới thiệu -> mục tiêu -> kinh nghiệm -> học vấn -> kỹ năng -> các mục khác
SECTION_ORDER = {"summary": 1, "objective": 2, "experience": 3, "education": 4, "skills": 5}
# Tên chuẩn cố định của 2 mục đầu hồ sơ theo ngôn ngữ CV — đọc từ [intro_titles] trong config/extraction_rules.toml
def intro_titles() -> dict[str, dict[str, str]]:
    return {key: {"vi": vi, "en": en} for key, (vi, en) in rulebook.rules()["intro_titles"].items()}

NOTE_AUTO = "Hồ sơ do bộ đọc tự động (theo luật) dựng từ PDF — đối chiếu với CV gốc trước khi gửi khách."


# Nhóm của một mục thô (summary / experience / education / skills) hoặc None nếu thuộc nhóm "các mục khác"
def _section_group(r: sections.RawSection) -> str | None:
    if r.key is not None:
        return SECTION_GROUP_BY_KEY.get(r.key)
    if r.type in ("experience", "career_path", "education"):
        return SECTION_GROUP_BY_KEY[r.type]
    title = rulebook.norm(r.title)
    return next((group for group, hints in SECTION_GROUP_HINTS if any(h in title for h in hints)), None)


# Bộ trích xuất theo luật
class RulesExtractor:
    name = "rules"
    stages = (base.Stage("read", "Đọc chữ trong CV"),
              base.Stage("sections", "Tách các mục, tìm họ tên và chức danh"),
              base.Stage("privacy", "Lọc thông tin nhạy cảm (SĐT, email, địa chỉ, ngày sinh...)"),
              base.Stage("content", "Tách công việc, học vấn, kỹ năng"),
              base.Stage("check", "Lập ô số liệu, lưu ý tuyển dụng và kiểm tra lần cuối"))

    @property
    def version(self) -> str:
        """Số phiên bản bộ luật + mã băm file luật (đổi luật là đổi phiên bản ghi vào metadata PDF)."""
        return f"{rulebook.rules()['version']}+{rulebook.rules_hash()}"

    # Trích xuất một CV PDF; không đọc được thì trả khung nhập tay (không ném lỗi)
    def extract(self, doc: base.SourceDoc, progress: base.Progress) -> base.ExtractionResult:
        today = doc.today or date.today()
        runs: list[base.StageRun] = []
        with base.stage_run(runs, self.stages[0], progress) as run:
            suffix = Path(doc.filename).suffix.lower()
            if suffix == ".docx":
                manual.probe_file(doc.data, doc.filename)          # file hỏng -> lỗi rõ ràng
                if not docx_convert.available():
                    run.status, run.detail = "skip", "chưa có LibreOffice để đọc DOCX"
                    return self._fallback(runs, "Máy chủ chưa cài LibreOffice để đọc CV dạng DOCX. Hãy xuất CV thành PDF hoặc "
                                                "chụp/lưu thành ảnh rồi gửi lại, hoặc nhập tay theo khung bên dưới.")
                pdf_bytes = docx_convert.to_pdf(doc.data, doc.filename)
                doc = replace(doc, data=pdf_bytes, filename=f"{Path(doc.filename).stem}.pdf")
                suffix = ".pdf"
            if suffix != ".pdf" and suffix not in settings.IMAGE_EXTENSIONS:
                manual.probe_file(doc.data, doc.filename)          # file hỏng -> lỗi rõ ràng
                run.status, run.detail = "skip", "chưa đọc được định dạng này"
                return self._fallback(runs, "Bộ đọc tự động chưa đọc được định dạng CV này. Hãy xuất CV thành PDF hoặc "
                                            "chụp/lưu thành ảnh rồi gửi lại, hoặc nhập tay theo khung bên dưới.")
            if suffix in settings.IMAGE_EXTENSIONS:
                manual.probe_file(doc.data, doc.filename)          # ảnh hỏng -> lỗi rõ ràng
                got = self._read_by_ocr(doc, run, "")
            else:
                got = self._read_picture_pdf(doc, run)             # PDF là ảnh chụp: ưu tiên OCR của mình
                try:
                    if got is None:
                        got = read_lines(doc.data, settings.max_cv_pages())
                except TooManyPagesError as e:
                    run.status, run.detail = "skip", "quá số trang cho phép"
                    return self._fallback(runs, str(e))
                except TextQualityError as e:
                    # PDF scan hoặc chữ lỗi mã hoá: máy chủ có OCR thì nhận dạng từ ảnh từng trang, không thì nhập tay
                    got = self._read_by_ocr(doc, run, str(e))
                except Exception as e:
                    # có thể là file hỏng, cũng có thể là lỗi trong bộ đọc: luôn để lại vết gọi để phân biệt
                    error_id = log_error(log, "CV_FILE_UNREADABLE", "Không đọc được lớp chữ của %s (%s)",
                                         mask_filename(doc.filename), type(e).__name__)
                    raise tag_error(base.ExtractionError(
                        "File CV bị hỏng hoặc không đúng định dạng PDF. Hãy mở file, lưu lại thành PDF rồi gửi lại."),
                        "CV_FILE_UNREADABLE", error_id) from e
            if isinstance(got, str):                               # chuỗi = lý do phải chuyển nhập tay
                return self._fallback(runs, got)
            lines, info = got
            lines, info["translated"], dropped = bilingual.clean_lines(lines)
            # dòng chữ cho bộ thử nghiệm "hybrid" (ai_assist che thông tin cá nhân trước khi gửi); bộ luật không dùng
            self.ai_source = {"lines": lines, "personal": set(), "header": set(), "name": None}
            run.detail = f"{info['pages']} trang, {len(lines)} dòng" + (", 2 cột" if info["two_columns"] else "") \
                + (f", OCR tin cậy {info['ocr_conf']:.0f}%" if info.get("ocr") else "") \
                + (f", bỏ {dropped} dòng/phần dịch tiếng Anh" if info["translated"] else "")
        with base.stage_run(runs, self.stages[1], progress) as run:
            pre, raws = sections.split_sections(lines)
            pre, headless = sections.headless_jobs(pre, raws)
            if headless:
                raws.insert(0, headless)
            for block in (pre, [l for r in raws if r.type == "personal" for l in r.lines]):
                personal.add_label_colons(block)
            ident = personal.Identity()
            personal.find_name_and_title(lines, sections.body_size(lines), ident)
            personal.find_original_stats(pre, ident)
            self.ai_source.update(
                personal={id(l) for r in raws if r.type in ("personal", "references") for l in r.lines},
                header={id(l) for l in pre},
                name=ident.full_name,
                name_ids=set(ident.name_ids),
            )
            run.detail = f"{len(raws)} mục"
            if not raws:
                run.status = "skip"
                return self._fallback(runs, "Không nhận ra tiêu đề mục nào trong CV nên chưa tách được nội dung — "
                                            "hãy nhập tay, đối chiếu tab CV gốc.")
        with base.stage_run(runs, self.stages[2], progress) as run:
            pid = {id(l) for l in pre} | {id(l) for r in raws if r.type == "personal" for l in r.lines}
            did = frozenset(id(l) for r in raws if r.key == "desired" for l in r.lines)
            before = {id(l) for l in pre} | {id(l) for r in raws for l in r.lines}
            kept = {id(l) for l in personal.strip_personal(pre, pid, ident, did)}
            for r in raws:
                r.lines = personal.strip_signature(personal.strip_personal(r.lines, pid, ident, did), ident.full_name)
                r.lines = personal.strip_page_break_lines(r.lines, ident.full_name)
                kept |= {id(l) for l in r.lines}
            # dòng bộ luật đã bỏ vì là thông tin cá nhân (ngày sinh, CMND, ...) cũng không gửi AI
            self.ai_source["personal"] |= before - kept
            self.ai_source["header_used"] = set(ident.used) | {id(l) for l in ident.intro}
            # bỏ mục thông tin cá nhân và mục chỉ còn rỗng sau khi lọc (vd dòng chức danh bị nhận nhầm là tiêu đề,
            # bên dưới chỉ có các dòng liên hệ đã cắt) — mục rỗng không có ích trong PDF
            raws = [r for r in raws if r.type != "personal" and any(l.text.strip() for l in r.lines)]
            run.detail = f"bỏ {len(ident.removed)} loại thông tin"
        with base.stage_run(runs, self.stages[3], progress) as run:
            cv, notes, conf = self._assemble(raws, ident, lines, info, today)
            if info.get("ocr"):
                cv["full_name"] = ocr.fix_surname(cv["full_name"])   # OCR hay rơi dấu họ in hoa ("NGUYÊN" -> "NGUYỄN")
            run.detail = f"{sum(len(s.get('jobs', [])) for s in cv['sections'])} công việc"
        with base.stage_run(runs, self.stages[4], progress) as run:
            removed: set[str] = set(ident.removed)
            captured: dict[str, list[str]] = {k: list(v) for k, v in ident.contacts.items()}
            # Không gom link từ thân bài/dự án vào khối liên hệ đầu trang; luôn giữ link dự án/công việc bất kể keep_contact
            notes += personal.scrub_cv(cv, removed, captured=None, keep_project_links=True)
            kept_kinds: set[str] = set()
            if doc.keep_contact:                                 # người dùng chọn giữ liên hệ: đưa vào dòng thông tin đầu hồ sơ
                contact_rows, kept_kinds = personal.contact_facts(captured, cv["language"])
                cv["facts"] = list(cv.get("facts") or []) + contact_rows
                removed -= kept_kinds
                self._removed_by_sections -= kept_kinds
            if ident.stats:                                      # CV có sẵn hàng ô số liệu -> giữ nguyên
                stats, self_created = ident.stats, []
                conf["stats"] = 0.8
            else:
                stats, self_created = analysis.build_stats(cv, today, cv["language"])
                if stats:
                    conf["stats"] = 0.6
            cv["stats"] = stats
            has_edu = any(s["type"] == "education" for s in cv["sections"])
            cv["model_notes"]["recruiting_flags"] = analysis.recruiting_flags(cv, today, has_edu, cv["language"])
            cv["model_notes"]["self_created"] = cv["model_notes"]["self_created"] + self_created
            cv["model_notes"]["removed"] = personal.removed_names(removed | self._removed_by_sections)
            for sec in cv["sections"]:
                for j in sec.get("jobs", []):
                    j.pop("_range", None)
            run.detail = f"{len(stats)} ô số liệu, {len(cv['model_notes']['recruiting_flags'])} lưu ý"
        warnings = [base.ReviewNote(p or None, m) for p, m in notes]
        return base.ExtractionResult(cv=cv, warnings=warnings, confidence=conf, stages=runs,
                                     backend=f"{self.name}-{self.version}")

    # PDF chỉ chứa ảnh chụp (có thể kèm lớp chữ sai dấu do app chụp gắn): đọc bằng OCR; không được thì None để dùng lớp chữ
    def _read_picture_pdf(self, doc: base.SourceDoc, run: base.StageRun):
        if not (ocr.available() and ocr.pdf_is_picture(doc.data)):
            return None
        got = self._read_by_ocr(doc, run, "")
        if isinstance(got, str):
            run.status, run.detail = "ok", ""
            return None
        return got

    # Đọc CV ảnh / PDF scan bằng OCR; trả (dòng, thông tin) hoặc CHUỖI lý do phải nhập tay (không ném lỗi)
    def _read_by_ocr(self, doc: base.SourceDoc, run: base.StageRun, pdf_reason: str):
        if not ocr.available():
            run.status = "skip"
            run.detail = "chưa bật nhận dạng chữ (OCR)"
            return pdf_reason or ("Máy chủ chưa bật bộ nhận dạng chữ (OCR) nên chưa đọc được CV dạng ảnh — hãy gửi "
                                  "bản PDF, hoặc nhập tay theo khung bên dưới.")
        try:
            return ocr.read_lines_ocr(doc.data, doc.filename, settings.max_cv_pages())
        except TextQualityError as e:                              # gồm cả TooManyPagesError
            run.status, run.detail = "skip", "ảnh khó đọc hoặc quá giới hạn"
            return str(e)
        except Exception as e:
            error_id = log_error(log, "OCR_READ_FAILED", "Không nhận dạng được chữ (OCR) của %s (%s)",
                                 mask_filename(doc.filename), type(e).__name__)
            raise tag_error(base.ExtractionError(
                "File CV bị hỏng hoặc không đúng định dạng. Hãy mở file, lưu lại thành PDF rồi gửi lại."),
                "OCR_READ_FAILED", error_id) from e

    # Ghép khối nhận diện + các mục thành hồ sơ đúng schema; trả (cv, cảnh báo, độ tin cậy)
    def _assemble(self, raws: list[sections.RawSection], ident: personal.Identity, lines: list[Line], info: dict,
                  today: date) -> tuple[dict, list[tuple[str, str]], dict[str, float]]:
        notes: list[tuple[str, str]] = []
        conf: dict[str, float] = {}
        self_created: list[str] = []
        other = [NOTE_AUTO.replace("dựng từ PDF", "dựng từ ảnh CV") if info.get("ocr") else NOTE_AUTO]
        if info.get("ocr"):
            msg = (f"CV đọc từ ảnh bằng nhận dạng chữ (OCR, độ tin cậy {info['ocr_conf']:.0f}%) — chữ có thể sai dấu, "
                   "sai số hoặc lẫn ký tự lạ; đối chiếu kỹ từng mục với CV gốc")
            other.append(msg)
            notes.append(("", msg))
        lang = analysis.detect_language(" ".join(l.text for r in raws for l in r.lines), [r.lang for r in raws])
        if lang == "bilingual_vi_en":
            vi_keys = {r.key for r in raws if r.lang == "vi"}
            dropped = [r for r in raws if r.lang == "en" and r.key in vi_keys]
            raws = [r for r in raws if r not in dropped]
            other.append(f"CV song ngữ: đã bỏ {len(dropped)} mục tiếng Anh trùng với mục tiếng Việt")
            notes.append(("", "CV song ngữ — hồ sơ chỉ giữ phần tiếng Việt, kiểm tra không sót nội dung"))

        # "Giới thiệu" và "Mục tiêu nghề nghiệp" là 2 mục riêng, mỗi mục một tên chuẩn cố định; chỉ gộp các mục CÙNG nhóm
        title_lang = "en" if lang == "en" else "vi"
        titles = intro_titles()
        for r in raws:
            group = _section_group(r)
            if group in titles:
                r.title = titles[group][title_lang]
                r.key = group

        # Đoạn văn không tiêu đề ở đầu CV -> ghép vào mục Mục tiêu (chưa có thì tạo)
        if ident.intro:
            objective_title = titles["objective"][title_lang]
            objective_raw = next((r for r in raws if r.key == "objective"), None)
            if objective_raw:
                objective_raw.lines = ident.intro + objective_raw.lines
            else:
                raws.insert(0, sections.RawSection(objective_title, "objective", "text", lang, ident.intro, 0.6,
                                                   "đoạn văn ở đầu CV không có tiêu đề — tiêu đề mục do hệ thống đặt"))
            self_created.append(f'Tiêu đề mục "{objective_title}" do hệ thống đặt cho đoạn văn ở đầu CV')

        # CV có 2 mục cùng nhóm (vd hai mục "Mục tiêu" rời nhau) -> gộp dòng vào mục đầu tiên của nhóm đó
        for key in titles:
            same = [idx for idx, r in enumerate(raws) if r.key == key]
            for extra_idx in same[1:]:
                raws[same[0]].lines.extend(raws[extra_idx].lines)
            raws = [r for idx, r in enumerate(raws) if idx not in same[1:]]

        # Sắp xếp theo thứ tự chuẩn hoá (SECTION_ORDER); các mục còn lại giữ nguyên thứ tự tương đối
        raws = sorted(raws, key=lambda r: SECTION_ORDER.get(_section_group(r), len(SECTION_ORDER) + 1))
        self._removed_by_sections: set[str] = set()
        if getattr(self, "ai_source", None) is not None:
            # dòng của từng mục (cùng thứ tự cv["sections"]) cho bộ "hybrid" dựng lại mục; bộ luật không dùng.
            # Chép TRƯỚC khi dựng mục: build_section sửa chữ dòng tại chỗ (ghép dòng chức danh bị ngắt)
            self.ai_source["sections"] = [(r.type, copy.deepcopy(r.lines)) for r in raws]
        built_sections = []
        for r in raws:
            b = content.build_section(r, today, self._removed_by_sections)
            i = len(built_sections)
            built_sections.append(b.section)
            for rel, v in b.confidence.items():
                conf[f"sections[{i}]" + (f".{rel}" if rel else "")] = v
            notes += [(f"sections[{i}]" + (f".{rel}" if rel else ""), m) for rel, m in b.notes]
        _clean_experience_bullets(built_sections)
        remap = _merge_summary_experience(built_sections, getattr(self, "ai_source", None))
        if remap:                                           # mục bảng tóm tắt đã gộp: dời cảnh báo/độ tin cậy theo
            moved = {np: v for p, v in conf.items() if (np := remap(p)) is not None}
            conf.clear()
            conf.update(moved)
            notes[:] = [(np, m) for p, m in notes if (np := remap(p)) is not None]
        if ident.full_name:
            name = ident.full_name
            conf["full_name"] = ident.name_conf
        else:
            name = manual.PLACEHOLDER_NAME
            conf["full_name"] = 0.0
            notes.append(("full_name", "không tìm thấy họ tên — đang để chữ tạm"))
            self_created.append(f"Họ tên đang để chữ tạm '{name}' — phải nhập họ tên thật")
        if ident.target_title:
            conf["target_title"] = ident.title_conf
        if info.get("translated"):
            other.append("CV có bản dịch tiếng Anh theo từng dòng: hồ sơ chỉ giữ phần tiếng Việt")
            notes.append(("", "CV song ngữ theo từng dòng — đã bỏ phần tiếng Anh, kiểm tra không sót nội dung"))
        if info.get("two_columns"):
            notes.append(("", "CV dạng 2 cột — thứ tự các mục có thể khác bản gốc, đối chiếu tab CV gốc"))
            other.append("CV dạng 2 cột: đã đọc cột trái trước, cột phải sau")
        if ident.leftover:
            notes.append(("", f"{ident.leftover} dòng ở đầu CV chưa xếp được vào mục nào — đối chiếu tab CV gốc"))
        cv = {
            "language": lang, "full_name": name, "target_title": ident.target_title, "birth_year": ident.birth_year,
            "gender": ident.gender, "facts": ident.facts, "expected_salary": ident.expected_salary, "stats": [],
            "sections": built_sections,
            "model_notes": {"removed": [], "self_created": self_created, "recruiting_flags": [], "other": other},
        }
        return cv, notes, conf

    # Không đọc tự động được -> khung nhập tay + lý do (vẫn là một kết quả hợp lệ, không phải lỗi)
    def _fallback(self, runs: list[base.StageRun], reason: str) -> base.ExtractionResult:
        self.ai_source = None          # khung nhập tay: không có gì để AI rà soát, không gửi chữ CV ra ngoài
        cv = manual.blank_cv(reason)
        notes, conf = manual.blank_review(cv, reason)
        return base.ExtractionResult(cv=cv, warnings=notes, confidence=conf, stages=runs,
                                     backend=f"{self.name}-{self.version}")

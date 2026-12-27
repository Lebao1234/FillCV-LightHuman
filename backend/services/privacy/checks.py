# Gói services/privacy/: lọc thông tin nhạy cảm của ứng viên + checklist PDF thành phẩm.
"""Bước 3: kiểm tra bảo mật và chất lượng (checklist mục 7 SKILL.md).

- scan_pii(cv)       : quét JSON trước khi xuất -> có vi phạm thì CHẶN xuất PDF.
- scan_pdf(pdf_path) : quét lại PDF thành phẩm.

Ghi chú: dùng PyMuPDF thay cho pdftotext/pdffonts để chạy được cả trên Windows
lẫn Docker mà không cần cài thêm poppler. Kết quả tương đương.
"""
import re
from pathlib import Path

from infra.settings import company, company_phone_digits


# A4: thông tin Light Human (được phép xuất hiện) đọc từ config/company.toml — cùng nguồn với header PDF,
# nên đổi SĐT/email/website công ty không làm mọi PDF bị chặn tải.
# SĐT được phép (của công ty)
def _allowed_phones() -> set[str]:
    return {company_phone_digits()}


# Email được phép (của công ty)
def _allowed_emails() -> set[str]:
    return {company()["company"]["email"].lower()}


# Tên miền được phép (của công ty)
def _allowed_domains() -> tuple[str, ...]:
    return (company()["company"]["domain"].lower(),)


# A8: một danh sách mạng xã hội dùng cho cả mẫu "Mạng xã hội" lẫn SOCIAL_LABEL bên dưới
SOCIAL_NETWORKS = ("linkedin", "facebook", "fb", "zalo", "behance", "github", "instagram", "tiktok", "skype", "telegram")
_SOCIAL_RE = "|".join(SOCIAL_NETWORKS)

# Danh sách các loại thông tin thuộc nhóm liên hệ / cá nhân được giữ khi bật keep_contact=True
CONTACT_KINDS = {"Số điện thoại", "Email", "Đường link", "Mạng xã hội", "Ngày sinh đầy đủ"}


# Hàm kiểm tra điều kiện lựa chọn giữa giữ contact vào template và cắt contact như cũ
def is_contact_allowed(kind: str, keep_contact: bool = False) -> bool:
    """Hàm if lựa chọn giữa giữ contact vào template và cắt contact như cũ.

    - Nếu keep_contact=True: giữ nguyên contact vào template, không coi loại thông tin liên hệ là vi phạm PII.
    - Nếu keep_contact=False (mặc định): cắt contact như cũ, coi toàn bộ thông tin liên hệ là vi phạm PII.
    """
    if keep_contact:
        # Lựa chọn giữ contact vào template
        return kind in CONTACT_KINDS
    else:
        # Lựa chọn cắt contact như cũ
        return False


# Hàm lọc danh sách vi phạm PII theo lựa chọn giữ contact
def filter_contact_violations(violations: list, keep_contact: bool = False) -> list:
    """Lọc danh sách vi phạm dựa trên lựa chọn giữ contact vào template hay cắt contact như cũ."""
    if keep_contact:
        filtered = []
        for v in violations:
            k = v.get("kind") if isinstance(v, dict) else v[0]
            if k not in CONTACT_KINDS:
                filtered.append(v)
        return filtered
    else:
        return violations

PATTERNS = {
    # Đầu số: "(+84)", "(028)", "+84", "+<mã quốc gia>", "84", "0". Đầu số không nằm giữa một chuỗi khác
    # (chữ, số, '.', ',', '-', '/') -> không bắt nhầm số tiền "10.000.000.000" hay mã "CPA0123456789".
    # Khi có "+" tường minh ở đầu (vd +84..., +945...), cho phép 7–12 chữ số theo sau; số liệu kiểu "+20.000.000 VNĐ"
    # khớp mẫu này được scan_text loại ra bằng _is_plus_amount().
    "Số điện thoại": re.compile(
        r"(?:\(\s*\+[1-9]\d{0,2}\s*\)|(?<![\w/.,\-+])\+[1-9]\d?)(?:[\s.\-]?\d){6,12}(?![\w/])"
        r"|(?:\(\s*(?:84|0\d{1,3})\s*\)|(?<![\w/.,\-+])(?:84|0))(?:[\s.\-]?\d){8,10}(?![\w/])"
    ),
    "Email": re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"),
    "Đường link": re.compile(
        # Đuôi dài (.com.vn, .edu.vn) phải đứng TRƯỚC .com/.vn, không thì 'abc.com.vn' bị cắt thành 'abc.com'
        r"https?://\S+|www\.\S+|\b[\w\-]+\.(?:com\.vn|edu\.vn|com|net|org|io|me|vn)\b(?:/\S*)?",
        re.IGNORECASE),
    # Chỉ bắt khi có dạng tài khoản/liên hệ ("Facebook: abc", "Zalo - 09..."), không bắt tên kỹ năng
    # như "Facebook Ads", "GitHub Actions". Đường link dạng facebook.com/... đã do mẫu "Đường link" bắt.
    "Mạng xã hội": re.compile(
        rf"\b(?:{_SOCIAL_RE})(?:\s*[:：]|\s+[\-–]\s)\s*\S+",
        re.IGNORECASE),
    # Cho phép MỘT dấu cách thừa trước dấu ngăn đầu ("28 -06-2003" của Canva); "01 - 03/2020" (khoảng thời gian) không khớp
    "Ngày sinh đầy đủ": re.compile(r"\b\d{1,2} ?[/.\-]\d{1,2}[/.\-](?P<year>(?:19|20)\d{2})\b"),
}

# Đơn vị tiền/số lượng đứng ngay sau con số: "+12 345 678 VNĐ", "+2.000.000 USD", "+1 500 000 triệu".
# Không đưa "đồng" vào đây: "+945 033 001 Đồng Nai" là SĐT kèm địa chỉ, không phải số tiền.
_AMOUNT_UNIT = re.compile(r"\s*(?:vnđ|vnd|usd|eur|triệu|trieu|tỷ\b|tỉ\b|nghìn|ngàn|million|billion|[$€%₫])", re.IGNORECASE)


# Chuỗi bắt đầu bằng "+" là SỐ LIỆU (mức tăng, số tiền) chứ không phải số điện thoại
def _is_plus_amount(value: str, after: str) -> bool:
    """`value`: chuỗi mẫu "Số điện thoại" bắt được; `after`: phần chữ đứng ngay sau nó.

    Số tiền viết kiểu Việt Nam ("+20.000.000"), số tròn nghìn ("+1 200 000 000", "+120000000") hoặc có đơn vị theo sau
    là số liệu. Số "+84" đủ 8–10 chữ số luôn là SĐT (kể cả "+84.912.345.678") trừ khi có đơn vị tiền theo sau.
    Trường hợp còn lại vẫn coi là SĐT: thà che thừa còn hơn để lọt thông tin liên hệ.
    """
    if not value.startswith("+"):
        return False
    digits = re.sub(r"\D", "", value)
    has_unit = bool(_AMOUNT_UNIT.match(after))
    if digits.startswith("84") and 8 <= len(digits) - 2 <= 10:
        return has_unit
    if has_unit or re.fullmatch(r"\+\d{1,3}(?:\.\d{3})+", value):
        return True
    return digits.endswith("000") and bool(re.fullmatch(r"\+\d+|\+\d{1,3}(?: \d{3})+", value))


# Một ngày đầy đủ chỉ bị coi là NGÀY SINH khi: có chữ "sinh"/"DOB"/"birth" ngay trước,
# hoặc năm nằm trong khoảng năm sinh của người đi làm (ngày cấp chứng chỉ, mốc công việc gần đây -> bỏ qua).
BIRTH_CONTEXT = re.compile(r"(?:sinh|\bDOB\b|birth|\bNS\b)[^\d]{0,15}$", re.IGNORECASE)
# A6 (đã xác nhận là chủ ý): KHÁC khoảng 1940–2015 ở models.py. Ở đây dùng để ĐOÁN một ngày đầy đủ có phải
# ngày sinh không -> siết tới 2010 (người đi làm) để không chặn nhầm ngày cấp chứng chỉ / mốc công việc 2011+.
# models.py chỉ kiểm tra năm sinh nhập vào có hợp lý không -> nới rộng hơn.
BIRTH_YEAR_MIN, BIRTH_YEAR_MAX = 1940, 2010

SOCIAL_LABEL = re.compile(rf"(?:{_SOCIAL_RE})\s*:?", re.IGNORECASE)

# Các trường KHÔNG đưa vào PDF -> không cần quét
SKIP_FIELDS = {"model_notes", "expected_salary"}


# Tên công nghệ có dạng "xxx.net/.io/..." — không phải đường link
TECH_NAMES = {"asp.net", "vb.net", "ado.net", "f#.net", "c#.net", "socket.io", "node.io", "draw.io"}


# Tách link thành tên miền + phần còn lại
def _split_link(url: str) -> tuple[str, str]:
    """Tách link thành (tên miền, phần còn lại). Bỏ 'user:pass@' và ':cổng' khỏi tên miền.

    'https://lighthuman.vn:x@facebook.com/abc' -> ('facebook.com', '/abc')
    """
    g = re.sub(r"^[a-z][a-z0-9+.\-]*://", "", url.lower())
    m = re.match(r"[^/?#]*", g)
    authority, rest = m.group(0), g[m.end():]
    host = authority.rsplit("@", 1)[-1]            # phần sau '@' cuối cùng mới là tên miền thật
    host = host.split(":", 1)[0].rstrip(".,;)")
    return host.removeprefix("www."), rest


# Lấy tên miền từ link
def _domain(url: str) -> str:
    """Lấy tên miền (host) từ chuỗi link: 'https://www.abc.vn/x' -> 'abc.vn'."""
    return _split_link(url)[0]


# Giá trị có thuộc danh sách được phép không
def _is_allowed(kind: str, value: str) -> bool:
    g = value.lower()
    if kind == "Số điện thoại":
        digits = re.sub(r"\D", "", g)
        allowed = _allowed_phones()
        return digits in allowed or digits.removeprefix("84") in {x[1:] for x in allowed}
    if kind == "Email":
        return g in _allowed_emails()
    if kind == "Đường link":
        if g.rstrip(".,;)") in TECH_NAMES:                  # g đã là chữ thường ("Draw.io" -> "draw.io")
            return True
        host, rest = _split_link(g)
        # So khớp đúng tên miền (hoặc tên miền con), không so chuỗi con
        if not any(host == domain or host.endswith("." + domain) for domain in _allowed_domains()):
            return False
        # Link Light Human nhưng nhúng link khác trong đường dẫn/query (?u=facebook.com/...) -> chặn
        return not any(not _is_allowed("Đường link", m.group(0)) for m in PATTERNS["Đường link"].finditer(rest))
    return False


# Nhóm mục chuyên môn được nới lỏng kiểm tra đường link, SĐT công việc và ngày tháng không kèm ngữ cảnh ngày sinh
_RELAXED_SECTION_TYPES = {"experience", "education", "career_path", "cards", "references"}
_RELAXED_PATH_MARKERS = (".jobs[", ".education[", ".career_path[", ".cards[", ".references[")
_RELAXED_TITLE_RE = re.compile(
    r"(?:kinh\s+nghiem|du\s+an|hoc\s+van|chung\s+chi|lo\s+trinh|qua\s+trinh\s+cong\s+tac|"
    r"nguoi\s+tham\s+chieu|nguoi\s+lien\s+he|nguoi\s+gioi\s+thieu|hoat\s+dong|giai\s+thuong|"
    r"experience|projects?|education|certificat|career\s+path|references?|activit|awards?)",
    re.IGNORECASE,
)
_RELAXED_PDF_HEADING_RE = re.compile(
    r"^[ \t◆◇▪■●•▸▹]*(?:"
    r"KINH\s+NGHI[EỆ]M(?:\s+L[AÀ]M\s+VI[EỆ]C)?|D[UỰ]\s+[AÁ]N|H[OỌ]C\s+V[AẤ]N|CH[UỨ]NG\s+CH[IỈ]|"
    r"L[OỘ]\s+TR[IÌ]NH(?:\s+S[UỰ]\s+NGHI[EỆ]P)?|QU[AÁ]\s+TR[IÌ]NH\s+C[OÔ]NG\s+T[AÁ]C|"
    r"NG[UƯ][OỜ]I\s+(?:THAM\s+CHI[EẾ]U|LI[EÊ]N\s+H[EỆ]|GI[OỚ]I\s+THI[EỆ]U)|HO[AẠ]T\s+[ĐD][OỘ]NG|GI[AẢ]I\s+TH[UƯ][OỞ]NG|"
    r"(?:WORK\s+)?EXPERIENCE|PROJECTS?|EDUCATION|CERTIFICATES?|CERTIFICATIONS?|CAREER\s+PATH|REFERENCES?|ACTIVITIES|AWARDS?"
    r")[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)
_STRICT_PDF_HEADING_RE = re.compile(
    r"^[ \t◆◇▪■●•▸▹]*(?:M[UỤ]C\s+TI[EÊ]U(?:\s+NGH[EỀ]\s+NGHI[EỆ]P)?|GI[OỚ]I\s+THI[EỆ]U|T[OÓ]M\s+T[AẮ]T|"
    r"CAREER\s+OBJECTIVE|SUMMARY|PROFILE|ABOUT\s+ME)[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)
_PDF_FOOTER_RE = re.compile(r"^[ \t]*Hồ sơ do Light Human.*$", re.MULTILINE)


# Kiểm tra tiêu đề mục có thuộc nhóm nội dung chuyên môn được nới lỏng PII không
def _is_relaxed_title(title: str | None) -> bool:
    from infra.text_utils import strip_accents

    return bool(title and _RELAXED_TITLE_RE.search(strip_accents(title)))


# Ngày đầy đủ có phải ngày sinh không
def _is_birth_date(text: str, m: re.Match, require_context: bool = False) -> bool:
    if BIRTH_CONTEXT.search(text[max(0, m.start() - 30):m.start()]):
        return True
    if require_context:
        return False
    return BIRTH_YEAR_MIN <= int(m.group("year")) <= BIRTH_YEAR_MAX


# Tìm thông tin nhạy cảm trong một chuỗi
def scan_text(text: str, keep_contact: bool = False, *, relax_work_content: bool = False) -> list[tuple[str, str]]:
    """Tìm thông tin nhạy cảm trong 1 chuỗi. Trả [(loại, giá trị)].

    Tham số `keep_contact`:
      - False (mặc định): Cắt contact như cũ, báo vi phạm nếu thấy SĐT/Email/Link/MXH.
      - True: Giữ contact vào template, không báo vi phạm với các thông tin liên hệ.
    Tham số `relax_work_content`:
      - True khi quét trong mục chuyên môn (Kinh nghiệm, Dự án, Học vấn, Chứng chỉ, Thẻ, Người tham chiếu):
        nới lỏng Đường link, SĐT và ngày tháng không kèm ngữ cảnh ngày sinh.
    """
    result = []
    for kind, pattern in PATTERNS.items():
        # Lựa chọn giữa giữ contact vào template và cắt contact như cũ
        if is_contact_allowed(kind, keep_contact):
            continue
        if relax_work_content and kind in ("Đường link", "Số điện thoại"):
            continue
        for m in pattern.finditer(text or ""):
            if kind == "Ngày sinh đầy đủ" and not _is_birth_date(text, m, require_context=relax_work_content):
                continue
            if kind == "Số điện thoại" and _is_plus_amount(m.group(0), text[m.end():m.end() + 12]):
                continue
            if not _is_allowed(kind, m.group(0)):
                result.append((kind, m.group(0)))
    return result


# Quét mọi chuỗi trong JSON hồ sơ
def scan_pii(data, path: str = "", keep_contact: bool = False, *, _relaxed: bool = False) -> list[dict]:
    """Duyệt TOÀN BỘ chuỗi trong JSON. Trả [{field, loai, value}]."""
    errors = []
    if isinstance(data, dict):
        sec_relaxed = _relaxed or (
            path.startswith("sections[")
            and (data.get("type") in _RELAXED_SECTION_TYPES or _is_relaxed_title(data.get("title")))
        )
        for k, v in data.items():
            if not path and k in SKIP_FIELDS:
                continue
            # Nhãn dạng "Zalo" / "Facebook" + nội dung ở trường bên cạnh = thông tin liên hệ
            if not keep_contact and k == "label" and isinstance(v, str) and SOCIAL_LABEL.fullmatch(v.strip()):
                errors.append({"field": f"{path}.{k}" if path else k,
                            "kind": "Mạng xã hội", "value": v.strip()})
            errors += scan_pii(v, f"{path}.{k}" if path else k, keep_contact=keep_contact, _relaxed=sec_relaxed)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            errors += scan_pii(v, f"{path}[{i}]", keep_contact=keep_contact, _relaxed=_relaxed)
    elif isinstance(data, str):
        in_work = _relaxed or any(m in path for m in _RELAXED_PATH_MARKERS)
        for kind, found in scan_text(data, keep_contact=keep_contact, relax_work_content=in_work):
            # Nới lỏng SĐT nằm trong mục người tham chiếu/liên hệ (references[].phone)
            if kind == "Số điện thoại" and ".references[" in path and path.endswith(".phone"):
                continue
            errors.append({"field": path, "kind": kind, "value": found})
    return errors


# Quét hồ sơ + dự án + vị trí trước khi xuất
def scan_pii_export(cv: dict, project: str, position: str, keep_contact: bool = False) -> list[dict]:
    """Quét mọi chữ sẽ vào PDF: hồ sơ + tên dự án (header) + vị trí (header, tên file)."""
    errors = scan_pii(cv, keep_contact=keep_contact)
    for name, value in (("Tên dự án", project), ("Vị trí", position)):
        for kind, found in scan_text(value or "", keep_contact=keep_contact):
            errors.append({"field": name, "kind": kind, "value": found})
    return errors


# PDF thành phẩm sạch thông tin liên hệ
def pdf_clean(checklist: list[dict] | None) -> bool:
    """PDF thành phẩm không còn thông tin liên hệ của ứng viên (mục 'pii' của scan_pdf)."""
    items = [r for r in (checklist or []) if r.get("code") == "pii"]
    return bool(items) and all(r["ok"] for r in items)


# A6 (đã xác nhận là chủ ý): checklist chỉ báo lỗi khi trang cuối dùng < 15% chiều cao. KHÁC ngưỡng 30% ở
# render.py: 30% là mức app CỐ thu nhỏ chữ để lấp đầy; thu nhỏ không phải lúc nào cũng đạt 30%, nên chỉ coi
# là lỗi thật khi trang cuối gần như trống (< 15%).
LAST_PAGE_ERROR_FILL = 0.15


# Mục checklist: font serif đã nhúng
def check_fonts(fonts: list[tuple]) -> dict:
    """Mục checklist 'font serif đã nhúng' từ danh sách `page.get_fonts()` của PyMuPDF.

    Mỗi phần tử: (xref, đuôi file font, loại, basefont, tên, encoding).
    N1: font Type3 (Chromium dùng cho ký tự không có trong Times New Roman, vd '▸') luôn được định nghĩa
    ngay trong PDF -> coi là ĐÃ nhúng, dù PyMuPDF báo đuôi 'n/a' và không có tên.
    """
    font_names = sorted({f[3] for f in fonts if f[3]})
    serif = [n for n in font_names if re.search(r"Times|Liberation.?Serif|Serif", n, re.IGNORECASE)]
    not_embedded = sorted({f[3] or "(không tên)" for f in fonts if f[1] in ("n/a", "") and f[2] != "Type3"})
    has_type3 = any(f[2] == "Type3" for f in fonts)
    detail = f"Font: {', '.join(font_names)}"
    if has_type3:
        detail += " (+ ký hiệu dạng Type3, đã nhúng)"
    if not_embedded:
        detail += f" — CHƯA nhúng: {not_embedded}"
    return {"code": "font", "item": "Font serif (Times New Roman / Liberation Serif) đã nhúng",
            "ok": bool(serif) and not not_embedded, "detail": detail}


# Tách phần văn bản thuộc mục người tham chiếu/liên hệ để nới lỏng kiểm tra SĐT trong khối đó
def _strip_reference_phones(text: str, lang: str = "vi") -> str:
    # Khối người tham chiếu bắt đầu từ dòng tiêu đề mục tới tiêu đề mục viết hoa kế tiếp, footer hoặc hết văn bản
    pattern = re.compile(
        r"(?:^|\n)[ \t]*(?i:NG[UƯ][OỜ]I\s+(?:THAM\s+CHI[EẾ]U|LI[EÊ]N\s+H[EỆ]|GI[OỚ]I\s+THI[EỆ]U)|REFERENCES?)[ \t]*\n.*?"
        r"(?=\n[ \t]*(?:[A-ZÀ-Ỹ][A-ZÀ-Ỹ0-9\s&/–-]{3,}[ \t]*\n|Hồ sơ do Light Human)|\Z)",
        re.DOTALL,
    )
    return pattern.sub(lambda m: PATTERNS["Số điện thoại"].sub("", m.group(0)), text)


# Quét văn bản PDF theo từng vùng: phần đầu/mục tiêu quét chặt, các mục chuyên môn nới lỏng link/SĐT/ngày tháng
def _scan_pdf_text_sections(text: str, keep_contact: bool = False) -> list[tuple[str, str]]:
    cleaned = _PDF_FOOTER_RE.sub("", _strip_reference_phones(text))
    if keep_contact:
        return scan_text(cleaned, keep_contact=True)
    markers = sorted(
        [(m.start(), True) for m in _RELAXED_PDF_HEADING_RE.finditer(cleaned)]
        + [(m.start(), False) for m in _STRICT_PDF_HEADING_RE.finditer(cleaned)],
        key=lambda item: item[0],
    )
    if not markers:
        return scan_text(cleaned, keep_contact=False)
    violations: list[tuple[str, str]] = []
    pos = 0
    relaxed = False
    for idx, next_relaxed in markers:
        if idx > pos:
            violations.extend(scan_text(cleaned[pos:idx], keep_contact=False, relax_work_content=relaxed))
        pos = idx
        relaxed = next_relaxed
    if pos < len(cleaned):
        violations.extend(scan_text(cleaned[pos:], keep_contact=False, relax_work_content=relaxed))
    return violations


# Checklist chất lượng cho PDF thành phẩm
def scan_pdf(pdf_path: Path, lang: str = "vi", keep_contact: bool = False) -> list[dict]:
    """Checklist cho PDF thành phẩm xuất bằng ngôn ngữ `lang`. Trả [{code, item, ok, detail}]."""
    import pymupdf as fitz

    from services.pdf import labels
    from services.pdf.pdf_utils import pdf_layout

    result = []
    with fitz.open(pdf_path) as doc:
        text = "\n".join(p.get_text() for p in doc)

        # 1. Font serif đã nhúng
        result.append(check_fonts([f for p in doc for f in p.get_fonts()]))

        # 2. Không còn thông tin liên hệ của ứng viên (hoặc giữ nếu keep_contact=True)
        violations = _scan_pdf_text_sections(text, keep_contact=keep_contact)
        if keep_contact:
            item_desc = "Cho phép thông tin liên hệ (chế độ giữ contact)"
        else:
            item_desc = "Không còn SĐT, email, link, ngày sinh của ứng viên"
        result.append({"code": "pii", "item": item_desc,
                   "ok": not violations,
                   "detail": "; ".join(f"{kind}: {val}" for kind, val in violations) or "Sạch"})

        # 3. Header đúng chuẩn: tiêu đề của ngôn ngữ xuất, không lẫn tiêu đề của ngôn ngữ kia (mục 3.1 SKILL.md)
        want = labels.texts(lang)["doc_title"]
        other = labels.texts("vi" if lang == "en" else "en")["doc_title"]
        flat = re.sub(r"\s+", " ", text.upper())          # chữ trích từ PDF có thể xuống dòng giữa cụm
        result.append({"code": "header", "item": f"Header: có '{want.upper()}', không có '{other}'",
                   "ok": want.upper() in flat and other.upper() not in flat,
                   "detail": ""})

        # 4. Tiêu đề PDF = tên file
        title = (doc.metadata or {}).get("title", "")
        result.append({"code": "title", "item": "Tiêu đề PDF trùng tên file",
                   "ok": title == Path(pdf_path).stem,
                   "detail": f"Tiêu đề: {title}"})

    # 5. Trang cuối không gần trống
    page_count, fill = pdf_layout(pdf_path)
    result.append({"code": "last_page", "item": "Trang cuối không gần trống",
               "ok": page_count == 1 or fill >= LAST_PAGE_ERROR_FILL,
               "detail": f"{page_count} trang, trang cuối dùng {fill:.0%}"})
    return result

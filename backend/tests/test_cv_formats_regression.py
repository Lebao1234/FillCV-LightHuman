"""Kiểm thử hồi quy cấu hình bóc tách (extraction_rules.toml v4) và thuật ngữ dịch cho nhiều mẫu CV."""
import pymupdf as fitz

from services.extraction import base as ext_base
from services.extraction.rules import extractor
from services.extraction.rules.common import rulebook
from services.extraction.rules.ocr import tesseract as ocr
from services.extraction.rules.reading import pdf_text
from services.extraction.rules.reading.lines import split_tabs, strip_bullet
from services.translation import nmt


# Kiểm tra rulebook v5 nạp đúng các tiêu đề, nhãn và từ khoá mới.
def test_rulebook_new_headings_labels_and_keywords():
    """Các tiêu đề, nhãn và từ khoá mới trong config/extraction_rules.toml khớp chính xác."""
    rulebook.rules.cache_clear()
    rulebook.rules_hash.cache_clear()

    r = rulebook.rules()
    assert r["version"] == "10"

    # Tiêu đề mục mới (gồm các mẫu CV sáng tạo/Canva)
    assert rulebook.match_heading("HỌC VẤN & CHỨNG CHỈ CHUYÊN MÔN")[0] == "education"
    assert rulebook.match_heading("KỸ NĂNG CHUYÊN MÔN")[0] == "skills"
    assert rulebook.match_heading("KỸ NĂNG LIÊN QUAN")[0] == "skills"
    assert rulebook.match_heading("EDUCATION AND CERTIFICATES")[0] == "education"
    assert rulebook.match_heading("AREAS OF EXPERTISE")[0] == "skills"
    assert rulebook.match_heading("WORK BACKGROUND")[0] == "experience"
    assert rulebook.match_heading("CERTIFICATIONS")[0] == "education"
    assert rulebook.match_heading("SKILLS & TOOLS")[0] == "skills"
    assert rulebook.match_heading("CASE STUDIES")[0] == "projects"
    assert "moderator" in r["experience"]["role_words"]
    assert "porfolio" in r["removed_kind"]["link"]

    # Nhãn nhạy cảm & học vấn mới
    assert "khu vuc" in r["removed_kind"]["address"]
    assert "tot nghiep" in r["education"]["degree_labels"]
    assert "benh vien" in r["education"]["school_words"]
    assert "nhan hang" in r["experience"]["company_words"]
    assert "trinh duoc vien" in r["experience"]["role_words"]
    assert "gia su" in r["experience"]["role_words"]

    # Không có trùng lặp/đè khoá giữa các nhóm headings, labels, removed_kind
    seen_h = {}
    for k, h in r["headings"].items():
        for lang in ("vi", "en"):
            for w in h.get(lang, []):
                nw = rulebook.norm(w)
                assert nw not in seen_h or seen_h[nw] == (k, h["type"])
                seen_h[nw] = (k, h["type"])
    seen_l = {}
    for k, ws in r["labels"].items():
        for w in ws:
            nw = rulebook.norm(w)
            assert nw not in seen_l, f"Trùng nhãn {nw}: {seen_l[nw]} vs {k}"
            seen_l[nw] = k
    seen_rk = {}
    for k, ws in r["removed_kind"].items():
        for w in ws:
            nw = rulebook.norm(w)
            assert nw not in seen_rk or seen_rk[nw] == k
            seen_rk[nw] = k


def test_extract_two_column_sidebar_cv_with_khu_vuc_and_clinic():
    """Mẫu CV 2 cột (cột trái: thông tin + kỹ năng; cột phải: mục tiêu + kinh nghiệm + học vấn)."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Khối đầu trang
    p.insert_text((42, 55), "TRAN MINH ANH", fontname="hebo", fontsize=18)
    p.insert_text((42, 75), "Trinh Duoc Vien", fontname="hebo", fontsize=11)

    # Cột trái (x < 195)
    p.insert_text((42, 115), "THONG TIN CA NHAN", fontname="hebo", fontsize=11)
    p.insert_text((42, 135), "Dien thoai: 0987654321", fontname="helv", fontsize=10)
    p.insert_text((42, 152), "Email: minhanh@example.com", fontname="helv", fontsize=10)
    p.insert_text((42, 169), "Nam sinh: 1996", fontname="helv", fontsize=10)
    p.insert_text((42, 186), "Khu vuc: Cau Giay, Ha Noi", fontname="helv", fontsize=10)

    p.insert_text((42, 230), "AREAS OF EXPERTISE", fontname="hebo", fontsize=11)
    p.insert_text((42, 250), "• Tu van duoc my pham", fontname="helv", fontsize=10)
    p.insert_text((42, 267), "• Cham soc khach hang", fontname="helv", fontsize=10)

    # Cột phải (x >= 220)
    p.insert_text((225, 115), "TOM TAT HO SO", fontname="hebo", fontsize=11)
    p.insert_text((225, 135), "Co 4 nam kinh nghiem tu van san pham da lieu tai phong kham.", fontname="helv", fontsize=10)

    p.insert_text((225, 175), "WORK BACKGROUND", fontname="hebo", fontsize=11)
    p.insert_text((225, 195), "Phong kham Da lieu ABC", fontname="hebo", fontsize=10)
    p.insert_text((225, 212), "Trinh duoc vien", fontname="helv", fontsize=10)
    p.insert_text((225, 229), "• Gioi thieu san pham toi bac si va nha thuoc.", fontname="helv", fontsize=10)

    p.insert_text((225, 270), "EDUCATION AND CERTIFICATES", fontname="hebo", fontsize=11)
    p.insert_text((225, 290), "Tot nghiep: Dai hoc Duoc Ha Noi", fontname="hebo", fontsize=10)
    p.insert_text((225, 307), "Chuyen nganh: Duoc lam sang", fontname="helv", fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "cv2.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    assert cv["full_name"] == "Tran Minh Anh"
    assert cv["target_title"] == "Trinh Duoc Vien"
    assert cv["birth_year"] == 1996
    assert "Số điện thoại" in cv["model_notes"]["removed"]
    assert "Email" in cv["model_notes"]["removed"]
    assert "Địa chỉ nhà" in cv["model_notes"]["removed"]

    sec_types = {s["type"]: s for s in cv["sections"]}
    assert "experience" in sec_types
    assert sec_types["experience"]["jobs"][0]["company"] == "Phong kham Da lieu ABC"
    assert "Trinh duoc vien" in (sec_types["experience"]["jobs"][0]["role"] or "")
    assert "education" in sec_types
    assert "Dai hoc Duoc Ha Noi" in sec_types["education"]["education"][0]["title"]


def test_glossary_reverse_lookup_new_terms():
    """Bảng thuật ngữ tra ngược en -> vi dịch đúng các cụm kỹ năng & chức danh mới."""
    nmt._glossary.cache_clear()
    nmt._glossary_reverse.cache_clear()

    assert nmt.glossary_lookup_to("Project Management", "vi") == "Quản trị dự án"
    assert nmt.glossary_lookup_to("Customer Service", "vi") == "Chăm sóc khách hàng"
    assert nmt.glossary_lookup_to("Medical Representative", "vi") == "Trình dược viên"


def test_extract_joywork_2page_sidebar_cv():
    """Mô phỏng CV 2 trang dạng Joywork: tên + chức danh ngắt 2 dòng, email ngắt dòng tại '.', KPIs, văn hoá mong muốn trang 2."""
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    # Sidebar trái trang 1 (x < 190)
    p1.insert_text((42, 145), "LE HOANG MINH", fontname="hebo", fontsize=16)
    p1.insert_text((42, 165), "CHAU", fontname="hebo", fontsize=16)
    p1.insert_text((42, 185), "Nhan Vien Cham Soc Khach", fontname="hebo", fontsize=10)
    p1.insert_text((42, 198), "Hang", fontname="hebo", fontsize=10)
    p1.insert_text((42, 225), "12/8 Nguyen Van Mau, Phuong Tan", fontname="helv", fontsize=9)
    p1.insert_text((42, 238), "Dinh, Quan 1 - TP. Ho Chi Minh", fontname="helv", fontsize=9)
    p1.insert_text((42, 255), "01/01/2004", fontname="helv", fontsize=9)
    p1.insert_text((42, 270), "lehoangminhchau0000@example.", fontname="helv", fontsize=9)
    p1.insert_text((42, 282), "com", fontname="helv", fontsize=9)
    p1.insert_text((42, 298), "0900 000 101", fontname="helv", fontsize=9)

    p1.insert_text((42, 330), "NANG LUC (KSA)", fontname="hebo", fontsize=11)
    p1.insert_text((42, 350), "Ky nang", fontname="hebo", fontsize=10)
    p1.insert_text((42, 370), "Word, Excel, Google Sheets", fontname="helv", fontsize=9)
    p1.insert_text((42, 388), "Cham soc khach hang", fontname="helv", fontsize=9)

    p1.insert_text((42, 430), "MONG MUON (QUYEN LOI)", fontname="hebo", fontsize=11)
    p1.insert_text((42, 450), "Muc luong ky vong", fontname="helv", fontsize=9)
    p1.insert_text((42, 465), "5 trieu - 15 trieu VND", fontname="hebo", fontsize=9)

    # Cột phải trang 1 (x >= 220)
    p1.insert_text((225, 55), "GIOI THIEU BAN THAN", fontname="hebo", fontsize=11)
    p1.insert_text((225, 75), "La sinh vien chuyen nganh Kinh doanh Quoc te tai Truong Dai hoc Mo TP.HCM.", fontname="helv", fontsize=10)

    p1.insert_text((225, 115), "KINH NGHIEM LAM VIEC (NHIEM VU)", fontname="hebo", fontsize=11)
    p1.insert_text((225, 140), "Nhan vien Sale OTA", fontname="hebo", fontsize=10)
    p1.insert_text((225, 155), "Cong ty TNHH MTV Venuestay", fontname="hebo", fontsize=10)
    p1.insert_text((225, 175), "• Tim kiem doi tac, khach hang tiem nang.", fontname="helv", fontsize=10)
    p1.insert_text((225, 195), "Ket qua dat duoc (KPIs):", fontname="hebo", fontsize=10)
    p1.insert_text((225, 212), "• Hoan thanh tot cong viec duoc giao.", fontname="helv", fontsize=10)

    p1.insert_text((225, 245), "Nhan vien Sale OTA", fontname="hebo", fontsize=10)
    p1.insert_text((225, 260), "Cong ty TNHH The Gioi Can Ho An Home", fontname="hebo", fontsize=10)
    p1.insert_text((225, 280), "• Cap nhat tinh trang phong trong hang ngay.", fontname="helv", fontsize=10)

    p1.insert_text((42, 820), "Nguon: joywork.vn · Xuat ngay 28/11/2026", fontname="helv", fontsize=8)
    p1.insert_text((520, 820), "Trang 1/2", fontname="helv", fontsize=8)

    # Trang 2
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((42, 55), "Van hoa mong muon", fontname="helv", fontsize=9)
    p2.insert_text((42, 72), "Toi mong muon duoc lam viec trong moi truong than thien.", fontname="helv", fontsize=9)
    p2.insert_text((42, 120), "HOC VAN", fontname="hebo", fontsize=11)
    p2.insert_text((42, 140), "Dai hoc Mo TP.HCM", fontname="hebo", fontsize=10)
    p2.insert_text((42, 155), "Quan tri Kinh Doanh", fontname="helv", fontsize=10)
    p2.insert_text((42, 170), "GPA: 3.2/4.0", fontname="helv", fontsize=10)
    p2.insert_text((42, 820), "Nguon: joywork.vn · Xuat ngay 28/11/2026", fontname="helv", fontsize=8)
    p2.insert_text((520, 820), "Trang 2/2", fontname="helv", fontsize=8)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "joywork.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    assert cv["full_name"] == "Le Hoang Minh Chau"
    assert cv["target_title"] == "Nhan Vien Cham Soc Khach Hang"
    assert cv["birth_year"] == 2004
    assert cv["expected_salary"] == "5 trieu - 15 trieu VND"
    assert "Email" in cv["model_notes"]["removed"]
    assert "Số điện thoại" in cv["model_notes"]["removed"]
    assert "Địa chỉ nhà" in cv["model_notes"]["removed"]

    sec_by_type = {s["type"]: s for s in cv["sections"]}
    assert "experience" in sec_by_type
    jobs = sec_by_type["experience"]["jobs"]
    assert len(jobs) == 2
    assert "Venuestay" in jobs[0]["company"]
    assert "An Home" in jobs[1]["company"]
    assert any("KPIs" in (g["title"] or "") for g in jobs[0]["groups"])

    assert "education" in sec_by_type
    edu = sec_by_type["education"]["education"]
    assert len(edu) == 1
    assert edu[0]["title"] == "Quan tri Kinh Doanh"
    assert "Dai hoc Mo TP.HCM" in (edu[0]["detail"] or "")
    assert "GPA: 3.2/4.0" in (edu[0].get("note") or "")


# Kiểm tra PDF Canva có ảnh nền full trang nhưng vẫn có vector text không bị đẩy sang OCR.
def test_canva_background_image_pdf_is_not_ocr():
    """PDF có ảnh nền lớn (>= 80% trang) kèm chữ vector rõ ràng dùng đường đọc trực tiếp, còn PDF scan/3 Tr vẫn qua OCR."""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 140), False)
    pix.set_rect(pix.irect, (105, 34, 34))
    img_bytes = pix.tobytes("png")

    # 1. Canva PDF: ảnh nền phủ kín trang + vector text >= 80 ký tự
    doc_canva = fitz.open()
    page = doc_canva.new_page(width=595, height=842)
    page.insert_image(fitz.Rect(0, 0, 595, 842), stream=img_bytes)
    page.insert_text((240, 80), "KIM MAU - CONTENT MODERATOR", fontname="hebo", fontsize=18)
    page.insert_text(
        (240, 120),
        "I am looking for a professional working environment to develop management skills and deliver value.",
        fontname="helv",
        fontsize=10,
    )
    for i in range(8):                                   # CV thật: hàng trăm chữ vector mỗi trang
        page.insert_text((240, 160 + 20 * i), f"Line {i}: handled customer requests, reports and daily operations "
                         "for the sales team.", fontname="helv", fontsize=9)
    canva_bytes = doc_canva.tobytes()
    doc_canva.close()
    assert ocr.pdf_is_picture(canva_bytes) is False

    # 1b. Word dán ảnh thiết kế phủ kín trang, chỉ vài ô chữ rời (~300 ký tự): nội dung thật nằm trong ảnh -> OCR
    doc_word = fitz.open()
    wp = doc_word.new_page(width=595, height=842)
    wp.insert_image(fitz.Rect(0, 0, 595, 842), stream=img_bytes)
    wp.insert_text((40, 60), "Nguyen Van A", fontname="hebo", fontsize=30)
    wp.insert_text((240, 360), "Technical Support 2024 - 2026 Ravo Pos (All-In-one Point Of Sale)", fontname="helv", fontsize=9)
    wp.insert_text((240, 700), "Technical Support - Call Center 2021-2023 GBG Group Services", fontname="helv", fontsize=9)
    word_bytes = doc_word.tobytes()
    doc_word.close()
    assert ocr.pdf_is_picture(word_bytes) is True

    # 2. Scan PDF: ảnh phủ kín trang và chỉ có text ẩn 3 Tr
    doc_scan = fitz.open()
    sp = doc_scan.new_page(width=595, height=842)
    sp.insert_image(fitz.Rect(0, 0, 595, 842), stream=img_bytes)
    sp.insert_text((60, 100), "Scanned hidden OCR layer text content long enough to exceed eighty characters threshold", fontname="helv", fontsize=10, render_mode=3)
    scan_bytes = doc_scan.tobytes()
    doc_scan.close()
    assert ocr.pdf_is_picture(scan_bytes) is True


# Kiểm tra nhận diện icon trước tiêu đề có ký tự đặc biệt và tách dòng dính qua khe 2 cột.
def test_ocr_icon_before_heading_and_cross_gutter_tab():
    """_icon_before_heading cho phép tiêu đề chứa &/(KSA), và layout_page tách dòng dính tab ngang qua khe cột."""
    ws = [
        {"text": "•", "left": 30, "top": 200, "width": 10, "height": 12, "conf": 85},
        {"text": "SKILLS", "left": 50, "top": 200, "width": 50, "height": 14, "conf": 95},
        {"text": "&", "left": 105, "top": 200, "width": 10, "height": 14, "conf": 95},
        {"text": "TOOLS", "left": 120, "top": 200, "width": 48, "height": 14, "conf": 95},
    ]
    assert ocr._icon_before_heading(ws) is True

    def mk(text: str, x0: float, x1: float, y0: float, size: float = 10.0, bold: bool = False) -> pdf_text.Line:
        parts = text.split("\t")
        spans: list[pdf_text.Span] = []
        for idx, part in enumerate(parts):
            if idx:
                spans.append(pdf_text.Span("\t", False, False, 0.0, 0.0))
            sx0 = x0 if idx == 0 else max(240.0, x0 + 210.0)
            sx1 = x1 if idx == len(parts) - 1 else min(sx0 + 140.0, 200.0)
            spans.append(pdf_text.Span(part, bold, False, sx0, sx1))
        return pdf_text.Line(text, spans, x0, y0, x1, y0 + size, 0, size)

    raw = [
        mk("● EDUCATION", 30, 190, 260, 12.0, True),
        mk("Ho Chi Minh City Open University", 30, 190, 280, 10.0, True),
        mk("● SKILLS", 30, 190, 420, 12.0, True),
        mk("Canva, CapCut", 30, 190, 445, 10.0, False),
        mk("● EXPERIENCE", 240, 520, 260, 12.0, True),
        mk("Talent media\t6/2023 - 8/2024", 240, 560, 280, 11.0, True),
        mk("Canva Pro\tMarketing Executive 12/2024 - 2/2025", 30, 560, 520, 10.0, False),
        mk("CapCut\tCONG TY TNHH CLEANLINK - DR.LEO", 30, 560, 540, 10.0, False),
    ]
    info = {"bullets": set(), "sizes": {10.0, 11.0, 12.0}, "gutter": 215.0, "two_columns": False}
    laid = pdf_text.layout_page(raw, 595.0, 842.0, info, gutter=215.0)
    assert info["two_columns"] is True
    assert all(ln.col in (0, 1) for ln in laid)
    assert [ln.col for ln in laid] == sorted(ln.col for ln in laid)
    assert any("CONG TY TNHH CLEANLINK" in ln.text and ln.col == 1 for ln in laid)


# Kiểm tra bóc CV 2 cột thiết kế theo mẫu Canva (tên ở đầu cột phải, mục kinh nghiệm không bị nuốt vào kỹ năng).
def test_canva_two_col_creative_cv_extraction():
    """CV 2 cột phong cách Canva có ảnh nền full trang được bóc đủ 3 kinh nghiệm, học vấn, chứng chỉ và kỹ năng tách bạch."""
    rulebook.rules.cache_clear()
    rulebook.rules_hash.cache_clear()

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 140), False)
    pix.set_rect(pix.irect, (105, 34, 34))
    bg_bytes = pix.tobytes("png")

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_image(fitz.Rect(0, 0, 595, 842), stream=bg_bytes)

    # Cột trái (x < 210): liên hệ + Portfolio + EDUCATION + CERTIFICATIONS + SKILLS
    p.insert_text((35, 250), "033-000-0002", fontname="helv", fontsize=9)
    p.insert_text((35, 270), "nguyenkimmau0000@example.com", fontname="helv", fontsize=9)
    p.insert_text((35, 290), "Portfolio:", fontname="helv", fontsize=9)

    p.insert_text((35, 365), "EDUCATION", fontname="hebo", fontsize=12)
    p.insert_text((35, 390), "Ho Chi Minh City Open University", fontname="hebo", fontsize=9.5)
    p.insert_text((35, 405), "Major: International Business", fontname="helv", fontsize=9)
    p.insert_text((35, 420), "2017 - 2021 | GPA: 3.3/4", fontname="helv", fontsize=9)

    p.insert_text((35, 450), "CERTIFICATIONS", fontname="hebo", fontsize=10.5)
    p.insert_text((35, 468), "• Fundamentals of Digital Marketing - Google", fontname="helv", fontsize=8.5)
    p.insert_text((35, 484), "• Voice Power & Public Speaking - NVHTN", fontname="helv", fontsize=8.5)

    p.insert_text((35, 520), "SKILLS", fontname="hebo", fontsize=12)
    p.insert_text((35, 542), "• English: Conversational Fluency (B1+)", fontname="helv", fontsize=8.5)
    p.insert_text((35, 558), "• Chinese: Basic (HSK 2)", fontname="helv", fontsize=8.5)
    p.insert_text((35, 574), "• Campaign Planning & Execution", fontname="helv", fontsize=8.5)
    p.insert_text((35, 590), "• Content Creation & Livestreaming", fontname="helv", fontsize=8.5)
    p.insert_text((35, 606), "• KOL/KOC & Influencer Marketing", fontname="helv", fontsize=8.5)
    p.insert_text((35, 622), "• Product & Market Analysis", fontname="helv", fontsize=8.5)
    p.insert_text((35, 638), "• Tools: Canva, CapCut", fontname="helv", fontsize=8.5)

    # Cột phải (x >= 240): KIM MAU + CONTENT MODERATOR + Intro + EXPERIENCE (3 jobs)
    p.insert_text((285, 55), "KIM MAU", fontname="hebo", fontsize=24)
    p.insert_text((305, 80), "CONTENT MODERATOR", fontname="hebo", fontsize=12)
    p.insert_text((240, 120), "I am looking for a professional working environment where I can use", fontname="helv", fontsize=9.5)
    p.insert_text((240, 134), "my knowledge and practical experience to bring real value to the company.", fontname="helv", fontsize=9.5)

    p.insert_text((245, 225), "EXPERIENCE", fontname="hebo", fontsize=12)
    p.insert_text((245, 250), "Talent media", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 250), "6/2023 - 8/2024", fontname="hebo", fontsize=9.5)
    p.insert_text((255, 266), "HASAKI Beauty & Clinic", fontname="hebo", fontsize=10)
    p.insert_text((255, 284), "• Plan and execute content strategies for marketing campaigns.", fontname="helv", fontsize=9)
    p.insert_text((255, 300), "Achievements", fontname="hebo", fontsize=9.5)
    p.insert_text((265, 316), "• Produced 152+ videos and hosted 168+ livestreams.", fontname="helv", fontsize=9)

    p.insert_text((245, 360), "Sale Marketing Excecutive", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 360), "9/2024 - 12/2024", fontname="hebo", fontsize=9.5)
    p.insert_text((255, 376), "MOKSA Co., Ltd (INTO YOU Vietnam)", fontname="hebo", fontsize=10)
    p.insert_text((255, 394), "• Manage and care for key B2B accounts.", fontname="helv", fontsize=9)
    p.insert_text((255, 410), "Achievements", fontname="hebo", fontsize=9.5)
    p.insert_text((265, 426), "• Generated over 785M VND in sales revenue.", fontname="helv", fontsize=9)

    p.insert_text((245, 470), "Marketing Executive", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 470), "12/2024 - 2/2025", fontname="hebo", fontsize=9.5)
    p.insert_text((255, 486), "CONG TY TNHH CLEANLINK - DR.LEO", fontname="hebo", fontsize=10)
    p.insert_text((255, 504), "• Research market trends, customer behavior, and industry insights.", fontname="helv", fontsize=9)
    p.insert_text((255, 520), "Achievements", fontname="hebo", fontsize=9.5)
    p.insert_text((265, 536), "• Collaborated with 65+ KOLs and managed 34 support teams.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva_kim_hoan.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    assert cv["full_name"] == "Kim Mau"
    assert cv["target_title"] == "Content Moderator"
    assert "Email" in cv["model_notes"]["removed"]
    assert "Số điện thoại" in cv["model_notes"]["removed"]

    sec_by_type = {s["type"]: s for s in cv["sections"]}
    assert "text" in sec_by_type
    assert "professional working environment" in " ".join(sec_by_type["text"].get("paragraphs") or [])

    assert "experience" in sec_by_type
    jobs = sec_by_type["experience"]["jobs"]
    assert len(jobs) == 3
    assert "HASAKI" in jobs[0]["company"]
    assert "MOKSA" in jobs[1]["company"]
    assert "CLEANLINK" in jobs[2]["company"]

    edu_entries = [e for s in cv["sections"] if s["type"] == "education" for e in (s.get("education") or [])]
    assert any("Open University" in (e["title"] or "") or "Open University" in (e["detail"] or "") for e in edu_entries)

    assert "tags" in sec_by_type
    skill_sec = sec_by_type["tags"]
    assert skill_sec["title"].upper() == "SKILLS"
    skill_text = " ".join(skill_sec.get("tags") or [])
    assert "MOKSA" not in skill_text
    assert "CLEANLINK" not in skill_text
    assert "Canva" in skill_text


# Kiểm tra Canva vẽ chấm tròn vector làm bullet, cột trái hơi tràn sang khe cột, và đoạn giới thiệu 5 dòng ngắt hàng.
def test_canva_vector_bullets_and_column_bleed():
    """Chấm tròn vector bên trái dòng được nhận là bullet, dòng cột trái tràn nhẹ không cắt ngang trang, giữ đủ đoạn giới thiệu."""
    rulebook.rules.cache_clear()
    rulebook.rules_hash.cache_clear()

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 140), False)
    pix.set_rect(pix.irect, (105, 34, 34))
    bg_bytes = pix.tobytes("png")

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_image(fitz.Rect(0, 0, 595, 842), stream=bg_bytes)

    def add_dot_bullet(x: float, y: float, text: str, size: float = 8.5) -> None:
        p.draw_circle((x, y - size * 0.3), 1.8, color=None, fill=(1, 1, 1))
        p.insert_text((x + 8, y), text, fontname="helv", fontsize=size)

    # Cột trái (x ~ 18..226): một số dòng hơi tràn nhẹ qua khe ~215
    p.insert_text((42, 250), "033-000-0002", fontname="helv", fontsize=9)
    p.insert_text((42, 270), "nguyenkimmau0000@example.com", fontname="helv", fontsize=9)
    p.insert_text((42, 290), "Portfolio:", fontname="helv", fontsize=9)

    p.insert_text((18, 395), "EDUCATION", fontname="hebo", fontsize=12)
    p.insert_text((18, 418), "Ho Chi Minh City Open University", fontname="hebo", fontsize=10.5)
    p.insert_text((18, 434), "Major: International Business", fontname="helv", fontsize=9.5)
    p.insert_text((65, 450), "2017 - 2021 | GPA: 3.3/4", fontname="helv", fontsize=9.5)

    p.insert_text((18, 480), "CERTIFICATIONS", fontname="hebo", fontsize=10.5)
    add_dot_bullet(22, 498, "Fundamentals of Digital Marketing - Google")
    add_dot_bullet(22, 514, "Voice Power & Public Speaking - NVHTN")
    add_dot_bullet(22, 530, "Basic Emcee & Voiceover Skills - NVHTN")

    p.insert_text((18, 565), "SKILLS", fontname="hebo", fontsize=12)
    add_dot_bullet(22, 586, "English: Conversational Fluency (B1+)")
    add_dot_bullet(22, 602, "Chinese: Basic (HSK 2)")
    add_dot_bullet(22, 618, "Campaign Planning & Execution")
    add_dot_bullet(22, 634, "Content Creation & Livestreaming")
    add_dot_bullet(22, 650, "KOL/KOC & Influencer Marketing")
    add_dot_bullet(22, 666, "Product & Market Analysis")
    add_dot_bullet(22, 682, "Tools: Canva, CapCut")

    # Cột phải (x >= 235): tên + chức danh + đoạn giới thiệu 5 dòng (< 12 từ ở các dòng 2, 4, 5) + EXPERIENCE
    p.insert_text((285, 55), "KIM MAU", fontname="hebo", fontsize=24)
    p.insert_text((305, 80), "CONTENT MODERATOR", fontname="hebo", fontsize=12)
    p.insert_text((235, 118), "I am looking for a professional working environment where I can use", fontname="helv", fontsize=9)
    p.insert_text((235, 130), "my knowledge, practical experience, and analytical skills to bring", fontname="helv", fontsize=9)
    p.insert_text((235, 142), "real value to the company and customers. In the future, I want to", fontname="helv", fontsize=9)
    p.insert_text((235, 154), "develop my management skills, lead a team, and contribute to the", fontname="helv", fontsize=9)
    p.insert_text((235, 166), "company's common goals.", fontname="helv", fontsize=9)

    p.insert_text((240, 225), "EXPERIENCE", fontname="hebo", fontsize=12)
    p.insert_text((240, 250), "Talent media", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 250), "6/2023 - 8/2024", fontname="hebo", fontsize=9.5)
    p.insert_text((250, 266), "HASAKI Beauty & Clinic", fontname="hebo", fontsize=10)
    p.insert_text((250, 284), "• Plan and execute content strategies for marketing campaigns.", fontname="helv", fontsize=9)
    p.insert_text((250, 300), "Achievements", fontname="hebo", fontsize=9.5)
    p.insert_text((260, 316), "• Produced 152+ videos and hosted 168+ livestreams.", fontname="helv", fontsize=9)

    p.insert_text((240, 480), "Sale Marketing Excecutive", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 480), "9/2024 - 12/2024", fontname="hebo", fontsize=9.5)
    p.insert_text((250, 496), "MOKSA Co., Ltd (INTO YOU Vietnam)", fontname="hebo", fontsize=10)
    p.insert_text((250, 514), "• Manage and care for key B2B accounts.", fontname="helv", fontsize=9)

    p.insert_text((240, 610), "Marketing Executive", fontname="hebo", fontsize=10.5)
    p.insert_text((485, 610), "12/2024 - 2/2025", fontname="hebo", fontsize=9.5)
    p.insert_text((250, 626), "CONG TY TNHH CLEANLINK - DR.LEO", fontname="hebo", fontsize=10)
    p.insert_text((250, 644), "• Coordinate with KOLs/KOCs to produce and optimize content.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva_vector_dots.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    # Đoạn giới thiệu đầy đủ cả 5 dòng
    text_secs = [s for s in cv["sections"] if s["type"] == "text"]
    assert text_secs
    intro_joined = " ".join(text_secs[0]["paragraphs"])
    assert "analytical skills" in intro_joined
    assert "common goals" in intro_joined

    # Đủ 3 công việc, không lẫn GPA/trường học vào kinh nghiệm
    exp_secs = [s for s in cv["sections"] if s["type"] == "experience"]
    assert len(exp_secs) == 1
    jobs = exp_secs[0]["jobs"]
    assert len(jobs) == 3
    assert "HASAKI" in jobs[0]["company"]
    assert "MOKSA" in jobs[1]["company"]
    assert "CLEANLINK" in jobs[2]["company"]
    assert not any("Open University" in str(j) or "GPA" in str(j) for j in jobs)

    # Học vấn gồm trường + 3 chứng chỉ tách riêng từng mục
    edu_entries = [e for s in cv["sections"] if s["type"] == "education" for e in (s.get("education") or [])]
    assert any("Open University" in (e["title"] or "") or "Open University" in (e["detail"] or "") for e in edu_entries)
    assert any("Fundamentals of Digital Marketing" in (e["title"] or "") or "Fundamentals of Digital Marketing" in (e["detail"] or "") for e in edu_entries)
    assert any("Voice Power" in (e["title"] or "") or "Voice Power" in (e["detail"] or "") for e in edu_entries)
    assert any("Basic Emcee" in (e["title"] or "") or "Basic Emcee" in (e["detail"] or "") for e in edu_entries)

    # Chỉ có 1 mục kỹ năng, không tách thêm "Tools", không gộp 4 dòng kỹ năng thành 1, chứa Canva & CapCut
    tag_secs = [s for s in cv["sections"] if s["type"] == "tags"]
    assert len(tag_secs) == 1
    tags = tag_secs[0]["tags"]
    assert "Campaign Planning & Execution" in tags
    assert "Content Creation & Livestreaming" in tags
    assert "Canva" in tags
    assert "CapCut" in tags
    assert all("MOKSA" not in t and "CLEANLINK" not in t for t in tags)


# Dựng một dòng của bảng 2 cột từ các ô (chữ, x0, x1, đậm); `tab`=False là hai ô bị ghép bằng dấu cách (không có tab)
def _table_line(y, cells, tab=True):
    from services.extraction.rules.reading.lines import Line, Span
    spans, text = [], ""
    for i, (t, x0, x1, bold) in enumerate(cells):
        if i:
            sep = "	" if tab else " "
            spans.append(Span(sep))
            text += sep
        spans.append(Span(t, bold, False, x0, x1))
        text += t
    return Line(text, spans, cells[0][1], y, cells[-1][2], y + 13, 0, 12.0)


def test_two_col_table_glued_cell_and_wrapped_label():
    """Ô trái dài sát ô phải (không có tab) vẫn tách đúng hai cột; nhãn bị xuống hàng được nối lại; tên ngắn rồi
    xuống dòng (ngành / trường) giữ là hai ý riêng."""
    from services.extraction.rules.content import dispatch as content
    lines = [
        _table_line(100, [("Chuyen nganh Duoc", 53, 150, True), ("Nam vung kien thuc doc hieu bang thanh phan", 235, 520, False)]),
        _table_line(113, [("Tot nghiep Cao Dang", 53, 170, True), ("de tu van san pham an toan.", 235, 400, False)]),
        _table_line(140, [("Cham soc khach hang & Bao", 53, 228, True), ("Theo doi tien trinh dap ung hoat chat", 235, 520, False)], tab=False),
        _table_line(153, [("cao", 53, 75, True), ("xu ly kich ung kip thoi giup tang ty le", 235, 520, False)]),
        _table_line(166, [("tai mua va bao cao don hang.", 235, 410, False)]),
    ]
    rows = content._parse_two_col_table(lines)
    assert rows is not None and len(rows) == 2
    assert [t for t, _ in rows[0]["left"]] == ["Chuyen nganh Duoc", "Tot nghiep Cao Dang"]
    assert [t for t, _ in rows[1]["left"]] == ["Cham soc khach hang & Bao cao"]
    assert " ".join(t for t, _ in rows[1]["right"]).startswith("Theo doi tien trinh")
    assert "Bao" not in " ".join(t for t, _ in rows[1]["right"]).split()[:1]
    assert all("left_x1" not in r for r in rows)


# Kiểm thử mẫu CV TopCV 2 trang 2 cột: chức danh dài nhiều dòng, danh hiệu/hoạt động tách riêng, tràn cột trang 2 và bullet đầu công việc
def test_topcv_two_page_sidebar_and_bullet_jobs():
    doc = fitz.open()
    # Trang 1: khối đầu trang bên phải ảnh (x>=250) + 2 cột bên dưới (trái x=35..220, phải x=250..560)
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((250, 55), "TRAN THI MAI", fontname="hebo", fontsize=20)
    p1.insert_text((250, 80), "Chuyen Vien Tuyen Dung Cap Cao/ Truong Nhom Tuyen Dung/ Truong", fontname="hebo", fontsize=11)
    p1.insert_text((250, 96), "Nhom Nhan Su", fontname="hebo", fontsize=11)
    p1.insert_text((250, 122), "Muc tieu nghe nghiep:", fontname="hebo", fontsize=10)
    p1.insert_text((250, 138), "Co kinh nghiem tuyen dung end-to-end va quan ly doi ngu nhan su.", fontname="helv", fontsize=10)

    # Cột trái trang 1 (x=35..225)
    p1.insert_text((35, 210), "Thong tin ca nhan", fontname="hebo", fontsize=12)
    p1.insert_text((35, 232), "11/06/1991", fontname="helv", fontsize=10)
    p1.insert_text((35, 250), "maitran@example.com", fontname="helv", fontsize=10)
    p1.insert_text((35, 268), "0909123456", fontname="helv", fontsize=10)

    p1.insert_text((35, 310), "Hoc van", fontname="hebo", fontsize=12)
    p1.insert_text((35, 332), "• Cao Dang Du Lich | Quan tri Kinh doanh", fontname="hebo", fontsize=10)
    p1.insert_text((35, 348), "2009 - 2012   Tot nghiep: Loai Kha", fontname="helv", fontsize=10)

    p1.insert_text((35, 390), "Danh hieu va giai thuong", fontname="hebo", fontsize=12)
    p1.insert_text((35, 412), "2025", fontname="helv", fontsize=10)
    p1.insert_text((35, 428), "Nhan Vien Uu Tu phong HCNS", fontname="helv", fontsize=10)

    p1.insert_text((35, 470), "Hoat dong & So thich", fontname="hebo", fontsize=12)
    p1.insert_text((35, 492), "• Hoat dong xa hoi (2022 - Nay):", fontname="helv", fontsize=10)
    p1.insert_text((35, 508), "Sang lap CLB thien nguyen.", fontname="helv", fontsize=10)

    # Cột phải trang 1 (x=250..560)
    p1.insert_text((250, 210), "Nang luc cot loi", fontname="hebo", fontsize=12)
    p1.insert_text((250, 232), "• Tuyen dung & Thu hut nhan tai:", fontname="hebo", fontsize=10)
    p1.insert_text((250, 248), "Trien khai tuyen dung da kenh hieu qua.", fontname="helv", fontsize=10)

    p1.insert_text((250, 310), "Kinh nghiem lam viec", fontname="hebo", fontsize=12)
    p1.insert_text((250, 335), "• Talent Acquisition Lead", fontname="hebo", fontsize=10)
    p1.insert_text((250, 352), "08/2026 - Nay", fontname="helv", fontsize=10)
    p1.insert_text((355, 352), "Cong ty TNHH Anh Duong", fontname="hebo", fontsize=10)
    p1.insert_text((250, 372), "Quan ly va phat trien doi ngu tuyen dung.", fontname="helv", fontsize=10)

    # Trang 2: cột trái còn 1 dòng Sở thích, cột phải còn 3 công việc tiếp theo + bản quyền topcv.vn
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((35, 50), "• So thich: Du lich, xem phim.", fontname="helv", fontsize=10)

    p2.insert_text((250, 50), "• Senior Talent Acquisition Executive (Chuyen Vien Tuyen", fontname="hebo", fontsize=10)
    p2.insert_text((250, 66), "Dung Cap Cao)", fontname="hebo", fontsize=10)
    p2.insert_text((250, 84), "2024 - 08/2026", fontname="helv", fontsize=10)
    p2.insert_text((355, 84), "Cong ty CP Sao Mai", fontname="hebo", fontsize=10)
    p2.insert_text((250, 104), "Quan ly Tuyen dung: Chu tri hoat dong tuyen dung cho 5 co so.", fontname="helv", fontsize=10)

    p2.insert_text((250, 150), "• Hanh chinh Nhan su Tong hop", fontname="hebo", fontsize=10)
    p2.insert_text((250, 168.5), "2021 - 2024", fontname="helv", fontsize=10)
    p2.insert_text((355, 167.2), "Tap doan Binh Minh", fontname="hebo", fontsize=10)
    p2.insert_text((250, 188), "Phu trach cham cong, tinh luong cho 200 nhan su.", fontname="helv", fontsize=10)

    p2.insert_text((250, 235), "• Quan ly Co so - Trung tam Tieng Anh", fontname="hebo", fontsize=10)
    p2.insert_text((250, 253.5), "2015 - 2021", fontname="helv", fontsize=10)
    p2.insert_text((355, 252.2), "Cong ty TNHH Phuong Nam", fontname="hebo", fontsize=10)
    p2.insert_text((250, 273), "Dieu hanh hoat dong van hanh tai co so.", fontname="helv", fontsize=10)
    p2.insert_text((510, 815), "© topcv.vn", fontname="helv", fontsize=8)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "topcv2.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    # 1. Chức danh giữ đủ cả 2 dòng, không cắt bỏ dòng đầu
    assert "Chuyen Vien Tuyen Dung Cap Cao" in (cv["target_title"] or "")
    assert "Nhom Nhan Su" in (cv["target_title"] or "")

    # 2. Kinh nghiệm có đủ 4 công việc riêng biệt (không nhét job 3, 4 thành sub_role hoặc bullet)
    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    assert len(exp_sec["jobs"]) == 4
    companies = [j["company"] for j in exp_sec["jobs"]]
    roles = [j["role"] for j in exp_sec["jobs"]]
    assert any("Anh Duong" in (c or "") for c in companies)
    assert any("Sao Mai" in (c or "") for c in companies)
    assert any("Binh Minh" in (c or "") for c in companies)
    assert any("Phuong Nam" in (c or "") for c in companies)
    assert any("Senior Talent Acquisition Executive" in (r or "") for r in roles)
    assert any("Hanh chinh Nhan su Tong hop" in (r or "") for r in roles)
    assert any("Quan ly Co so" in (r or "") for r in roles)
    # Dòng Sở thích ở cột trái trang 2 không bị trộn vào công việc đầu
    assert all("So thich" not in b for j in exp_sec["jobs"] for g in (j.get("groups") or []) for b in (g.get("bullets") or []))

    # 3. Danh hiệu và giải thưởng + Hoạt động & Sở thích tách thành mục riêng, không bị nuốt vào Học vấn
    titles = [s["title"].lower() for s in cv["sections"]]
    assert any("danh hieu" in t for t in titles)
    assert any("hoat dong" in t for t in titles)
    edu_sec = next(s for s in cv["sections"] if s["type"] == "education")
    assert len(edu_sec["education"]) == 1
    assert all("topcv.vn" not in str(s).lower() for s in cv["sections"])


# Kiểm thử mẫu CV tiếng Anh Canva 2 cột: tên trường giữ làm tiêu đề khi chỉ có Major/GPA, không tách sai, và giữ nhóm Achievements
def test_canva_english_edu_cert_and_achievements():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    # Cột trái (x=25..225)
    p.insert_text((30, 240), "033-000-0001", fontname="helv", fontsize=10)
    p.insert_text((30, 265), "minhthu@example.com", fontname="helv", fontsize=10)
    p.insert_text((30, 320), "EDUCATION", fontname="hebo", fontsize=20)
    p.insert_text((30, 350), "Ho Chi Minh City Open University", fontname="hebo", fontsize=12)
    p.insert_text((30, 368), "Major: International Business", fontname="helv", fontsize=11)
    p.insert_text((30, 386), "2017 - 2021 | GPA: 3.3/4", fontname="helv", fontsize=11)
    p.insert_text((30, 412), "CERTIFICATIONS", fontname="hebo", fontsize=12)
    p.insert_text((30, 430), "• Fundamentals of Marketing - Google", fontname="helv", fontsize=10)
    p.insert_text((30, 480), "SKILLS", fontname="hebo", fontsize=20)
    p.insert_text((30, 505), "• English: Fluent", fontname="helv", fontsize=10)

    # Cột phải (x=250..565)
    p.insert_text((260, 55), "LE MINH THU", fontname="hebo", fontsize=28)
    p.insert_text((260, 82), "CONTENT MODERATOR", fontname="helv", fontsize=14)
    p.insert_text((250, 130), "Seeking a professional environment to apply analytical and content skills.", fontname="helv", fontsize=10)
    p.insert_text((250, 220), "EXPERIENCE", fontname="hebo", fontsize=20)
    p.insert_text((250, 250), "Talent media   6/2023 - 8/2024", fontname="hebo", fontsize=12)
    p.insert_text((250, 268), "ALPHA Beauty & Clinic", fontname="hebo", fontsize=10)
    p.insert_text((250, 286), "• Plan content strategies for campaigns.", fontname="helv", fontsize=9)
    p.insert_text((250, 304), "Achievements", fontname="hebo", fontsize=11)
    p.insert_text((250, 322), "• Produced 150+ short videos.", fontname="helv", fontsize=9)
    p.insert_text((250, 355), "Marketing Executive   12/2024 - 2/2025", fontname="hebo", fontsize=12)
    p.insert_text((250, 373), "BETA CO., LTD", fontname="hebo", fontsize=10)
    p.insert_text((250, 391), "• Coordinate with KOLs to optimize content.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva_en.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    assert cv["language"] == "en"
    assert cv["target_title"] == "Content Moderator"
    edu_sec = next(s for s in cv["sections"] if s["type"] == "education")
    assert edu_sec["education"][0]["title"] == "Ho Chi Minh City Open University"
    assert "International Business" in (edu_sec["education"][0]["detail"] or "")
    assert edu_sec["education"][0]["period"] == "2017 – 2021"

    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    assert len(exp_sec["jobs"]) == 2
    assert any((g.get("title") or "").lower() == "achievements" for g in exp_sec["jobs"][0]["groups"])


# Kiểm thử các quy tắc mới cho OCR/bố cục: SĐT dấu '+', chức danh nhà sáng lập/cộng tác viên, sửa lỗi OCR và nối ngoặc kép xuống dòng
def test_ocr_tokens_roles_plus_phone_and_quote_wrap():
    # 1. Sửa token OCR ngày thiếu '/' (kể cả 1 chữ số và ký tự '!') và email rớt dấu '.'
    assert ocr._fix_date_token("4!2024") == "4/2024"
    assert ocr._fix_date_token("07I2026") == "07/2026"
    assert ocr._fix_date_token("tester@gmadilcom") == "tester@gmadil.com"

    # 2. Khử dòng Tesseract đọc trùng đè lên nhau (giữ dòng đủ chữ/độ tin cậy cao)
    dup_words = [
        {"region": 0, "pass": 0, "block": 4, "par": 1, "line": 2, "word": 1, "x": 100, "y": 200, "w": 60, "h": 20, "conf": 95.0, "text": "Nha"},
        {"region": 0, "pass": 0, "block": 4, "par": 1, "line": 2, "word": 2, "x": 170, "y": 200, "w": 80, "h": 20, "conf": 95.0, "text": "sang"},
        {"region": 0, "pass": 0, "block": 4, "par": 1, "line": 2, "word": 3, "x": 260, "y": 200, "w": 50, "h": 20, "conf": 95.0, "text": "lap"},
        {"region": 0, "pass": 0, "block": 4, "par": 1, "line": 3, "word": 1, "x": 165, "y": 203, "w": 60, "h": 20, "conf": 72.0, "text": "song"},
        {"region": 0, "pass": 0, "block": 4, "par": 1, "line": 3, "word": 2, "x": 230, "y": 203, "w": 45, "h": 20, "conf": 74.0, "text": "lao"},
    ]
    kept = ocr._drop_overlapping_lines(dup_words)
    assert [w["text"] for w in kept] == ["Nha", "sang", "lap"]

    # 3. Chức danh Nha sang lap / Cong tac vien (không cần in đậm như OCR), SĐT '+945 ...' và chứng chỉ ngắt dòng trước dấu ngoặc
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((240, 55), "PHAM MINH KHANG", fontname="hebo", fontsize=20)
    p.insert_text((220, 95), "+945 033 001   khangpham@example.com", fontname="helv", fontsize=10)
    p.insert_text((35, 160), "GIOI THIEU BAN THAN", fontname="hebo", fontsize=12)
    p.insert_text((35, 182), "Co kinh nghiem van hanh va quan li thu mua.", fontname="helv", fontsize=10)
    p.insert_text((250, 160), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=12)
    p.insert_text((250, 185), "Cong ty ABC Home", fontname="helv", fontsize=10)
    p.insert_text((250, 202), "Nha sang lap va quan li", fontname="helv", fontsize=10)
    p.insert_text((250, 218), "10/2022 - 2025", fontname="helv", fontsize=10)
    p.insert_text((250, 236), "Xay dung va quan li he thong ban hang.", fontname="helv", fontsize=10)
    p.insert_text((250, 270), "He thong cho thue phong SAO MAI", fontname="helv", fontsize=10)
    p.insert_text((250, 287), "Cong tac vien", fontname="helv", fontsize=10)
    p.insert_text((250, 303), "4/2024 - 2025", fontname="helv", fontsize=10)
    p.insert_text((250, 321), "Tu van khach hang va ho tro don hang.", fontname="helv", fontsize=10)
    p.insert_text((250, 365), "CHUNG CHI", fontname="hebo", fontsize=12)
    p.insert_text((250, 388), "• Chung nhan For admirable effort to compete in", fontname="helv", fontsize=10)
    p.insert_text((250, 404), '"National Logistics Contest Vietnam 2024"', fontname="helv", fontsize=10)
    p.insert_text((250, 424), "• Chung nhan hoan thanh khoa hoc: Quan tri chuoi cung ung", fontname="helv", fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "banner_roles.pdf", "", "", keep_contact=False), None)
    cv = res.cv
    assert "Số điện thoại" in cv["model_notes"]["removed"]
    assert "Email" in cv["model_notes"]["removed"]

    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    assert len(exp_sec["jobs"]) == 2
    assert exp_sec["jobs"][0]["role"] == "Nha sang lap va quan li"
    assert exp_sec["jobs"][0]["company"] == "Cong ty ABC Home"
    assert exp_sec["jobs"][1]["role"] == "Cong tac vien"
    assert "SAO MAI" in (exp_sec["jobs"][1]["company"] or "")

    cert_sec = next(s for s in cv["sections"] if s["type"] == "education")
    assert len(cert_sec["education"]) == 2
    assert cert_sec["education"][0]["period"] == "2024"


# Kiểm thử mẫu CV Vieclam24h 2 cột: tiêu đề tách chữ 'L ÀM', công ty ngắt 2 dòng kèm ngày trên dòng đầu có bullet, học vấn 1 khối
def test_vieclam24h_spaced_heading_and_two_line_company_jobs():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((43, 210), "LIEN HE", fontname="hebo", fontsize=13)
    p1.insert_text((43, 232), "0909000111", fontname="helv", fontsize=10)
    p1.insert_text((43, 250), "tan@example.com", fontname="helv", fontsize=10)
    p1.insert_text((43, 300), "HOC VAN", fontname="hebo", fontsize=13)
    p1.insert_text((43, 322), "2009 - 2013", fontname="helv", fontsize=10)
    p1.insert_text((43, 338), "DAI HOC VAN HOA TPHCM", fontname="helv", fontsize=10)
    p1.insert_text((43, 354), "• Cu Nhan Kinh Doanh", fontname="helv", fontsize=10)
    p1.insert_text((43, 370), "• Loai tot nghiep: Kha", fontname="helv", fontsize=10)

    p1.insert_text((260, 55), "TRAN NHAT TAN", fontname="hebo", fontsize=20)
    p1.insert_text((260, 82), "CHUYEN VIEN KINH DOANH", fontname="helv", fontsize=13)
    p1.insert_text((260, 140), "MUC TIEU NGHE NGHIEP", fontname="hebo", fontsize=13)
    p1.insert_text((260, 162), "Co kinh nghiem kinh doanh B2B trong linh vuc y te.", fontname="helv", fontsize=10)
    p1.insert_text((260, 210), "KINH NGHIEM L AM VIEC", fontname="hebo", fontsize=13)
    p1.insert_text((277, 235), "• Cong ty Co Phan Xuat Nhap", fontname="helv", fontsize=11)
    p1.insert_text((460, 235), "03/2014 - 05/2016", fontname="helv", fontsize=10)
    p1.insert_text((277, 252), "Khau Binh Tay", fontname="helv", fontsize=11)
    p1.insert_text((277, 269), "Nhan vien kinh doanh", fontname="helv", fontsize=10)
    p1.insert_text((277, 286), "• Tim kiem va mo rong kenh ban hang.", fontname="helv", fontsize=10)
    p1.insert_text((277, 320), "• Cong Ty TNHH Van Phong Pham", fontname="helv", fontsize=11)
    p1.insert_text((460, 320), "05/2016 - 01/2021", fontname="helv", fontsize=10)
    p1.insert_text((277, 337), "Vinhempich", fontname="helv", fontsize=11)
    p1.insert_text((277, 354), "Truong nhom kinh doanh", fontname="helv", fontsize=10)
    p1.insert_text((277, 371), "• Quan ly va ho tro nhom ban hang.", fontname="helv", fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "vl24h.pdf", "", "", keep_contact=False), None)
    cv = res.cv
    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    assert len(exp_sec["jobs"]) == 2
    assert exp_sec["jobs"][0]["company"] == "Cong ty Co Phan Xuat Nhap Khau Binh Tay"
    assert exp_sec["jobs"][0]["role"] == "Nhan vien kinh doanh"
    assert exp_sec["jobs"][1]["company"] == "Cong Ty TNHH Van Phong Pham Vinhempich"
    assert exp_sec["jobs"][1]["role"] == "Truong nhom kinh doanh"

    edu_sec = next(s for s in cv["sections"] if s["type"] == "education")
    assert edu_sec["education"][0]["period"] == "2009 – 2013"


# Kiểm thử CV ngành F&B/dịch vụ: tiêu đề 'KINH NGHIỆM CÔNG VIỆC', 'Nữ' trong Thông tin liên hệ không mở mục mới,
# công việc có bullet + tên chức danh + thời gian và gạch đầu dòng '•' gộp trong đoạn văn
def test_fb_service_cv_kinh_nghiem_cong_viec_and_gender_in_personal():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((36, 270), "Thong tin lien he", fontname="hebo", fontsize=14)
    p.insert_text((36, 305), "31/12/1996", fontname="helv", fontsize=14)
    p.insert_text((36, 324), "Nu", fontname="helv", fontsize=14)
    p.insert_text((36, 343), "0764000111", fontname="helv", fontsize=14)
    p.insert_text((36, 362), "thaovi@example.com", fontname="helv", fontsize=14)
    p.insert_text((36, 381), "58 Nguyen Dinh Chieu,", fontname="helv", fontsize=14)
    p.insert_text((36, 398), "phuong 3, Q.Phu Nhuan, TP.HCM", fontname="helv", fontsize=14)
    p.insert_text((36, 460), "Diem manh", fontname="helv", fontsize=14)
    p.insert_text((54, 478), "• Thich nghi moi truong tot", fontname="helv", fontsize=12)

    p.insert_text((266, 56), "TRAN THAO VI", fontname="helv", fontsize=36)
    p.insert_text((266, 138), "HOC VAN", fontname="hebo", fontsize=12)
    p.insert_text((266, 160), "Saigontourist Hospitality College", fontname="hebo", fontsize=11)
    p.insert_text((266, 175), "10/2014-05/2016 Chuyen nganh: Quan ly nha hang", fontname="helv", fontsize=10)

    p.insert_text((266, 208), "KINH NGHIEM CONG VIEC", fontname="hebo", fontsize=12)
    p.insert_text((284, 240), "• Head Bar ,barista 10/2014-12/2017", fontname="helv", fontsize=12)
    p.insert_text((269, 254), "CAFFE DEMO", fontname="helv", fontsize=10)
    p.insert_text((269, 266), "- Phuc vu thuc uong.", fontname="helv", fontsize=10)

    p.insert_text((284, 300), "• Hostess 3/2018-11/2021", fontname="helv", fontsize=12)
    p.insert_text((266, 314), "Sky Lounge & Bar", fontname="helv", fontsize=12)
    p.insert_text((269, 328), "• Chao don khach • Sap xep cho ngoi • Ban giao ca.", fontname="helv", fontsize=10)

    p.insert_text((284, 360), "• Telesale 11/2020-2/2021", fontname="helv", fontsize=12)
    p.insert_text((269, 374), "ABC Corp", fontname="helv", fontsize=11)
    p.insert_text((269, 386), "- Tu van khach hang qua dien thoai.", fontname="helv", fontsize=10)

    p.insert_text((284, 418), "• Saler ,Promoter 12/2021- Nay", fontname="helv", fontsize=12)
    p.insert_text((266, 432), "XYZ Group", fontname="helv", fontsize=12)
    p.insert_text((266, 446), "- Cham soc khach hang moi va cu.", fontname="helv", fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "fb.pdf", "", "", keep_contact=False), None)
    cv = res.cv
    assert cv["gender"] == "Nữ"
    assert cv["birth_year"] == 1996
    assert "Địa chỉ nhà" in cv["model_notes"]["removed"]
    assert all(s["title"].lower() != "nu" for s in cv["sections"])

    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    assert len(exp_sec["jobs"]) == 4
    assert [j["role"] for j in exp_sec["jobs"]] == ["Head Bar ,barista", "Hostess", "Telesale", "Saler ,Promoter"]
    assert len(exp_sec["jobs"][1]["groups"][0]["bullets"]) == 3


# Kiểm thử CV 1 cột có 2 vùng chia cột con ở giữa (Tóm tắt | Liên hệ) và cuối trang (Học vấn + Giải thưởng | Kỹ năng)
# với kích thước vùng dưới < 15% trang và ghi chú GPA/xếp loại nằm trong education[].note
def test_subcolumn_edu_skills_and_edu_note():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((190, 28), "NGUYEN THUY AN", fontname="hebo", fontsize=22)
    p.insert_text((197, 52), "Muc tieu nghe nghiep", fontname="hebo", fontsize=12)
    p.insert_text((197, 68), "Nhan vien kinh doanh voi 2 nam kinh nghiem ban hang.", fontname="helv", fontsize=11)

    p.insert_text((44, 164), "TOM TAT CHUYEN MON", fontname="hebo", fontsize=13)
    p.insert_text((317, 164), "LIEN HE", fontname="hebo", fontsize=13)
    p.insert_text((45, 188), "Nhan vien Sales & CSKH tu van ban hang.", fontname="helv", fontsize=10)
    p.insert_text((317, 188), "Dien thoai: 0909111222", fontname="helv", fontsize=10)
    p.insert_text((45, 202), "Ho tro sau ban va xay dung quan he ben vung.", fontname="helv", fontsize=10)
    p.insert_text((317, 202), "Ngay sinh: 28-12-2002", fontname="helv", fontsize=10)

    p.insert_text((47, 240), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=13)
    y = 262
    for idx in range(5):
        p.insert_text((47, y), f"Nhan vien Kinh Doanh {idx + 1} | T6/202{idx}-Nay", fontname="hebo", fontsize=10)
        p.insert_text((58, y + 14), f"Cong ty Co Phan Demo {idx + 1}", fontname="helv", fontsize=10)
        p.insert_text((62, y + 28), "• Tim kiem va phat trien khach hang moi trong linh vuc san xuat.", fontname="helv", fontsize=10)
        p.insert_text((62, y + 42), "• Tu van dich vu, cham soc khach hang va theo doi don hang.", fontname="helv", fontsize=10)
        p.insert_text((62, y + 56), "• Dam phan va ky ket hop dong voi khach hang doanh nghiep.", fontname="helv", fontsize=10)
        y += 80

    p.insert_text((42, 680), "HOC VAN", fontname="hebo", fontsize=13)
    p.insert_text((300, 680), "KY NANG", fontname="hebo", fontsize=13)
    p.insert_text((42, 700), "• Dai hoc Nong Lam TP.HCM | 2020-2023", fontname="helv", fontsize=10)
    p.insert_text((317, 700), "• Ky nang giao tiep", fontname="helv", fontsize=10)
    p.insert_text((317, 714), "• Giai quyet van de", fontname="helv", fontsize=10)
    p.insert_text((42, 725), "• Cu nhan Quan Tri Kinh Doanh", fontname="helv", fontsize=10)
    p.insert_text((317, 725), "• Thanh thao ky nang tin hoc", fontname="helv", fontsize=10)
    p.insert_text((59, 740), "• GPA 3.64/4", fontname="helv", fontsize=10)
    p.insert_text((317, 740), "• Lap ke hoach", fontname="helv", fontsize=10)
    p.insert_text((59, 754), "• Loai tot nghiep: Xuat sac", fontname="helv", fontsize=10)
    p.insert_text((317, 754), "• Phan mem CRM", fontname="helv", fontsize=10)
    p.insert_text((42, 772), "GIAI THUONG VA CHUNG NHAN", fontname="hebo", fontsize=13)
    p.insert_text((45, 790), "Nhan vien Xuat sac (2024)", fontname="hebo", fontsize=10)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "subcol.pdf", "", "", keep_contact=False), None)
    cv = res.cv
    assert cv["birth_year"] == 2002
    assert "Số điện thoại" in cv["model_notes"]["removed"]

    edu_sec = next(s for s in cv["sections"] if s["type"] == "education")
    assert len(edu_sec["education"]) == 1
    assert edu_sec["education"][0]["title"] == "Cu nhan Quan Tri Kinh Doanh"
    assert edu_sec["education"][0]["detail"] == "Dai hoc Nong Lam TP.HCM"
    assert edu_sec["education"][0]["period"] == "2020 – 2023"
    assert "GPA 3.64/4" in (edu_sec["education"][0].get("note") or "")
    assert "Loai tot nghiep: Xuat sac" in (edu_sec["education"][0].get("note") or "")

    skill_sec = next(s for s in cv["sections"] if s["type"] == "tags")
    assert len(skill_sec["tags"]) == 5
    assert "Ky nang giao tiep" in skill_sec["tags"]
    assert "Phan mem CRM" in skill_sec["tags"]


# Kiểm tra mục Kinh nghiệm có xen Dự án năm đơn 2025 + trường có dấu "-" không bị gộp vào job đầu.
def test_experience_splits_single_year_projects_and_hyphenated_university():
    """Dự án ghi năm đơn 2025 căn phải sau job 04/2026 - 09/2026 tách thành mục riêng, giữ nguyên tên trường và nối '& Natural'."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Cột trái (x < 210)
    p.insert_text((35, 290), "LIEN HE", fontname="hebo", fontsize=11)
    p.insert_text((35, 310), "0900 111 222", fontname="helv", fontsize=9)
    p.insert_text((35, 326), "ungvien.demo@example.com", fontname="helv", fontsize=9)
    p.insert_text((35, 360), "HOC VAN", fontname="hebo", fontsize=11)
    p.insert_text((35, 380), "Dai hoc Kinh te - Tai chinh TP.HCM", fontname="hebo", fontsize=9)
    p.insert_text((35, 396), "Quan tri Kinh doanh", fontname="helv", fontsize=9)
    p.insert_text((35, 412), "2022 - 2026", fontname="helv", fontsize=9)

    # Cột phải (x >= 230)
    p.insert_text((240, 60), "TRAN THI DEMO", fontname="hebo", fontsize=18)
    p.insert_text((240, 90), "Sinh vien nganh Quan tri Kinh doanh co nen tang kien thuc ve Nhan su.", fontname="helv", fontsize=9)

    p.insert_text((240, 140), "KINH NGHIEM", fontname="hebo", fontsize=11)
    p.insert_text((240, 162), "Cong ty Co phan MISA", fontname="hebo", fontsize=10)
    p.insert_text((240, 180), "Thuc tap sinh Tuyen dung", fontname="hebo", fontsize=10)
    p.insert_text((485, 180), "04/2026 - 09/2026", fontname="helv", fontsize=9)
    p.insert_text((240, 198), "• Phoi hop voi cac phong ban tiep nhan nhu cau nhan su.", fontname="helv", fontsize=9)
    p.insert_text((240, 214), "• Thuc hien sourcing va sang loc 150+ CV ung vien.", fontname="helv", fontsize=9)

    p.insert_text((240, 240), "Dai hoc Kinh te - Tai chinh TP.HCM", fontname="hebo", fontsize=10)
    p.insert_text((240, 258), "Du an Phan tich du lieu ung dung", fontname="hebo", fontsize=10)
    p.insert_text((515, 258), "2025", fontname="helv", fontsize=9)
    p.insert_text((240, 276), "• Phan cong cong viec va phoi hop nhom trong du an.", fontname="helv", fontsize=9)
    p.insert_text((240, 292), "• Tong hop, phan tich va trinh bay ket qua du an.", fontname="helv", fontsize=9)

    p.insert_text((240, 318), "Du an khoi nghiep nhom - Nen thom Soar Organic", fontname="hebo", fontsize=10)
    p.insert_text((515, 318), "2025", fontname="helv", fontsize=9)
    p.insert_text((240, 334), "& Natural", fontname="hebo", fontsize=10)
    p.insert_text((240, 352), "• Phoi hop nhom xay dung y tuong theo tung hang muc.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "demo_proj.pdf", "", "", keep_contact=False), None)
    exp_sec = next(s for s in res.cv["sections"] if s["type"] == "experience")
    jobs = exp_sec["jobs"]

    assert len(jobs) == 3
    assert "MISA" in jobs[0]["company"]
    assert jobs[0]["period"] == "04/2026 – 09/2026"
    misa_bullets = [b for g in jobs[0]["groups"] for b in g["bullets"]]
    assert not any("Kinh te" in b or "Du an" in b for b in misa_bullets)

    assert jobs[1]["company"] == "Dai hoc Kinh te - Tai chinh TP.HCM"
    assert jobs[1]["period"] == "2025"
    assert "Phan tich du lieu" in (jobs[1]["role"] or "")

    assert jobs[2]["period"] == "2025"
    assert any("& Natural" in x for x in (jobs[2]["company"], jobs[2]["role"] or ""))
    assert not any("& Natural" in (g["title"] or "") for g in jobs[2]["groups"])


# Kiểm tra CV 2 cột 2 trang kiểu Vieclam24h: chức danh giãn chữ, rating 3+PUA, kỹ năng dạng câu dài và SĐT người liên hệ xuyên trang.
def test_vieclam24h_spaced_title_skill_ratings_prose_skills_and_reference_phone():
    """Chức danh giãn chữ không bị rời từng ký tự; rating '3 ' gộp thành '(3/5)'; kỹ năng dài thành bullets; Người liên hệ giữ SĐT."""
    from core import pipeline
    from services.privacy import checks

    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)

    # Cột trái trang 1 (x < 210)
    p1.insert_text((35, 190), "LIEN HE", fontname="hebo", fontsize=11)
    p1.insert_text((35, 210), "0900000103", fontname="helv", fontsize=9)
    p1.insert_text((35, 226), "ungvien.v24@example.com", fontname="helv", fontsize=9)

    p1.insert_text((35, 270), "TIN HOC", fontname="hebo", fontsize=11)
    p1.insert_text((35, 290), "• Tin hoc van phong", fontname="helv", fontsize=9)
    p1.insert_text((175, 290), "3 \ue97d", fontname="helv", fontsize=9)

    p1.insert_text((35, 330), "NGOAI NGU", fontname="hebo", fontsize=11)
    p1.insert_text((35, 350), "• Tieng Anh", fontname="helv", fontsize=9)
    p1.insert_text((175, 350), "3 \ue97d", fontname="helv", fontsize=9)

    p1.insert_text((35, 390), "NGUOI LIEN HE", fontname="hebo", fontsize=11)
    p1.insert_text((35, 410), "• Le Van Mau", fontname="helv", fontsize=9)

    # Cột phải trang 1 (x >= 230): chức danh giãn letter-spacing (2.2pt giữa mỗi chữ cái)
    p1.insert_text((240, 60), "TRAN NHAT DEMO", fontname="hebo", fontsize=18)
    x = 240.0
    for ch in "CHUYEN VIEN KINH DOANH":
        if ch == " ":
            x += 4.5
            continue
        p1.insert_text((x, 82), ch, fontname="helv", fontsize=10)
        x += fitz.get_text_length(ch, fontname="helv", fontsize=10) + 2.2

    p1.insert_text((240, 120), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=11)
    p1.insert_text((240, 142), "Cong ty Co Phan XNK Binh Tay", fontname="hebo", fontsize=10)
    p1.insert_text((485, 142), "03/2014 - 05/2016", fontname="helv", fontsize=9)
    p1.insert_text((240, 160), "Nhan vien kinh doanh", fontname="helv", fontsize=9)
    p1.insert_text((240, 178), "• Tim kiem khach hang nha sach tai TP.HCM.", fontname="helv", fontsize=9)

    # Trang 2: cột trái nối tiếp NGUOI LIEN HE, cột phải có KY NANG dạng câu dài
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((35, 50), "Co Phan Vac Xin va Sinh Pham", fontname="helv", fontsize=9)
    p2.insert_text((35, 65), "Nam Hung Viet", fontname="helv", fontsize=9)
    p2.insert_text((35, 80), "Truong phong kinh doanh", fontname="helv", fontsize=9)
    p2.insert_text((35, 95), "0900000102", fontname="helv", fontsize=9)

    p2.insert_text((240, 50), "KY NANG", fontname="hebo", fontsize=11)
    p2.insert_text((240, 72), "• Ky nang giao tiep, thuyet phuc va", fontname="helv", fontsize=9)
    p2.insert_text((248, 86), "xay dung moi quan he voi khach hang.", fontname="helv", fontsize=9)
    p2.insert_text((240, 106), "• Kha nang tim kiem khach hang, phan tich nhu cau va chot ban hang.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "v24_demo.pdf", "", "", keep_contact=False), None)
    from services.ai.models import CVData
    cv = pipeline.clean_cv(CVData.model_validate(res.cv).model_dump())

    # 1. Chức danh không bị tách thành từng chữ cái rời rạc
    assert cv["target_title"] == "Chuyen Vien Kinh Doanh"

    # 2. Tin học & Ngoại ngữ gộp rating (3/5), không tạo thẻ "3"; Kỹ năng câu dài chuyển thành bullets
    tools_sec = next(s for s in cv["sections"] if "TIN HOC" in s["title"].upper())
    assert tools_sec["type"] == "tags"
    assert tools_sec["tags"] == ["Tin hoc van phong (3/5)"]

    lang_sec = next(s for s in cv["sections"] if "NGOAI NGU" in s["title"].upper())
    assert lang_sec["type"] == "tags"
    assert "Tieng Anh (3/5)" in lang_sec["tags"]

    skills_sec = next(s for s in cv["sections"] if s["title"].upper() == "KY NANG")
    assert skills_sec["type"] == "bullets"
    assert len(skills_sec["bullets"]) == 2
    assert "xay dung moi quan he voi khach hang." in skills_sec["bullets"][0]

    # 3. Người liên hệ tách đúng khỏi Kinh nghiệm, giữ được SĐT 0900000102 và không bị scan_pii báo lỗi
    ref_sec = next(s for s in cv["sections"] if s["type"] == "references")
    assert len(ref_sec["references"]) == 1
    ref = ref_sec["references"][0]
    assert ref["name"] == "Le Van Mau"
    assert "Nam Hung Viet" in (ref["company"] or "")
    assert "Truong phong kinh doanh" in (ref["title"] or "")
    assert ref["phone"] == "0900000102"
    assert checks.scan_pii(cv, keep_contact=False) == []


# Kiểm tra Năng lực cốt lõi dạng cards không bị hạ thành bullets, chức danh bullet không đậm trước công ty, và tiêu đề 'Hoat dong&So thich'.
def test_cards_with_colon_bullets_unbold_bullet_role_and_tight_ampersand_heading():
    """Thẻ năng lực có '• Tiêu đề:' giữ dạng cards; bullet chức danh trước dòng ngày/công ty không bị dính job trên; 'Hoat dong&So thich' tách mục."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Cột trái (x < 210)
    p.insert_text((35, 120), "Thong tin ca nhan", fontname="hebo", fontsize=11)
    p.insert_text((35, 140), "0900000104", fontname="helv", fontsize=9)
    p.insert_text((35, 156), "ungvien.loan@example.com", fontname="helv", fontsize=9)

    p.insert_text((35, 200), "Danh hieu va giai thuong", fontname="hebo", fontsize=11)
    p.insert_text((35, 220), "2025", fontname="helv", fontsize=9)
    p.insert_text((35, 236), "Nhan Vien Uu Tu phong HCNS", fontname="helv", fontsize=9)

    p.insert_text((35, 280), "Hoat dong&So thich", fontname="hebo", fontsize=11)
    p.insert_text((35, 300), "• Hoat dong xa hoi (2022 - Hien tai):", fontname="helv", fontsize=9)
    p.insert_text((42, 314), "Sang lap CLB thien nguyen.", fontname="helv", fontsize=9)

    # Cột phải (x >= 240)
    p.insert_text((240, 50), "PHAM TO DEMO", fontname="hebo", fontsize=16)
    p.insert_text((240, 72), "Chuyen Vien Tuyen Dung Cap Cao", fontname="hebo", fontsize=10)

    p.insert_text((240, 110), "Nang luc cot loi", fontname="hebo", fontsize=11)
    p.insert_text((240, 130), "• Tuyen dung & Thu hut nhan tai:", fontname="hebo", fontsize=9)
    p.insert_text((240, 146), "Tuyen dung end-to-end tu tuyen mass den vi tri cap cao va giu chan ung vien.", fontname="helv", fontsize=9)
    p.insert_text((240, 170), "• Dao tao & Dieu phoi doi ngu:", fontname="hebo", fontsize=9)
    p.insert_text((240, 186), "Huong dan nghiep vu, phan cong cong viec va theo doi hieu suat doi ngu.", fontname="helv", fontsize=9)

    p.insert_text((240, 225), "Kinh nghiem lam viec", fontname="hebo", fontsize=11)
    p.insert_text((240, 245), "• Hanh chinh Nhan su Tong hop", fontname="helv", fontsize=9)
    p.insert_text((240, 261), "2021 - 2024   Tap doan Vingroup", fontname="hebo", fontsize=9)
    p.insert_text((240, 277), "Tuyen dung & Hoi nhap:", fontname="hebo", fontsize=9)
    p.insert_text((240, 293), "Theo doi dinh bien va dao tao noi quy Tap doan.", fontname="helv", fontsize=9)

    p.insert_text((240, 320), "• Quan ly Co so - Trung tam Tieng Anh", fontname="helv", fontsize=9)
    p.insert_text((240, 336), "2015 - 2021   Cong ty TNHH Tuong Lai Viet An", fontname="hebo", fontsize=9)
    p.insert_text((240, 352), "Truc tiep tuyen dung, dao tao va danh gia hieu suat KPIs.", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "to_loan_demo.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    # 1. Năng lực cốt lõi giữ dạng cards (2 thẻ), không bị hạ thành bullets
    core_sec = next(s for s in cv["sections"] if "Nang luc" in s["title"])
    assert core_sec["type"] == "cards"
    assert len(core_sec["cards"]) == 2
    assert "Tuyen dung & Thu hut nhan tai" in core_sec["cards"][0]["title"]

    # 2. 'Quan ly Co so - Trung tam Tieng Anh' gắn đúng vào job 2, không rơi vào job 1
    exp_sec = next(s for s in cv["sections"] if s["type"] == "experience")
    jobs = exp_sec["jobs"]
    assert len(jobs) == 2
    assert "Vingroup" in jobs[0]["company"]
    j0_bullets = [b for g in jobs[0]["groups"] for b in g["bullets"]]
    assert not any("Quan ly Co so" in b for b in j0_bullets)
    assert "Tuong Lai Viet An" in jobs[1]["company"]
    assert "Quan ly Co so" in (jobs[1]["role"] or "")

    # 3. 'Hoat dong&So thich' tách thành mục riêng, không bị nuốt vào Danh hiệu
    titles = [s["title"] for s in cv["sections"]]
    assert any("Hoat dong" in t for t in titles)
    award_sec = next(s for s in cv["sections"] if "Danh hieu" in s["title"])
    assert not any("Hoat dong" in b for b in award_sec["bullets"])


# Kiểm tra nới lỏng tách từ khi giãn chữ hẹp (0.09*size) và nới lỏng SĐT trong khối Người liên hệ khi quét PDF.
def test_tight_word_spacing_and_reference_phone_in_pdf_scan():
    """Khoảng cách 0.09*size giữa 2 span vẫn chèn dấu cách; _strip_reference_phones bỏ qua SĐT trong khối Người liên hệ nhưng vẫn giữ SĐT ngoài."""
    from services.privacy import checks

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((40, 80), "Giu", fontname="helv", fontsize=10)
    w_giu = fitz.get_text_length("Giu", fontname="helv", fontsize=10)
    p.insert_text((40 + w_giu + 0.95, 80), "chan", fontname="helv", fontsize=10)
    w_chan = fitz.get_text_length("chan", fontname="helv", fontsize=10)
    p.insert_text((40 + w_giu + 0.95 + w_chan + 0.95, 80), "ung vien", fontname="helv", fontsize=10)
    raw = pdf_text._raw_lines(p, 0)
    doc.close()
    assert raw[0].text == "Giu chan ung vien"

    # Tiêu đề viết hoa có giãn nhẹ 0.10*size không bị tách rời từng chữ ("L I E N H E")
    doc2 = fitz.open()
    p2 = doc2.new_page(width=595, height=842)
    x = 40.0
    for ch in "LIEN":
        p2.insert_text((x, 80), ch, fontname="hebo", fontsize=10)
        x += fitz.get_text_length(ch, fontname="hebo", fontsize=10) + 1.0
    raw2 = pdf_text._raw_lines(p2, 0)
    doc2.close()
    assert raw2[0].text == "LIEN"

    # Dính dấu câu/ký hiệu ở ranh giới span ("CV,dao", "So thich:Du lich", "Tham muu&Phoi hop", "co so(Ha Noi")
    doc3 = fitz.open()
    p3 = doc3.new_page(width=595, height=842)
    p3.insert_text((40, 80), "CV,dao tao; So thich:Du lich; Tham muu&Phoi hop; co so(Ha Noi)", fontname="helv", fontsize=10)
    raw3 = pdf_text._raw_lines(p3, 0)
    doc3.close()
    assert raw3[0].text == "CV, dao tao; So thich: Du lich; Tham muu & Phoi hop; co so (Ha Noi)"

    pdf_text_sample = (
        "KINH NGHIEM LAM VIEC\n"
        "Cong ty A\n"
        "NGUOI LIEN HE\n"
        "Le Van Mau · 0900000102\n"
        "Thong tin lien he cua nguoi tham chieu duoc cung cap khi co yeu cau.\n"
        "HOAT DONG\n"
        "CLB thien nguyen\n"
    )
    cleaned = checks._strip_reference_phones(pdf_text_sample, "vi")
    assert checks.scan_text(cleaned, keep_contact=False) == []

    # SĐT ứng viên ngoài khối Người liên hệ vẫn phải bị bắt lỗi
    leak_sample = "MUC TIEU\nLien he 0900000103\n" + pdf_text_sample
    violations = checks.scan_text(checks._strip_reference_phones(leak_sample, "vi"), keep_contact=False)
    assert any(v[1] == "0900000103" for v in violations)


# Kiểm tra CV 2 cột kiểu TopCV có icon ở tiêu đề (💡 Học vấn, 🖹 Chứng chỉ), ngày tách dòng và Toà án
def test_two_column_icon_headings_split_date_and_court_company():
    """Tiêu đề có icon Unicode vẫn tách được Học vấn/Chứng chỉ; công việc có ngày xuống dòng không biến thành vị trí con."""
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    # 1) Kiểm tra icon Unicode ở tiêu đề (💡 Học vấn, 🖹 Chứng chỉ) qua pdf_text.finalize_lines + split_sections
    raw_lines = [
        pdf_text.Line("NGUYEN MINH THU", [pdf_text.Span("NGUYEN MINH THU", True, False)], 20, 180, 170, 200, 0, 16, 0),
        pdf_text.Line("Muc tieu nghe nghiep", [pdf_text.Span("Muc tieu nghe nghiep", True, False)], 20, 320, 170, 335, 0, 13, 0),
        pdf_text.Line("Phat trien chuyen mon phap ly doanh nghiep.", [pdf_text.Span("Phat trien chuyen mon phap ly doanh nghiep.", False, False)], 20, 345, 175, 360, 0, 10, 0),
        pdf_text.Line("\U0001f4a1 Hoc van", [pdf_text.Span("\U0001f4a1", False, False), pdf_text.Span(" Hoc van", True, False)], 230, 30, 330, 45, 0, 13, 1),
        pdf_text.Line("Dai hoc Luat Ha Noi\t2018 - 2022", [pdf_text.Span("Dai hoc Luat Ha Noi\t2018 - 2022", False, False)], 230, 55, 550, 70, 0, 10, 1),
        pdf_text.Line("Chuyen nganh: Luat dan su", [pdf_text.Span("Chuyen nganh: Luat dan su", True, False)], 230, 75, 420, 90, 0, 10, 1),
        pdf_text.Line("\uf0c0 Kinh nghiem lam viec", [pdf_text.Span("\uf0c0 Kinh nghiem lam viec", True, False)], 230, 110, 410, 125, 0, 13, 1),
        pdf_text.Line("Nhan vien phap ly\t07/09/2026 - 07/11/2026", [pdf_text.Span("Nhan vien phap ly\t07/09/2026 - 07/11/2026", True, False)], 230, 135, 550, 150, 0, 10, 1),
        pdf_text.Line("CONG TY TNHH SAO MAI", [pdf_text.Span("CONG TY TNHH SAO MAI", True, False)], 230, 155, 430, 170, 0, 10, 1),
        pdf_text.Line("Soan thao, ra soat hop dong thuong mai.", [pdf_text.Span("Soan thao, ra soat hop dong thuong mai.", False, False)], 240, 175, 550, 190, 0, 10, 1, bullet=True),
        pdf_text.Line("Nhan vien hanh chinh - phap ly", [pdf_text.Span("Nhan vien hanh chinh - phap ly", True, False)], 230, 205, 420, 220, 0, 10, 1),
        pdf_text.Line("03/01/2025 - 01/09/2026", [pdf_text.Span("03/01/2025 - 01/09/2026", False, False)], 435, 212, 550, 227, 0, 10, 1),
        pdf_text.Line("CONG TY TNHH KY THUAT BINH MINH", [pdf_text.Span("CONG TY TNHH KY THUAT BINH MINH", True, False)], 230, 232, 480, 247, 0, 10, 1),
        pdf_text.Line("Thuc hien thu tuc phap ly doanh nghiep.", [pdf_text.Span("Thuc hien thu tuc phap ly doanh nghiep.", False, False)], 240, 252, 550, 267, 0, 10, 1, bullet=True),
        pdf_text.Line("Hanh chinh - nhan su\t25/11/2022 - 27/02/2023", [pdf_text.Span("Hanh chinh - nhan su\t25/11/2022 - 27/02/2023", True, False)], 230, 282, 550, 297, 0, 10, 1),
        pdf_text.Line("CONG TY BDS PHUONG NAM", [pdf_text.Span("CONG TY BDS PHUONG NAM", True, False)], 230, 302, 460, 317, 0, 10, 1),
        pdf_text.Line("Tuyen dung nhan su, chon loc ung vien.", [pdf_text.Span("Tuyen dung nhan su, chon loc ung vien.", False, False)], 240, 322, 550, 337, 0, 10, 1, bullet=True),
        pdf_text.Line("Thuc tap sinh\t22/04/2022 - 02/06/2022", [pdf_text.Span("Thuc tap sinh\t22/04/2022 - 02/06/2022", True, False)], 230, 352, 550, 367, 0, 10, 1),
        pdf_text.Line("TOA AN NHAN DAN HUYEN DONG ANH", [pdf_text.Span("TOA AN NHAN DAN HUYEN DONG ANH", True, False)], 230, 30, 480, 45, 1, 10, 1),
        pdf_text.Line("Sap xep ho so, photo tai lieu.", [pdf_text.Span("Sap xep ho so, photo tai lieu.", False, False)], 240, 50, 550, 65, 1, 10, 1, bullet=True),
        pdf_text.Line("\U0001f5b9 Chung chi", [pdf_text.Span("\U0001f5b9", False, False), pdf_text.Span(" Chung chi", True, False)], 230, 80, 340, 95, 1, 13, 1),
        pdf_text.Line("08/11/2025 - 13/12/2025\tKy nang hop dong trong doanh nghiep", [pdf_text.Span("08/11/2025 - 13/12/2025\tKy nang hop dong trong doanh nghiep", False, False)], 230, 105, 550, 120, 1, 10, 1),
    ]
    cleaned_lines, _ = pdf_text.finalize_lines(raw_lines, {"pages": 2, "two_columns": True})
    _, raws = sections.split_sections(cleaned_lines)
    keys = [r.key for r in raws]
    assert keys.count("education") == 2, f"Expected Học vấn + Chứng chỉ, got {keys}"
    assert "experience" in keys

    built_sections = [content.build_section(r, date(2026, 12, 8), set()).section for r in raws]
    edu_secs = [s for s in built_sections if s["type"] == "education"]
    assert any("Dai hoc Luat Ha Noi" in e["title"] for s in edu_secs for e in s["education"])
    assert any("Ky nang hop dong trong doanh nghiep" in e["title"] for s in edu_secs for e in s["education"])

    exp_sec = next(s for s in built_sections if s["type"] == "experience")
    jobs = exp_sec["jobs"]
    assert len(jobs) == 4
    assert [j["company"] for j in jobs] == [
        "CONG TY TNHH SAO MAI",
        "CONG TY TNHH KY THUAT BINH MINH",
        "CONG TY BDS PHUONG NAM",
        "TOA AN NHAN DAN HUYEN DONG ANH",
    ]
    assert jobs[2]["role"] == "Hanh chinh - nhan su"
    assert all(not j["sub_roles"] for j in jobs)


# Kiểm tra nới lỏng link, SĐT và ngày tháng trong mục chuyên môn (Kinh nghiệm, Dự án, Chứng chỉ/Cards)
def test_scan_pii_relaxes_work_sections_but_keeps_strict_top_and_email():
    """Link/SĐT/ngày không có ngữ cảnh sinh trong Kinh nghiệm/Dự án/Cards không bị chặn; đầu trang & email vẫn chặn."""
    from services.privacy import checks

    cv = {
        "full_name": "NGUYEN VAN A",
        "target_title": "Marketing Manager",
        "facts": [{"label": "Khu vực", "value": "TP.HCM"}],
        "sections": [
            {"type": "text", "title": "MỤC TIÊU NGHỀ NGHIỆP", "paragraphs": ["Phát triển thương hiệu."]},
            {
                "type": "experience",
                "title": "KINH NGHIỆM LÀM VIỆC",
                "jobs": [
                    {
                        "company": "Công ty ABC",
                        "period": "01/2020 – 06/2024",
                        "role": "Trưởng phòng",
                        "meta": [],
                        "groups": [{"title": None, "bullets": ["Ra mắt sản phẩm ngày 15/06/2008 tại https://bravigo.vn/demo, hotline 028 3842 9999."]}],
                        "sub_roles": [],
                    }
                ],
            },
            {
                "type": "cards",
                "title": "Chứng chỉ",
                "cards": [{"title": "HubSpot", "items": ["https://appna2.hubspot.com/academy/cert"]}],
            },
        ],
    }
    assert checks.scan_pii(cv, keep_contact=False) == []

    # PDF text tương ứng (kể cả ký hiệu ◆ và ngắt trang có footer Light Human giữa mục DỰ ÁN) cũng sạch
    pdf_txt = (
        "HỒ SƠ ỨNG VIÊN\nNGUYEN VAN A\n◆ MỤC TIÊU NGHỀ NGHIỆP\nPhát triển thương hiệu.\n"
        "◆ KINH NGHIỆM LÀM VIỆC\nCông ty ABC\n15/06/2008 https://bravigo.vn/demo 028 3842 9999\n"
        "◆ DỰ ÁN\nTour Booking\nHồ sơ do Light Human giới thiệu · Trang 1/2\n"
        "https://github.com/user/ExamHocazBe.git\n"
        "◆ Chứng chỉ\nhttps://appna2.hubspot.com/academy/cert\n"
    )
    assert checks._scan_pdf_text_sections(pdf_txt, keep_contact=False) == []

    # Phần đầu trang hoặc email/ngữ cảnh sinh tường minh vẫn bị bắt khi keep_contact=False
    bad_cv = {
        **cv,
        "facts": [{"label": "Liên hệ", "value": "0901234567"}],
        "sections": [
            {
                "type": "experience",
                "title": "KINH NGHIỆM LÀM VIỆC",
                "jobs": [{"company": "ABC", "groups": [{"title": None, "bullets": ["Email: user@gmail.com, ngày sinh 15/06/1998"]}], "meta": [], "sub_roles": []}],
            }
        ],
    }
    kinds = {v["kind"] for v in checks.scan_pii(bad_cv, keep_contact=False)}
    assert kinds == {"Số điện thoại", "Email", "Ngày sinh đầy đủ"}


# Kiểm tra link dự án trong mục DỰ ÁN: luôn giữ dù keep_contact=False/True, và không bị trộn trùng vào Website đầu trang
def test_project_links_kept_and_not_duplicated_in_top_contacts():
    """Link trong mục DỰ ÁN luôn được giữ; khi keep_contact=True, Website đầu trang chỉ giữ link chính trên đầu CV."""
    from services.privacy import checks

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 50), "NGUYEN MINH DUC", fontname="hebo", fontsize=16)
    p.insert_text((42, 70), "Java Backend Developer", fontname="helv", fontsize=11)
    p.insert_text((42, 90), "0901234567  duc@example.com  https://github.com/minhduc03  09/05/2003", fontname="helv", fontsize=10)
    p.insert_text((42, 130), "MUC TIEU NGHE NGHIEP", fontname="hebo", fontsize=12)
    p.insert_text((42, 150), "Phat trien he thong Java Spring Boot.", fontname="helv", fontsize=10)
    p.insert_text((42, 190), "DU AN", fontname="hebo", fontsize=12)
    p.insert_text((42, 210), "Tour Booking Website", fontname="hebo", fontsize=10)
    p.insert_text((42, 226), "• Link Github:", fontname="helv", fontsize=10)
    p.insert_text((42, 242), "BackEnd: https://github.com/minhduc03/Travel-Be.git", fontname="helv", fontsize=10)
    p.insert_text((42, 258), "• Mo ta: He thong dat tour du lich.", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    # 1. Che contact (keep_contact=False): bỏ link đầu trang nhưng vẫn giữ link trong DỰ ÁN và không báo lỗi PII
    res_strip = extractor.RulesExtractor().extract(
        ext_base.SourceDoc(pdf_bytes, "proj_strip.pdf", "", "", keep_contact=False), None
    )
    proj_sec = next(s for s in res_strip.cv["sections"] if "DU AN" in s["title"].upper())
    assert "Travel-Be.git" in str(proj_sec)
    assert not any(f["label"] == "Website" for f in res_strip.cv["facts"])
    assert checks.scan_pii(res_strip.cv, keep_contact=False) == []

    # 2. Giữ contact (keep_contact=True): Website đầu trang chỉ có link chính, KHÔNG chứa Travel-Be.git
    res_keep = extractor.RulesExtractor().extract(
        ext_base.SourceDoc(pdf_bytes, "proj_keep.pdf", "", "", keep_contact=True), None
    )
    website_fact = next(f for f in res_keep.cv["facts"] if f["label"] == "Website")
    assert website_fact["value"] == "https://github.com/minhduc03"
    assert "Travel-Be.git" not in website_fact["value"]


# Kiểm tra tên trường đại học có dấu "-" bị ngắt 2 dòng không bị đảo vế trong mục Học vấn
def test_education_hyphenated_wrapped_school_name_not_split():
    """'Trường Đại học Ngoại Ngữ -' + 'Tin học Thành phố Hồ Chí Minh' giữ nguyên tên trường, không bị tách làm bằng cấp."""
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    lines = [
        pdf_text.Line("TRÌNH ĐỘ HỌC VẤN", [pdf_text.Span("TRÌNH ĐỘ HỌC VẤN", True, False)], 40, 40, 220, 56, 0, 13, -1),
        pdf_text.Line("Trường Đại học Ngoại Ngữ -", [pdf_text.Span("Trường Đại học Ngoại Ngữ -", True, False)], 40, 65, 230, 80, 0, 10, -1, left=40, right=400),
        pdf_text.Line("Tin học Thành phố Hồ Chí Minh", [pdf_text.Span("Tin học Thành phố Hồ Chí Minh", True, False)], 40, 82, 240, 97, 0, 10, -1, left=40, right=400),
        pdf_text.Line("Kinh doanh quốc tế", [pdf_text.Span("Kinh doanh quốc tế", False, False)], 40, 100, 180, 115, 0, 10, -1),
        pdf_text.Line("2022-2026", [pdf_text.Span("2022-2026", False, False)], 40, 118, 120, 133, 0, 10, -1),
        pdf_text.Line("GPA: 3.23/4.0", [pdf_text.Span("GPA: 3.23/4.0", False, False)], 40, 136, 130, 151, 0, 10, -1),
    ]
    _, raws = sections.split_sections(lines)
    edu_sec = content.build_section(raws[0], date(2026, 12, 8), set()).section
    assert len(edu_sec["education"]) == 1
    ed = edu_sec["education"][0]
    assert ed["title"] == "Kinh doanh quốc tế"
    assert ed["detail"] == "Trường Đại học Ngoại Ngữ - Tin học Thành phố Hồ Chí Minh"
    assert ed["period"] == "2022 – 2026"
    assert ed["note"] == "GPA: 3.23/4.0"


# Kiểm tra nới lỏng link, ngày tháng (không có ngữ cảnh ngày sinh) và SĐT trong các mục chuyên môn
def test_privacy_relaxes_links_dates_phones_in_work_sections():
    """Mục kinh nghiệm, dự án, học vấn, chứng chỉ được nới lỏng link/ngày/SĐT nhưng vẫn chặn email & đầu trang."""
    from services.privacy import checks

    cv = {
        "full_name": "NGUYEN VAN A",
        "target_title": "Marketing Manager",
        "facts": [{"label": "Khu vực", "value": "TP. Hồ Chí Minh"}],
        "sections": [
            {
                "type": "text",
                "title": "MỤC TIÊU NGHỀ NGHIỆP",
                "paragraphs": ["Phát triển hệ thống marketing tổng thể."],
            },
            {
                "type": "experience",
                "title": "KINH NGHIỆM LÀM VIỆC",
                "jobs": [
                    {
                        "company": "Công ty ABC",
                        "period": "01/2020 – 06/2025",
                        "role": "Trưởng phòng Marketing",
                        "meta": [],
                        "groups": [
                            {
                                "title": None,
                                "bullets": [
                                    "Triển khai website https://bravigo.vn/san-pham và hotline 0901234567.",
                                    "Tham gia dự án thành lập từ 15/06/2008.",
                                ],
                            }
                        ],
                        "sub_roles": [],
                    }
                ],
            },
            {
                "type": "cards",
                "title": "CHỨNG CHỈ",
                "cards": [
                    {"title": "HubSpot", "items": ["https://appna2.hubspot.com/academy/cert/1"]},
                ],
            },
        ],
    }

    assert checks.scan_pii(cv, keep_contact=False) == []

    # Nếu vẫn còn ngày sinh có ngữ cảnh tường minh hoặc email cá nhân -> vẫn bị chặn
    cv_with_leak = {
        **cv,
        "facts": [{"label": "Liên hệ", "value": "https://facebook.com/nguyenvana"}],
    }
    viols = checks.scan_pii(cv_with_leak, keep_contact=False)
    assert any(v["kind"] == "Đường link" for v in viols)

    # Kiểm tra quét văn bản PDF thành phẩm cũng đồng bộ quy tắc nới lỏng theo từng mục
    pdf_sample = (
        "NGUYEN VAN A\n"
        "MỤC TIÊU NGHỀ NGHIỆP\n"
        "Phát triển hệ thống marketing.\n"
        "KINH NGHIỆM LÀM VIỆC\n"
        "Triển khai https://bravigo.vn/san-pham và hotline 0901234567 ngày 15/06/2008.\n"
        "CHỨNG CHỈ\n"
        "https://appna2.hubspot.com/academy/cert/1\n"
    )
    assert checks._scan_pdf_text_sections(pdf_sample, keep_contact=False) == []
    assert checks._scan_pdf_text_sections("NGUYEN VAN A\nhttps://facebook.com/a\n" + pdf_sample, keep_contact=False) != []


# CV kiểu "cột nhãn": tiêu đề mục ở cột trái, nội dung bắt đầu CÙNG HÀNG ở cột phải -> đọc thành 'SUMMARY\t...'
def test_label_column_headings_on_same_row_as_content():
    """Mẫu JobsGO: nhãn SUMMARY/SKILLS/EXPERIENCE/EDUCATION bên trái, dòng nội dung đầu tiên nằm cùng hàng."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((180, 30), "+84900000000  an.nguyen@example.com  Ha Noi", fontname="helv", fontsize=8)
    p.insert_text((240, 80), "AN NGUYEN", fontname="helv", fontsize=16)

    p.insert_text((40, 120), "SUMMARY", fontname="hebo", fontsize=9)
    p.insert_text((145, 120), "Having worked across multiple roles, I am able to learn quickly and adapt.",
                  fontname="helv", fontsize=8)
    p.insert_text((145, 132), "I also have strong problem-solving skills.", fontname="helv", fontsize=8)

    p.insert_text((40, 160), "SKILLS", fontname="hebo", fontsize=9)
    p.insert_text((145, 160), "• Material Sourcing", fontname="helv", fontsize=8)
    p.insert_text((350, 160), "• Timeline Management", fontname="helv", fontsize=8)
    p.insert_text((145, 172), "• Sample Review", fontname="helv", fontsize=8)
    p.insert_text((350, 172), "• Supplier Communication", fontname="helv", fontsize=8)

    p.insert_text((40, 200), "EXPERIENCE", fontname="hebo", fontsize=9)
    p.insert_text((145, 200), "PLANNING STAFF AT ALPHA CO., LTD", fontname="hebo", fontsize=9)
    p.insert_text((145, 212), "Oct 2019 - Mar 2021", fontname="hebo", fontsize=8)
    p.insert_text((145, 226), "• Work directly with suppliers", fontname="helv", fontsize=9)
    p.insert_text((145, 238), "• Solve production issues", fontname="helv", fontsize=9)
    p.insert_text((145, 256), "DEVELOPER AT BETA INDUSTRIAL CO.LTD", fontname="hebo", fontsize=9)
    p.insert_text((145, 268), "Jun 2022 - Mar 2026", fontname="hebo", fontsize=8)
    p.insert_text((145, 282), "• Check consumption and cost.", fontname="helv", fontsize=9)

    p.insert_text((40, 310), "EDUCATION", fontname="hebo", fontsize=9)
    p.insert_text((145, 310), "GAMMA TECHNOLOGY UNIVERSITY", fontname="hebo", fontsize=9)
    p.insert_text((145, 322), "Bien Hoa, Sep 2015 - Oct 2019", fontname="hebo", fontsize=8)
    p.insert_text((145, 334), "BA in Business Administration", fontname="helv", fontsize=8)

    p.insert_text((40, 362), "LANGUAGES", fontname="hebo", fontsize=9)
    p.insert_text((145, 362), "English: Intermediate", fontname="helv", fontsize=8)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "label_col.pdf"), None)
    cv = res.cv
    by_type = {}
    for s in cv["sections"]:
        by_type.setdefault(s["type"], s)

    assert cv["full_name"] == "An Nguyen"
    assert "experience" in by_type and "education" in by_type
    jobs = by_type["experience"]["jobs"]
    assert len(jobs) == 2
    assert jobs[0]["company"] == "ALPHA CO., LTD" and jobs[0]["period"] == "Oct 2019 – Mar 2021"
    assert "Work directly with suppliers" in jobs[0]["groups"][0]["bullets"]
    edu = by_type["education"]["education"]
    assert len(edu) == 1                                  # dòng "Bien Hoa, <thời gian>" không mở văn bằng mới
    assert edu[0]["title"] == "BA in Business Administration"
    assert "GAMMA TECHNOLOGY UNIVERSITY" in edu[0]["detail"] and edu[0]["period"] == "Sep 2015 – Oct 2019"
    assert "Having worked across multiple roles" in by_type["text"]["paragraphs"][0]
    skills = next(s for s in cv["sections"] if s["title"] == "SKILLS")
    assert skills["type"] == "tags"                       # lưới gạch đầu dòng 2 cột, không phải bảng "Nhãn | Nội dung"
    assert skills["tags"] == ["Material Sourcing", "Timeline Management", "Sample Review", "Supplier Communication"]


# Tên công ty sát lề phải là ngày ("Cong ty Tinasoft<Tab>06/2024 - 01/2025"): chữ cuối tên không thành tiền tố "T" của
# ngày; dòng cuối không dấu đầu dòng của công việc trên (cách dòng trên 4pt, cách tiêu đề dưới 15pt) không bị lấy làm
# chức danh của công việc dưới
def test_company_tail_letter_and_last_line_of_previous_job():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 50), "NGUYEN VAN KIEM", fontname="hebo", fontsize=18)
    p.insert_text((42, 70), "Backend Developer", fontname="helv", fontsize=11)
    p.insert_text((42, 110), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=12)
    y = 135
    p.insert_text((42, y), "Cong ty Alpha VN", fontname="helv", fontsize=10)
    p.insert_text((480, y), "02/2025 - 10/2025", fontname="helv", fontsize=10)
    p.insert_text((42, y + 22), "Backend Java Developer", fontname="helv", fontsize=10)
    p.insert_text((50, y + 40), "• Xay dung RESTful API cho module khach hang", fontname="helv", fontsize=10)
    p.insert_text((42, y + 55), "Viet tai lieu API bang Swagger", fontname="helv", fontsize=10)
    p.insert_text((42, y + 70), "Phoi hop voi frontend de tich hop API", fontname="helv", fontsize=10)
    y += 96
    p.insert_text((42, y), "Cong ty co phan Tinasoft", fontname="helv", fontsize=10)
    p.insert_text((480, y), "06/2024 - 01/2025", fontname="helv", fontsize=10)
    p.insert_text((42, y + 22), "Fresher Backend Java Developer", fontname="helv", fontsize=10)
    p.insert_text((50, y + 40), "• Phat trien he thong ERP bang Java Spring Boot", fontname="helv", fontsize=10)
    y += 70
    p.insert_text((42, y), "Trung tam eEdu - VNPT-IT", fontname="helv", fontsize=10)
    p.insert_text((480, y), "02/2024 - 05/2024", fontname="helv", fontsize=10)
    p.insert_text((42, y + 22), "Intern Web Developer", fontname="helv", fontsize=10)
    p.insert_text((50, y + 40), "• Xay dung giao dien web bang Vue.js", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "cv.pdf", "", "", keep_contact=False), None).cv
    jobs = next(s for s in cv["sections"] if s["type"] == "experience")["jobs"]
    assert [j["company"] for j in jobs] == ["Cong ty Alpha VN", "Cong ty co phan Tinasoft", "Trung tam eEdu - VNPT-IT"]
    assert [j["period"] for j in jobs] == ["02/2025 – 10/2025", "06/2024 – 01/2025", "02/2024 – 05/2024"]
    assert jobs[1]["role"] == "Fresher Backend Java Developer"
    alpha = [b for g in jobs[0]["groups"] for b in g["bullets"]]
    assert alpha[-1] == "Phoi hop voi frontend de tich hop API"


# "Giới thiệu" và "Mục tiêu nghề nghiệp" là 2 mục riêng (tên chuẩn cố định), không gộp đoạn văn vào gạch đầu dòng
def test_summary_and_objective_stay_separate():
    from services.pdf import labels
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((40, 60), "TRAN VAN TEST", fontname="hebo", fontsize=24)
    p.insert_text((40, 85), "Business Student", fontname="helv", fontsize=12)
    # Một cột: mục tiêu (gạch đầu dòng) đứng trước giới thiệu (đoạn văn) -> hồ sơ xếp Giới thiệu trước, không gộp
    p.insert_text((40, 160), "CAREER OBJECTIVE", fontname="hebo", fontsize=13)
    p.insert_text((40, 185), "- Learn and gain practical working experience.", fontname="helv", fontsize=10)
    p.insert_text((40, 203), "- Grow with the company for the long term.", fontname="helv", fontsize=10)
    p.insert_text((40, 250), "ABOUT ME", fontname="hebo", fontsize=13)
    p.insert_text((40, 275), "A first-year business student who enjoys teamwork and communication.", fontname="helv",
                  fontsize=10)
    p.insert_text((40, 330), "EDUCATION", fontname="hebo", fontsize=13)
    p.insert_text((40, 355), "Hanoi University   2025 - Present", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "two_intro.pdf", "", "", keep_contact=False),
                                            None).cv
    titles = [s["title"] for s in cv["sections"]]
    assert titles[:2] == ["SUMMARY", "CAREER OBJECTIVE"]
    summary, objective = cv["sections"][0], cv["sections"][1]
    assert "teamwork" in " ".join(summary.get("paragraphs") or summary.get("bullets") or [])
    objective_text = " ".join(objective.get("bullets") or objective.get("paragraphs") or [])
    assert "practical working experience" in objective_text and "teamwork" not in objective_text

    assert labels.translate_title("GIỚI THIỆU", "vi") == "GIỚI THIỆU BẢN THÂN"
    assert labels.translate_title("Mục tiêu trong công việc", "en") == "Career Objective"
    assert labels.translate_title("About me", "vi") == "Giới thiệu bản thân"


# CV Canva dạng cột mốc: ngày tháng xếp dọc ở cột hẹp bên trái nội dung công việc, tiêu đề chữ giãn cách
# ("Co n g V iec"), "Ky n a n g", chấm đầu dòng vẽ riêng có dòng xuống thụt lề treo, chức danh in đậm xuống dòng
def test_canva_timeline_dates_spaced_headings_and_hanging_bullets():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Chữ giãn cách: mỗi mảnh một lần chèn, cách nhau rộng hơn khoảng chữ bình thường
    def spaced(x, y, pieces, size):
        for piece in pieces:
            p.insert_text((x, y), piece, fontname="hebo", fontsize=size)
            x += fitz.get_text_length(piece, fontname="hebo", fontsize=size) + size * 0.3

    # Dòng có chấm đầu dòng vẽ bằng hình tròn (không phải ký tự)
    def dot_line(x, y, text, bold=False):
        p.draw_circle((x - 9, y - 3.5), 2, color=(0, 0, 0), fill=(0, 0, 0))
        p.insert_text((x, y), text, fontname="hebo" if bold else "helv", fontsize=12)

    spaced(25, 350, ["Hoc", "Van"], 20)
    p.insert_text((27, 390), "DAI HOC KINH TE TP. HCM", fontname="hebo", fontsize=13)
    p.insert_text((28, 410), "(2021 - 2025)", fontname="helv", fontsize=12)
    spaced(26, 540, ["Ky", "n", "a", "n", "g"], 20)
    dot_line(47, 575, "Tieng Anh: IELTS 5.5.")
    dot_line(47, 597, "Tin hoc van phong: MS Word;")
    p.insert_text((47, 619), "MS Excel; MS Powerpoint", fontname="helv", fontsize=12)
    p.insert_text((47, 641), "(Passed IC3).", fontname="helv", fontsize=12)
    dot_line(47, 663, "Tieng Han: So cap.")

    p.insert_text((262, 80), "NGUYEN THI MAI", fontname="hebo", fontsize=24)
    p.insert_text((296, 140), "mai.test@example.com", fontname="helv", fontsize=14)
    spaced(297, 350, ["Co", "n", "g", "V", "iec"], 23)
    p.insert_text((337, 400), "Le tan Rosa spa", fontname="hebo", fontsize=15)
    for y, piece in ((420, "Thang 8"), (437, "2025 -"), (454, "Thang 11"), (471, "2025")):
        p.insert_text((259, y), piece, fontname="helv", fontsize=10)
    p.insert_text((337, 427), "Trach nhiem chinh:", fontname="hebo", fontsize=10)
    p.insert_text((354, 444), "Tiep don va cham soc khach hang", fontname="helv", fontsize=10)
    p.insert_text((354, 461), "Ho tro tu van dich vu cho khach hang", fontname="helv", fontsize=10)
    p.insert_text((341, 672), "THU NGAN KS TAN SON", fontname="hebo", fontsize=15)
    p.insert_text((341, 696), "NHAT", fontname="hebo", fontsize=15)
    for y, piece in ((702, "Thang 7"), (722, "2026 -"), (742, "D a u"), (762, "Thang 9"), (782, "2026")):
        p.insert_text((246, y), piece, fontname="helv", fontsize=12)
    p.insert_text((338, 720), "Trach nhiem chinh:", fontname="hebo", fontsize=10)
    p.insert_text((356, 738), "Doi soat giao dich chuyen khoan va the", fontname="helv", fontsize=10)
    p.insert_text((356, 756), "Xuat hoa don VAT cho khach", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva.pdf"), None).cv
    by_type = {s["type"]: s for s in cv["sections"]}
    exp = by_type["experience"]
    assert exp["title"] == "Cong Viec"
    jobs = exp["jobs"]
    assert len(jobs) == 2
    assert jobs[0]["period"] == "Thang 8 2025 – Thang 11 2025"
    assert (jobs[0]["role"], jobs[0]["company"]) == ("Le tan", "Rosa spa")
    assert jobs[0]["groups"][0]["bullets"][0] == "Tiep don va cham soc khach hang"
    assert jobs[1]["period"] == "Thang 7 2026 – Dau Thang 9 2026"
    assert (jobs[1]["role"], jobs[1]["company"]) == ("THU NGAN", "KS TAN SON NHAT")
    assert by_type["education"]["education"][0]["period"] == "2021 – 2025"
    skills = next(s for s in cv["sections"] if s["title"] == "Ky nang")
    items = skills.get("bullets") or skills.get("tags")
    assert any("MS Word; MS Excel; MS Powerpoint (Passed IC3)." in t for t in items)
    assert not any(t.startswith(("MS Excel", "(Passed")) for t in items)


# CV Canva giãn chữ đều (~5% cỡ chữ) cả trong đoạn văn: không chèn dấu cách giữa từng chữ; đoạn mục tiêu có "TP.HCM,"
# không bị coi là địa chỉ; tên công ty dài có " - " không bị hạ thành vai trò phụ; tiêu đề hoạt động xuống 2 dòng;
# sinh viên năm cuối không được lập ô "Trình độ học vấn: Cử nhân"
def test_canva_letter_tracking_prose_objective_long_company_and_student_degree():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Chèn từng chữ với khoảng giãn đều như Canva
    def tracked(x, y, text, size=11, font="helv", track=0.55):
        for ch in text:
            p.insert_text((x, y), ch, fontname=font, fontsize=size)
            x += fitz.get_text_length(ch, fontname=font, fontsize=size) + track

    # Dòng có chấm đầu dòng vẽ bằng hình tròn
    def dot(x, y, text):
        p.draw_circle((x - 8, y - 3.5), 1.8, color=(0, 0, 0), fill=(0, 0, 0))
        p.insert_text((x, y), text, fontname="helv", fontsize=10)

    p.insert_text((40, 60), "TRAN THI LAN", fontname="hebo", fontsize=24)
    p.insert_text((40, 110), "lan.test@example.com", fontname="helv", fontsize=10)
    tracked(40, 150, "MUC TIEU NGHE NGHIEP", 13, "hebo")
    tracked(40, 172, "La sinh vien nam cuoi nganh du lich tai TP.HCM, mong muon duoc lam viec")
    tracked(40, 188, "trong moi truong nang dong de phat trien ky nang chuyen mon va hoc hoi them.")
    tracked(40, 230, "KINH NGHIEM LAM VIEC", 13, "hebo")
    p.insert_text((40, 252), "Thang 6/2025 - Thang 8/2025", fontname="hebo", fontsize=11)
    p.insert_text((40, 270), "Cong ty Co phan Su kien Va Du lich META", fontname="hebo", fontsize=10)
    p.insert_text((40, 286), "Thuc tap sinh - Bo phan kinh doanh", fontname="helv", fontsize=10)
    dot(60, 302, "Tim hieu san pham va chuong trinh tour du lich.")
    p.insert_text((40, 326), "Thang 9/2025 - Thang 12/2025", fontname="hebo", fontsize=11)
    p.insert_text((40, 344), "Cong ty Co Phan Phat trien Dich vu - Du lich Binh An", fontname="hebo", fontsize=10)
    p.insert_text((40, 360), "Thuc tap sinh - Bo phan Marketing", fontname="helv", fontsize=10)
    dot(60, 376, "Viet noi dung bai dang cho fanpage cong ty.")
    tracked(40, 410, "HOAT DONG HOC TAP VA", 13, "hebo")
    tracked(40, 428, "THUC HANH CHUYEN NGANH", 13, "hebo")
    p.insert_text((40, 450), "- Tham gia du an khao sat diem den du lich cua khoa.", fontname="helv", fontsize=10)
    tracked(40, 490, "HOC VAN", 13, "hebo")
    p.insert_text((40, 512), "Truong Dai hoc Cong nghiep TP.HCM", fontname="hebo", fontsize=10)
    p.insert_text((40, 528), "Chuyen nganh: Quan tri du lich - Trinh do: Sinh vien nam cuoi", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva_tracking.pdf"), None).cv
    objective = cv["sections"][0]
    assert " ".join(objective.get("paragraphs") or objective.get("bullets") or []) == (
        "La sinh vien nam cuoi nganh du lich tai TP.HCM, mong muon duoc lam viec "
        "trong moi truong nang dong de phat trien ky nang chuyen mon va hoc hoi them.")
    by_type = {s["type"]: s for s in cv["sections"]}
    jobs = by_type["experience"]["jobs"]
    assert [(j["company"], j["role"]) for j in jobs] == [
        ("Cong ty Co phan Su kien Va Du lich META", "Thuc tap sinh - Bo phan kinh doanh"),
        ("Cong ty Co Phan Phat trien Dich vu - Du lich Binh An", "Thuc tap sinh - Bo phan Marketing"),
    ]
    assert all(not j.get("sub_roles") for j in jobs)
    activities = next(s for s in cv["sections"] if s["title"] == "HOAT DONG HOC TAP VA THUC HANH CHUYEN NGANH")
    assert activities["bullets"] == ["Tham gia du an khao sat diem den du lich cua khoa."]
    assert not any(s["label"] in ("Education", "Trình độ học vấn") for s in cv["stats"])


# Bóc đơn giản: mục Kinh nghiệm tách không chắc (rơi chữ, vai trò con không tên, tên công ty lẫn trong gạch đầu dòng)
# thì giữ nguyên các dòng như CV gốc; kết quả tách bình thường thì không bị hạ
def test_experience_simple_mode_when_split_is_unreliable():
    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.content.items import Item

    lines = ["Thang 6/2025 - Thang 8/2025", "Cong ty Co phan Su kien META", "Thuc tap sinh kinh doanh",
             "Tim hieu san pham va chuong trinh tour du lich.", "Thang 9/2025 - Thang 12/2025",
             "Cong ty Co Phan Du lich Binh An", "Thuc tap sinh Marketing", "Viet noi dung bai dang cho fanpage."]
    items = [Item(t, t) for t in lines]
    good = [
        {"company": "Cong ty Co phan Su kien META", "period": "Thang 6/2025 – Thang 8/2025",
         "role": "Thuc tap sinh kinh doanh", "groups": [{"bullets": [lines[3]]}]},
        {"company": "Cong ty Co Phan Du lich Binh An", "period": "Thang 9/2025 – Thang 12/2025",
         "role": "Thuc tap sinh Marketing", "groups": [{"bullets": [lines[7]]}]},
    ]
    assert content._experience_unreliable(good, items) == ""
    # Việc chỉ ghi vị trí, không có tên công ty (việc tự do, CV sinh viên) vẫn là tách đúng
    solo = ["Feb 2026 - Present | Kitchen Crew", "Ensured accuracy and quality in daily operations.",
            "2023-2025 | Freelance English Tutor", "Managed appointments and client schedules."]
    solo_jobs = [{"company": "", "period": "Feb 2026 – Present", "role": "Kitchen Crew", "groups": [{"bullets": [solo[1]]}]},
                 {"company": "", "period": "2023 – 2025", "role": "Freelance English Tutor",
                  "groups": [{"bullets": [solo[3]]}]}]
    assert content._experience_unreliable(solo_jobs, [Item(t, t) for t in solo]) == ""
    swallowed = [{**good[0], "sub_roles": [{"name": "", "period": good[1]["period"],
                                            "groups": [{"bullets": lines[5:]}]}]}]
    assert "vai trò con không tên" in content._experience_unreliable(swallowed, items)
    company_in_bullets = [{**good[0], "groups": [{"bullets": [lines[3], *lines[5:]]}]}]
    assert "tên công ty" in content._experience_unreliable(company_in_bullets, items)
    dropped = [good[0]]
    assert "chưa xếp được" in content._experience_unreliable(dropped, items)
    # Câu mô tả có dấu chấm cuối mở đầu bằng "Cong ty" không phải tên công ty bị rơi
    assert not content._starts_with_company("Cong ty to chuc su kien cuoi nam cho 200 khach.", ["cong ty"])


# Ô số liệu: chứng chỉ trùng tên bậc học ("Scrum Master", "Intermediate", "Doctor of Pharmacy online") không lập ô
# "Trình độ học vấn"; bệnh viện, trung tâm, công ty viễn thông vẫn được đếm là doanh nghiệp (chỉ bỏ trường học)
def test_degree_stat_ignores_certificates_and_company_count_keeps_hospitals():
    from datetime import date

    from services.extraction.rules import analysis
    def edu(*titles):
        return {"sections": [{"type": "education",
                              "education": [{"title": t, "detail": None, "period": None} for t in titles]}]}

    for cert in ("Professional Scrum Master (PSM I)", "Tieng Anh trinh do Intermediate",
                 "Chung chi Doctor of Pharmacy online", "AWS Certified Solutions Architect - Associate",
                 "Chung chi Machine Learning - Stanford University"):
        assert analysis.highest_degree(edu(cert)) is None, cert
    assert analysis.highest_degree(edu("Thac si Quan tri Kinh doanh")) == "Thạc sĩ"
    assert analysis.highest_degree(edu("Master of Business Administration"), "en") == "Master"
    assert analysis.highest_degree(edu("Cu nhan Ke toan", "Chung chi IELTS 7.0")) == "Cử nhân"

    jobs = [{"company": c, "role": "Nhan vien", "_range": ((y, 1), (y + 1, 12))} for c, y in (
        ("Benh vien Da khoa X", 2018), ("Trung tam Anh ngu Y", 2020),
        ("Cong ty Vien thong Z", 2022), ("Truong Dai hoc W", 2024))]
    cv = {"language": "vi", "sections": [{"type": "experience", "title": "Kinh nghiem", "jobs": jobs}]}
    stats, _ = analysis.build_stats(cv, date(2026, 12, 17), "vi")
    assert {"value": "3", "label": "Doanh nghiệp đã làm việc", "source": "generated"} in stats


# Định dạng do nhân viên đánh dấu trong ô soạn thảo: **đậm**, *nghiêng*, ++gạch chân++ ra thẻ đúng trên PDF; "C++",
# "5*" và thẻ HTML gõ tay không bị hiểu nhầm; dịch máy nhận chữ đã bỏ dấu
def test_rich_text_marks_render_and_strip():
    from infra.text_utils import strip_marks
    from services.pdf.render import bold_filter

    html = str(bold_filter("**Đậm** và *nghiêng* và ++gạch++, ***cả hai***"))
    assert html == ('<span class="k">Đậm</span> và <span class="i">nghiêng</span> và <span class="u">gạch</span>, '
                    '<span class="k"><span class="i">cả hai</span></span>')
    assert str(bold_filter("Lập trình C++ và C#, khách sạn 5* <b>")) == "Lập trình C++ và C#, khách sạn 5* &lt;b&gt;"
    assert strip_marks("**Nhãn:** *nội dung* ++chính++ C++") == "Nhãn: nội dung chính C++"


# Tiêu đề chữ giãn cách đọc từ ảnh: biểu tượng mũ tốt nghiệp dính thành chữ "F", chữ "O" thành số "0" -> vẫn là mục
# Học vấn và hiện đúng tên; số đứng riêng trước tiêu đề ("GPA: 3.3/4" + "Kỹ n ă n g" bị ghép nhầm) thì không bỏ
def test_ocr_spaced_heading_with_icon_letter_and_zero():
    from infra.text_utils import collapse_letter_spacing
    from services.extraction.rules.common import rulebook
    for raw in ("FE D U C ATI 0 N", "E D U C A T I 0 N"):
        text = collapse_letter_spacing(raw)
        assert rulebook.match_heading(text)[0] == "education"
        assert rulebook.respace_heading(text) == "EDUCATION"
    for raw in ("4 Kỹ n ă n g", "GPA: 3.3/4 Kỹ n ă n g", "X S K I L L S"):
        assert rulebook.match_heading(collapse_letter_spacing(raw)) is None


# Học vấn "ngày trước, nội dung sau": tên trường xuống dòng sau từ nối "and" được nối liền; gạch đầu dòng dưới văn bằng
# có dòng đầu không gạch là thành tích (ghi chú) của văn bằng đó, không phải văn bằng mới
def test_education_date_first_wrapped_school_and_bullet_awards():
    from datetime import date

    from services.extraction.rules.content.education import build_education
    from services.extraction.rules.content.items import Item
    from services.extraction.rules.reading.lines import Line
    from services.extraction.rules.structure.sections import RawSection

    def item(text, bullet=False):
        return Item(text, text, [Line(text)], bullet)

    items = [item("2024 - Present"), item("2nd Year"), item("Saigon College of Medicine and"), item("Pharmacy"),
             item("2021 - 2024"), item("Graduated"), item("Thanh Loc High School"),
             item("First place - English competition 11 (2022)", True), item("Art club member", True)]
    raw = RawSection("EDUCATION", "education", "education", "en")
    got = build_education(raw, items, date(2026, 12, 17)).section["education"]
    assert [(e["title"], e["detail"], e["period"], e["note"]) for e in got] == [
        ("2nd Year", "Saigon College of Medicine and Pharmacy", "2024 – Present", None),
        ("Graduated", "Thanh Loc High School", "2021 – 2024", "First place - English competition 11 (2022); Art club member"),
    ]


# Mục kỹ năng có nhóm con: tiêu đề phụ khác kiểu chữ ("KỸ NĂNG MỀM") và dòng thường là tên loại kỹ năng
# ("kỹ năng chuyên môn") thành tên thẻ; dòng "…:" ngay sau tên nhóm (OCR đọc "." thành ":") là ý của nhóm đó;
# nhóm để trống ("kĩ năng phần mềm") bị bỏ
def test_skill_subgroups_become_cards():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, size=10, bold=False):
        return pdf_text.Line(text, [pdf_text.Span(text, bold, False)], 40, y, 40 + 6 * len(text), y + size + 2, 0,
                             size, -1, left=40, right=400)

    lines = [ln("KỸ NĂNG", 40, 14, True), ln("kĩ năng phần mềm", 54), ln("KỸ NĂNG MỀM", 62, 10, True),
             ln("Giao tiếp tốt.", 76),
             ln("Làm việc nhóm.", 90), ln("kỹ năng chuyên môn", 108), ln("Đọc bản vẽ kỹ thuật:", 122),
             ln("Đo kiểm sản phẩm.", 136), ln("HỌC VẤN", 170, 14, True), ln("Cao đẳng Kỹ thuật", 192),
             ln("2023 - 2026", 206)]
    _, raws = sections.split_sections(lines)
    assert [r.key for r in raws] == ["skills", "education"]
    sec = content.build_section(raws[0], date(2026, 12, 18), set()).section
    assert sec["type"] == "cards"
    assert [(c["title"], c["items"]) for c in sec["cards"]] == [
        ("KỸ NĂNG MỀM", ["Giao tiếp tốt.", "Làm việc nhóm."]),
        ("kỹ năng chuyên môn", ["Đọc bản vẽ kỹ thuật", "Đo kiểm sản phẩm."]),
    ]


# Đuôi ngắn toàn chữ HOA của gạch đầu dòng ("… phục vụ gia công" / "CNC.") có khung OCR thấp hơn -> vẫn nối,
# kể cả trong danh sách kỹ năng (nơi dòng mới viết HOA thường là ý mới)
def test_short_caps_tail_joins_bullet():
    from services.extraction.rules.content.items import logical_items

    def ln(text, y, size, x0=225, x1=566, bullet=False):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y, x1, y + size, 0, size, 1,
                             bullet=bullet, left=219, right=577)

    lines = [ln("Đọc bản vẽ: hiểu kích thước và yêu cầu gia công.", 100, 7.5, bullet=True),
             ln("CAD/CAM: có kiến thức về phần mềm phục vụ gia công", 114, 7.1, bullet=True),
             ln("CNC.", 128.2, 5.8, x0=232, x1=250), ln("Tác phong: cẩn thận.", 140, 7.5, bullet=True)]
    for join_upper in (True, False):
        got = [it.plain for it in logical_items(lines, join_upper=join_upper)]
        assert got[1] == "CAD/CAM: có kiến thức về phần mềm phục vụ gia công CNC.", join_upper
        assert len(got) == 3


# Câu bị ngắt ngay trước năm ("... trưởng nhóm từ năm" / "2019") vẫn là một ý; mốc đứng riêng sau chức danh dài vẫn tách
def test_year_wrapped_out_of_sentence_stays_in_sentence():
    from services.extraction.rules.content.items import logical_items

    # Một dòng thường trong cột rộng 50..550
    def ln(text, y, x1):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], 50, y, x1, y + 10, 0, 10, 0, left=50, right=550)

    got = logical_items([ln("Phụ trách nhóm kinh doanh khu vực miền Nam và làm trưởng nhóm từ năm", 100, 545), ln("2019", 112, 75)])
    assert len(got) == 1 and got[0].plain.endswith("từ năm 2019")
    got = logical_items([ln("Trưởng nhóm kinh doanh khu vực miền Nam và các tỉnh Tây Nguyên", 100, 545), ln("12/2021", 112, 90)])
    assert len(got) == 2


# OCR: tháng hai chữ số không hợp lệ do nét thừa ("21/2026") bỏ chữ số đầu; ngày đủ "20/10/2025" giữ nguyên
def test_ocr_fix_invalid_two_digit_month():
    assert ocr._fix_date_token("21/2026-3/2026") == "1/2026-3/2026"
    assert ocr._fix_date_token("13/2024") == "3/2024"
    assert ocr._fix_date_token("12/2024") == "12/2024"
    assert ocr._fix_date_token("20/10/2025") == "20/10/2025"
    assert ocr._fix_date_token("10/2025") == "10/2025"


# OCR: dải đầu trang màu trung bình (chữ trắng) chạm thanh bên tối vẫn được nhận là mảng nền cần đảo màu
def test_mid_tone_header_band_next_to_dark_sidebar():
    import cv2
    import numpy as np

    gray = np.full((2200, 1600), 235, np.uint8)
    gray[:, :530] = 40                        # thanh bên tối cả chiều cao
    gray[70:320, :1060] = 140                 # dải đầu trang xanh xám đè lên thanh bên
    cv2.putText(gray, "NGUYEN VAN A", (60, 200), cv2.FONT_HERSHEY_SIMPLEX, 3, 250, 6)
    boxes = ocr._dark_panels(gray)
    assert any(x0 <= 60 and y0 <= 140 and x1 >= 700 and y1 >= 200 and y1 < 600 for x0, y0, x1, y1 in boxes)


# Ô ngày canh phải chữ nhỏ hơn, canh theo đỉnh tiêu đề công việc (OCR: tâm lệch ~6pt) vẫn ghép cùng hàng "tên\tngày"
def test_top_aligned_date_cell_joins_title_row():
    def ln(text, x0, y0, x1, y1, size):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y0, x1, y1, 0, size, 1)

    rows = pdf_text._merge_same_row([
        ln("tại khu vực sản xuất.", 263.6, 607.8, 354.6, 617.8, 6.8),
        ln("4/2023-8/2023", 489.7, 621.9, 564.7, 630.1, 7.1),
        ln("Kinh doanh quần áo nhỏ lẻ", 243.6, 625.6, 388.7, 637.9, 8.2),
    ])
    assert [r.text for r in rows] == ["tại khu vực sản xuất.", "Kinh doanh quần áo nhỏ lẻ\t4/2023-8/2023"]


# Tên trường viết HOA xuống dòng ngay sau loại trường ("TRƯỜNG CAO ĐẲNG" / "KINH TẾ ĐỐI NGOẠI") -> một tên trường
def test_school_name_wrapped_after_school_type():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, size=10, bold=False):
        return pdf_text.Line(text, [pdf_text.Span(text, bold, False)], 40, y, 40 + 6 * len(text), y + size + 2, 0,
                             size, -1, left=40, right=400)

    lines = [ln("HỌC VẤN", 40, 14, True), ln("2024-2027", 62), ln("TRƯỜNG CAO ĐẲNG", 80),
             ln("KINH TẾ ĐỐI NGOẠI", 96), ln("Khoá 28 chuyên ngành Thu Mua", 116)]
    _, raws = sections.split_sections(lines)
    sec = content.build_section(raws[0], date(2026, 12, 18), set()).section
    assert [(e["title"], e["detail"], e["period"]) for e in sec["education"]] == [
        ("TRƯỜNG CAO ĐẲNG KINH TẾ ĐỐI NGOẠI", "Khoá 28 chuyên ngành Thu Mua", "2024 – 2027")]


# "… | since 2025" cuối dòng = từ mốc đó đến nay; "từ 2020" giữa câu thì không phải mốc làm việc
def test_since_year_is_open_period():
    from datetime import date

    from services.extraction.rules.common import dates
    today = date(2026, 12, 18)
    p = dates.find_period("Internship Delegations | since 2025", today)
    assert (p.text, p.start, p.end, p.present) == ("2025 – Present", (2025, 1), None, True)
    assert dates.find_period("Công ty A\ttừ 03/2024", today).text == "03/2024 – Nay"
    assert dates.find_period("tăng doanh thu từ 2020.", today) is None
    assert dates.find_period("Từ 03/2024 công tác", today) is None


# Ảnh OCR (không có chữ đậm): tiêu đề công việc xếp 2–3 dòng sát nhau trên dòng có ngày, "Role at Company" xuống dòng,
# tên đơn vị tách hai dòng quanh dấu " - "; thẻ kỹ năng không nhận chấm đầu dòng lẻ
def test_stacked_job_titles_without_bold():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, x=260, size=7.0, bullet=False):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x, y, x + 5 * len(text), y + size + 2, 0,
                             size, 1, bullet=bullet, left=255, right=580)

    lines = [ln("EXPERIENCE", 240, size=11),
             ln("Tour Guide and Tour Leader at XO tours- Voted 1 of the", 271),
             ln("Top 9 food tours in the world by Forbes | 10/2024-2026", 283.5),
             ln("Delivered high-quality customer experiences.", 309, x=280, bullet=True),
             ln("International Program Coordinator - Canadian", 340),
             ln("Internship Delegations | since 2025", 353),
             ln("Served as a key point of contact for students.", 379, x=280, bullet=True),
             ln("Facilitated cross-cultural communication.", 392, x=280, bullet=True),
             ln("English Teacher & Tutor:", 426),
             ln("International and Public School", 440),
             ln("Students | 2023-2024", 453),
             ln("Contributed to curriculum design.", 487, x=280, bullet=True),
             ln("EXPERTISE", 520, size=11), ln("Creativity", 545, x=270), ln("•", 558, x=300),
             ln("Negotiation", 566, x=270)]
    _, raws = sections.split_sections(lines)
    today = date(2026, 12, 18)
    jobs = content.build_section(raws[0], today, set()).section["jobs"]
    assert [(j["company"], j["role"], j["period"], sum(len(g["bullets"]) for g in j["groups"])) for j in jobs] == [
        ("XO tours- Voted 1 of the Top 9 food tours in the world by Forbes", "Tour Guide and Tour Leader",
         "10/2024 – 2026", 1),
        ("Canadian Internship Delegations", "International Program Coordinator", "2025 – Present", 2),
        ("International and Public School Students", "English Teacher & Tutor", "2023 – 2024", 1),
    ]
    assert content.build_section(raws[1], today, set()).section["tags"] == ["Creativity", "Negotiation"]


# Dải tiêu đề tối hẹp (đọc riêng) sau khi đảo màu còn nền xám + mép đen: nhị phân hoá thì Tesseract mới đọc ra chữ
def test_binarize_banner_crop():
    import numpy as np
    from PIL import Image

    band = np.full((60, 500), 165, np.uint8)
    band[:, :4] = band[:, -4:] = 0
    band[20:40, 200:300] = 10
    out = np.asarray(ocr._binarize(Image.fromarray(band)))
    assert out[5, 100] == 255 and out[30, 250] == 0


# Học vấn "tên trường / ngành / năm" nhiều mục liền nhau: dòng chữ sau dòng chỉ-có-ngày mở mục mới;
# người tham chiếu xếp 2 cột cạnh nhau tách thành 2 người
def test_content_led_education_and_two_column_references():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, x=40, size=8.0, x1=None):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x, y, x1 or x + 5 * len(text), y + size + 2, 0,
                             size, -1, left=40, right=400)

    lines = [ln("EDUCATION", 370, size=11), ln("Van Ngoc High School", 395), ln("Main", 411), ln("2017-2019", 426),
             ln("Holmesglen Institute", 450), ln("2020-2021", 465), ln("Hilton Academy", 484), ln("2020-2023", 497),
             ln("REFERENCES", 700, size=11), ln("Anil Upreti\tMaki Kubozono", 735, x1=330),
             ln("Oriental Teahouse. / head chef\tRoots Plant-Based cafe./ Manager", 750, x1=390)]
    _, raws = sections.split_sections(lines)
    today = date(2026, 12, 18)
    edu = content.build_section(raws[0], today, set()).section["education"]
    assert [(e["title"], e["detail"], e["period"]) for e in edu] == [
        ("Main", "Van Ngoc High School", "2017 – 2019"), ("Holmesglen Institute", None, "2020 – 2021"),
        ("Hilton Academy", None, "2020 – 2023")]
    refs = content.build_section(raws[1], today, set()).section["references"]
    assert [(r["name"], r["title"]) for r in refs] == [
        ("Anil Upreti", "Oriental Teahouse. / head chef"), ("Maki Kubozono", "Roots Plant-Based cafe./ Manager")]


# Dòng neo "Công ty  Tháng – Tháng" bị gộp với dòng chức danh bên dưới thành một ý: công ty và chức danh vẫn tách riêng
def test_multiline_anchor_keeps_role_separate():
    from datetime import date

    from services.extraction.rules.content import experience as content_experience
    from services.extraction.rules.content.items import Item

    def ln(text, y):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], 246, y, 246 + 5 * len(text), y + 9, 0, 7.0, 1)

    head = Item("", "", [ln("Roots Plant-Based Cafe May 2026- September 2026", 400), ln("Service Sub-leader", 418)])
    head.plain = head.text = "Roots Plant-Based Cafe May 2026- September 2026 Service Sub-leader"
    comp, role, _, period = content_experience._split_head([head], 0, [0], True, date(2026, 12, 18))
    assert (comp, role, period.text) == ("Roots Plant-Based Cafe", "Service Sub-leader", "May 2026 – September 2026")


# Ô ngày canh giữa khối tên công ty 2 dòng ("Beauty Shop, New" / "2023 - 2025" / "Zealand"): ghép vào dòng trên;
# đuôi "Zealand" nối vào tên công ty; học vấn "Completed: 2020" + gạch đầu dòng mô tả; tham chiếu "Available Upon Request"
def test_centered_date_wrapped_company_and_education_notes():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, x0, y0, x1, y1, size, bullet=False):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y0, x1, y1, 0, size, 1, bullet=bullet,
                             left=270, right=580)

    rows = pdf_text._merge_same_row([ln("Beauty Shop, New", 287.2, 506.5, 369.2, 514.3, 5.5),
                                     ln("2023 - 2025", 518.0, 513.2, 561.4, 519.1, 5.2),
                                     ln("Zealand", 286.8, 518.4, 324.3, 525.0, 5.8)])
    assert [r.text for r in rows] == ["Beauty Shop, New\t2023 - 2025", "Zealand"]

    lines = [ln("EDUCATION", 280, 100, 380, 112, 11),
             ln("Year 12 -WestLake Girl High School,", 290, 120, 450, 128, 6.5),
             ln("Auckland New Zealand", 290, 133, 400, 141, 6.1), ln("Completed: 2020", 290, 159, 370, 168, 7.3),
             ln("Studied in an English-speaking academic environment", 295, 185, 500, 193, 6.5, True),
             ln("EXPERIENCE", 280, 360, 380, 372, 11), ln("Customer Service", 285, 391, 371, 399, 6.6),
             ln("Beauty Shop, New\t2023 - 2025", 287, 406.5, 561, 414.3, 5.5), ln("Zealand", 287, 418.4, 324, 425, 5.8),
             ln("Managed customer concerns and resolved issues promptly.", 287, 433, 560, 441, 4.8),
             ln("REFERENCES", 360, 700, 460, 712, 11), ln("Available Upon Request", 367, 730, 470, 738, 6.5),
             ln("Professional Reference", 363, 746, 470, 754, 6.5)]
    _, raws = sections.split_sections(lines)
    today = date(2026, 12, 18)
    built = {r.key: content.build_section(r, today, set()).section for r in raws}
    assert built["education"]["education"] == [{
        "title": "Year 12 -WestLake Girl High School, Auckland New Zealand", "detail": None, "period": "2020",
        "note": "Studied in an English-speaking academic environment"}]
    jobs = built["experience"]["jobs"]
    assert [(j["company"], j["role"], j["period"]) for j in jobs] == [
        ("Beauty Shop, New Zealand", "Customer Service", "2023 – 2025")]
    assert built["references"]["references"] == []


# Chấm tròn của đường thời gian bị OCR đọc thành "@" đứng đầu dòng -> bỏ; "@" giữa dòng (email) giữ nguyên
def test_ocr_drops_leading_timeline_at_sign():
    def w(text, x, line):
        return {"text": text, "x": x, "y": 100 * line, "w": 12 * len(text), "h": 20, "conf": 90.0,
                "block": 1, "par": 1, "line": line, "word": 0}

    out = ocr.clean_words([w("@", 10, 1), w("Assistant", 40, 1), w("Manager", 160, 1),
                           w("name", 10, 2), w("@", 60, 2), w("mail.com", 80, 2)])
    assert [x["text"] for x in out] == ["Assistant", "Manager", "name", "@", "mail.com"]


# CV thiết kế 3 cột có mã QR (dữ liệu giả): dòng Tesseract gom ngang nhiều cột kèm rác không được làm mất dòng kề bên,
# nét gạch chân link không thành dấu đầu dòng, hoạ tiết cao + đọc không chắc bị bỏ, mỗi ô giữ cỡ chữ riêng
def test_ocr_three_column_junk_and_qr():
    import cv2
    import numpy as np

    def w(text, x, y, line, h=20, ww=None, conf=90.0):
        return {"text": text, "x": x, "y": y, "w": ww or 12 * len(text), "h": h, "conf": conf,
                "block": 1, "par": 1, "line": line, "word": 0}

    # 1. Khung dòng 1 cao (rác mã QR) đè lên khung dòng 2, nhưng chữ hai dòng không chồng nhau -> giữ cả hai
    rows = [w("BIP", 10, 100, 1, h=120), w("Cac", 300, 180, 1), w("cong", 360, 180, 1), w("cu", 430, 180, 1),
            w("Semrush", 300, 210, 2), w("De", 700, 210, 2), w("quen", 740, 210, 2)]
    kept = {x["text"] for x in ocr._drop_overlapping_lines(rows)}
    assert {"Cac", "Semrush", "quen"} <= kept
    # bản đọc trùng thật (từ đè lên từ) vẫn bị khử
    dup = [w("Nha", 100, 200, 1), w("sang", 160, 200, 1), w("song", 162, 203, 2)]
    assert [x["text"] for x in ocr._drop_overlapping_lines(dup)] == ["Nha", "sang"]

    # 2. "•" không đứng trước chữ (gạch chân link: chuỗi "•" liền nhau / cuối dòng) bị bỏ; "•" ngay trước chữ giữ
    out = ocr.clean_words([w("•", 100, 100, 1, h=6, ww=90), w("•", 300, 100, 1, h=6, ww=90),
                           w("2023", 500, 92, 1), w("-", 560, 100, 1, h=4), w("2026", 580, 92, 1),
                           w("0327", 10, 200, 2), w("•", 400, 208, 2, h=6), w("•", 600, 208, 2, h=6)])
    assert [x["text"] for x in out] == ["•", "2023", "-", "2026", "0327"]
    # 3. Từ cao gấp mấy lần chữ cùng dòng + độ tin cậy thấp (hoa, cây trang trí) -> bỏ
    out = ocr.clean_words([w("Nghien", 10, 100, 1), w("cuu", 100, 100, 1), w("tu", 160, 100, 1),
                           w("khoa", 200, 100, 1), w("NEN", 500, 60, 1, h=120, conf=33.0)])
    assert [x["text"] for x in out] == ["Nghien", "cuu", "tu", "khoa"]

    # 4. Ô cùng dòng Tesseract giữ cỡ chữ riêng: tiêu đề cột giữa to, tên trường cột phải nhỏ
    lines = ocr.words_to_lines([w("MUC", 100, 100, 1, h=40), w("TIEU", 170, 100, 1, h=40),
                                w("FPT", 600, 110, 1, h=24), w("POLY", 660, 110, 1, h=24)], 0.5)
    parts = split_tabs(lines[0])
    assert [p.text for p in parts] == ["MUC TIEU", "FPT POLY"] and parts[0].size > parts[1].size * 1.5

    # 5. Mã QR bị xoá trắng trước khi OCR (Tesseract đọc ô vuông của mã thành chữ rác)
    qr = cv2.QRCodeEncoder.create().encode("https://example.com/profile")
    qr = cv2.resize(qr, (qr.shape[1] * 8, qr.shape[0] * 8), interpolation=cv2.INTER_NEAREST)
    page = np.full((600, 600), 255, np.uint8)
    page[100:100 + qr.shape[0], 100:100 + qr.shape[1]] = qr
    assert ocr._mask_qr(page).min() == 255
    blank = np.full((200, 200), 255, np.uint8)
    assert ocr._mask_qr(blank) is blank


# Học vấn căn giữa (tên trường rồi chuyên ngành lệch lề trái), "Education" (logo) dưới "HỌC VẤN", chức danh nằm dưới
# họ tên khi cột trái đứng trước trong danh sách dòng, hàng số liệu phải nằm sát hàng chú thích
def test_centered_education_repeated_heading_title_below_name():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import personal, sections
    def ln(text, x0, y0, x1, y1, size, col=1):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y0, x1, y1, 0, size, col,
                             left=415, right=595)

    lines = [ln("HỌC VẤN", 451, 87, 517, 105, 12.4), ln("Education", 497, 118, 525, 124, 5.1),
             ln("FPT POLYTECHNIC", 443, 137, 544, 145, 6.5), ln("CHUYÊN NGÀNH DIGITAL MARKETING", 420, 157, 583, 163, 5.7),
             ln("2023 - 2026", 427, 179, 491, 187, 6.4)]
    _, raws = sections.split_sections(lines)
    built = content.build_section(raws[0], date(2026, 12, 18), set()).section
    assert built["education"] == [{"title": "CHUYÊN NGÀNH DIGITAL MARKETING", "detail": "FPT POLYTECHNIC",
                                   "period": "2023 – 2026", "note": None}]

    head = [ln("NGUYEN THI AN", 180, 53, 472, 76, 15.7, -1), ln("Thông tin liên hệ", 28, 169, 152, 184, 7.4, 0),
            ln("0900000000", 44, 216, 91, 226, 5.4, 0), ln("DIGITAL MARKETING", 184, 85, 310, 94, 8.0, 1)]
    ident = personal.Identity()
    personal.find_name_and_title(head, 6.5, ident)
    assert ident.target_title == "Digital Marketing"

    ident = personal.Identity()
    personal.find_original_stats([ln("56 Tô\tTân Phú", 42, 248, 120, 254, 5.7, 0),
                                  ln("FACE BOOK\tZALO", 34, 344, 140, 353, 5.4, 0)], ident)
    assert ident.stats == []
    personal.find_original_stats([ln("14 năm\t6+ năm", 40, 100, 200, 112, 10, 0),
                                  ln("Kinh nghiệm\tQuản lý", 40, 116, 200, 124, 7, 0)], ident)
    assert [s["value"] for s in ident.stats] == ["14 năm", "6+ năm"]


# CV dạng đơn (dữ liệu giả): tiêu đề viết HOA, riêng "Kinh nghiệm làm việc" viết thường không nổi bật vẫn mở mục;
# khối chữ ký "Ứng viên" + họ tên cuối CV bị bỏ khỏi mục cuối
def test_lowercase_major_heading_and_signature_block():
    from services.extraction.rules.structure import personal, sections
    def ln(text, y, size=12.5, x0=56):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y, x0 + 8 * len(text), y + size, 0, size,
                             -1)

    lines = [ln("THÔNG TIN CÁ NHÂN", 97, 15.8), ln("Học vấn: Đã tốt nghiệp THPT", 245),
             ln("Kinh nghiệm làm việc", 270, 12.7, 97), ln("Bán nước takeaway", 293), ln("Phụ bếp nhà hàng", 315),
             ln("MỤC TIÊU NGHỀ NGHIỆP", 365, 12.9), ln("Tôi mong muốn được làm việc lâu dài.", 389),
             ln("KỸ NĂNG", 420, 15.8), ln("Giao tiếp tốt", 445), ln("Ứng viên", 600, 16, 300),
             ln("Trần Thị Mai", 625, 16, 280)]
    _, raws = sections.split_sections(lines)
    assert [r.key for r in raws] == ["personal", "education", "experience", "objective", "skills"]
    skills = personal.strip_signature(raws[-1].lines, "Trần Thị Mai")
    assert [x.text for x in skills] == ["Giao tiếp tốt"]
    assert personal.strip_signature(raws[1].lines, "Trần Thị Mai") == raws[1].lines


# "<Chức danh> - <Đơn vị>" rồi "<năm>  <Công ty>": đơn vị trực thuộc giữ dấu ngăn khi ghép vào tên công ty
def test_role_line_unit_joins_company_with_dash():
    from datetime import date

    from services.extraction.rules.content import experience as content_experience
    from services.extraction.rules.content import items as content_items
    def ln(text, y, bullet=False):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], 308, y, 540, y + 10, 0, 9.7, 1,
                             bullet=bullet, left=300, right=580)

    # dòng chức danh có ký hiệu đầu dòng (như bản gốc) -> vế "Công ty ..." ở dòng năm mới là công ty
    items = content_items.logical_items([ln("Quản lý Cơ sở - Trung tâm Tiếng Anh", 515, True),
                                        ln("2015 - 2021\tCông ty TNHH Tương Lai Việt Ấn", 532)])
    comp, role, _, period = content_experience._split_head(items, 1, [0, 1], True, date(2026, 12, 18))
    assert (comp, role, period.text) == ("Công ty TNHH Tương Lai Việt Ấn - Trung tâm Tiếng Anh", "Quản lý Cơ sở",
                                         "2015 – 2021")


# Dấu đường thời gian OCR đọc thành chữ ("Ở", "[I") đầu >= 3 dòng thẳng cột bị bỏ; chữ thật đầu dòng ("Ở Hà Nội") giữ
def test_ocr_timeline_marks_dropped():
    from services.extraction.rules.ocr import tesseract as ocr
    def w(text, x, line, h=20):
        return {"text": text, "x": x, "y": line * 40, "w": 12 * len(text), "h": h, "conf": 90,
                "block": 1, "par": 1, "line": line}

    words = []
    for i, mark in enumerate(["Ở", "[I", "D"], start=1):
        words += [w(mark, 50, i), w("Công", 110, i), w("ty", 170, i)]
    words += [w("Ở", 50, 4), w("Hà", 66, 4), w("Nội", 100, 4)]
    kept = [x["text"] for x in ocr._drop_timeline_marks(words)]
    assert kept == ["Công", "ty"] * 3 + ["Ở", "Hà", "Nội"]


# "Thực tập sinh tại <Công ty>" tách chức danh/công ty; "dự kiến" sau dấu ngăn vẫn là khoảng thời gian
def test_role_at_company_and_expected_end_date():
    from datetime import date

    from services.extraction.rules.common import dates
    from services.extraction.rules.content import experience as content_experience
    line = pdf_text.Line("x", [], 0, 0, 1, 1, 0, 10, -1)
    parts = content_experience._split_role_at("Thực tập sinh tại Ngân hàng ABC", line)
    assert [p for p, _ in parts] == ["Thực tập sinh", "Ngân hàng ABC"]
    assert content_experience._split_role_at("Khách sạn tại Đà Nẵng", line) == [("Khách sạn tại Đà Nẵng", line)]
    p = dates.find_period("2022 - dự kiến tốt nghiệp 2026", date(2026, 12, 18))
    assert (p.start, p.end) == ((2022, 1), (2026, 12))


# Vùng "mặt" màu phẳng (chữ in đậm "CV XIN VIỆC", biểu tượng hình người trong vòng tròn) không phải ảnh chân dung
def test_face_box_needs_photo_tones():
    import numpy as np

    from services import portrait

    text_like = np.full((100, 100), 255, np.uint8)
    text_like[20:80, 30:45] = 0
    icon_like = np.full((100, 100), 230, np.uint8)
    icon_like[10:90, 10:90] = 100
    icon_like[30:60, 40:60] = 250
    photo_like = np.tile(np.linspace(60, 200, 100, dtype=np.uint8), (100, 1))
    assert not portrait._photo_like(text_like, (0, 0, 100, 100))
    assert not portrait._photo_like(icon_like, (0, 0, 100, 100))
    assert portrait._photo_like(photo_like, (0, 0, 100, 100))


# Kinh nghiệm 2 cột con (OCR): trái "thời gian / công ty", phải "chức danh / gạch đầu dòng" -> đọc từng công việc
def test_experience_sub_columns_left_date_company_right_role_bullets():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(y, *cells, bullet=False):
        xs = {0: (300, 420), 1: (470, 760)}
        if len(cells) == 1:
            k, text = cells[0]
            x0, x1 = xs[k]
            return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y, x1, y + 12, 0, 11, 1,
                                 bullet=bullet, left=290, right=780)
        text = "\t".join(t for _, t in cells)
        line = pdf_text.Line(text, [pdf_text.Span(text, False, False)], 300, y, 760, y + 12, 0, 11, 1,
                             left=290, right=780)
        line._tab_xs = [(xs[k][0], xs[k][1], 11, y, y + 12) for k, _ in cells]
        return line

    lines = [ln(100, (0, "T6/2025 - T6/2026"), (1, "Nhân viên thu ngân")),
             ln(120, (0, "Nhà hàng Hoa Mai"), (1, "• Thực hiện thanh toán bằng tiền mặt, thẻ ngân")),
             ln(140, (1, "hàng và ví điện tử với độ chính xác cao.")),
             ln(160, (1, "• Hỗ trợ tư vấn thực đơn, tiếp nhận và xử lý yêu cầu"), bullet=True),
             ln(180, (1, "của khách hàng.")),
             ln(200, (0, "T9/2025 -"), (1, "Thành viên dự án phụ trách kinh doanh –")),
             ln(220, (0, "T12/2025"), (1, "marketing")),
             ln(240, (0, "Dự án sản xuất và"), (1, "• Tham gia xây dựng ý tưởng, kế hoạch kinh")),
             ln(260, (0, "kinh doanh Nước"), (1, "doanh và quảng bá sản phẩm.")),
             ln(280, (0, "Mắm"), (1, "• Tư vấn, giới thiệu sản phẩm cho khách hàng."))]
    raw = sections.RawSection("KINH NGHIỆM LÀM VIỆC", "experience", "experience", "vi", lines)
    jobs = content.build_section(raw, date(2026, 12, 19), set()).section["jobs"]
    got = [(j["company"], j["role"], j["period"]) for j in jobs]
    assert got == [("Nhà hàng Hoa Mai", "Nhân viên thu ngân", "T6/2025 – T6/2026"),
                   ("Dự án sản xuất và kinh doanh Nước Mắm", "Thành viên dự án phụ trách kinh doanh – marketing",
                    "T9/2025 – T12/2025")]
    bullets = [b for j in jobs for g in j["groups"] for b in g["bullets"]]
    assert bullets[0] == "Thực hiện thanh toán bằng tiền mặt, thẻ ngân hàng và ví điện tử với độ chính xác cao."
    assert bullets[-1] == "Tư vấn, giới thiệu sản phẩm cho khách hàng."


# Khoảng thời gian bị ngắt dòng / mất dấu gạch trong Kinh nghiệm được nối lại; hai năm rời nhau không bị ghép
def test_experience_split_and_glued_ranges():
    from services.extraction.rules.content import experience as content_experience
    def ln(text, y):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], 10, y, 300, y + 10, 0, 10)

    out = content_experience.join_split_ranges([ln("Công ty Cổ phần ABC | 07/2021- -", 0), ln("12/2021 Marketing Ads", 12),
                                                ln("Công ty XYZ", 30), ln("20242026", 42), ln("07/2025 05/2026", 54)])
    assert [x.text for x in out] == ["Công ty Cổ phần ABC | 07/2021 - 12/2021", "Marketing Ads", "Công ty XYZ",
                                     "2024 - 2026", "07/2025 - 05/2026"]
    assert content_experience._unglue_range("Năm 2024 2026") == "Năm 2024 2026"
    assert content_experience._unglue_range("0912345678") == "0912345678"


# Tiêu đề có ký hiệu rác OCR đầu/cuối dòng ("fỂÖ._ KINH NGHIỆM LÀM VIỆC", "Kinh nghiệm làm việc ˆ") vẫn khớp;
# "LIÊN LẠC" là mục thông tin cá nhân (địa chỉ trong đó bị bỏ, không thành một mục riêng)
def test_heading_ocr_junk_and_contact_heading():
    from services.extraction.rules.common import rulebook
    assert rulebook.match_heading("fỂÖ._ KINH NGHIỆM LÀM VIỆC")[0] == "experience"
    assert rulebook.match_heading("Kinh nghiệm làm việc ˆ")[0] == "experience"
    assert rulebook.match_heading("ABC KINH NGHIỆM LÀM VIỆC") is None
    from services.extraction.rules.structure import sections
    assert sections._clean_title("fỂÖ._ KINH NGHIỆM LÀM VIỆC") == "KINH NGHIỆM LÀM VIỆC"
    assert sections._clean_title("Kinh nghiệm làm việc ˆ") == "Kinh nghiệm làm việc"
    assert rulebook.match_heading("LIÊN LẠC")[0] == "personal"
    assert rulebook.match_heading("ACHIEVEMENTS IN ACADEMICS")[0] == "highlights"
    assert rulebook.match_heading("EXTRACURRICULAR EXPERIENCES")[0] == "activities"


# Khối tiêu đề xếp chồng "CÔNG TY X / Vị trí: <9 từ> / Thời gian: ..." ngay đầu mục: công ty và chức danh vẫn nhận đủ
def test_stacked_head_with_long_labelled_role():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, bullet=False):
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], 237 + (12 if bullet else 0), y, 520, y + 9, 0,
                             8, 1, bullet=bullet, left=230, right=580)

    lines = [ln("CÔNG TY CANIFA", 130), ln("Vị trí: Nhân viên bán hàng & Thu ngân", 148),
             ln("Thời gian: 06/2024 - 05/2025", 166), ln("Tư vấn, giới thiệu sản phẩm cho khách.", 186, True),
             ln("PARIS BAGUETTE", 400), ln("Vị trí: Phụ bếp bánh", 418), ln("Thời gian: 07/2025 - 07/2026", 436),
             ln("Hỗ trợ cán bột, tạo hình các loại bánh.", 456, True)]
    raw = sections.RawSection("KINH NGHIỆM LÀM VIỆC", "experience", "experience", "vi", lines)
    jobs = content.build_section(raw, date(2026, 12, 19), set()).section["jobs"]
    assert [(j["company"], j["role"]) for j in jobs] == [("CÔNG TY CANIFA", "Nhân viên bán hàng & Thu ngân"),
                                                         ("PARIS BAGUETTE", "Phụ bếp bánh")]


# Chữ OCR nằm gọn trong khoảng tab của dòng cùng hàng ("KINH\tLÀM VIỆC" + "NGHIỆM") được chèn vào đúng chỗ
def test_fill_tab_gap_word_on_same_row():
    head = pdf_text.Line("KINH\tLÀM VIỆC", [], 267, 381, 408, 396, 0, 15.4)
    head._tab_xs = [(267, 298, 15.4, 381, 396), (350, 408, 15.4, 381, 396)]
    mid = pdf_text.Line("NGHIỆM", [], 301, 381, 347, 399, 0, 18.1)
    out = pdf_text._fill_tab_gaps([head, mid])
    assert [x.text for x in out] == ["KINH NGHIỆM LÀM VIỆC"]


# Kinh nghiệm: "2024" (chỉ một mốc, cùng lề dòng khoảng thời gian) cũng là mốc công việc; dòng công ty ngắn ngay trước
# gạch đầu dòng thuộc phần đầu; "1. Tiệm bánh X" (số thứ tự đọc thành dấu đầu dòng) + "Vịtrí: ..." -> công ty + chức danh
def test_experience_lone_year_anchor_and_numbered_company():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.structure import sections
    def ln(text, y, bullet=False, x=253):
        x0 = x + (12 if bullet else 0)
        return pdf_text.Line(text, [pdf_text.Span(text, False, False)], x0, y, x0 + 5 * len(text), y + 8, 0, 7.5, 1,
                             bullet=bullet, left=240, right=560)

    def jobs_of(lines):
        raw = sections.RawSection("KINH NGHIỆM", "experience", "experience", "vi", lines)
        return [(j["company"], j["role"], j["period"]) for j in
                content.build_section(raw, date(2026, 12, 19), set()).section["jobs"]]

    lines = [ln("2024", 453), ln("Nhân viên Sale & CSKH", 471), ln("Thời trang mỹ phẩm Hoa Mai", 486),
             ln("Tư vấn sản phẩm, giải đáp thắc mắc của khách hàng.", 505, True),
             ln("Báo cáo doanh số theo ngày/tuần.", 521, True), ln("07/2025 05/2026", 600),
             ln("Nhân viên Sale & CSKH", 617), ln("Tài chính FE CREDIT", 632),
             ln("Tư vấn các sản phẩm vay tiêu dùng.", 647, True)]
    assert jobs_of(lines) == [("Thời trang mỹ phẩm Hoa Mai", "Nhân viên Sale & CSKH", "2024"),
                              ("Tài chính FE CREDIT", "Nhân viên Sale & CSKH", "07/2025 – 05/2026")]
    lines = [ln("01/2024-07/2025", 326), ln("Tiệm bánh Hoa Mai", 342, True), ln("Vịtrí: Content, nhân viên bán hàng", 357),
             ln("Lên ý tưởng, viết bài sản phẩm và ưu đãi.", 372, True), ln("10/2025-05/2026", 450),
             ln("Tiệm bánh Ngọc Lan", 466, True), ln("Vị trí: Sale Admin", 481),
             ln("Tư vấn cho khách mua trực tiếp và online.", 496, True)]
    assert jobs_of(lines) == [("Tiệm bánh Hoa Mai", "Content, nhân viên bán hàng", "01/2024 – 07/2025"),
                              ("Tiệm bánh Ngọc Lan", "Sale Admin", "10/2025 – 05/2026")]


# Tên công ty bỏ nhãn "Công ty:" và số La Mã đầu dòng; chức danh bỏ "//" thừa cuối dòng
def test_company_label_and_role_trailing_slashes_cleaned():
    from services.extraction.rules.content.experience import _tidy_head
    assert _tidy_head("Công ty: ABC Xây Dựng", "Kế toán //") == ("ABC Xây Dựng", "Kế toán")
    assert _tidy_head("II. CÔNG TY TNHH MẪU", "Kỹ sư") == ("CÔNG TY TNHH MẪU", "Kỹ sư")
    assert _tidy_head("Công ty TNHH Mẫu", "") == ("Công ty TNHH Mẫu", "")


# Tiêu đề kèm chữ Hán ("工作经验 (KINH NGHIỆM)") và tên mục mới trong rulebook vẫn nhận đúng loại
def test_cjk_and_new_headings_matched():
    from services.extraction.rules.common import rulebook
    assert rulebook.match_heading("工作经验 (KINH NGHIỆM LÀM VIỆC)")[0] == "experience"
    assert rulebook.match_heading("GIÁO DỤC")[0] == "education"
    assert rulebook.match_heading("Thông tin học vấn")[0] == "education"
    assert rulebook.match_heading("Kinh nghiệm việc làm")[0] == "experience"
    assert rulebook.match_heading("4.WORK EXPERIENCE")[0] == "experience"


# Mốc "YYYY/MM" đọc ra năm + tháng; số điện thoại / GPA không bị nhận nhầm
def test_year_slash_month_dates():
    from datetime import date

    from services.extraction.rules.common import dates
    p = dates.find_period("2023/09 - 2025/07", date(2026, 12, 18))
    assert (p.start, p.end) == ((2023, 9), (2025, 7))
    assert dates.find_period("Tel 2023/1234", date(2026, 12, 18)) is None
    p = dates.find_period("Công ty Mẫu ((02/01/2025 > 20/08/2026))", date(2026, 12, 18))
    assert (p.start, p.end) == ((2025, 1), (2026, 8))


# "CHỨC DANH NHÀ HÀNG | THƯƠNG HIỆU" -> phần HOA không có từ chức danh là công ty; ô nhãn bảng "Position (s)" là nhãn
def test_assign_head_brand_company_and_table_role_label():
    from services.extraction.rules.content.experience import assign_head
    from services.extraction.rules.reading.lines import Line, Span

    def ln(t):
        return Line(t, spans=[Span(t)])

    parts = [(t, ln(t)) for t in ("GIÁM SÁT NHÀ HÀNG", "THƯƠNG HIỆU MẪU QUẬN 1")]
    assert assign_head(parts)[:2] == ("THƯƠNG HIỆU MẪU QUẬN 1", "GIÁM SÁT NHÀ HÀNG")
    parts = [(t, ln(t)) for t in ("Technical Support", "Mau Pos (All-In-one Point Of Sale)")]
    assert assign_head(parts)[:2] == ("Mau Pos (All-In-one Point Of Sale)", "Technical Support")
    parts = [(t, ln(t)) for t in ("Position (s)", "Data Engineer")]
    assert assign_head(parts)[:2] == ("", "Data Engineer")


# Công việc chỉ ghi "TÊN CÔNG TY (2024)"; tên công ty có " – " giữa 2 nửa HOA; chức danh và công ty ở 2 dòng đậm liền nhau
def test_paren_year_job_dash_company_and_role_line_above_company():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((60, 60), "NGUYEN VAN MAU", fontname="hebo", fontsize=20)
    p.insert_text((60, 120), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=13)
    p.insert_text((60, 145), "I. CONG TY CP MAU SO 5 - ALPHAX (2020 - 2023)", fontname="hebo", fontsize=11)
    p.insert_text((70, 162), "• Lap ke hoach thi cong cong trinh.", fontname="helv", fontsize=10)
    p.insert_text((60, 190), "II. TONG CONG TY MAU HA (2024)", fontname="hebo", fontsize=11)
    p.insert_text((60, 206), "Truong phong Ke hoach", fontname="hebo", fontsize=11)
    p.insert_text((70, 222), "• Quan ly tien do du an.", fontname="helv", fontsize=10)
    p.insert_text((60, 250), "Nhan vien Tu van Ban hang", fontname="hebo", fontsize=11)
    p.insert_text((60, 264), "Salon Mau Binh Dinh", fontname="hebo", fontsize=11)
    p.insert_text((60, 280), "10/2024 - 03/2025", fontname="helv", fontsize=10)
    p.insert_text((70, 296), "• Tu van dich vu cho khach hang.", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "mau.pdf", "", "", keep_contact=False), None)
    jobs = next(s for s in res.cv["sections"] if s["type"] == "experience")["jobs"]
    got = [(j["company"], j.get("role") or "", j["period"]) for j in jobs]
    assert got[0][:2] == ("CONG TY CP MAU SO 5 – ALPHAX", "")
    assert got[1] == ("TONG CONG TY MAU HA", "Truong phong Ke hoach", "2024")
    assert got[2][:2] == ("Salon Mau Binh Dinh", "Nhan vien Tu van Ban hang")


# Văn bằng ghi ngày căn phải ("Master of X ⇥ 2025 - Present") + dòng trường bên dưới: không ghép theo bảng 2 cột
def test_education_right_aligned_dates_keep_school_under_its_degree():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((36, 60), "NGUYEN VAN MAU", fontname="hebo", fontsize=20)
    p.insert_text((36, 120), "EDUCATION", fontname="hebo", fontsize=13)
    p.insert_text((36, 140), "Master of Science in Computer Science", fontname="hebo", fontsize=9)
    p.insert_text((480, 140), "2025 - Present", fontname="helv", fontsize=9)
    p.insert_text((36, 151), "Mau University | Hanoi, Vietnam", fontname="helv", fontsize=8.5)
    p.insert_text((36, 164), "Bachelor's Degree in Computer Science", fontname="hebo", fontsize=9)
    p.insert_text((480, 164), "2015 - 2019", fontname="helv", fontsize=9)
    p.insert_text((36, 175), "Mau University | Degree classification: Good", fontname="helv", fontsize=8.5)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "edu.pdf", "", "", keep_contact=False), None)
    edu = next(s for s in res.cv["sections"] if s["type"] == "education")["education"]
    assert [e["period"] for e in edu] == ["2025 – Present", "2015 – 2019"]
    assert edu[0]["detail"].startswith("Mau University") and "Hanoi" in edu[0]["detail"]
    assert "Hanoi" not in (edu[1]["detail"] or "")


# Tên trường đậm 2 dòng / "(2009 - 2012)" / chuyên ngành chữ thường / xếp loại: vẫn là MỘT văn bằng
def test_education_plain_major_after_date_line_stays_in_entry():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((300, 60), "NGUYEN VAN MAU", fontname="hebo", fontsize=20)
    p.insert_text((15, 290), "HOC VAN", fontname="hebo", fontsize=13)
    p.insert_text((15, 315), "Truong Hoc Vien Buu Chinh Vien", fontname="hebo", fontsize=9)
    p.insert_text((15, 330), "Thong Mau", fontname="hebo", fontsize=9)
    p.insert_text((12, 349), "(2009 - 2012)", fontname="helv", fontsize=9)
    p.insert_text((15, 369), "Dien Tu Vien Thong", fontname="helv", fontsize=9)
    p.insert_text((15, 384), "Xep loai: Kha", fontname="helv", fontsize=9)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "edu2.pdf", "", "", keep_contact=False), None)
    edu = next(s for s in res.cv["sections"] if s["type"] == "education")["education"]
    assert len(edu) == 1
    assert (edu[0]["period"], edu[0]["detail"]) == ("2009 – 2012", "Dien Tu Vien Thong")


# Span ngắn trong dòng giãn chữ đều (" th" kẹp giữa dấu tiếng Việt của phông dự phòng): không chèn dấu cách giữa chữ
def test_short_span_uses_line_tracking():
    def span(text, x=100.0, w=5.0, gap=0.52):
        chars, cx = [], x
        for ch in text:
            chars.append({"c": ch, "bbox": (cx, 0, cx + w, 11), "origin": (cx, 10)})
            cx += w + gap
        return {"chars": chars, "size": 11.0, "text": text}

    assert pdf_text._span_text(span(" th"), line_tracking=0.52) == " th"
    assert pdf_text._span_text(span("ng Qu"), line_tracking=0.52) == "ng Qu"


# "CHỨC DANH - BỘ PHẬN X | NHÀ HÀNG Y" / "Z (01/2023 - 09/2025)": phòng ban theo chức danh, đuôi "Z" nối vào tên công ty
def test_department_part_follows_role_and_wrapped_company_tail():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 60), "NGUYEN VAN MAU", fontname="hebo", fontsize=20)
    p.insert_text((72, 120), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=13)
    p.insert_text((72, 145), "GIAM SAT NHA HANG - BO PHAN DICH VU KHACH HANG | NHA HANG MAU", fontname="hebo", fontsize=11)
    p.insert_text((72, 160), "SUKI (01/2023 - 09/2025)", fontname="helv", fontsize=11)
    p.insert_text((80, 178), "• Giam sat ca lam viec.", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "dept.pdf", "", "", keep_contact=False), None)
    job = next(s for s in res.cv["sections"] if s["type"] == "experience")["jobs"][0]
    assert (job["company"], job["role"]) == ("NHA HANG MAU SUKI", "GIAM SAT NHA HANG - BO PHAN DICH VU KHACH HANG")


# "(Thời gian: 2024 - 2025)": cắt mốc xong không còn sót nhãn "(Thời gian:)"; "part time" không bị cắt
def test_cut_period_drops_empty_time_label():
    from datetime import date

    from services.extraction.rules.content.items import cut_period
    assert cut_period("(Thời gian: 2024 - 2025)", date(2026, 12, 18))[0] == ""
    assert cut_period("Nhân viên part time 2020 - 2022", date(2026, 12, 18))[0] == "Nhân viên part time"


# Ô ngày ghi 2 lần ("July 2022 – April 2023 - 07.2022 - 04.2023"): lấy khoảng số, phủ cả ô; 2 khoảng khác năm thì giữ khoảng đầu
def test_duplicated_date_cell_takes_numeric_range():
    from datetime import date

    from services.extraction.rules.common import dates
    today = date(2026, 12, 18)
    for text, shown in (("ANABUKI July 2022 – April 2023 - 07.2022 - 04.2023", "07.2022 – 04.2023"),
                        ("KHAI LAND\tMay - 2018 - November 2019 - 05 .2018 - 11.2019", "05.2018 – 11.2019"),
                        ("GATE CENTER January - December 2020 - 01.2020 - 12.2020", "01.2020 – 12.2020")):
        p = dates.find_period(text, today)
        assert p.text == shown and not text[p.span[1]:].strip()
        assert text[:p.span[0]].strip() in ("ANABUKI", "KHAI LAND", "GATE CENTER")
    p = dates.find_period("Cty A\t01/2020 - 03/2021, 05/2021 - Nay", today)
    assert p.text == "01/2020 – 03/2021"
    assert dates.find_period("1 2 3 4 5 6 7 8 9 " * 20 + "y", today) is None      # không quay lui mũ


# Tiêu đề song ngữ "A/ B" ở cột trái, icon font trước tiêu đề không làm nó thành gạch đầu dòng
def test_bilingual_heading_and_icon_before_heading():
    assert rulebook.match_heading("Employment history/ Kinh nghiệm làm việc")[0] == "experience"
    assert rulebook.match_heading("Career Objective /Mục tiêu nghề nghiệp")[0] == "objective"
    assert rulebook.match_heading("PERSONAL SKILLS")[0] == "skills"
    ln = pdf_text.Line("\uf0c0 Employment history/ Kinh nghiệm làm việc", [pdf_text.Span("\uf0c0 Employment history/ Kinh nghiệm làm việc")],
                       20, 400, 300, 412, 0, 12.0)
    strip_bullet(ln)
    assert not ln.bullet and ln.text.startswith("Employment")
    ln = pdf_text.Line("• Kế toán", [pdf_text.Span("• Kế toán")], 20, 400, 300, 412, 0, 10.0)
    strip_bullet(ln)
    assert ln.bullet


# CV dịch theo dòng: mục chỉ có tiếng Anh vẫn giữ; tên công ty viết HOA cạnh ngày giữ; dòng Việt nhận dấu gạch đầu dòng
# của dòng tiếng Anh vừa bỏ
def test_translation_keeps_english_only_section_and_caps_company():
    from services.extraction.rules.language import bilingual
    y = [0]

    def ln(text, bullet=False):
        y[0] += 14
        return pdf_text.Line(text, [pdf_text.Span(text)], 30, y[0], 300, y[0] + 10, 0, 10.0, 0, bullet)

    lines = [ln("Career Objective / Mục tiêu nghề nghiệp"),
             ln("Continuously enhance legal knowledge and skills for clients", True),
             ln("Aspire to develop expertise in cross-border legal matters", True),
             ln("Education / Học vấn"),
             ln("Mau high school for the gifted/", True),
             ln("Trường trung học phổ thông chuyên Mẫu"),
             ln("Work experience / Kinh nghiệm làm việc"),
             ln("Kết nối người mua với chủ nhà và hỗ trợ giao dịch."),
             ln("GATE ENGLISH CENTER\tJanuary 2020 - December 2020"),
             ln("Connecting buyers with the owners and facilitate", True),
             ln("transactions./Kết nối người mua với chủ nhà và hỗ trợ giao dịch"),
             *[ln(f"Kỹ năng số {k} tốt / Good skill number {k} for the team") for k in range(8)]]
    out, translated, _ = bilingual.clean_lines(lines)
    texts = [o.text for o in out]
    assert translated
    assert any(t.startswith("Continuously") for t in texts) and any(t.startswith("Aspire") for t in texts)
    assert not any(t.startswith("Mau high school") for t in texts)
    assert next(o for o in out if o.text.startswith("Trường")).bullet
    assert any(t.startswith("GATE ENGLISH CENTER") for t in texts)
    assert any(t.startswith("Connecting buyers") for t in texts)          # nửa đầu câu "Anh/ Việt" xuống dòng: giữ


# Gạch đầu dòng dừng ở từ nối ("... information on") nối với dòng sau dù dòng sau viết hoa
def test_bullet_wrap_after_connector_word():
    from services.extraction.rules.content.items import logical_items
    a = pdf_text.Line("Providing the director with data and information on", [pdf_text.Span("x")], 30, 100, 400, 110, 0, 10.0,
                      0, True)
    b = pdf_text.Line("Vietnamese market to support decisions.", [pdf_text.Span("x")], 36, 113, 250, 123, 0, 10.0, 0)
    c = pdf_text.Line("Arranging schedules for the team.", [pdf_text.Span("x")], 30, 126, 250, 136, 0, 10.0, 0, True)
    assert [len(it.lines) for it in logical_items([a, b, c])] == [2, 1]


# Đầu việc: "Korean - Owned" không bị tách; "tại văn phòng Vitaxel" nhắc lại tên "VITAXEL OFFICE" thì giữ nguyên chức danh
def test_head_parts_compound_and_repeated_brand():
    from services.extraction.rules.content.experience import _exp_parts, _names_same_brand
    assert _exp_parts("Manager of Korean - Owned English Language Center") == [
        "Manager of Korean - Owned English Language Center"]
    assert _names_same_brand("văn phòng Vitaxel", ["VITAXEL OFFICE"])
    assert not _names_same_brand("Công ty TNHH Mẫu", ["CÔNG TY KHÁC"])


# Dòng công ty "Mau Co., Ltd." dưới chức danh vẫn là tên công ty; khối bảng "Position (s) ⇥ ... ⇥ ngày" trùng thời gian
# là công việc riêng, dòng "Project description ⇥ ..." không thành tên công ty
def test_legal_abbr_company_line_and_position_table_blocks():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 60), "NGUYEN VAN MAU", fontname="hebo", fontsize=20)
    p.insert_text((72, 110), "WORK EXPERIENCE", fontname="hebo", fontsize=13)
    p.insert_text((72, 135), "Mar 2025 - Sep 2026 Content Moderator", fontname="helv", fontsize=11)
    p.insert_text((72, 150), "Mau Co., Ltd.", fontname="hebo", fontsize=11)
    p.insert_text((80, 168), "• Reviewed image content on the platform.", fontname="helv", fontsize=10)
    p.insert_text((72, 210), "PROFESSIONAL EXPERIENCE", fontname="hebo", fontsize=13)
    y = 235
    for role, period, desc in (("Data Analyst", "Jun 2023 - Nov 2026", "The project builds a reporting system"),
                               ("Data Engineer", "Oct 2025 - Nov 2026", "Process data and build pipelines")):
        p.insert_text((72, y), "Position (s)", fontname="hebo", fontsize=10)
        p.insert_text((180, y), role, fontname="hebo", fontsize=10)
        p.insert_text((400, y), period, fontname="hebo", fontsize=10)
        p.insert_text((72, y + 16), "Project description", fontname="helv", fontsize=10)
        p.insert_text((180, y + 16), desc + " and inventory data for the store chain,", fontname="helv", fontsize=10)
        p.insert_text((180, y + 29), "and sales data.", fontname="helv", fontsize=10)    # xuống hàng trong ô giá trị
        p.insert_text((72, y + 45), "Team size", fontname="helv", fontsize=10)
        p.insert_text((180, y + 45), "6 members", fontname="helv", fontsize=10)
        y += 80
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "abbr.pdf", "", "", keep_contact=False), None)
    exps = [s for s in res.cv["sections"] if s["type"] == "experience"]
    assert (exps[0]["jobs"][0]["company"], exps[0]["jobs"][0]["role"]) == ("Mau Co., Ltd.", "Content Moderator")
    jobs = exps[1]["jobs"]
    assert [j["role"] for j in jobs] == ["Data Analyst", "Data Engineer"]
    assert not any(j["company"] and "project" in j["company"].lower() for j in jobs)
    bullets = [b for g in jobs[0]["groups"] for b in g["bullets"]]
    assert any(b.endswith("store chain, and sales data.") for b in bullets)


# Họ tên song ngữ kèm chữ Hán ("BÙI VĂN A / 裴文胜"): bỏ nửa chữ Hán; nửa Latin sau "/" giữ nguyên
def test_name_drops_cjk_half():
    from services.extraction.rules.structure.personal import _drop_cjk_half
    assert _drop_cjk_half("NGUYỄN VĂN MẪU / 阮文") == "NGUYỄN VĂN MẪU"
    assert _drop_cjk_half("Giáo viên Tiếng Trung / 中文教师") == "Giáo viên Tiếng Trung"
    assert _drop_cjk_half("Kế toán / Accountant") == "Kế toán / Accountant"


# Thẻ kỹ năng "A, B, and C": bỏ "and" thừa; mục Chứng chỉ mỗi dòng ghi năm cuối là một chứng chỉ;
# bản dịch EnViT5 dính chữ rác ("Du lịchName") được dọn
def test_tags_and_cert_rows_and_t5_glued_word():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.content import education as content_education
    from services.extraction.rules.content.items import logical_items
    from services.extraction.rules.structure.sections import RawSection
    from services.translation.nmt import _t5_clean

    def lines(*texts):
        return [pdf_text.Line(t, [pdf_text.Span(t)], 30, 100 + 30 * k, 30 + 6 * len(t), 110 + 30 * k, 0, 10.0, 0,
                              False, 30, 500) for k, t in enumerate(texts)]

    raw = RawSection("SKILLS", "skills", "tags", "en")
    built = content.build_tags(raw, logical_items(lines("Careful, detail-oriented, and highly focused")))
    assert built.section["tags"] == ["Careful", "detail-oriented", "highly focused"]
    raw = RawSection("CERTIFICATIONS", "certificates", "education", "en")
    built = content_education.build_education(raw, logical_items(lines("TOEIC 660 - 2024", "MOS Specialist 2024")),
                                              date(2026, 12, 18))
    assert len(built.section["education"]) == 2
    assert _t5_clean("Du lịchName", "Traveling", "vi") == "Du lịch"
    assert _t5_clean("Dùng JavaScript", "Use JavaScript", "vi") == "Dùng JavaScript"


# CV Canva timeline: sidebar trái ít chữ, cột ngày nằm GIỮA sidebar và khối công việc. Khe cột phải là khe sạch cạnh
# sidebar (không phải khe cắt ngang tên công việc), ngày thành mốc của từng công việc chứ không thành thẻ kỹ năng;
# tên công việc không đậm, cỡ như nội dung, "<chức danh> tại/at <nơi làm>" dài 2 dòng; chức danh nằm trong hàng nút
# "chức danh | SĐT | email" dưới họ tên (ô chức danh ở bên trái, phía trên sidebar)
def test_canva_timeline_middle_date_column_plain_titles_and_pill_row_title():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    def txt(x, y, text, size=9, bold=False):
        p.insert_text((x, y), text, fontname="hebo" if bold else "helv", fontsize=size)

    def bullet(x, y, text):
        txt(x - 10, y, "\u2022")
        txt(x, y, text)

    txt(190, 150, "TRAN THI MAU", 33, bold=True)
    txt(47, 250, "Tro giang Tieng Anh", 11)
    txt(243, 256, "0901234567", 11)
    txt(400, 256, "mau.test@example.com", 11)
    txt(36, 310, "HOC VAN", 16, bold=True)
    bullet(51, 345, "Dai hoc Mau")
    txt(32, 400, "KY NANG", 16, bold=True)
    for k, skill in enumerate(("Tu van", "Giao tiep", "Lam viec nhom", "Ban hang")):
        bullet(41, 425 + 17 * k, skill)
    txt(32, 640, "NGOAI NGU", 16, bold=True)
    bullet(52, 672, "Tieng Anh")
    txt(339, 282, "KINH NGHIEM", 16, bold=True)
    jobs = [
        (296, 307, ["Nhan vien ban hang - Cham soc khach hang at cua", "hang thoi trang tre em Mau Kid"],
         "09/2021-06/2024", 193),
        (408, 310, ["Thuc tap giang day", "truong Trung hoc co so Mau"], "03/2025-04/2025", 185),
        (520, 298, ["Tro giang - Giao vien day Tieng Anh at Trung tam Mau"], "05/2025-12/2025",
         177),
        (640, 298, ["Nhan vien ban hang - to chuc workshop"], "12/2024-2026", 187),
    ]
    for y, x, title_lines, period, date_x in jobs:
        for k, t in enumerate(title_lines):
            txt(x, y + 12 * k, t)
        txt(date_x, y + 10, period, 12)
        yb = y + 12 * len(title_lines) + 12
        for k, b in enumerate(("Tu van va cham soc khach hang moi ngay tai cua hang chinh",
                               "Ho tro sap xep hang hoa va kiem tra ton kho cuoi ngay lam viec",
                               "Phoi hop voi dong nghiep de giai quyet phan hoi cua khach hang")):
            bullet(x + 16, yb + 13 * k, b)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "timeline.pdf"), None).cv
    assert cv["target_title"] == "Tro giang Tieng Anh"
    by_type = {s["type"]: s for s in cv["sections"]}
    jobs_out = by_type["experience"]["jobs"]
    assert [j["period"] for j in jobs_out] == ["09/2021 – 06/2024", "03/2025 – 04/2025", "05/2025 – 12/2025",
                                               "12/2024 – 2026"]
    assert jobs_out[0]["company"] == "cua hang thoi trang tre em Mau Kid"
    assert jobs_out[0]["role"].startswith("Nhan vien ban hang")
    assert (jobs_out[1]["role"], jobs_out[1]["company"]) == ("Thuc tap giang day", "truong Trung hoc co so Mau")
    assert jobs_out[3]["role"] == "Nhan vien ban hang - to chuc workshop"
    tags = [t for s in cv["sections"] if s["type"] == "tags" for t in s["tags"]]
    assert tags and not any(ch.isdigit() for t in tags for ch in t)


# CV 2 trang kiểu "Implementation Executive": đầu trang 2 nhắc lại tên + liên hệ và dòng "Công ty (tiếp theo)" không được
# làm bộ luật bỏ cấu trúc kinh nghiệm; tiêu đề dự án in hoa dài là tên nhóm; dòng nghiêng dưới công ty là mô tả công ty;
# bảng "Nhãn⇥Nội dung" của mục kỹ năng giữ nguyên một mục dù nhãn trùng tiêu đề ("Công cụ", "Ngoại ngữ"); "Draw.io" giữ
def test_page_break_lines_caps_project_titles_and_skill_label_table():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)

    # Chữ trang 1
    def t1(x, y, text, font="helv", size=10.0):
        p1.insert_text((x, y), text, fontname=font, fontsize=size)

    t1(43, 50, "NGUYEN THI HOA", "hebo", 20)
    t1(43, 75, "Chuyen vien trien khai phan mem")
    t1(43, 90, "0987654321 | hoa.fake@example.com")
    t1(43, 130, "KINH NGHIEM LAM VIEC", "hebo", 12)
    t1(43, 155, "Business Analyst / QA", "hebo", 10.6)
    t1(480, 155, "08/2025 - 11/2026")
    t1(43, 170, "Cong ty Mau")
    t1(43, 185, "Nen tang POS cho ban le va F&B (san pham cot loi)", "heit", 9)
    t1(56, 200, "• Trien khai cho 10 khach hang kem ho tro go-live", size=9.3)
    t1(56, 214, "• Viet hon 2.500 test case va kiem thu hoi quy tren staging", size=9.3)
    t1(43, 240, "DIEM KHAC BIET CUA TOI", "hebo", 9.3)
    t1(56, 255, "• Giai quyet dung van de cua khach hang khi tich hop API ngan hang", size=9.3)
    p2 = doc.new_page(width=595, height=842)

    # Chữ trang 2
    def t2(x, y, text, font="helv", size=9.3):
        p2.insert_text((x, y), text, fontname=font, fontsize=size)

    t2(43, 20, "Nguyen Thi Hoa · Chuyen vien trien khai phan mem")
    t2(350, 20, "hoa.fake@example.com · 0987654321")
    t2(43, 60, "Cong ty Mau (tiep theo)", size=10)
    t2(43, 80, "TICH HOP THANH TOAN NGAN HANG CHO LIEN HIEP HOP TAC XA MIEN NAM", "hebo")
    t2(56, 95, "• Mo ta luong thanh toan hai chieu giua hop tac xa va thanh vien")
    t2(56, 110, "• De xuat doi soat tu dong khi giao dich khop voi don hang")
    t2(43, 140, "Thuc tap sinh Product Owner", "hebo", 10.6)
    t2(480, 140, "03/2025 - 06/2025")
    t2(43, 155, "Cong ty Thu Nghiem", size=10)
    t2(56, 170, "• Thu thap yeu cau va viet tai lieu nghiep vu truoc khi phat hanh")
    t2(43, 210, "KY NANG", "hebo", 12)
    rows = [("Trien khai", "Khao sat nhu cau · Dao tao nguoi dung · Ho tro go-live"),
            ("Tai lieu", "Huong dan su dung · Tai lieu dao tao · Release note"),
            ("Cong cu", "Jira · Figma · Draw.io · Postman · SQL"),
            ("Cong cu AI", "ChatGPT · NotebookLM"),
            ("Ky nang mem", "Giao tiep voi khach hang · Lam viec nhom"),
            ("Ngoai ngu", "Tieng Viet (ban ngu) · Tieng Anh (trung cap)")]
    for k, (label, value) in enumerate(rows):
        t2(43, 235 + 18 * k, label, "hebo")
        t2(136, 235 + 18 * k, value)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "trien_khai.pdf"), None).cv
    exp = next(s for s in cv["sections"] if s["title"] == "KINH NGHIEM LAM VIEC")
    assert exp["type"] == "experience"
    jobs = exp["jobs"]
    assert [(j["role"], j["company"]) for j in jobs] == [("Business Analyst / QA", "Cong ty Mau"),
                                                          ("Thuc tap sinh Product Owner", "Cong ty Thu Nghiem")]
    assert [m["text"] for m in jobs[0]["meta"]] == ["Nen tang POS cho ban le va F&B (san pham cot loi)"]
    titles = [g["title"] for g in jobs[0]["groups"]]
    assert titles == [None, "DIEM KHAC BIET CUA TOI", "TICH HOP THANH TOAN NGAN HANG CHO LIEN HIEP HOP TAC XA MIEN NAM"]
    text = str(cv["sections"])
    assert "Nguyen Thi Hoa" not in text and "tiep theo" not in text
    skills = [s for s in cv["sections"] if s["title"] in ("KY NANG", "Cong cu", "Ngoai ngu", "Ky nang mem")]
    assert len(skills) == 1 and skills[0]["type"] == "cards"
    cards = {c["title"]: c["items"] for c in skills[0]["cards"]}
    assert list(cards) == [label for label, _ in rows]
    assert cards["Cong cu"] == ["Jira · Figma · Draw.io · Postman · SQL"]


# Mô tả trong ô thẻ bị ngắt dòng (ô lưới không tự nối): dòng mở đầu chữ thường nối vào ý trước nếu ý trước chưa hết câu
def test_cards_join_wrapped_cell_lines():
    from services.extraction.rules.content import dispatch
    from services.extraction.rules.content.items import Item
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure.sections import RawSection

    # Một ý một dòng; in đậm = tên thẻ
    def item(text, bold=False):
        return Item(text, text, [Line(text, [Span(text, bold, False)], cell=True)])

    items = [item("Khao sat nhu cau", True), item("Tim hieu quy trinh hien tai cua"), item("khach hang va doi chieu"),
             item("Dao tao nguoi dung", True), item("Dao tao theo vai tro."), item("con dong sau cau da ket thuc")]
    cards = dispatch.build_cards(RawSection("NANG LUC COT LOI", "competencies", "bullets", "vi"), items).section["cards"]
    assert cards == [{"title": "Khao sat nhu cau", "items": ["Tim hieu quy trinh hien tai cua khach hang va doi chieu"]},
                     {"title": "Dao tao nguoi dung", "items": ["Dao tao theo vai tro.", "con dong sau cau da ket thuc"]}]

    # Ô lưới tên công cụ viết thường (cạnh nhau hoặc ngay dưới nhau): mỗi ô là một ý, không nối thành một câu
    def cell(text, x, y, bold=False):
        return Item(text, text, [Line(text, [Span(text, bold, False)], x0=x, y0=y, x1=x + 40, y1=y + 10, cell=True)])

    grid = [cell("Cong cu", 50, 100, True), cell("Git", 50, 120), cell("npm", 150, 120), cell("webpack", 50, 140),
            cell("jQuery", 150, 140)]
    cards = dispatch.build_cards(RawSection("KY NANG", "skills", "bullets", "vi"), grid).section["cards"]
    assert cards == [{"title": "Cong cu", "items": ["Git", "npm", "webpack", "jQuery"]}]

    # Gạch đầu dòng ngắn bị ngắt xuống dòng ("• Your" / "literature") vẫn nối; chữ ở cột bên cạnh thì không
    short = cell("Your", 50, 120)
    short.bullet = True
    grid = [cell("Ky nang", 50, 100, True), short, cell("literature", 50, 134), cell("nghiem thu", 220, 140)]
    cards = dispatch.build_cards(RawSection("KY NANG", "skills", "bullets", "vi"), grid).section["cards"]
    assert cards == [{"title": "Ky nang", "items": ["Your literature", "nghiem thu"]}]


# "Kỹ sư" và "Cử nhân" là hai văn bằng khác nhau: ô trình độ ghi đúng tên bằng, bản tiếng Anh ra "Bachelor of Engineering"
def test_engineer_degree_is_not_bachelor():
    from services.extraction.rules import analysis
    edu = lambda *titles: {"sections": [{"type": "education", "title": "HOC VAN", "education": [
        {"title": t, "detail": "Truong Dai hoc Mau", "period": "2014 – 2019", "note": ""} for t in titles]}]}
    assert analysis.highest_degree(edu("Ky su Cong nghe thong tin")) == "Kỹ sư"
    assert analysis.highest_degree(edu("Cu nhan Ke toan")) == "Cử nhân"
    assert analysis.highest_degree(edu("Bachelor of Engineering in Mechanics"), "en") == "Bachelor of Engineering"
    assert analysis.highest_degree(edu("Bachelor of Science")) == "Cử nhân"
    assert analysis.highest_degree(edu("Ky su Xay dung", "Thac si Quan tri")) == "Thạc sĩ"


# Chức danh dài chạm lề phải, dòng dưới CHỈ ghi một mốc ("THANG 12/2021"): mốc không bị nối vào chức danh và là ngày
# của công việc đó, dù khối công việc này lệch lề vài pt so với các công việc ghi khoảng thời gian
def test_lone_date_under_long_role_is_job_period():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Ghi một dòng chữ
    def t(x, y, text, font="helv", size=10.0):
        p.insert_text((x, y), text, fontname=font, fontsize=size)

    t(43, 50, "TRAN MINH ANH", "hebo", 20)
    t(43, 75, "Nhan vien van phong")
    t(43, 120, "KINH NGHIEM LAM VIEC", "hebo", 12)
    t(52, 145, "Trung tam Kiem nghiem Mau - Vien Mau", "hebo", 12)
    t(52, 160, "THUC TAP KIEM NGHIEM VI SINH VAT TRONG THUC PHAM")           # dòng rộng nhất
    t(52, 172, "THANG 12/2021")
    t(58, 188, "• Dinh luong vi sinh vat hieu khi trong mau thuc pham")
    t(58, 202, "• Lap bao cao ket qua kiem nghiem moi tuan")
    t(43, 230, "Cong ty Mau Hanh Chinh", "hebo", 12)
    t(43, 245, "NHAN VIEN HANH CHINH")
    t(43, 257, "THANG 5/2024 - THANG 11/2025")
    t(58, 273, "• Quan ly va luu tru ho so khach hang theo dot")
    t(43, 310, "KY NANG", "hebo", 12)
    t(58, 330, "• Tin hoc van phong")
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "van_phong.pdf"), None).cv
    exp = next(s for s in cv["sections"] if s["title"] == "KINH NGHIEM LAM VIEC")
    assert exp["type"] == "experience"
    assert [(j["role"], j["company"]) for j in exp["jobs"]] == [
        ("THUC TAP KIEM NGHIEM VI SINH VAT TRONG THUC PHAM", "Trung tam Kiem nghiem Mau - Vien Mau"),
        ("NHAN VIEN HANH CHINH", "Cong ty Mau Hanh Chinh")]
    assert exp["jobs"][0]["period"] and "12/2021" in exp["jobs"][0]["period"]



# Bảng cột khoá (ngày + công ty bên trái, chức danh + gạch đầu dòng bên phải) dưới vùng 2 cột Thông tin | Học vấn,
# nối sang đầu trang sau; đoạn giới thiệu mở bằng "•" vẫn giữ trong mục tiêu
def test_key_column_table_reads_row_by_row_across_pages():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)

    # Ghi một dòng chữ
    def t(p, x, y, text, font="helv", size=9.0):
        p.insert_text((x, y), text, fontname=font, fontsize=size)

    t(p1, 198, 60, "TRAN THI MAU", "hebo", 22)
    t(p1, 198, 85, "Tro ly kinh doanh", size=12)
    t(p1, 198, 110, "• Muc tieu ngan han: Tiep nhan va lam chu quy trinh quan ly don hang, hop")
    t(p1, 198, 122, "dong tai Quy Cong Ty trong thoi gian som nhat va ho tro doi ngu kinh doanh.")
    t(p1, 198, 140, "• Muc tieu dai han: Tro thanh mot truong nhom dieu phoi kinh doanh chuyen nghiep")
    t(p1, 198, 152, "va toi uu hoa cac quy trinh quan ly khach hang cho cong ty.")
    t(p1, 55, 230, "THONG TIN CA NHAN", "hebo", 13)
    t(p1, 53, 255, "Quan Mau, Thanh pho Mau")
    t(p1, 53, 270, "Tieng Anh giao tiep")
    t(p1, 302, 230, "HOC VAN", "hebo", 13)
    t(p1, 300, 255, "Truong Dai Hoc Mau")
    t(p1, 300, 270, "Ngon Ngu Anh")
    t(p1, 300, 285, "2013 - 2017")
    t(p1, 53, 325, "KINH NGHIEM LAM VIEC", "hebo", 13)
    for top, company, role in ((345, "CONG TY CO PHAN MAU A", "Tro ly kinh doanh A"),
                               (460, "CONG TY CO PHAN MAU B", "Tro ly kinh doanh B")):
        t(p1, 54, top, "06/2023 - 04/2026" if top > 400 else "06/2026 - 10/2026")
        t(p1, 54, top + 14, company, "hebo")
        t(p1, 227, top, role, "hebo")
        for k in range(4):
            t(p1, 230, top + 13 + 12 * k, f"• Theo doi don hang, hop dong va bao cao doanh so cua bo phan so {k + 1}")
    p2 = doc.new_page(width=595, height=842)
    t(p2, 54, 50, "11/2021 - 04/2023")
    t(p2, 54, 64, "NGAN HANG MAU C", "hebo")
    t(p2, 227, 50, "Sale Officer", "hebo")
    for k in range(3):
        t(p2, 230, 63 + 12 * k, f"• Tim kiem va cham soc khach hang ca nhan theo danh sach so {k + 1}")
    t(p2, 55, 150, "KY NANG", "hebo", 13)
    t(p2, 302, 150, "HOAT DONG", "hebo", 13)
    for k in range(5):
        t(p2, 56, 172 + 12 * k, f"• Ky nang lam viec nhom va giao tiep so {k + 1}")
        t(p2, 302, 172 + 12 * k, f"• Cong tac vien su kien cong dong so {k + 1}")
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "bang_cot_khoa.pdf"), None).cv
    exp = next(s for s in cv["sections"] if s["type"] == "experience")
    assert [(j["company"], j["role"]) for j in exp["jobs"]] == [
        ("CONG TY CO PHAN MAU A", "Tro ly kinh doanh A"), ("CONG TY CO PHAN MAU B", "Tro ly kinh doanh B"),
        ("NGAN HANG MAU C", "Sale Officer")]
    assert all(len(j["groups"][0]["bullets"]) >= 3 for j in exp["jobs"])
    edu = next(s for s in cv["sections"] if s["type"] == "education")
    assert len(edu["education"]) == 1                      # gạch đầu dòng công việc không lọt sang Học vấn
    intro = cv["sections"][0]
    assert sum(("Muc tieu ngan han" in x or "Muc tieu dai han" in x)
               for x in intro.get("bullets") or intro.get("paragraphs") or []) == 2


# CV 2 cột, cột trái không tiêu đề: cột liên hệ không nhãn (ngày sinh, SĐT, link, địa chỉ, năm chứng chỉ) không bị xếp
# thành mục Kinh nghiệm (lộ địa chỉ); cột trái liệt kê việc làm có khoảng thời gian thật thì vẫn thành Kinh nghiệm,
# còn dòng địa chỉ lẫn trong đó ở lại phần đầu CV để bị xoá
def test_untitled_left_column_contact_not_experience():
    import json

    def build(left):
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)

        def put(x, y, s, f="helv", z=9.0):
            page.insert_text((x, y), s, fontname=f, fontsize=z)
        put(30, 80, "TRAN VAN MAU", "hebo", 20)
        put(30, 100, "Ke toan tong hop", z=11)
        for k, s in enumerate(left):
            put(30, 140 + 16 * k, s)
        put(260, 80, "HOC VAN", "hebo", 13)
        put(260, 98, "Dai hoc Kinh te Mau")
        put(470, 98, "2014 - 2018")
        put(260, 130, "KY NANG", "hebo", 13)
        put(272, 148, "- Excel nang cao")
        put(272, 162, "- Phan mem MISA")
        put(260, 194, "HOAT DONG", "hebo", 13)
        put(272, 212, "- Tinh nguyen vien CLB Ke toan tre, to chuc hoi thao nghe nghiep")
        data = doc.tobytes()
        doc.close()
        res = extractor.RulesExtractor().extract(ext_base.SourceDoc(data, "x.pdf", "", "", keep_contact=False), None)
        return res.cv

    contact = ["15/08/1996", "0901234567", "mau.fake@example.com", "facebook.com/tran.van.mau.fake",
               "12 Nguyen Trai, Phuong Mau, Quan 1, TP HCM", "IELTS 6.5 - 2021", "Tin hoc van phong MOS 2019"]
    cv = build(contact)
    assert [s["type"] for s in cv["sections"] if s["type"] == "experience"] == []
    text = json.dumps(cv["sections"], ensure_ascii=False)
    assert all(p not in text for p in ("Nguyen Trai", "facebook", "0901234567", "15/08/1996", "mau.fake"))

    jobs = ["Cong ty Mau A", "01/2020 - 12/2022", "Ke toan vien", "12 Nguyen Trai, Phuong Mau, Quan 1, TP HCM",
            "Cong ty Mau B", "01/2023 - Nay", "Ke toan truong"]
    cv = build(jobs)
    exp = next(s for s in cv["sections"] if s["type"] == "experience")
    assert "Cong ty Mau A" in json.dumps(exp, ensure_ascii=False)
    assert "Nguyen Trai" not in json.dumps(cv["sections"], ensure_ascii=False)


# Gộp bảng tóm tắt kinh nghiệm vào mục chi tiết: chỉ khớp theo thời gian khi chức danh không khác hẳn (việc song song
# không gán nhầm công ty, chức danh trong bảng không mất); cảnh báo/độ tin cậy dời đúng mục và công việc mới
def test_merge_summary_experience_matches_and_remaps_paths():
    period = "01/2020 – 12/2022"

    # Bốn mục: Mục tiêu, Tóm tắt (bảng), Chi tiết (thiếu công ty), Học văn
    def secs(detail_role):
        return [
            {"type": "text", "title": "Muc tieu", "paragraphs": ["x"]},
            {"type": "experience", "title": "Tom tat", "jobs": [
                {"company": "Cong ty A", "role": "Ke toan", "period": period},
                {"company": "Cong ty B", "role": "Thu ky", "period": "2018 – 2019"}]},
            {"type": "experience", "title": "Chi tiet", "jobs": [
                {"company": "", "role": detail_role, "period": period, "groups": [{"title": None, "bullets": ["y"]}]}]},
            {"type": "education", "title": "Hoc van", "education": []},
        ]

    s = secs("Truong nhom kinh doanh")
    remap = extractor._merge_summary_experience(s, None)
    assert [x["title"] for x in s] == ["Muc tieu", "Chi tiet", "Hoc van"]
    assert [(j["company"], j["role"]) for j in s[1]["jobs"]] == [
        ("Cong ty A", "Ke toan"), ("Cong ty B", "Thu ky"), ("", "Truong nhom kinh doanh")]
    assert remap("sections[3].education") == "sections[2].education"
    assert remap("sections[2].jobs[0].company") == "sections[1].jobs[2].company"
    assert remap("sections[1].jobs[1].role") == "sections[1].jobs[1].role"
    assert remap("sections[1]") is None and remap("full_name") == "full_name" and remap("") == ""

    s = secs("Ke toan tong hop")
    remap = extractor._merge_summary_experience(s, None)
    assert [(j["company"], j["role"]) for j in s[1]["jobs"]] == [("Cong ty B", "Thu ky"), ("Cong ty A", "Ke toan tong hop")]
    assert remap("sections[1].jobs[0].role") is None                    # việc bảng đã ghép vào việc chi tiết
    assert remap("sections[2].jobs[0].period") == "sections[1].jobs[1].period"


# ----- Lô lỗi CV 12/2026: bảng thông tin không dấu ':', cột ngày ngược, tiêu đề ghép, bảng kẻ khung, địa chỉ lẫn dòng -----

# Dựng PDF giả từ các dòng (x, y, chữ, cỡ, đậm) bằng font có dấu tiếng Việt và bóc bằng bộ luật
def _extract_rows(rows: list[tuple], boxes: list[tuple] = ()) -> dict:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    for x, y, text, size, bold in rows:
        page.insert_text((x, y), text, fontname="hebo" if bold else "helv", fontsize=size)
    for box in boxes:
        page.draw_rect(fitz.Rect(*box))
    data = doc.tobytes()
    doc.close()
    return extractor.RulesExtractor().extract(ext_base.SourceDoc(data, "fake.pdf"), None).cv


# "Ho va ten Le Van An" không dấu ':' vẫn nhận ra họ tên, năm sinh và bỏ số điện thoại
def test_label_rows_without_colon_give_name_and_birth_year():
    cv = _extract_rows([
        (40, 50, "THONG TIN CA NHAN", 13, True), (40, 72, "Ho va ten Le Van An", 11, False),
        (40, 88, "Ngay sinh 03/1993", 11, False), (40, 104, "So dien thoai 0912345678", 11, False),
        (40, 140, "MUC TIEU NGHE NGHIEP", 13, True), (40, 160, "Tro thanh ky su giam sat gioi trong ba nam toi.", 11, False),
    ])
    assert cv["full_name"] == "Le Van An" and cv["birth_year"] == 1993
    assert "0912345678" not in str(cv)


# Câu thường mở đầu bằng từ trùng nhãn, hoặc chỉ có một dòng kiểu nhãn: không thêm dấu ':'
def test_label_colon_needs_at_least_two_rows():
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import personal

    lines = [Line(t, [Span(t)], 0, 20 * i, 100, 20 * i + 10, 0, 10, 0)
             for i, t in enumerate(["Ngày sinh 03/1993", "Thích đọc sách và học hỏi"])]
    personal.add_label_colons(lines)
    assert [l.text for l in lines] == ["Ngày sinh 03/1993", "Thích đọc sách và học hỏi"]


# Tiêu đề có từ đi kèm được nhận khi có kiểu chữ tiêu đề; dòng chữ thường giữa câu thì không
def test_heading_with_extra_words_and_lowercase_wrap():
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure.sections import heading_of

    # Loại mục của một dòng chữ đậm/thường
    def key(text: str, bold: bool) -> str | None:
        ln = Line(text, [Span(text, bold)], 0, 0, 100, 10, 0, 10, 0)
        hit = heading_of(ln)
        return hit[0] if hit else None

    assert key("Kỹ năng bản thân", True) == "skills" and key("PERSONAL ACHIEVEMENTS", True) == "highlights"
    assert key("Dự án nhóm", True) == "projects" and key("Đôi nét về bản thân", True) == "summary"
    assert key("experiences - gained from daily work or", False) is None
    assert rulebook.known_heading_part("Kỹ năng làm việc nhóm") is None


# "Từ năm 2020 đến năm 2022" là khoảng thời gian
def test_period_with_year_word():
    from datetime import date

    from services.extraction.rules.common import dates

    for text in ("Từ năm 2020 đến năm 2022", "năm 2020 - năm 2022"):
        p = dates.find_period(text, date(2026, 12, 1))
        assert p and p.is_range and (p.start[0], p.end[0]) == (2020, 2022), text


# Cột ngày xếp ngược (mốc kết thúc ở trên, bắt đầu ở dưới) được ghép vào đúng công việc, không lọt vào thân việc
def test_reversed_date_column_goes_to_each_job():
    rows = [(40, 50, "LE VAN AN", 20, True), (200, 100, "KINH NGHIEM LAM VIEC", 13, True)]
    jobs = (("Cong ty Co phan Alpha", "Ky su hien truong", "Hien nay", "03/2023"),
            ("Cong ty TNHH Beta", "Nhan vien ke hoach", "05/2022", "05/2020"))
    for k, (company, role, end, start) in enumerate(jobs):
        y = 130 + k * 160
        rows += [(200, y, company, 11, True), (200, y + 18, f"- Chuc vu: {role}", 11, False),
                 (200, y + 36, "- Cong viec phu trach:", 11, True), (200, y + 54, "+ Lap ho so thau va theo doi tien do", 11, False),
                 (200, y + 72, "+ Kiem tra khoi luong", 11, False),
                 (130, y + 45, end if end != "Hien nay" else "Present", 11, True), (130, y + 95, start, 11, True)]
    cv = _extract_rows(rows)
    got = [(j["company"], j["role"], j["period"]) for s in cv["sections"] for j in s.get("jobs", [])]
    assert got == [("Cong ty Co phan Alpha", "Ky su hien truong", "03/2023 – Present"),
                   ("Cong ty TNHH Beta", "Nhan vien ke hoach", "05/2020 – 05/2022")]
    groups = next(s for s in cv["sections"] if s.get("jobs"))["jobs"][0]["groups"]
    assert groups[0]["title"] == "Cong viec phu trach" and len(groups[0]["bullets"]) == 2


# "<ngày>: <chức danh> - <mảng>" ngắt sang dòng đậm dưới; "<chức danh>, <công ty>"; tên công ty có ", LTD" không bị cắt
def test_dated_bold_title_splits_role_and_company():
    cv = _extract_rows([
        (40, 50, "LE VAN AN", 20, True), (40, 100, "WORKING EXPERIENCE", 13, True),
        (40, 130, "September 2015 - September 2018: Relationship Manager - Priority", 11, True),
        (40, 143, "Banking - Alphabank", 11, True), (40, 160, "- Support key customers every week", 11, False),
        (40, 200, "June 2012 - May 2014: Personal Banker, Beta Bank NA", 11, True),
        (40, 216, "- Generate sales revenue", 11, False),
    ])
    jobs = [j for s in cv["sections"] for j in s.get("jobs", [])]
    assert [(j["company"], j["role"]) for j in jobs] == [
        ("Alphabank", "Relationship Manager - Priority Banking"), ("Beta Bank NA", "Personal Banker")]
    assert not any("quản lý" in s["label"].lower() or "management" in s["label"].lower() for s in cv["stats"])

    from services.extraction.rules.content.experience import _split_role_comma
    assert _split_role_comma("PLANNING STAFF AT ALPHA CO., LTD") is None


# Bảng kẻ khung 3 cột: mỗi cột thành một thẻ, không trộn chữ giữa các cột
def test_framed_table_reads_column_by_column():
    cols, top, mid, bottom = (40, 220, 380, 550), 130, 146, 200
    rows = [(40, 50, "LE VAN AN", 20, True), (40, 110, "SKILLS", 13, True)]
    cells = (("Computing", ["MS Word", "MS Excel"]), ("Soft Skills", ["+ Problem solving", "+ Leadership"]),
             ("Languages", ["+ English", "+ French"]))
    boxes = []
    for k, (head, items) in enumerate(cells):
        rows.append((cols[k] + 3, top + 12, head, 9, True))
        rows += [(cols[k] + 3, mid + 12 + 14 * i, t, 9, False) for i, t in enumerate(items)]
        boxes += [(cols[k], top, cols[k + 1], mid), (cols[k], mid, cols[k + 1], bottom)]
    cv = _extract_rows(rows, boxes)
    cards = next(s for s in cv["sections"] if s["type"] == "cards")["cards"]
    assert [(c["title"], c["items"]) for c in cards] == [
        ("Computing", ["MS Word", "MS Excel"]), ("Soft Skills", ["Problem solving", "Leadership"]),
        ("Languages", ["English", "French"])]


# Địa chỉ nhà dính cùng dòng với nội dung khác bị cắt khỏi mục; số liệu và nơi làm việc thì giữ
def test_home_address_inside_section_text_is_removed():
    from services.extraction.rules.structure import personal

    cv = {"sections": [
        {"type": "text", "title": "A", "paragraphs": ["Language: English 12/3 Le Loi Street, District 1, Ho Chi Minh City"]},
        {"type": "bullets", "title": "B", "bullets": ["Quản lý 12 Cửa hàng tại Hà Nội", "Đạt 120 Đơn hàng mỗi tháng"]},
        {"type": "experience", "title": "C", "jobs": [{"company": "X", "groups": [
            {"title": None, "bullets": ["Khai trương chi nhánh 12 Lê Lợi, Quận 1, Hồ Chí Minh"]}]}]}]}
    removed: set[str] = set()
    notes = personal.scrub_cv(cv, removed)
    assert "Le Loi" not in str(cv["sections"][0]) and "Language: English" in cv["sections"][0]["paragraphs"][0]
    assert "address" in removed and any(p == "sections[0].paragraphs[0]" for p, _ in notes)
    assert cv["sections"][1]["bullets"] == ["Quản lý 12 Cửa hàng tại Hà Nội", "Đạt 120 Đơn hàng mỗi tháng"]
    assert "Lê Lợi" in str(cv["sections"][2])


# Ảnh mất tiêu đề "Kinh nghiệm": từ 3 dòng "nơi làm (năm)" ở phần đầu CV được dựng thành mục; ít hơn thì không
def test_headless_jobs_from_name_and_year_lines():
    from datetime import date

    from services.extraction.rules.content.experience import build_experience
    from services.extraction.rules.content.items import logical_items
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure.sections import headless_jobs

    texts = ["Nha hang Alpha (2026)", "Waiter", "Phuc vu khach tai ban an", "Khach san Beta (2016-2018)\tLe tan",
             "Don khach va xep phong", "Cua hang Gamma (since 2021)", "Ban trang suc"]
    pre = [Line(t, [Span(t)], 40, 20 * i, 300, 20 * i + 10, 0, 10, 1) for i, t in enumerate(texts)]
    for k in (2, 4, 6):
        pre[k].bullet = True
    rest, sec = headless_jobs(list(pre), [])
    assert rest == [] and sec.type == "experience"
    jobs = build_experience(sec, logical_items(sec.lines), date(2026, 12, 1)).section["jobs"]
    assert [(j["company"], j["role"]) for j in jobs[:2]] == [("Nha hang Alpha", "Waiter"), ("Khach san Beta", "Le tan")]
    assert jobs[2]["company"] == "Cua hang Gamma" and "2021" in jobs[2]["period"]
    assert headless_jobs(pre[:3], [])[1] is None
    # mảnh câu bị cắt sang ô phải không phải chức danh: bỏ qua, lấy dòng ngắn có từ chức danh ngay dưới tên nơi làm
    pre[2].text, pre[2].spans = "Ho tro chuan bi\tkhai truong.", [Span("Ho tro chuan bi\tkhai truong.")]
    job = build_experience(headless_jobs(list(pre), [])[1], logical_items(pre), date(2026, 12, 1)).section["jobs"][0]
    assert job["role"] == "Waiter"


# "Language: ..." ở khối liên hệ đầu cột phải, sau mục Skills của cột trái: thành mục riêng, dòng dưới vẫn ở phần đầu CV
def test_language_line_in_right_header_is_kept():
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure.sections import split_sections

    rows = [("SKILLS", 0, 100, 14), ("Excel", 0, 120, 10), ("Language: English - Thai", 1, 40, 10), ("0912345678", 1, 55, 10)]
    lines = [Line(t, [Span(t)], 40 + 250 * col, y, 200 + 250 * col, y + 10, 0, size, col) for t, col, y, size in rows]
    pre, out = split_sections(lines)
    assert [ln.text for ln in pre] == ["0912345678"]
    assert [(s.key, [ln.text for ln in s.lines]) for s in out] == [("skills", ["Excel"]), ("languages", ["English - Thai"])]


# Ảnh chân dung bị cắt thành 2 dải sát nhau được ghép lại; hình mũi tên một màu không được chọn làm ảnh chân dung
def test_portrait_joins_tiles_and_skips_flat_drawing():
    import io

    from PIL import Image

    from services import portrait

    # Ảnh PNG có nhiều màu (giống ảnh chụp) hoặc một màu (hình vẽ)
    def png(w: int, h: int, flat: bool) -> bytes:
        im = Image.new("RGB", (w, h), (20, 40, 120))
        if not flat:
            im.putdata([((x * 7) % 256, (y * 5) % 256, (x * y) % 256) for y in range(h) for x in range(w)])
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    # PDF một trang chỉ chứa các ảnh cho trước
    def pdf(images: list[tuple]) -> bytes:
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        for rect, data in images:
            page.insert_image(fitz.Rect(*rect), stream=data, keep_proportion=False)
        out = doc.tobytes()
        doc.close()
        return out

    tiles = [((25, 60, 165, 135), png(280, 150, False)), ((25, 135, 165, 260), png(281, 151, False))]
    assert portrait.extract_photo_from_pdf(pdf([((25, 60, 165, 136), png(280, 152, False))])) is None   # một dải lẻ: quá dẹt
    tiles[1] = ((25, 135, 165, 210), png(281, 151, False))
    assert portrait.extract_photo_from_pdf(pdf(tiles)) is not None
    assert portrait.extract_photo_from_pdf(pdf([((25, 60, 125, 200), png(200, 280, True))])) is None


# Trang nền xám trung bình: chữ trắng và chữ đen đều thành đậm trên nền trắng
def test_mid_tone_page_keeps_white_and_black_ink():
    import numpy as np

    lum = np.full((800, 800), 140, np.uint8)
    lum[200:206, 100:300] = 255
    lum[500:506, 100:300] = 10
    out = ocr._ink_on_mid_tone(lum)[:, :, 0]
    assert out[203, 200] < 60 and out[503, 200] < 60 and out[350, 600] > 240


# Bảng timeline TopCV (trái: chức danh + ngày, hoặc chỉ ngày; phải: công ty + gạch đầu dòng),
# kèm mục Hoạt động dạng DD/MM/YYYY ở trang 2 phía trên cột Kỹ năng
def test_topcv_timeline_left_role_right_company_and_page2_activity():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)

    def t(p, x, y, text, font="helv", size=10.0):
        p.insert_text((x, y), text, fontname=font, fontsize=size)

    t(p1, 165, 55, "TRAN VAN MAU", "hebo", 20)
    t(p1, 430, 22, "nam")
    t(p1, 430, 46, "0912345678")
    t(p1, 430, 70, "ung.vien@example.com")
    t(p1, 430, 95, "02/03/1995")
    t(p1, 18, 220, "Kinh nghiem lam viec", "hebo", 14)

    entries = [
        (255, "Nhan Vien Ban Hang", "8/2017 - 8/2018", "Hoa&mai", [
            "Sap xep quay hang moi ngay",
            "Gioi thieu cac mau san pham moi theo tung mua cho khach den cua hang",
        ]),
        (320, "Sale", "10/2018 - 5/2019", "BDS Binh Minh Xanh", [
            "Goi dien cho khach hang moi",
        ]),
        (385, None, "2/2021 - 12/2021", "Labo rang sao", [
            "Gioi thieu vat lieu tai cac phong kham trong khu vuc",
        ]),
        (450, "Sale", "2/2022 - 10/2022", "456in", [
            "Tim khach tai cac cua hang in an",
        ]),
    ]
    for y, role, period, comp, bullets in entries:
        if role:
            t(p1, 18, y, role, "hebo", 10)
        t(p1, 24, y + 20, period, size=9)
        t(p1, 205, y, comp, "hebo", 10)
        for k, b in enumerate(bullets):
            t(p1, 205, y + 20 + 15 * k, "• " + b, size=9.5)

    p2 = doc.new_page(width=595, height=842)
    t(p2, 18, 35, "Hoat dong", "hebo", 14)
    t(p2, 18, 68, "sale", "hebo", 10)
    t(p2, 24, 90, "1/1/2024 - 10/5/2026", size=9)
    t(p2, 205, 68, "sale cong ty nuoc giai khat Song Xanh", "hebo", 10)
    t(p2, 205, 90, "sale kenh cua hang, quan li khu vuc duoc ban giao.", size=9.5)
    t(p2, 18, 155, "Danh hieu va giai thuong", "hebo", 14)
    t(p2, 24, 195, "2023", size=9)
    t(p2, 60, 195, "nhan vien tieu bieu cua thang", size=9.5)
    t(p2, 220, 345, "Cac ky nang", "hebo", 14)
    t(p2, 220, 385, "Giao tiep, ung xu", "hebo", 9.5)
    t(p2, 220, 405, "Co the trinh bay y tuong ro rang", size=9.5)
    pdf_bytes = doc.tobytes()
    doc.close()

    cv = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "topcv_timeline.pdf"), None).cv
    exp = next(s for s in cv["sections"] if s["type"] == "experience")
    assert [(j["company"], j["role"], j["period"]) for j in exp["jobs"]] == [
        ("Hoa & mai", "Nhan Vien Ban Hang", "8/2017 – 8/2018"),
        ("BDS Binh Minh Xanh", "Sale", "10/2018 – 5/2019"),
        ("Labo rang sao", None, "2/2021 – 12/2021"),
        ("456in", "Sale", "2/2022 – 10/2022"),
    ]
    assert all(j["groups"] and j["groups"][0]["bullets"] for j in exp["jobs"])
    awards = next(s for s in cv["sections"] if "Danh hieu" in s["title"])
    assert all("Song Xanh" not in b for b in awards.get("bullets", []))

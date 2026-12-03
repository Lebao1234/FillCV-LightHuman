"""Kiểm thử hồi quy cấu hình bóc tách (extraction_rules.toml v4) và thuật ngữ dịch cho nhiều mẫu CV."""
import pymupdf as fitz

from services.extraction import base as ext_base
from services.extraction.rules import extractor, ocr, pdf_text, rulebook
from services.translation import nmt


# Kiểm tra rulebook v4 nạp đúng các tiêu đề, nhãn và từ khoá mới.
def test_rulebook_new_headings_labels_and_keywords():
    """Các tiêu đề, nhãn và từ khoá mới trong config/extraction_rules.toml khớp chính xác."""
    rulebook.rules.cache_clear()
    rulebook.rules_hash.cache_clear()

    r = rulebook.rules()
    assert r["version"] == "4"

    # Tiêu đề mục mới (gồm các mẫu CV sáng tạo/Canva)
    assert rulebook.match_heading("HỌC VẤN & CHỨNG CHỈ CHUYÊN MÔN")[0] == "education"
    assert rulebook.match_heading("KỸ NĂNG CHUYÊN MÔN")[0] == "skills"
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
    p1.insert_text((42, 145), "BUI NGUYEN MINH", fontname="hebo", fontsize=16)
    p1.insert_text((42, 165), "NGOC", fontname="hebo", fontsize=16)
    p1.insert_text((42, 185), "Nhan Vien Cham Soc Khach", fontname="hebo", fontsize=10)
    p1.insert_text((42, 198), "Hang", fontname="hebo", fontsize=10)
    p1.insert_text((42, 225), "104/8 Mai Thi Luu, Phuong Tan", fontname="helv", fontsize=9)
    p1.insert_text((42, 238), "Dinh, Quan 1 - TP. Ho Chi Minh", fontname="helv", fontsize=9)
    p1.insert_text((42, 255), "12/11/2004", fontname="helv", fontsize=9)
    p1.insert_text((42, 270), "buinguyenminhngoc9999@gmail.", fontname="helv", fontsize=9)
    p1.insert_text((42, 282), "com", fontname="helv", fontsize=9)
    p1.insert_text((42, 298), "0918 816 990", fontname="helv", fontsize=9)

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

    assert cv["full_name"] == "Bui Nguyen Minh Ngoc"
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
    page.insert_text((240, 80), "KIM HOAN - CONTENT MODERATOR", fontname="hebo", fontsize=18)
    page.insert_text(
        (240, 120),
        "I am looking for a professional working environment to develop management skills and deliver value.",
        fontname="helv",
        fontsize=10,
    )
    canva_bytes = doc_canva.tobytes()
    doc_canva.close()
    assert ocr.pdf_is_picture(canva_bytes) is False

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
    p.insert_text((35, 250), "033-597-4110", fontname="helv", fontsize=9)
    p.insert_text((35, 270), "nguyenkimhoan1199@gmail.com", fontname="helv", fontsize=9)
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

    # Cột phải (x >= 240): KIM HOAN + CONTENT MODERATOR + Intro + EXPERIENCE (3 jobs)
    p.insert_text((285, 55), "KIM HOAN", fontname="hebo", fontsize=24)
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

    assert cv["full_name"] == "Kim Hoan"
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
    p.insert_text((42, 250), "033-597-4110", fontname="helv", fontsize=9)
    p.insert_text((42, 270), "nguyenkimhoan1199@gmail.com", fontname="helv", fontsize=9)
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
    p.insert_text((285, 55), "KIM HOAN", fontname="hebo", fontsize=24)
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
    from services.extraction.rules.pdf_text import Line, Span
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
    from services.extraction.rules import content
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
    p.insert_text((30, 240), "033-597-0001", fontname="helv", fontsize=10)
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

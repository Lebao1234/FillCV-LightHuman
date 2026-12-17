"""Kiểm thử hồi quy cấu hình bóc tách (extraction_rules.toml v4) và thuật ngữ dịch cho nhiều mẫu CV."""
import pymupdf as fitz

from services.extraction import base as ext_base
from services.extraction.rules import extractor, ocr, pdf_text, rulebook
from services.translation import nmt


# Kiểm tra rulebook v5 nạp đúng các tiêu đề, nhãn và từ khoá mới.
def test_rulebook_new_headings_labels_and_keywords():
    """Các tiêu đề, nhãn và từ khoá mới trong config/extraction_rules.toml khớp chính xác."""
    rulebook.rules.cache_clear()
    rulebook.rules_hash.cache_clear()

    r = rulebook.rules()
    assert r["version"] == "7"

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
    p1.insert_text((35, 210), "0981810848", fontname="helv", fontsize=9)
    p1.insert_text((35, 226), "ungvien.v24@example.com", fontname="helv", fontsize=9)

    p1.insert_text((35, 270), "TIN HOC", fontname="hebo", fontsize=11)
    p1.insert_text((35, 290), "• Tin hoc van phong", fontname="helv", fontsize=9)
    p1.insert_text((175, 290), "3 \ue97d", fontname="helv", fontsize=9)

    p1.insert_text((35, 330), "NGOAI NGU", fontname="hebo", fontsize=11)
    p1.insert_text((35, 350), "• Tieng Anh", fontname="helv", fontsize=9)
    p1.insert_text((175, 350), "3 \ue97d", fontname="helv", fontsize=9)

    p1.insert_text((35, 390), "NGUOI LIEN HE", fontname="hebo", fontsize=11)
    p1.insert_text((35, 410), "• Dao Cong Tam", fontname="helv", fontsize=9)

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
    p2.insert_text((35, 95), "0941355613", fontname="helv", fontsize=9)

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

    # 3. Người liên hệ tách đúng khỏi Kinh nghiệm, giữ được SĐT 0941355613 và không bị scan_pii báo lỗi
    ref_sec = next(s for s in cv["sections"] if s["type"] == "references")
    assert len(ref_sec["references"]) == 1
    ref = ref_sec["references"][0]
    assert ref["name"] == "Dao Cong Tam"
    assert "Nam Hung Viet" in (ref["company"] or "")
    assert "Truong phong kinh doanh" in (ref["title"] or "")
    assert ref["phone"] == "0941355613"
    assert checks.scan_pii(cv, keep_contact=False) == []


# Kiểm tra Năng lực cốt lõi dạng cards không bị hạ thành bullets, chức danh bullet không đậm trước công ty, và tiêu đề 'Hoat dong&So thich'.
def test_cards_with_colon_bullets_unbold_bullet_role_and_tight_ampersand_heading():
    """Thẻ năng lực có '• Tiêu đề:' giữ dạng cards; bullet chức danh trước dòng ngày/công ty không bị dính job trên; 'Hoat dong&So thich' tách mục."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)

    # Cột trái (x < 210)
    p.insert_text((35, 120), "Thong tin ca nhan", fontname="hebo", fontsize=11)
    p.insert_text((35, 140), "0983811691", fontname="helv", fontsize=9)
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
        "Dao Cong Tam · 0941355613\n"
        "Thong tin lien he cua nguoi tham chieu duoc cung cap khi co yeu cau.\n"
        "HOAT DONG\n"
        "CLB thien nguyen\n"
    )
    cleaned = checks._strip_reference_phones(pdf_text_sample, "vi")
    assert checks.scan_text(cleaned, keep_contact=False) == []

    # SĐT ứng viên ngoài khối Người liên hệ vẫn phải bị bắt lỗi
    leak_sample = "MUC TIEU\nLien he 0981810848\n" + pdf_text_sample
    violations = checks.scan_text(checks._strip_reference_phones(leak_sample, "vi"), keep_contact=False)
    assert any(v[1] == "0981810848" for v in violations)


# Kiểm tra CV 2 cột kiểu TopCV có icon ở tiêu đề (💡 Học vấn, 🖹 Chứng chỉ), ngày tách dòng và Toà án
def test_two_column_icon_headings_split_date_and_court_company():
    """Tiêu đề có icon Unicode vẫn tách được Học vấn/Chứng chỉ; công việc có ngày xuống dòng không biến thành vị trí con."""
    from datetime import date

    from services.extraction.rules import content, sections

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

    from services.extraction.rules import content, sections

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
    assert titles[:2] == ["Summary", "Career Objective"]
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

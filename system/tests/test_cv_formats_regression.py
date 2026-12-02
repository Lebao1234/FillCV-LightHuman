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
    assert "GPA: 3.2/4.0" in (edu[0]["detail"] or "")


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

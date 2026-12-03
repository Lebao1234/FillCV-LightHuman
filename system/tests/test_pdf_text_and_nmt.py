"""Kiểm thử sửa lỗi dính chữ trong pdf_text và sót tiếng Anh khi dịch en -> vi trong nmt."""
import pymupdf as fitz

from core import pipeline
from services.extraction import base as ext_base
from services.extraction.rules import extractor, pdf_text, sections
from services.pdf import render
from services.translation import nmt


class _FakeEnViEngine:
    name = "fake-en-vi"
    targets = ("en", "vi")
    online = False

    def translate(self, texts: list[str], target: str = "en") -> list[str]:
        mapping = {
            "CORE COMPETENCIES": "Năng lực cốt lõi",
            "Vendor Management": "Quản lý nhà cung cấp",
            "Led team tại Hà Nội": "Dẫn dắt đội ngũ tại Hà Nội",
            "Managed 5 engineers": "Quản lý 5 kỹ sư",
        }
        return [mapping.get(t, f"[VI] {t}") for t in texts]


def test_raw_lines_inserts_space_between_separated_spans():
    """Hai span cùng dòng cách nhau > 0.16 * size nhưng không có ký tự space ở cuối/đầu phải được chèn dấu cách."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Vẽ 2 đoạn chữ tách rời nhau ~3.5pt (khoảng cách từ bình thường) bằng 2 font khác nhau để PyMuPDF tách span
    page.insert_text((72, 100), "Kinh nghiem", fontname="helv", fontsize=11)
    w = fitz.get_text_length("Kinh nghiem", fontname="helv", fontsize=11)
    page.insert_text((72 + w + 3.5, 100), "lam viec", fontname="hebo", fontsize=11)
    # Dấu chấm sát chữ trước (gap ~ 0.5pt) không được chèn dấu cách
    w2 = fitz.get_text_length("lam viec", fontname="hebo", fontsize=11)
    page.insert_text((72 + w + 3.5 + w2 + 0.5, 100), ".", fontname="helv", fontsize=11)

    lines = pdf_text._raw_lines(page, 0)
    doc.close()

    assert len(lines) == 1
    assert lines[0].text == "Kinh nghiem lam viec."


def test_raw_lines_fixes_tight_intraspan_word_sticking():
    """Khi khoảng cách từ trong cùng 1 span chỉ ~1.4pt (PyMuPDF dict mặc định dính chữ), rawdict vẫn tách được dấu cách."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    w = fitz.get_text_length("Kinh", fontname="helv", fontsize=11)
    page.insert_text((50, 100), "Kinh", fontname="helv", fontsize=11)
    page.insert_text((50 + w + 1.4, 100), "nghiem", fontname="helv", fontsize=11)

    # Xác nhận get_text('dict') mặc định của PyMuPDF thực sự bị dính chữ ở gap=1.4pt
    raw_dict_text = page.get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["text"]
    assert raw_dict_text == "Kinhnghiem"

    lines = pdf_text._raw_lines(page, 0)
    doc.close()

    assert len(lines) == 1
    assert lines[0].text == "Kinh nghiem"


def test_translate_en_to_vi_covers_custom_titles_tags_and_mixed_lines():
    """Dịch Anh -> Việt phải dịch cả tiêu đề mục ngoài bảng chuẩn, tag nhiều từ và câu lẫn tên địa danh Việt."""
    cv = {
        "full_name": "Nguyen Van A",
        "target_title": "Project Manager",
        "language": "en",
        "stats": [{"value": "5+ years", "label": "Experience"}],
        "sections": [
            {"title": "CORE COMPETENCIES", "type": "tags", "tags": ["Vendor Management", "Python", "AWS"]},
            {
                "title": "WORK EXPERIENCE",
                "type": "experience",
                "jobs": [
                    {
                        "company": "ABC Co., Ltd.",
                        "period": "Jan 2020 - Present",
                        "role": "Lead",
                        "meta": [],
                        "groups": [{"title": None, "bullets": ["Led team tại Hà Nội", "Managed 5 engineers"]}],
                        "sub_roles": [],
                    }
                ],
            },
        ],
    }

    nmt.set_engine(_FakeEnViEngine())
    try:
        res = nmt.translate_cv(cv, target="vi")
    finally:
        nmt.set_engine(None)

    out = res.cv
    assert out["stats"][0]["value"] == "5+ năm"
    sec_comp = out["sections"][0]
    assert sec_comp["title"] == "NĂNG LỰC CỐT LÕI"
    assert sec_comp["tags"][0] == "Quản lý nhà cung cấp"
    assert sec_comp["tags"][1] == "Python"
    assert sec_comp["tags"][2] == "AWS"

    bullets = out["sections"][1]["jobs"][0]["groups"][0]["bullets"]
    assert bullets[0] == "Dẫn dắt đội ngũ tại Hà Nội"
    assert bullets[1] == "Quản lý 5 kỹ sư"


def test_compound_heading_with_more_than_8_words_and_page_footer_drop():
    """Tiêu đề ghép dài (>8 từ cả cụm nhưng vế đầu <=8 từ) vẫn tách mục mới; chân trang Page 1 of 1 bị bỏ."""
    ln = pdf_text.Line(
        text="KỸ NĂNG CHUYÊN MÔN & THÔNG TIN BỔ SUNG",
        spans=[pdf_text.Span("KỸ NĂNG CHUYÊN MÔN & THÔNG TIN BỔ SUNG", bold=True)],
        bullet=True,
    )
    hit = sections.heading_of(ln)
    assert hit is not None
    assert hit[0] == "skills"
    assert hit[1] == "tags"

    footer = pdf_text.Line(text="Hồ sơ ứng tuyển – Trình Dược Viên – Page 1 of 1", y0=810, y1=820, size=10)
    footer._edge = True
    body = pdf_text.Line(text="Kinh nghiệm làm việc", y0=120, y1=132, size=11)
    kept = pdf_text._drop_running_lines([body, footer])
    assert kept == [body]


def test_extract_cv_header_experience_no_date_and_two_col_tables():
    """Mô phỏng đúng bố cục một CV bán hàng dược mỹ phẩm (dữ liệu giả): tên ngang hàng liên hệ, kinh nghiệm không ngày, bảng 2 cột."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    # Phần đầu trang: tên + chức danh bên trái, liên hệ bên phải
    p.insert_text((110, 62), "TRAN THI MINH AN", fontname="hebo", fontsize=20)
    p.insert_text((110, 86), "NHAN VIEN SALE DUOC MY PHAM", fontname="hebo", fontsize=11)
    p.insert_text((420, 56), "Dien thoai: 0900000000", fontname="helv", fontsize=10)
    p.insert_text((420, 72), "Email: an.test@example.com", fontname="helv", fontsize=10)
    p.insert_text((420, 88), "Nam sinh: 1990", fontname="helv", fontsize=10)
    p.insert_text((420, 104), "Khu vuc: Tan Binh, TP.HCM", fontname="helv", fontsize=10)

    # Mục tiêu nghề nghiệp
    p.insert_text((42, 145), "MUC TIEU NGHE NGHIEP", fontname="hebo", fontsize=12)
    p.insert_text((48, 170), "Ung dung nen tang chuyen mon nganh Duoc de phat trien doanh so ben vung.", fontname="helv", fontsize=10)

    # Kinh nghiệm làm việc (không có mốc thời gian, không có chữ Công ty)
    p.insert_text((42, 210), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=12)
    p.insert_text((42, 232), "Beauty Advisor (Chuyen vien Tu van Duoc My Pham)", fontname="hebo", fontsize=10)
    p.insert_text((42, 248), "Nhan hang Obagi Medical", fontname="hebo", fontsize=10)
    p.insert_text((42, 268), "• Truc tiep tu van, danh gia tinh trang da va thiet ke phac do.", fontname="helv", fontsize=10)
    p.insert_text((42, 284), "• Giai thich ro co che hoat dong cua hoat chat manh.", fontname="helv", fontsize=10)

    # Học vấn & chứng chỉ (bảng 2 cột)
    p.insert_text((42, 325), "HOC VAN & CHUNG CHI CHUYEN MON", fontname="hebo", fontsize=12)
    p.insert_text((42, 350), "Chuyen nganh Duoc", fontname="hebo", fontsize=10)
    p.insert_text((210, 350), "Nam vung kien thuc doc hieu bang thanh phan hoat chat", fontname="helv", fontsize=10)
    p.insert_text((42, 365), "Tot nghiep: Cao Dang Duoc", fontname="hebo", fontsize=10)
    p.insert_text((210, 365), "len cau truc da de tu van an toan.", fontname="helv", fontsize=10)

    p.insert_text((42, 405), "Chung chi Cham soc da co ban", fontname="hebo", fontsize=10)
    p.insert_text((210, 405), "Dao tao bai ban ve giai phau sinh ly da va benh ly", fontname="helv", fontsize=10)
    p.insert_text((42, 420), "Benh vien Da Lieu TP.HCM", fontname="hebo", fontsize=10)
    p.insert_text((210, 420), "thuong gap va quy trinh cham soc da", fontname="helv", fontsize=10)
    p.insert_text((210, 435), "chuan y khoa.", fontname="helv", fontsize=10)

    # Kỹ năng chuyên môn & thông tin bổ sung (bảng 2 cột có dòng tiêu đề)
    p.insert_text((42, 475), "KY NANG CHUYEN MON & THONG TIN BO SUNG", fontname="hebo", fontsize=12)
    p.insert_text((42, 498), "Nhom Ky Nang", fontname="hebo", fontsize=10)
    p.insert_text((210, 498), "Nang Luc Ung Dung Thuc Te", fontname="hebo", fontsize=10)
    p.insert_text((42, 520), "Kien thuc Duoc my pham", fontname="hebo", fontsize=10)
    p.insert_text((210, 520), "Phan tich thanh phan, lua chon nong do va phoi hop", fontname="helv", fontsize=10)
    p.insert_text((210, 535), "cac hoat chat treatment phu hop voi tung loai da.", fontname="helv", fontsize=10)
    p.insert_text((42, 560), "Tu van & Chot don (Sales)", fontname="hebo", fontsize=10)
    p.insert_text((210, 560), "Khai thac dung nhu cau, tu van thuyet phuc kheo leo.", fontname="helv", fontsize=10)

    # Chân trang Page 1 of 1
    p.insert_text((42, 815), "Ho so ung tuyen - Trinh Duoc Vien", fontname="helv", fontsize=9)
    p.insert_text((500, 815), "Page 1 of 1", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "cv.pdf", "", "", keep_contact=False), None)
    cv = res.cv

    assert cv["full_name"] == "Tran Thi Minh An"
    assert cv["target_title"] == "Nhan Vien Sale Duoc My Pham"
    assert cv["birth_year"] == 1990
    assert "Số điện thoại" in cv["model_notes"]["removed"]
    assert "Email" in cv["model_notes"]["removed"]

    sec_by_type = {s["type"]: s for s in cv["sections"]}
    assert "experience" in sec_by_type
    jobs = sec_by_type["experience"]["jobs"]
    assert len(jobs) == 1
    assert "Beauty Advisor" in (jobs[0]["role"] or "")
    assert "Obagi Medical" in jobs[0]["company"]
    assert len(jobs[0]["groups"][0]["bullets"]) == 2

    edu = sec_by_type["education"]["education"]
    assert len(edu) == 2
    assert "Cao Dang Duoc" in edu[0]["title"]
    assert "Nam vung kien thuc" in (edu[0]["detail"] or "")
    assert "Chung chi Cham soc da co ban" in edu[1]["title"]
    assert "chuan y khoa" in (edu[1]["detail"] or "")

    # Bảng "nhóm kỹ năng | mô tả": giữ cả cột mô tả (thẻ năng lực), không chỉ lấy tên nhóm
    assert "cards" in sec_by_type
    skill_cards = sec_by_type["cards"]["cards"]
    assert [c["title"] for c in skill_cards] == ["Kien thuc Duoc my pham", "Tu van & Chot don (Sales)"]
    assert all(len(c["items"]) == 1 and len(c["items"][0].split()) > 6 for c in skill_cards)
    assert all("Page 1 of 1" not in c["title"] + " ".join(c["items"]) for c in skill_cards)


def test_experience_without_dates_and_non_bold_headers():
    """Mục kinh nghiệm không ghi ngày và font không có cờ bold vẫn tách được chức danh + công ty + gạch đầu dòng."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((110, 62), "TRAN THI MINH AN", fontname="hebo", fontsize=20)
    p.insert_text((42, 130), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=12)
    p.insert_text((42, 152), "Beauty Advisor (Chuyen vien Tu van Duoc My Pham)", fontname="helv", fontsize=10)
    p.insert_text((42, 168), "Nhan hang Obagi Medical", fontname="helv", fontsize=10)
    p.insert_text((42, 188), "• Truc tiep tu van va danh gia tinh trang da.", fontname="helv", fontsize=10)
    p.insert_text((42, 204), "• Quan ly ton kho tai quay va bao cao doanh so.", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "cv.pdf", "", ""), None)
    exp = next(s for s in res.cv["sections"] if s["type"] == "experience")
    assert len(exp["jobs"]) == 1
    assert "Beauty Advisor" in (exp["jobs"][0]["role"] or "")
    assert exp["jobs"][0]["company"] == "Nhan hang Obagi Medical"
    assert len(exp["jobs"][0]["groups"][0]["bullets"]) == 2


# Dấu "+" đầu dòng: "+ 3 năm..." là gạch đầu dòng; "+84 912...", "+945 033 001" là SĐT nên giữ nguyên dấu "+"
def test_strip_bullet_plus_sign_number_vs_phone():
    # Chạy _strip_bullet trên một dòng chữ, trả (có phải gạch đầu dòng, chữ còn lại)
    def strip(text: str) -> tuple[bool, str]:
        ln = pdf_text.Line(text)
        pdf_text._strip_bullet(ln)
        return ln.bullet, ln.text

    assert strip("+ 3 năm kinh nghiệm bán hàng") == (True, "3 năm kinh nghiệm bán hàng")
    assert strip("+ 5 dự án triển khai ERP") == (True, "5 dự án triển khai ERP")
    assert strip("+ Quản lý nhóm 3 người") == (True, "Quản lý nhóm 3 người")
    assert strip("+84 912 345 678") == (False, "+84 912 345 678")
    assert strip("+945 033 001") == (False, "+945 033 001")
    assert strip("- 2019 chuyển công tác") == (False, "- 2019 chuyển công tác")


# Số liệu có dấu "+" trong mô tả công việc ("+20.000.000 VND") không bị coi là SĐT và không bị xoá khỏi hồ sơ
def test_plus_amount_in_bullet_is_kept_and_phone_is_removed():
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 62), "TRAN THI MAU", fontname="hebo", fontsize=20)
    p.insert_text((42, 84), "Dien thoai: +84 900 111 222", fontname="helv", fontsize=10)
    p.insert_text((42, 130), "KINH NGHIEM LAM VIEC", fontname="hebo", fontsize=12)
    p.insert_text((42, 152), "Cong ty TNHH Dich vu Thu Nghiem", fontname="hebo", fontsize=10)
    p.insert_text((42, 168), "Ke toan tong hop", fontname="hebo", fontsize=10)
    p.insert_text((42, 188), "• Doi soat cong no, doanh thu tang +20.000.000 VND moi thang.", fontname="helv", fontsize=10)
    p.insert_text((42, 204), "• Tiet kiem chi phi +1 200 000 000 moi nam.", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "cv.pdf", "", ""), None)
    exp = next(s for s in res.cv["sections"] if s["type"] == "experience")
    bullets = exp["jobs"][0]["groups"][0]["bullets"]
    assert any("+20.000.000 VND" in b for b in bullets)
    assert any("+1 200 000 000" in b for b in bullets)
    assert "Số điện thoại" in res.cv["model_notes"]["removed"]
    assert "900 111 222" not in str(res.cv)


# Bộ dịch giả: thêm tiền tố để thấy đoạn nào đã đi qua dịch máy
class _MarkEngine:
    name = "mark"
    targets = ("en", "vi")
    online = False

    def translate(self, texts, target="en"):
        return [f"<{target}> {t}" for t in texts]


def test_translate_full_coverage_keeps_names_contacts_and_tools():
    """Dịch đầy đủ: thẻ kỹ năng, tiêu đề lạ, dòng thông tin còn tiếng nguồn đều qua dịch máy; tên công ty, thời gian,
    email, tên công cụ giữ nguyên; tiêu đề ghép tra bảng từng vế; câu Việt có từ không dấu không bị dịch lại."""
    cv = {
        "full_name": "Nguyễn Văn A",
        "facts": [{"label": "Mong muốn", "value": "Làm việc tại Tân Bình"},
                  {"label": "Email", "value": "a.test@example.com"}],
        "sections": [
            {"type": "tags", "title": "KỸ NĂNG CHUYÊN MÔN & THÔNG TIN BỔ SUNG",
             "tags": ["Đàm phán", "Excel", "MS Office", "Tư vấn bán hàng"]},
            {"type": "bullets", "title": "Thành tích nổi bật trong công việc", "bullets": ["Tăng doanh số 20%."]},
            {"type": "experience", "title": "Kinh nghiệm làm việc", "jobs": [
                {"company": "Công ty Cổ phần Dược Minh An", "period": "03/2020 – Nay", "role": "Chuyên viên tư vấn",
                 "meta": [], "groups": [], "sub_roles": []}]},
        ],
    }
    nmt.set_engine(_MarkEngine())
    try:
        out = nmt.translate_cv(cv, "en").cv
        assert out["full_name"] == "Nguyễn Văn A"
        assert out["facts"][0]["value"].startswith("<en> ")
        assert out["facts"][1]["value"] == "a.test@example.com"
        tags = out["sections"][0]
        assert "<en>" not in tags["title"] and "KỸ NĂNG" not in tags["title"] and " & " in tags["title"]
        assert tags["tags"][0].startswith("<en> ") and tags["tags"][3].startswith("<en> ")
        assert tags["tags"][1:3] == ["Excel", "MS Office"]
        assert out["sections"][1]["title"].startswith("<en> ")
        job = out["sections"][2]["jobs"][0]
        assert job["company"] == "Dược Minh An Joint Stock Company" and job["period"] == "03/2020 – Present"
        # Chiều ngược lại: câu tiếng Việt có âm tiết không dấu ("kinh doanh") là tiếng Việt, không đưa vào dịch máy
        vi = nmt.translate_cv({"sections": [{"type": "tags", "title": "Skills", "tags": ["Python", "Nhân viên kinh doanh"]},
                                            {"type": "bullets", "title": "Other", "bullets": ["Nhân viên kinh doanh"]}]},
                              "vi").cv
        assert vi["sections"][0]["tags"] == ["Python", "Nhân viên kinh doanh"]
        assert vi["sections"][1]["bullets"] == ["Nhân viên kinh doanh"]
    finally:
        nmt.set_engine(None)


def test_render_html_wide_tags_vs_short_tags():
    """Thẻ ngắn giữ nguyên dạng tag gọn; thẻ dài (>45 ký tự) chuyển sang dạng tag-wide đủ rộng và in đậm nhãn trước ':'."""
    cv_short = {
        "full_name": "Nguyen Van A",
        "sections": [{"type": "tags", "title": "Kỹ năng", "tags": ["Python", "Excel", "SQL"]}],
    }
    html_short = render.render_html(cv_short, "P1", "Test")
    assert '<div class="tags">' in html_short
    assert 'class="tags tags-wide"' not in html_short

    cv_wide = {
        "full_name": "Nguyen Van A",
        "sections": [
            {
                "type": "tags",
                "title": "Kỹ năng chuyên môn",
                "tags": [
                    "Kiến thức Dược mỹ phẩm: Phân tích thành phần, lựa chọn nồng độ và phối hợp hoạt chất treatment.",
                    "Tư vấn & Chốt đơn (Sales): Khai thác đúng nhu cầu, tư vấn thuyết phục khéo léo.",
                ],
            }
        ],
    }
    html_wide = render.render_html(cv_wide, "P1", "Test")
    assert 'class="tags tags-wide"' in html_wide
    assert 'class="tag tag-wide"' in html_wide
    assert '<span class="k">Kiến thức Dược mỹ phẩm:</span>' in html_wide


def test_clean_cv_merges_wrapped_tag_lines_preserves_short_tags():
    """Dòng bị ngắt khi dán vào thẻ dài được ghép lại thành 1 thẻ hoàn chỉnh; thẻ ngắn giữ nguyên từng thẻ."""
    cleaned = pipeline.clean_cv({
        "full_name": "Nguyen Van A",
        "sections": [
            {
                "type": "tags",
                "title": "Kỹ năng chuyên môn",
                "tags": [
                    "Kiến thức Dược mỹ phẩm:  Phân tích thành phần, lựa chọn nồng độ và phối hợp các hoạt chất treatment",
                    "(Retinol, BHA, Vitamin C, Niacinamide, Arbutin...) phù hợp với từng tình trạng da.",
                    "Tư vấn & Chốt đơn (Sales):  Khai thác đúng nhu cầu, tư vấn thuyết phục khéo léo và thúc đẩy doanh số bán",
                    "hàng.",
                    "Tác phong & Thời gian:  Sẵn sàng làm việc thời gian hành chính; tác",
                    "phong chỉn chu, giao tiếp tự tin.",
                ],
            },
            {"type": "tags", "title": "Công cụ", "tags": ["Python", "Excel", "SQL"]},
        ],
    })
    wide_tags = cleaned["sections"][0]["tags"]
    assert len(wide_tags) == 3
    assert wide_tags[0].startswith("Kiến thức Dược mỹ phẩm: Phân tích thành phần")
    assert wide_tags[0].endswith("từng tình trạng da.")
    assert wide_tags[1].endswith("doanh số bán hàng.")
    assert wide_tags[2].endswith("tác phong chỉn chu, giao tiếp tự tin.")
    assert cleaned["sections"][1]["tags"] == ["Python", "Excel", "SQL"]



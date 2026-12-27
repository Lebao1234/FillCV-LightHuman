"""Kiểm thử sửa lỗi dính chữ trong pdf_text và sót tiếng Anh khi dịch en -> vi trong nmt."""
import json

import pymupdf as fitz

from core import pipeline
from services.extraction import base as ext_base
from services.extraction.rules import extractor
from services.extraction.rules.reading import pdf_text
from services.extraction.rules.reading.lines import strip_bullet
from services.extraction.rules.structure import sections
from services.pdf import labels, render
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
    # Chạy strip_bullet (reading/lines.py) trên một dòng chữ, trả (có phải gạch đầu dòng, chữ còn lại)
    def strip(text: str) -> tuple[bool, str]:
        ln = pdf_text.Line(text)
        strip_bullet(ln)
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




# Dấu chấm cuối câu không biến từ thường thành "tên công cụ": thẻ kỹ năng câu dài vẫn được dịch, PDF không lẫn hai thứ tiếng
def test_tech_word_ignores_sentence_punctuation():
    assert not nmt._tech_word("teamwork.")
    assert not nmt._tech_word("(team)")
    assert all(nmt._tech_word(w) for w in ["Node.js", "C++", "(SQL)", "MS", "v2.0,"])


# EnViT5: tách câu (kể cả câu dính "environments.With"), IN HOA -> Hoa Đầu Từ, bỏ tiền tố ngôn ngữ và "Hãy" tự thêm
def test_envit5_helpers():
    assert nmt._t5_sentences("Learn fast. Adapt well") == ["Learn fast.", "Adapt well"]
    assert nmt._t5_sentences("new environments.With experience") == ["new environments.", "With experience"]
    assert nmt._t5_sentences("Node.js and C.P Group") == ["Node.js and C.P Group"]
    assert nmt._t5_case("PAYROLL DEPARTMENT STAFF") == "Payroll Department Staff"
    assert nmt._t5_case("SQL") == "SQL" and nmt._t5_case("Use SQL daily") == "Use SQL daily"
    assert nmt._t5_clean("vi: Hãy làm việc với nhà cung cấp", "Work with suppliers", "vi") == "Làm việc với nhà cung cấp"
    assert nmt._t5_clean("Hãy liên hệ", "Please contact", "vi") == "Hãy liên hệ"
    assert nmt._t5_clean("en: Master Excel", "Thành thạo Excel", "en") == "Master Excel"


# EnViT5 dịch từng câu với tiền tố nguồn rồi ghép lại đúng đoạn; thư mục có spiece.model được nhận là "t5"
def test_envit5_engine_with_fake_model(tmp_path, monkeypatch):
    class FakeSp:
        def encode(self, text, out_type=str):
            return text.split()

        def decode(self, tokens):
            return " ".join(tokens)

    class FakeResult:
        def __init__(self, tokens):
            self.hypotheses = [tokens]

    class FakeTranslator:
        def translate_batch(self, sources, **_kw):
            self.seen = sources
            return [FakeResult(["vi:", *[t.upper() for t in s[1:-1]]]) for s in sources]

    eng = nmt.T5Engine.__new__(nmt.T5Engine)
    eng._sp, eng._translator = FakeSp(), FakeTranslator()
    out = eng.translate(["Learn fast. Adapt well", "SOLVE ISSUES"], target="vi")
    assert out == ["LEARN FAST. ADAPT WELL", "SOLVE ISSUES"]
    assert [s[0] for s in eng._translator.seen] == ["en:", "en:", "en:"]
    assert eng._translator.seen[2][1:3] == ["Solve", "Issues"]

    (tmp_path / "model.bin").write_bytes(b"x")
    (tmp_path / "spiece.model").write_bytes(b"x")
    assert nmt.model_kind(tmp_path) == "t5"
    monkeypatch.setenv("TRANSLATE_T5_MODEL_DIR", str(tmp_path))
    assert nmt._t5_dir() == tmp_path
    monkeypatch.setenv("TRANSLATE_T5_MODEL_DIR", "off")
    assert nmt._t5_dir() is None


# Mục DỰ ÁN: tên dự án (lưu ở "company") được dịch; tên song ngữ lấy vế đã đúng ngôn ngữ; mục kinh nghiệm giữ tên công ty
def test_project_names_are_translated():
    assert nmt._bilingual_pick("Hệ thống thi trực tuyến (Online Exam System)", "en") == "Online Exam System"
    assert nmt._bilingual_pick("Hệ thống thi trực tuyến (Online Exam System)", "vi") == "Hệ thống thi trực tuyến"
    assert nmt._bilingual_pick("Website bán bánh (ReactJS)", "en") is None
    assert nmt._bilingual_pick("Website bán bánh (Spring Boot, MySQL)", "en") is None

    class Fake:
        name, targets = "fake", ("en", "vi")

        def translate(self, texts, target="en"):
            return [f"EN[{t}]" for t in texts]

    cv = {"full_name": "Nguyễn Văn A", "sections": [
        {"type": "experience", "title": "KINH NGHIỆM LÀM VIỆC", "jobs": [{"company": "Công ty Cổ phần Alpha", "role": ""}]},
        {"type": "experience", "title": "DỰ ÁN", "jobs": [
            {"company": "Website hệ thống bán bánh ngọt", "role": ""},
            {"company": "Hệ thống thi trực tuyến (Online Exam System)", "role": ""}]}]}
    nmt.set_engine(Fake())
    try:
        out = nmt.translate_cv(cv, "en").cv
    finally:
        nmt.set_engine(None)
    assert out["sections"][0]["jobs"][0]["company"] == "Alpha Joint Stock Company"
    assert out["sections"][1]["jobs"][0]["company"] == "EN[Website hệ thống bán bánh ngọt]"
    assert out["sections"][1]["jobs"][1]["company"] == "Online Exam System"


# Mô hình viết số thành chữ ("3 năm" -> "three years", "tháng 2" -> "February") vẫn đạt; số bịa thêm/sai thì không
def test_spelled_numbers_pass_the_number_check():
    src = "Doanh thu đạt hơn 40 triệu trong vòng 3 năm vừa qua"
    out = nmt._digits_back("Revenue reached over 40 million in the last three years.", src)
    assert out == "Revenue reached over 40 million in the last 3 years."
    assert nmt.check_translation(src, out) == (True, "")
    assert nmt.check_translation("Doanh thu hơn 13 triệu trong tháng 2 năm 2025", "Revenue over 13 million in February 2025")[0]
    assert nmt.check_translation("Làm việc hơn 1 năm tại công ty", "Worked for over a year at the company")[0]
    assert nmt.check_translation("Over a year since May 2024", "Hơn 1 năm kể từ tháng 5 năm 2024", "vi")[0]
    assert not nmt.check_translation("Quản lý 5 người", "Managed 6 people")[0]
    assert not nmt.check_translation("Quản lý 5 người", "Managed 5 people in 2020")[0]
    assert not nmt.check_translation("Quản lý nhóm", "Managed a team of 3")[0]
    assert nmt._digits_back("Managed five people", "Quản lý nhóm") == "Managed five people"   # bản gốc không có số 5


# Tên đơn vị kiểu mô tả + thương hiệu viết HOA được dịch, thương hiệu phải giữ nguyên; tên riêng thuần Việt giữ nguyên
def test_descriptive_company_name_is_translated_keeping_brand():
    assert nmt._descriptive_company("Hệ thống cho thuê phòng GOHOME")
    assert not nmt._descriptive_company("Nhà hàng Hương Sen")
    assert not nmt._descriptive_company("HỆ THỐNG CHO THUÊ PHÒNG GOHOME")

    answers = {"Hệ thống cho thuê phòng GOHOME": "GOHOME Room Rental System", "Chuỗi cửa hàng BMART": "Store chain"}

    class Fake:
        name, targets = "fake", ("en", "vi")

        def translate(self, texts, target="en"):
            return [answers.get(t, t) for t in texts]

    # Dịch hồ sơ chỉ có một công ty, trả tên công ty sau khi dịch
    def company(name):
        cv = {"full_name": "Nguyễn Văn A", "sections": [
            {"type": "experience", "title": "KINH NGHIỆM LÀM VIỆC", "jobs": [{"company": name, "role": ""}]}]}
        nmt.set_engine(Fake())
        try:
            return nmt.translate_cv(cv, "en").cv["sections"][0]["jobs"][0]["company"]
        finally:
            nmt.set_engine(None)

    assert company("Hệ thống cho thuê phòng GOHOME") == "GOHOME Room Rental System"
    assert company("Chuỗi cửa hàng BMART") == "Chuỗi cửa hàng BMART"        # bản dịch mất thương hiệu -> giữ gốc
    assert company("Nhà hàng Hương Sen") == "Nhà hàng Hương Sen"


# Tiêu đề mục cụ thể ("CHỨNG CHỈ") không bị đổi thành tên chuẩn của nhóm ("EDUCATION")
def test_specific_section_titles_keep_their_meaning():
    from services.pdf import labels
    assert labels.translate_title("CHỨNG CHỈ", "en") == "CERTIFICATES"
    assert labels.translate_title("Khóa học", "en") == "Courses"
    assert labels.translate_title("Certifications", "vi") == "Chứng chỉ"
    assert labels.translate_title("TRÌNH ĐỘ HỌC VẤN", "en") == "EDUCATION"


# Năm nằm riêng một dòng phía trên nội dung được nối vào dòng sau; dấu "- " mô hình tự thêm bị bỏ
def test_bare_year_bullet_and_model_added_dash():
    from services.extraction.rules.content.dispatch import _join_bare_years
    assert _join_bare_years(["2025", "Nhân viên ưu tú", "2017 Top 50 Booker Club"]) == [
        "2025 Nhân viên ưu tú", "2017 Top 50 Booker Club"]
    assert _join_bare_years(["**2019 – 2021**", "Giải nhất"]) == ["**2019 – 2021** Giải nhất"]
    assert _join_bare_years(["Giải nhất", "2025"]) == ["Giải nhất", "2025"]          # năm cuối mục giữ nguyên
    assert _join_bare_years(["2020", "2021", "Giải nhì"]) == ["2020", "2021 Giải nhì"]
    assert nmt._t5_clean("en: - To make periodic reports.", "Thực hiện báo cáo định kỳ.", "en") == "To make periodic reports."
    assert nmt._t5_clean("- Kiểm thử", "- Testing", "vi") == "- Kiểm thử"


# Câu đưa vào EnViT5 được viết lại cho rõ nghĩa; số thứ tự "first" thay cho số 1 vẫn đạt kiểm tra số liệu
def test_t5_source_rewrites_and_ordinals():
    assert nmt._t5_source("Là sinh viên, em mong muốn") == "Là sinh viên, tôi mong muốn"
    assert nmt._t5_source("Em là sinh viên năm nhất") == "Tôi là sinh viên năm thứ nhất"
    assert nmt._t5_source("Gắn kết anh chị em đồng nghiệp") == "Gắn kết anh chị em đồng nghiệp"
    assert nmt._t5_source("Điểm GPA kỳ 1: 3.1/4.0") == "Điểm GPA học kỳ 1: 3.1/4.0"
    assert nmt._t5_source("GPA học kỳ 2") == "GPA học kỳ 2"
    assert nmt.check_translation("Điểm GPA kỳ 1 năm nhất: 3.1/4.0",
                                 "GPA of the first semester of the first year: 3.1/4.0")[0]
    assert nmt.glossary_lookup_to("Du lịch", "en") == "Travel"


# Mục gạch đầu dòng: hai ý dính nhau ".- " được tách, dòng chỉ là tên miền (dấu trang tạo CV) bị bỏ
def test_bullets_split_inline_dash_and_drop_bare_domain():
    from services.extraction.rules.content.dispatch import _BARE_DOMAIN_RE, _INLINE_DASH_RE
    assert _INLINE_DASH_RE.split("Học hỏi trong môi trường năng động.- Tìm kiếm cơ hội.") == [
        "Học hỏi trong môi trường năng động.", "Tìm kiếm cơ hội."]
    assert _INLINE_DASH_RE.split("GPA 3.1/4.0 - khá") == ["GPA 3.1/4.0 - khá"]
    assert _BARE_DOMAIN_RE.match("Viec3s.comb") and _BARE_DOMAIN_RE.match("www.topcv.vn")
    assert not _BARE_DOMAIN_RE.match("Đọc sách") and not _BARE_DOMAIN_RE.match("github.com/abc")


# Đang học ("2025 – nay", năm kết thúc trong tương lai) không lập ô trình độ "Cử nhân"; OCR "QUÁN TRỊ" -> "QUẢN TRỊ"
def test_ongoing_study_has_no_degree_stat_and_ocr_pair_fix():
    from services.extraction.rules import analysis
    from services.extraction.rules.ocr import tesseract as ocr
    edu = lambda period: {"sections": [{"type": "education", "education": [
        {"title": "Quản trị kinh doanh", "detail": "Đại học Bách khoa", "period": period}]}]}
    assert analysis.highest_degree(edu("2025 – nay")) is None
    assert analysis.highest_degree(edu("2024 – 2099")) is None
    assert analysis.highest_degree(edu("2015 – 2019")) == "Cử nhân"
    w = lambda t: {"text": t}
    assert ocr._fix_pair(w("QUÁN"), w("TRỊ"))["text"] == "QUẢN"
    assert ocr._fix_pair(w("Quán"), w("trị"))["text"] == "Quản"
    assert ocr._fix_pair(w("quán"), w("cà"))["text"] == "quán"
    assert ocr._fix_pair(w("Chuyển"), w("ngành:"))["text"] == "Chuyên"
    assert ocr._fix_pair(w("Tỉnh"), w("thần"))["text"] == "Tinh"
    assert ocr._fix_pair(w("phần"), w("tâm"))["text"] == "phân"
    assert ocr._fix_next(w("CAO"), w("ĐẰNG"))["text"] == "ĐẲNG"
    assert ocr._fix_next(w("Cao"), w("đằng,"))["text"] == "đẳng,"
    assert ocr._fix_next(w("ông"), w("đằng"))["text"] == "đằng"


# Chức danh ghép " - " dịch từng vế, giữ dấu ngăn; gạch nối "First - year" do mô hình tạo được gộp lại
def test_target_title_translated_part_by_part():
    assert nmt._t5_clean("First - year student", "Sinh viên năm nhất", "en") == "First-year student"
    assert nmt._t5_clean("End - to - end", "End - to - end", "en") == "End - to - end"

    class Fake:
        name, targets = "fake", ("en", "vi")

        def translate(self, texts, target="en"):
            return [{"Sinh viên năm nhất": "First-Year Student", "Quản trị kinh doanh": "Business Administration"}
                    .get(t, t) for t in texts]

    nmt.set_engine(Fake())
    try:
        out = nmt.translate_cv({"full_name": "A", "target_title": "Sinh viên năm nhất - Quản trị kinh doanh",
                                "sections": []}, "en").cv
    finally:
        nmt.set_engine(None)
    assert out["target_title"] == "First-Year Student - Business Administration"


# Thang điểm "(3/5)" và mốc thời gian đầu đoạn không đưa vào mô hình; chữ viết tắt ngành y được viết đầy đủ
def test_rating_and_leading_period_are_kept_and_abbreviations_expanded():
    assert nmt._protect_edges("Tiếng Anh (3/5)") == ("", "Tiếng Anh", " (3/5)")
    assert nmt._protect_edges("03/2023 - 05/2026, THÀNH TÍCH & KPI") == ("03/2023 - 05/2026, ", "THÀNH TÍCH & KPI", "")
    assert nmt._protect_edges("03/2023 - 05/2026") == ("", "03/2023 - 05/2026", "")
    assert nmt._t5_source("BV Da Liễu, PKĐK Vigor") == "Bệnh viện Da Liễu, Phòng khám Đa khoa Vigor"
    assert nmt._t5_source("Mong muốn phát triển") == "Tôi mong muốn phát triển"
    assert nmt._t5_clean("Achievement & Kpi", "THÀNH TÍCH & KPI", "en") == "Achievement & KPI"

    class Fake:
        name, targets = "fake", ("en", "vi")

        def translate(self, texts, target="en"):
            return [{"Tiếng Anh": "English", "THÀNH TÍCH": "ACHIEVEMENTS"}.get(t, t) for t in texts]

    cv = {"full_name": "A", "sections": [
        {"type": "tags", "title": "NGOẠI NGỮ", "tags": ["Tiếng Anh (3/5)"]},
        {"type": "bullets", "title": "HOẠT ĐỘNG", "bullets": ["03/2023 - 05/2026, THÀNH TÍCH"]}]}
    nmt.set_engine(Fake())
    try:
        out = nmt.translate_cv(cv, "en").cv
    finally:
        nmt.set_engine(None)
    assert out["sections"][0]["tags"] == ["English (3/5)"]
    assert out["sections"][1]["bullets"] == ["03/2023 - 05/2026, ACHIEVEMENTS"]


# PDF: chữ HOA đầu span đứng hơi xa chữ thường do font ("K|inh") không bị tách thành "K inh"
def test_kerned_capital_is_not_split():
    from services.extraction.rules.reading import pdf_text
    chars = [{"c": c, "bbox": (x0, 0, x1, 10)} for c, x0, x1 in
             (("K", 0.0, 7.0), ("i", 7.4, 9.0), ("n", 9.0, 14.0), ("h", 14.0, 19.0))]
    assert pdf_text._span_text({"chars": chars, "size": 11.25}) == "Kinh"


# Mục còn ngoặc "(" chưa đóng: dòng sau dù trông như nhãn "Đức như:" vẫn nối vào mục đó
def test_unclosed_parenthesis_continues_item():
    from services.extraction.rules.content.items import logical_items
    from services.extraction.rules.reading.lines import Line, Span
    rows = ["• Quản lý khách hàng khu vực: ( Quận 3, 4, 5, Thủ", "Đức như: BV Bình Dân, BV Chợ Rẫy)", "• Phát triển 3 khách hàng mới"]
    lines = []
    for i, t in enumerate(rows):
        ln = Line(t.lstrip("• "), [Span(t.lstrip("• "))], 40.0, 100.0 + i * 14, 300.0, 111.0 + i * 14, 0, 10.0)
        ln.bullet = t.startswith("•")
        lines.append(ln)
    texts = [it.plain for it in logical_items(lines)]
    assert texts[0] == "Quản lý khách hàng khu vực: ( Quận 3, 4, 5, Thủ Đức như: BV Bình Dân, BV Chợ Rẫy)"
    assert len(texts) == 2


# Tiếng Việt IN HOA / Hoa Đầu Từ đổi về viết thường kiểu câu trước khi dịch, giữ chữ viết tắt và thương hiệu
def test_vietnamese_title_case_is_lowered_before_translation():
    assert nmt._t5_case("Cử Nhân Kinh Doanh Xuất Bản Phẩm", "en") == "Cử nhân kinh doanh xuất bản phẩm"
    assert nmt._t5_case("THÀNH TÍCH & KPI", "en") == "Thành tích và KPI"
    assert nmt._t5_case("Hệ Thống Cho Thuê Phòng GOHOME", "en") == "Hệ thống cho thuê phòng GOHOME"
    assert nmt._t5_case("Đại diện Kinh Doanh", "en") == "Đại diện Kinh Doanh"       # chưa đủ 3 từ hoa / không đều
    assert nmt._t5_case("Dùng SQL hằng ngày", "en") == "Dùng SQL hằng ngày"


# Gốc là chức danh viết HOA / Hoa Đầu Từ -> bản dịch ngắn cũng Hoa Đầu Từ (kể cả sau "/" và "-")
def test_short_title_like_output_is_title_cased():
    assert nmt._t5_clean("Talent acquisition lead", "Trưởng Nhóm Thu Hút Nhân Tài", "en") == "Talent Acquisition Lead"
    assert nmt._t5_clean("senior recruiter/team leader", "CHUYÊN VIÊN TUYỂN DỤNG/TRƯỞNG NHÓM", "en") == \
        "Senior Recruiter/Team Leader"
    assert nmt._t5_clean("First-year student of business", "SINH VIÊN NĂM NHẤT", "en") == "First-Year Student of Business"
    assert nmt._t5_clean("Seek work opportunities.", "Tìm kiếm cơ hội làm việc.", "en") == "Seek work opportunities."


# Câu ngắn bị dịch ra chữ HOA vô nghĩa khi đi chung lô -> dịch lại riêng câu đó
def test_shouting_output_is_retried_alone():
    class FakeSp:
        def encode(self, text, out_type=str):
            return text.split()

        def decode(self, tokens):
            return " ".join(tokens)

    class FakeTranslator:
        def translate_batch(self, sources, **_kw):
            alone = len(sources) == 1
            return [type("R", (), {"hypotheses": [["en:", "First-Year", "Student"] if alone else ["en:", "FIRST-YEARS"]]})()
                    if s[1:3] == ["Sinh", "viên"] else type("R", (), {"hypotheses": [["en:", "Other"]]})()
                    for s in sources]

    eng = nmt.T5Engine.__new__(nmt.T5Engine)
    eng._sp, eng._translator = FakeSp(), FakeTranslator()
    assert eng.translate(["Sinh viên giỏi", "Câu khác dài hơn"], target="en") == ["First-Year Student", "Other"]
    assert nmt._shouting_output("en: FIRST-YEARS", "Sinh viên năm nhất")
    assert not nmt._shouting_output("KPI", "KPI")


# Thời gian kiểu "Tháng 8 2025" sang dạng số khi dịch tiếng Anh; bảng thuật ngữ nhận "kĩ"/"kỹ", "A-B"/"A - B";
# "Nhãn: giá trị" ghép từ bảng; tên chứng chỉ/phần mềm viết đúng chuẩn
def test_vi_month_dates_glossary_variants_and_term_casing():
    assert nmt._vi_dates_to_en("Tháng 7 2026 – Đầu Tháng 9 2026") == "07/2026 – Early 09/2026"
    assert nmt._vi_dates_to_en("tháng 3/2020 – Present") == "03/2020 – Present"
    assert nmt.glossary_lookup("Các kĩ năng khác") == "Other skills"
    assert nmt.glossary_lookup("Tài chính-Ngân hàng") == "Finance - Banking"
    assert nmt._labeled_terms("**Tiếng hàn**: Sơ cấp.", "en") == "**Korean**: Elementary."
    assert nmt._labeled_terms("Tiếng hàn: một chút", "en") is None
    assert nmt._fix_terms("English: Ielts 5.5, MS powerpoint (passed ic3)") == "English: IELTS 5.5, MS PowerPoint (passed IC3)"
    assert nmt._is_acronym("IC3") and not nmt._is_acronym("B2")
    cv = {"language": "vi", "full_name": "A", "sections": [{"type": "bullets", "title": "Kỹ năng",
                                                             "bullets": ["**Tiếng hàn**: Sơ cấp."]}]}
    assert nmt.translate_cv(cv, "en").cv["sections"][0]["bullets"] == ["**Korean**: Elementary."]


# "Nhãn: phần sau": nhãn có trong bảng thuật ngữ được dịch riêng và giữ in đậm; mô hình làm mất "**" thì in đậm lại
def test_known_label_split_and_bold_restore():
    assert nmt._split_known_label("**Tin học văn phòng**: MS Word; MS Excel.", "en") == (
        "**Office Computer Skills**: ", "MS Word; MS Excel", ".")
    assert nmt._split_known_label("**Nhãn lạ**: abc", "en") == ("", "**Nhãn lạ**: abc", "")
    assert nmt._restore_bold_label("**Kỹ năng mềm**: Làm việc nhóm", "Soft skills: Teamwork") == "**Soft skills**: Teamwork"
    assert nmt._restore_bold_label("Kỹ năng mềm: Làm việc nhóm", "Soft skills: Teamwork") == "Soft skills: Teamwork"
    cv = {"language": "vi", "full_name": "A", "sections": [{"type": "bullets", "title": "Kỹ năng", "bullets": [
        "**Tin học văn phòng**: MS Word, MS Excel."]}]}
    assert nmt.translate_cv(cv, "en").cv["sections"][0]["bullets"] == ["**Office Computer Skills**: MS Word, MS Excel."]


# Tên trường: chỉ đổi theo bảng tên chính thức [schools] (nhiều cách viết), trường lạ giữ nguyên; "T8/2025" và
# "1 năm" sang tiếng Anh
def test_school_official_names_t_dates_and_singular_year():
    assert nmt.school_lookup_to("ĐẠI HỌC KINH TẾ TP. HCM", "en") == "UNIVERSITY OF ECONOMICS HO CHI MINH CITY"
    assert nmt.school_lookup_to("Trường ĐH Kinh tế TPHCM", "en") == "University of Economics Ho Chi Minh City"
    assert nmt.school_lookup_to("Đại học ABC", "en") is None
    assert nmt.school_lookup_to("University of Economics Ho Chi Minh City", "vi") == "Đại học Kinh tế TP.HCM"
    cv = {"language": "vi", "full_name": "A", "sections": [{"type": "education", "title": "Học vấn", "education": [
        {"title": "Cử nhân", "detail": "Đại học Kinh tế TP.HCM", "period": "2021 – 2025", "note": ""},
        {"title": "Cử nhân", "detail": "Đại học ABC", "period": "2017 – 2021", "note": ""}]}]}
    edu = nmt.translate_cv(cv, "en").cv["sections"][0]["education"]
    assert [e["detail"] for e in edu] == ["University of Economics Ho Chi Minh City", "Đại học ABC"]
    assert nmt._vi_dates_to_en("T7/2026 – Đầu T9/2026") == "07/2026 – Early 09/2026"
    assert labels.translate_term("1 năm", "en") == "1 year" and labels.translate_term("3 năm", "en") == "3 years"


# Token lạ "⁇" của sentencepiece trong bản dịch T5 bị bỏ, không in ra PDF thành "??"
def test_t5_clean_drops_unknown_token_mark():
    from services.translation.nmt import _t5_clean
    assert _t5_clean("\u2047  Tôi đang tìm việc.", "I am looking for a job.", "vi") == "Tôi đang tìm việc."


# Hồ sơ giả có tên ứng viên trong một gạch đầu dòng và một số điện thoại trong đoạn văn
def _ai_cv():
    return {"full_name": "Trần Thị Bích", "sections": [
        {"type": "bullets", "title": "THÀNH TÍCH", "bullets": ["Trần Thị Bích đạt giải nhân viên xuất sắc năm 2023",
                                                              "Quản lý nhóm 5 người bán hàng"]},
        {"type": "text", "title": "MỤC TIÊU", "paragraphs": ["Liên hệ qua số 0912 345 678 để trao đổi thêm"]}]}


# Dịch bằng AI: tên và SĐT được che trước khi gửi, AI giữ chỗ giữ thì trả lại đúng; ghi chú nói rõ dịch bằng AI
def test_ai_engine_masks_name_and_contact_then_restores(monkeypatch):
    import json

    from services.extraction import ai_assist

    sent = []

    # AI giả: ghi lại phần gửi đi, "dịch" bằng cách thêm tiền tố EN, giữ nguyên chỗ giữ
    def fake_call(text, system=ai_assist.PROMPT, timeout=None):
        sent.append((text, system))
        return {k: f"EN {v}" for k, v in json.loads(text).items()}

    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    nmt.set_engine(nmt.AiEngine())
    try:
        res = nmt.translate_cv(_ai_cv(), "en")
    finally:
        nmt.set_engine(None)
    payload = " ".join(t for t, _ in sent)
    assert "Bích" not in payload and "0912" not in payload and "[[1]]" in payload
    assert "tiếng Anh" in sent[0][1]
    assert res.online and not res.fallback
    assert res.cv["sections"][0]["bullets"][0] == "EN Trần Thị Bích đạt giải nhân viên xuất sắc năm 2023"
    assert res.cv["sections"][1]["paragraphs"][0] == "EN Liên hệ qua số 0912 345 678 để trao đổi thêm"
    assert any("Dịch bằng AI" in m for m in res.cv["model_notes"]["self_created"])


# AI làm mất chỗ giữ, bỏ sót khoá hoặc đổi số -> đoạn đó giữ bản gốc; đoạn khác vẫn dịch
def test_ai_engine_bad_segments_keep_source(monkeypatch):
    import json

    from services.extraction import ai_assist

    # AI giả: mất chỗ giữ ở đoạn 1, đổi số ở đoạn 2, bỏ sót đoạn 3
    def fake_call(text, system=ai_assist.PROMPT, timeout=None):
        keys = list(json.loads(text))
        return {keys[0]: "Won the best employee award in 2023", keys[1]: "Managed a sales team of 6"}

    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    nmt.set_engine(nmt.AiEngine())
    try:
        res = nmt.translate_cv(_ai_cv(), "en")
    finally:
        nmt.set_engine(None)
    assert res.cv["sections"][0]["bullets"] == _ai_cv()["sections"][0]["bullets"]
    assert res.cv["sections"][1]["paragraphs"] == _ai_cv()["sections"][1]["paragraphs"]
    assert res.summary()["kept"] == 3


# AI lỗi -> dùng dịch máy dự phòng (chữ gốc, không che) và ghi chú; không có dự phòng -> báo lỗi, không trả bản lẫn tiếng
# Dịch AI quá hạn tổng (AI_TOTAL_SECONDS) -> không gọi AI nữa, chuyển sang dịch máy offline
def test_ai_engine_total_deadline_falls_back_to_mt(monkeypatch):
    from services.extraction import ai_assist

    class FakeMt:
        name, targets, online = "envit5-fake", ("en", "vi"), False

        # Trả bản "dịch" giả
        def translate(self, texts, target="en"):
            return [f"MT {t}" for t in texts]

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(AssertionError("không được gửi")))
    monkeypatch.setattr(nmt, "AI_TOTAL_SECONDS", 0)
    monkeypatch.setattr(nmt, "_fallback_engine", lambda: FakeMt())
    nmt.set_engine(nmt.AiEngine())
    try:
        res = nmt.translate_cv(_ai_cv(), "en")
        assert res.fallback and res.engine == "envit5-fake"
    finally:
        nmt.set_engine(None)


def test_ai_engine_failure_falls_back_to_mt(monkeypatch):
    import pytest

    from services.extraction import ai_assist

    # AI giả luôn lỗi mạng
    def failing_call(text, system=ai_assist.PROMPT, timeout=None):
        raise ai_assist.AIError("không kết nối được dịch vụ AI hoặc quá thời gian chờ")

    seen = []

    class FakeMt:
        name, targets, online = "envit5-fake", ("en", "vi"), False

        # Ghi lại chữ nhận được và trả bản "dịch" giả
        def translate(self, texts, target="en"):
            seen.extend(texts)
            return [f"MT {t}" for t in texts]

    monkeypatch.setattr(ai_assist, "call_model", failing_call)
    monkeypatch.setattr(nmt, "_fallback_engine", lambda: FakeMt())
    nmt.set_engine(nmt.AiEngine())
    try:
        res = nmt.translate_cv(_ai_cv(), "en")
        assert res.fallback and not res.online and res.engine == "envit5-fake"
        assert any("Trần Thị Bích" in t for t in seen)
        assert any("dịch máy offline" in m for m in res.cv["model_notes"]["other"])

        # AI chạy lại được: không lấy bản dịch máy đã nhớ tạm rồi ghi nhãn "Dịch bằng AI"
        monkeypatch.setattr(ai_assist, "call_model", lambda text, system="", timeout=None: {
            k: f"AI {v}" for k, v in json.loads(text).items()})
        again = nmt.translate_cv(_ai_cv(), "en")
        assert again.online and "MT " not in json.dumps(again.cv, ensure_ascii=False)
        monkeypatch.setattr(ai_assist, "call_model", failing_call)
        monkeypatch.setattr(nmt, "_fallback_engine", lambda: None)
        with pytest.raises(nmt.TranslatorUnavailable):
            nmt.translate_cv({**_ai_cv(), "target_title": "Nhân viên kinh doanh khu vực"}, "en")
    finally:
        nmt.set_engine(None)


# TRANSLATE_ENGINE=ai cần khoá AI mới bật; mặc định "mt" không gửi ra ngoài
def test_translate_engine_setting(monkeypatch):
    monkeypatch.delenv("TRANSLATE_ENGINE", raising=False)
    monkeypatch.setenv("AI_API_KEY", "test-key")
    assert not nmt._ai_ready() and not nmt.is_online()
    monkeypatch.setenv("TRANSLATE_ENGINE", "ai")
    assert nmt.is_available() and nmt.is_online()
    assert nmt.supported_targets() == ("en", "vi")
    assert isinstance(nmt._get_engine(), nmt.AiEngine)
    monkeypatch.setenv("AI_API_KEY", "")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert not nmt._ai_ready()


# CV 2 cột kiểu Canva: khối đầu bên phải rộng (cắt qua khe), nửa dưới cột trái là kinh nghiệm không tiêu đề, cột phải có HỌC VẤN + KỸ NĂNG + liên hệ
def test_right_sidebar_two_column_without_left_heading_splits_cleanly():
    import pymupdf as fitz

    from services.extraction import base as ext_base
    from services.extraction.rules import extractor

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    # Khối đầu bên phải rộng (x=280..560, cắt qua khe x~395)
    p.insert_text((290, 60), "NGUYEN LE PHUONG MAU", fontname="hebo", fontsize=18)
    p.insert_text((290, 85), "CONTENT MARKETING", fontname="heit", fontsize=11)
    p.insert_text((285, 115), "Toi la Phuong Mau, sinh nam 2003 kha da nhiem va lanh tinh.", fontname="helv", fontsize=9.5)
    p.insert_text((285, 130), "Trong cong viec toi thuong dam nhan vai tro truong nhom dan dat team.", fontname="helv", fontsize=9.5)

    # Cột trái (x=25..375): các công việc KHÔNG có tiêu đề mục phía trên
    p.insert_text((25, 220), "THUC TAP TAI TRUONG MAM NON QUOC TE BUSY BEES [2025]", fontname="hebo", fontsize=10)
    p.insert_text((25, 236), "Chiu trach nhiem phan hoi khach hang tiem nang va chuyen thong tin.", fontname="helv", fontsize=9)
    p.insert_text((25, 252), "Len y tuong bai viet, sang tao noi dung tren cac nen tang digital.", fontname="helv", fontsize=9)
    p.insert_text((25, 280), "CONTENT CREATOR CONG TY CP ROOTCARE [2023 - 2025]", fontname="hebo", fontsize=10)
    p.insert_text((25, 296), "Phat trien y tuong va sang tao noi dung mang thoi trang tren digital.", fontname="helv", fontsize=9)
    p.insert_text((25, 312), "Tham gia san xuat, quay chup va de xuat cac chuong trinh khuyen mai.", fontname="helv", fontsize=9)

    # Cột phải (x=415..570): HỌC VẤN, KỸ NĂNG và liên hệ
    p.insert_text((415, 220), "HOC VAN", fontname="hebo", fontsize=11)
    p.insert_text((415, 238), "Dai hoc Van hoa TPHCM", fontname="hebo", fontsize=9.5)
    p.insert_text((415, 252), "2021 - 2025", fontname="helv", fontsize=9)
    p.insert_text((415, 266), "Truyen thong Van hoa", fontname="helv", fontsize=9)
    p.insert_text((415, 300), "KY NANG", fontname="hebo", fontsize=11)
    p.insert_text((415, 318), "• Quan sat va hoc hoi", fontname="helv", fontsize=9)
    p.insert_text((415, 334), "• Tu duy sang tao", fontname="helv", fontsize=9)
    p.insert_text((415, 370), "0900000105", fontname="helv", fontsize=9)
    p.insert_text((415, 385), "thanh.fake@example.com", fontname="helv", fontsize=9)

    pdf_bytes = doc.tobytes()
    doc.close()

    res = extractor.RulesExtractor().extract(ext_base.SourceDoc(pdf_bytes, "canva_2col.pdf"), None)
    cv = res.cv
    assert cv["full_name"] == "Nguyen Le Phuong Mau"
    dumped = str(cv["sections"])
    assert "0900000105" not in dumped and "thanh.fake@example.com" not in dumped
    intro_sec = next((s for s in cv["sections"] if s["type"] == "text"), None)
    exp_sec = next((s for s in cv["sections"] if s["title"] == "Kinh nghiệm làm việc"), None)
    assert intro_sec is not None and exp_sec is not None
    assert "THUC TAP" not in " ".join(intro_sec["paragraphs"])
    assert "Dai hoc Van hoa TPHCM" not in str(exp_sec)


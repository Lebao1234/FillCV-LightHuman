"""Kiểm tra các hàm định dạng ký tự trong infra.text_utils, mẫu regex trong rules/common/patterns.py, và nhãn rules/structure/personal.py."""
from infra import text_utils as tu
from services.extraction.rules.common import patterns as tp
from services.extraction.rules.structure import personal


# Các hàm chuẩn hoá dùng chung trong infra.text_utils
def test_infra_text_utils():
    assert tu.strip_accents("Đặng Thị Lan") == "Dang Thi Lan"
    assert tu.collapse_spaces("  a   b\n c  ") == "a b c"
    assert tu.norm_match("  KINH NGHIỆM LÀM VIỆC: ") == "kinh nghiem lam viec"
    assert tu.term_key("  Kế toán trưởng: ") == "kế toán trưởng"
    assert tu.term_key("  Lĩnh vực. ", ":.") == "lĩnh vực"
    assert tu.sanitize_filename_part("Đặng / Thị: Lan?") == "Dang Thi Lan"
    assert tu.tidy_inline("( Đại học ) . ") == "(Đại học)"


# Năm sinh lấy đúng từ ngày đầy đủ hoặc chỉ có năm; số điện thoại không bị nhận nhầm
def test_birth_year_and_day_month():
    assert tp.birth_year("27/04/2001") == 2001
    assert tp.birth_year("Năm sinh 1992") == 1992
    assert tp.birth_year("không có năm") is None
    assert tp.has_day_month("27/04/2001") and tp.has_day_month("27.04")
    assert not tp.has_day_month("1992")


# Dọn dấu ngăn và ký tự thừa sau khi cắt bớt nội dung
def test_separators_and_tidy():
    assert tp.join_separators("Q.1 • TP.HCM |") == "Q.1, TP.HCM"
    assert tp.tidy_after_cut("Liên hệ: () , ") == "Liên hệ"
    assert tp.letter_count("12/3 Lê Lợi") == 5


# Đổi chữ viết HOA toàn bộ về dạng thường; chữ khác giữ nguyên
def test_case_helpers():
    assert tp.sentence_case("KẾ TOÁN TRƯỞNG") == "Kế toán trưởng"
    assert tp.sentence_case("Kế toán") == "Kế toán"
    assert tp.name_case("NGUYỄN VĂN A") == "Nguyễn Văn A"
    assert tp.name_case("Nguyễn Văn A") == "Nguyễn Văn A"


# Nhãn "Ngày sinh" có ngày/tháng: giữ năm, ghi là đã ẩn ngày sinh; chỉ có năm thì không ẩn gì
def test_apply_label_birth():
    ident = personal.Identity()
    assert personal._apply_label("Ngày sinh", "27/04/2001", "birth", ident, [], True)
    assert ident.birth_year == 2001 and "birth" in ident.removed
    ident = personal.Identity()
    assert personal._apply_label("Năm sinh", "1992", "birth", ident, [], True)
    assert ident.birth_year == 1992 and "birth" not in ident.removed


# Nhãn mong muốn/chức danh chỉ được nhận ở khối thông tin cá nhân; loại nhãn lạ trả False
def test_apply_label_personal_only_and_unknown():
    ident, wish = personal.Identity(), []
    assert not personal._apply_label("Vị trí", "KẾ TOÁN TRƯỞNG", "title", ident, wish, False)
    assert ident.target_title is None
    assert personal._apply_label("Vị trí", "KẾ TOÁN TRƯỞNG", "title", ident, wish, True, desired=True)
    assert ident.target_title == "Kế toán trưởng" and wish == ["Kế toán trưởng"]
    assert not personal._apply_label("Lạ", "gì đó", "khong-co", ident, wish, True)


# Gộp chữ giãn cách, sửa dính dấu phẩy/hai chấm và lọc ký tự PUA
def test_collapse_letter_spacing_and_glued_punct():
    assert tu.collapse_letter_spacing("C H U Y Ê N  V I Ê N") == "CHUYÊN VIÊN"
    assert tu.collapse_letter_spacing("KINH NGHIỆM L ÀM VIỆC") == "KINH NGHIỆM LÀM VIỆC"
    assert tu.collapse_letter_spacing("N G O Ạ I  N G Ữ") == "NGOẠI NGỮ"
    assert tu.collapse_letter_spacing("LIÊN H Ệ") == "LIÊN HỆ"
    assert tu.fix_glued_punct("thiết bị,vật tư y tế") == "thiết bị, vật tư y tế"
    assert tu.fix_glued_punct("https://lighthuman.vn") == "https://lighthuman.vn"
    assert tu.fix_glued_punct("3,5 năm") == "3,5 năm"


# Chặn tên/chức danh bị nhận nhầm từ câu văn xuôi hoặc cụm mô tả trong ngoặc
def test_name_and_prose_title_guards():
    from services.extraction.rules.reading.lines import Line, Span
    assert not personal._namelike("(tự kinh doanh)")
    ln_bold = Line("Sinh viên ngành Quản trị Kinh doanh có nền tảng kiến thức về", [], 0, 0, 100, 12, 0, 12.0, 0)
    ln_bold.spans = [Span("Sinh viên ngành Quản trị Kinh doanh có nền tảng kiến thức về", True, False)]
    assert personal._looks_like_prose_start([ln_bold], 0, ln_bold, ln_bold.text, 10.0)
    ln_lower = Line("hơn trong các hội nhóm Facebook, vốn ban đầu khoảng 1 triệu đồng.", [], 0, 0, 100, 12, 0, 11.0, 0)
    assert personal._looks_like_prose_start([ln_lower], 0, ln_lower, ln_lower.text, 11.0)


# Tiêu đề giãn chữ phải khớp đúng mục (LIÊN HỆ -> personal, NGOẠI NGỮ -> tags) và bỏ nhãn link rỗng trong cards
def test_spaced_headings_and_bare_link_card():
    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections
    h_contact = sections.heading_of(Line("LIÊN H Ệ", [Span("LIÊN H Ệ", True, False)], 0, 0, 50, 12, 0, 12.0))
    assert h_contact is not None and h_contact[1] == "personal"
    h_lang = sections.heading_of(Line("N G O Ạ I  N G Ữ", [Span("N G O Ạ I  N G Ữ", True, False)], 0, 0, 50, 12, 0, 12.0))
    assert h_lang is not None and h_lang[0] == "languages"
    raw = sections.RawSection("DỰ ÁN", "projects", "auto", "vi")
    items = content.logical_items([
        Line("Tour Booking", [Span("Tour Booking", True, False)], 0, 0, 80, 12, 0, 11.0, 0),
        Line("Link Github", [Span("Link Github", False, False)], 0, 14, 80, 26, 0, 11.0, 0),
    ])
    built = content.build_cards(raw, items)
    assert built.section["cards"] == [{"title": "Tour Booking", "items": []}]


# Giữ link dự án ở mục Dự án khi keep_project_links=True, không trộn vào facts đầu trang, và bỏ icon emoji khỏi địa chỉ
def test_scrub_cv_project_links_and_contact_icons():
    sample = {
        "language": "vi",
        "sections": [
            {
                "type": "experience",
                "title": "DỰ ÁN",
                "jobs": [{"company": "ShopCake", "groups": [{"title": None, "bullets": ["BackEnd: https://github.com/u/ShopCake.git"]}]}],
            }
        ],
    }
    captured = {"link": ["https://github.com/u"]}
    personal.scrub_cv(sample, set(), captured=None, keep_project_links=True)
    assert "https://github.com/u/ShopCake.git" in sample["sections"][0]["jobs"][0]["groups"][0]["bullets"][0]
    assert captured["link"] == ["https://github.com/u"]

    personal.scrub_cv(sample, set(), captured=None, keep_project_links=False)
    assert "github.com" not in str(sample["sections"][0])

    store: dict[str, list[str]] = {}
    personal._capture(store, "address", "📞 ✉ 🔗 Quận Nam Từ Liêm, Hà Nội")
    assert store["address"] == ["Quận Nam Từ Liêm, Hà Nội"]


# Gom các dòng con dưới Học vấn (trường, bằng cấp, loại tốt nghiệp) thành 1 mục chuẩn với title/detail/period/note
def test_education_groups_degree_and_note_under_school():
    from datetime import date

    from services.extraction.rules.content import education as content_education
    from services.extraction.rules.content import items as content_items
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections
    raw = sections.RawSection("HỌC VẤN", "education", "education", "vi")
    lines = [
        Line("ĐẠI HỌC VĂN HÓA TPHCM\t2009 - 2013", [Span("ĐẠI HỌC VĂN HÓA TPHCM", True, False), Span("\t"), Span("2009 - 2013", True, False)], 0, 0, 200, 12, 0, 11.0, 0, bullet=True),
        Line("Cử Nhân Kinh Doanh Xuất Bản Phẩm", [Span("Cử Nhân Kinh Doanh Xuất Bản Phẩm", True, False)], 0, 14, 200, 26, 0, 11.0, 0, bullet=True),
        Line("Loại tốt nghiệp: Trung bình khá", [Span("Loại tốt nghiệp: Trung bình khá", True, False)], 0, 28, 200, 40, 0, 11.0, 0, bullet=True),
    ]
    b = content_education.build_education(raw, content_items.logical_items(lines), date(2026, 12, 6))
    assert b.section["education"] == [{
        "title": "Cử Nhân Kinh Doanh Xuất Bản Phẩm",
        "detail": "ĐẠI HỌC VĂN HÓA TPHCM",
        "period": "2009 – 2013",
        "note": "Loại tốt nghiệp: Trung bình khá",
    }]

    # Dạng bảng 2 cột không có ngày ở dòng đầu -> vẫn gom thành 1 mục duy nhất
    lines_led = [
        Line("ĐẠI HỌC VĂN HÓA TPHCM", [Span("ĐẠI HỌC VĂN HÓA TPHCM", True, False)], 0, 0, 150, 12, 0, 11.0, 0, bullet=True),
        Line("2009 - 2013", [Span("2009 - 2013", True, False)], 160, 0, 220, 12, 0, 11.0, 0),
        Line("Cử Nhân Kinh Doanh Xuất Bản Phẩm", [Span("Cử Nhân Kinh Doanh Xuất Bản Phẩm", True, False)], 0, 14, 200, 26, 0, 11.0, 0, bullet=True),
        Line("Loại tốt nghiệp: Trung bình khá", [Span("Loại tốt nghiệp: Trung bình khá", True, False)], 0, 28, 200, 40, 0, 11.0, 0, bullet=True),
    ]
    b_led = content_education.build_education(raw, content_items.logical_items(lines_led), date(2026, 12, 6))
    assert b_led.section["education"] == [{
        "title": "Cử Nhân Kinh Doanh Xuất Bản Phẩm",
        "detail": "ĐẠI HỌC VĂN HÓA TPHCM",
        "period": "2009 – 2013",
        "note": "Loại tốt nghiệp: Trung bình khá",
    }]


# Dòng mô tả sau ngày tháng trong Kinh nghiệm không bị kéo vào meta; Kỹ năng viết hoa đầu dòng không bị gộp thành 1 thẻ
def test_experience_first_action_line_not_meta_and_skills_split():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.content import experience as content_experience
    from services.extraction.rules.content import items as content_items
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections

    exp_raw = sections.RawSection("KINH NGHIỆM LÀM VIỆC", "experience", "experience", "vi")
    exp_lines = [
        Line("Công ty SP Home", [Span("Công ty SP Home", True, False)], 0, 0, 120, 12, 0, 11.0, 0),
        Line("Nhà sáng lập và quản lí", [Span("Nhà sáng lập và quản lí", False, False)], 0, 14, 130, 26, 0, 11.0, 0),
        Line("10/2022 - 2025", [Span("10/2022 - 2025", True, False)], 0, 28, 90, 40, 0, 11.0, 0),
        Line("Lên kế hoạch, xây dựng và quản lí công ty SP Home", [Span("Lên kế hoạch, xây dựng và quản lí công ty SP Home", False, False)], 0, 42, 220, 54, 0, 11.0, 0),
        Line(".", [Span(".", False, False)], 0, 56, 10, 68, 0, 11.0, 0, bullet=True),
        Line("Có hơn 3,000 khách hàng", [Span("Có hơn 3,000 khách hàng", False, False)], 0, 70, 150, 82, 0, 11.0, 0, bullet=True),
    ]
    b_exp = content_experience.build_experience(exp_raw, content_items.logical_items(exp_lines), date(2026, 12, 6))
    job = b_exp.section["jobs"][0]
    assert job["meta"] == []
    assert job["groups"][0]["bullets"] == [
        "Lên kế hoạch, xây dựng và quản lí công ty SP Home",
        "Có hơn 3,000 khách hàng",
    ]

    sk_raw = sections.RawSection("KỸ NĂNG", "skills", "tags", "vi")
    sk_lines = [
        Line("Am hiểu kiến thức về chuỗi cung", [Span("Am hiểu kiến thức về chuỗi cung", False, False)], 0, 0, 170, 12, 0, 11.0, 0, left=0, right=180),
        Line("ứng và những luật trong Incoterms", [Span("ứng và những luật trong Incoterms", False, False)], 0, 14, 175, 26, 0, 11.0, 0, left=0, right=180),
        Line("Kiến thức về thư tín thương mại", [Span("Kiến thức về thư tín thương mại", False, False)], 0, 28, 172, 40, 0, 11.0, 0, left=0, right=180),
        Line("Tìm kiếm, đánh giá nhà cung cấp", [Span("Tìm kiếm, đánh giá nhà cung cấp", False, False)], 0, 42, 174, 54, 0, 11.0, 0, left=0, right=180),
    ]
    sk_raw.lines = sk_lines
    b_sk = content.build_section(sk_raw, date(2026, 12, 6), set())
    items_out = b_sk.section.get("bullets") or b_sk.section.get("tags")
    assert items_out == [
        "Am hiểu kiến thức về chuỗi cung ứng và những luật trong Incoterms",
        "Kiến thức về thư tín thương mại",
        "Tìm kiếm, đánh giá nhà cung cấp",
    ]


# Dòng tiếp nối bắt đầu bằng từ viết tắt in hoa hoặc liệt kê sau dấu ':' (vd "IOL, dao, nhầy...") phải nối vào bullet trên
def test_bullet_acronym_and_colon_list_continuation():
    from services.extraction.rules.content import items as content_items
    from services.extraction.rules.reading.lines import Line, Span

    lines = [
        Line("Tư vấn các máy Phaco, Laser, siêu âm mắt, đo nhãn áp..., vật tư tiêu hao liên quan đến mổ phaco:",
             [Span("Tư vấn các máy Phaco, Laser, siêu âm mắt, đo nhãn áp..., vật tư tiêu hao liên quan đến mổ phaco:", False, False)],
             20, 0, 220, 12, 0, 10.0, 0, bullet=True, left=20, right=280),
        Line("IOL, dao, nhầy...",
             [Span("IOL, dao, nhầy...", False, False)],
             20, 14, 100, 26, 0, 10.0, 0, bullet=False, left=20, right=280),
    ]
    items = content_items.logical_items(lines)
    assert len(items) == 1
    assert items[0].plain.endswith("mổ phaco: IOL, dao, nhầy...")


# Chuẩn hoá viết tắt/thuật ngữ tiếng Việt trước dịch máy vi -> en và nhận diện tiêu đề song ngữ dài
def test_vi_en_pre_normalize_glossary_and_bilingual_heading():
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections
    from services.translation import nmt

    assert nmt.glossary_lookup_to("Kế toán quản trị", "en") == "Management Accountant"
    assert nmt.glossary_lookup_to("Kỹ năng", "en") == "Skills"
    norm_line = nmt._pre_normalize_vi("Báo cáo cho BGĐ và BP về thuế TNCN, TNDN, cân đối Thu – Chi")
    assert "Board of Directors" in norm_line
    assert "department" in norm_line
    assert "personal income tax" in norm_line
    assert "corporate income tax" in norm_line
    assert "revenue and expenditure" in norm_line

    h = sections.heading_of(Line(
        "V. Trình Độ Học Vấn Và Quá Trình Học Tập / Education and Learning",
        [Span("V. Trình Độ Học Vấn Và Quá Trình Học Tập / Education and Learning", True, False)],
        0, 0, 400, 14, 0, 12.0, 0,
    ))
    assert h is not None and h[0] == "education"


# Lọc icon liên hệ (☎, ✉, ⌂, ✦) và giữ lại tên thành phố ("TP. Hồ Chí Minh") vào facts khi ẩn địa chỉ quận/phường
def test_contact_icons_and_city_fact_from_address():
    from services.extraction.rules.reading.lines import Line, Span

    store: dict[str, list[str]] = {}
    personal._capture(store, "address", "⌂ Gò Vấp, TP. Hồ Chí Minh ✦")
    assert store["address"] == ["Gò Vấp, TP. Hồ Chí Minh"]

    ident = personal.Identity()
    ln = Line("⌂ Gò Vấp, TP. Hồ Chí Minh", [Span("⌂ Gò Vấp, TP. Hồ Chí Minh", False, False)], 0, 0, 200, 12, 0, 10.0, 0)
    personal.strip_personal([ln], {id(ln)}, ident)
    assert "address" in ident.removed
    assert {"label": "Địa điểm", "value": "TP. Hồ Chí Minh"} in ident.facts


# Lộ trình sự nghiệp có tab ngăn cột không bị tách ngang dấu '–' trong chức danh và bỏ ký hiệu ●/○ đầu chức danh
def test_career_path_preserves_dash_in_role_and_strips_circle_marker():
    from datetime import date

    from services.extraction.rules.content import experience as content_experience
    from services.extraction.rules.content import items as content_items
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections

    raw = sections.RawSection("LỘ TRÌNH SỰ NGHIỆP", "career_path", "career_path", "vi")
    lines = [
        Line("10/2026 – Nay\t● Trưởng phòng Tài chính – Kế toán\tNail La Mos",
             [Span("10/2026 – Nay", False, False), Span("\t"), Span("● Trưởng phòng Tài chính – Kế toán", True, False), Span("\t"), Span("Nail La Mos", False, True)],
             0, 0, 400, 12, 0, 10.0, 0),
        Line("02/2026 – 09/2026\t○ Phó phòng Tài chính – Nhân lực\tNail La Mos",
             [Span("02/2026 – 09/2026", False, False), Span("\t"), Span("○ Phó phòng Tài chính – Nhân lực", True, False), Span("\t"), Span("Nail La Mos", False, True)],
             0, 14, 400, 26, 0, 10.0, 0),
    ]
    b = content_experience.build_career_path(raw, content_items.logical_items(lines), date(2026, 12, 6))
    assert b.section["career_path"] == [
        {"period": "10/2026 – Nay", "title": "Trưởng phòng Tài chính – Kế toán", "company": "Nail La Mos", "current": True},
        {"period": "02/2026 – 09/2026", "title": "Phó phòng Tài chính – Nhân lực", "company": "Nail La Mos", "current": False},
    ]


# Bảng 2 cột có nhiều hàng 1 dòng liên tiếp phải tách đúng từng hàng; lưới thẻ 2 cột (Năng lực cốt lõi) phải dựng thành cards
def test_two_col_table_single_line_rows_and_two_col_cards():
    from datetime import date

    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.content import tables as content_tables
    from services.extraction.rules.reading.lines import Line, Span
    from services.extraction.rules.structure import sections

    table_lines = [
        Line("Phần mềm\tMISA, ERP • Excel", [Span("Phần mềm", True, False, 0, 60), Span("\t"), Span("MISA, ERP • Excel", False, False, 150, 260)], 0, 0, 260, 12, 0, 10.0, 0),
        Line("Nghiệp vụ nhân sự\tTổng hợp chấm công", [Span("Nghiệp vụ nhân sự", True, False, 0, 90), Span("\t"), Span("Tổng hợp chấm công", False, False, 150, 260)], 0, 14, 260, 26, 0, 10.0, 0),
        Line("Kỹ năng quản lý\tQuản lý đội ngũ", [Span("Kỹ năng quản lý", True, False, 0, 80), Span("\t"), Span("Quản lý đội ngũ", False, False, 150, 260)], 0, 28, 260, 40, 0, 10.0, 0),
        Line("Ngoại ngữ\tTiếng Trung giao tiếp", [Span("Ngoại ngữ", True, False, 0, 60), Span("\t"), Span("Tiếng Trung giao tiếp", False, False, 150, 260)], 0, 42, 260, 54, 0, 10.0, 0),
    ]
    rows = content_tables.parse_two_col_table(table_lines)
    assert rows is not None and len(rows) == 4

    card_raw = sections.RawSection("NĂNG LỰC CỐT LÕI", "competencies", "bullets", "vi")
    card_raw.lines = [
        Line("Quản lý BCTC & Thuế\tNgân sách & Kế hoạch tài chính", [Span("Quản lý BCTC & Thuế", True, False, 0, 120), Span("\t"), Span("Ngân sách & Kế hoạch tài chính", True, False, 250, 400)], 0, 0, 400, 12, 0, 10.0, 0),
        Line("Trực tiếp lập BCTC.\tChủ trì xây dựng AOP.", [Span("Trực tiếp lập BCTC.", False, False, 0, 120), Span("\t"), Span("Chủ trì xây dựng AOP.", False, False, 250, 400)], 0, 14, 400, 26, 0, 10.0, 0),
        Line("Phân tích P&L\tDòng tiền & Vốn lưu động", [Span("Phân tích P&L", True, False, 0, 120), Span("\t"), Span("Dòng tiền & Vốn lưu động", True, False, 250, 400)], 0, 34, 400, 46, 0, 10.0, 0),
        Line("P&L theo Shopee.\tKế hoạch thu – chi.", [Span("P&L theo Shopee.", False, False, 0, 120), Span("\t"), Span("Kế hoạch thu – chi.", False, False, 250, 400)], 0, 48, 400, 60, 0, 10.0, 0),
    ]
    b = content.build_section(card_raw, date(2026, 12, 6), set())
    assert b.section["type"] == "cards"
    assert [c["title"] for c in b.section["cards"]] == [
        "Quản lý BCTC & Thuế",
        "Ngân sách & Kế hoạch tài chính",
        "Phân tích P&L",
        "Dòng tiền & Vốn lưu động",
    ]


# Nhãn họ tên song ngữ có '&' hoặc '/' và giá trị song ngữ 'Tên Việt / English Name'; không nhận nhầm nhãn 'Tình trạng hôn nhân'
def test_bilingual_name_label_and_marital_guard():
    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.reading.lines import Line, Span

    lab = content.label_of("Họ & tên / Full Name: Nguyễn Văn A / A Nguyen Van")
    assert lab == ("Họ & tên / Full Name", "Nguyễn Văn A / A Nguyen Van")

    ident = personal.Identity()
    lines = [
        Line("Họ & tên / Full Name: Nguyễn Văn A / A Nguyen Van", [Span("Họ & tên / Full Name: Nguyễn Văn A / A Nguyen Van", False, False)], 0, 10, 300, 22, 0, 11.0, 0),
        Line("Tình trạng hôn nhân", [Span("Tình trạng hôn nhân", False, False)], 0, 30, 120, 42, 0, 11.0, 0),
    ]
    personal.find_name_and_title(lines, 11.0, ident)
    assert ident.full_name == "Nguyễn Văn A"

    assert not personal._namelike("Tình trạng hôn nhân")
    ident2 = personal.Identity()
    personal.find_name_and_title(
        [Line("Tình trạng hôn nhân", [Span("Tình trạng hôn nhân", False, False)], 0, 30, 120, 42, 0, 11.0, 0)],
        11.0,
        ident2,
    )
    assert ident2.full_name is None


# Tên file PDF: có vị trí thì "LH - CV <Vị trí> - ..."; chưa có vị trí thì không để hai dấu cách (tiêu đề PDF bị gộp
# cách nên lệch tên file -> checklist "Tiêu đề PDF trùng tên file" hỏng)
def test_build_filename_with_and_without_position():
    from datetime import date

    from services.pdf import render

    d = date(2026, 12, 11)
    assert render.build_filename("Kế toán", "Trần Văn A", d) == "LH - CV Ke toan - Tran Van A - 11122026.pdf"
    assert render.build_filename("", "Trần Văn A", d) == "LH - CV - Tran Van A - 11122026.pdf"
    assert "  " not in render.build_filename("", "Trần Văn A", d, "en")

"""Kiểm thử đọc CV dạng ảnh có bố cục thiết kế (docs/specs/ocr-cv-anh-thiet-ke.md) — chỉ dữ liệu tổng hợp, không cần
Tesseract: ảnh vẽ bằng OpenCV/Pillow, từ OCR và dòng chữ dựng tay."""
from datetime import date

import cv2
import numpy as np
from PIL import Image, ImageDraw

from services.extraction.rules.content import dispatch as content
from services.extraction.rules.ocr import tesseract as ocr
from services.extraction.rules.reading.lines import Line, Span
from services.extraction.rules.structure import personal, sections


# Một từ OCR giả (toạ độ điểm ảnh) thuộc dòng (block, par, line) của lượt đọc `pass_no`
def _word(text, x, y, w, h=30, conf=95.0, line=1, pass_no=0):
    return {"block": 1, "par": 1, "line": line, "word": x, "x": x, "y": y, "w": w, "h": h, "conf": conf,
            "text": text, "pass": pass_no}


# Một dòng chữ giả như bộ đọc OCR trả ra (không đậm)
def _line(text, x0, y0, x1, size, col=0, bullet=False):
    return Line(text, [Span(text)], x0, y0, x1, y0 + size, 0, size, col, bullet=bullet)


# F1: dải banner nền tối chữ trắng (nhỏ hơn ngưỡng mảng tối) được nhận để đảo màu; thanh kỹ năng đặc thì không
def test_dark_banner_detected_but_solid_bar_ignored():
    page = np.full((2200, 1555), 255, np.uint8)
    page[1000:1065, 600:1500] = 40                                   # banner ~1.7% trang
    cv2.putText(page, "Content Marketing", (720, 1048), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 235, 4)
    page[1300:1330, 600:1200] = 40                                   # thanh kỹ năng đặc, không có chữ
    boxes = ocr._dark_panels(page)
    assert len(boxes) == 1
    x0, y0, x1, y1 = boxes[0]
    assert abs(x0 - 600) <= 4 and abs(x1 - 1500) <= 4 and abs(y0 - 1000) <= 4 and abs(y1 - 1065) <= 4


# F2: từ đọc bù được gắn vào dòng chính cùng hàng (lấp chỗ trống, không tạo dấu tab); từ ở hàng khác giữ dòng riêng
def test_recovered_word_joins_main_line_instead_of_being_dropped():
    main = [_word("Tốt", 100, 100, 50), _word("nghiệp", 165, 100, 100), _word("Giỏi", 360, 100, 60)]
    rec = [_word("loại", 280, 102, 65, h=28, conf=93, pass_no=3), _word("Marketing", 100, 400, 150, pass_no=4)]
    attached = ocr._attach_to_lines(main, rec)
    assert attached[0]["pass"] == 0 and attached[0]["line"] == 1
    assert attached[1]["pass"] == 4
    lines = ocr.words_to_lines(ocr.clean_words(main + attached), 0.5)
    texts = sorted(ln.text for ln in lines)
    assert texts == ["Marketing", "Tốt nghiệp loại Giỏi"]


# F3: chấm tròn đặc bên trái từ đầu dòng là dấu đầu dòng; dấu chấm câu nhỏ hay chấm ở xa thì không
def test_bullet_dot_found_by_shape():
    img = Image.new("L", (900, 400), 255)
    draw = ImageDraw.Draw(img)
    draw.ellipse((40, 108, 52, 120), fill=0)                         # chấm đầu dòng cao 12 (~40% chữ)
    draw.ellipse((60, 212, 63, 215), fill=0)                         # dấu "." cuối câu cột bên (quá nhỏ)
    draw.ellipse((10, 308, 22, 320), fill=0)                         # chấm cách chữ quá xa (> 2.5 lần cao chữ)
    words = [
        _word("Quản", 70, 100, 80, line=1), _word("lý", 160, 100, 30, line=1),
        _word("Phối", 70, 200, 80, line=2), _word("hợp", 160, 200, 60, line=2),
        _word("Thiết", 120, 300, 80, line=3), _word("kế", 210, 300, 40, line=3),
    ]
    out = ocr._add_bullet_dots(img, words)
    dots = [w for w in out if w["text"] == "•"]
    assert [d["line"] for d in dots] == [1]
    lines = ocr.words_to_lines(ocr.clean_words(out), 0.5)
    assert any(ln.text == "• Quản lý" for ln in lines)


# F4: "nay" bị font tròn đọc thành "ngụ" — chỉ sửa khi đứng ngay sau "ngày -"
def test_nay_misread_fixed_only_after_date_dash():
    words = [_word("Lam", 100, 100, 60), _word("|", 170, 100, 8), _word("T6/2025", 190, 100, 120),
             _word("-", 320, 112, 10, h=4), _word("ngụ", 340, 100, 60)]
    other = [_word("nơi", 100, 200, 50, line=2), _word("ngụ", 160, 200, 60, line=2)]
    texts = {w["line"]: [] for w in words + other}
    for w in ocr.clean_words(words + other):
        texts[w["line"]].append(w["text"])
    assert texts[1][-1] == "nay"
    assert texts[2] == ["nơi", "ngụ"]


# Mép banner bị đọc thành "|" ở đầu/cuối dòng là rác; "|" ngăn giữa hai cụm thì giữ
def test_edge_pipes_dropped():
    words = [_word("|", 50, 100, 6), _word("Content", 200, 100, 120), _word("Marketing", 335, 100, 150),
             _word("|", 640, 100, 6)]
    assert [w["text"] for w in ocr.clean_words(words)] == ["Content", "Marketing"]
    mid = [_word("Lam", 100, 100, 60), _word("|", 170, 100, 8), _word("2025", 190, 100, 80)]
    assert [w["text"] for w in ocr.clean_words(mid)] == ["Lam", "|", "2025"]


# R8: từ ngắn có dấu chồng ("về") nằm giữa câu không bị xoá như biểu tượng đầu dòng; biểu tượng đầu dòng vẫn bị xoá
def test_mask_icons_keeps_short_word_inside_sentence():
    page = np.full((400, 1000), 255, np.uint8)
    page[100:127, 50:120] = 0                                        # "môn"
    page[90:130, 150:190] = 0                                        # "về" (khối gần vuông, cao hơn chữ bên phải)
    page[103:127, 220:360] = 0                                       # "content,"
    page[250:290, 50:90] = 0                                         # biểu tượng đầu dòng
    page[263:287, 120:300] = 0                                       # chữ sau biểu tượng
    out = ocr._mask_icons(page)
    assert out[110, 170] == 0
    assert out[270, 70] == 255


# F5: tiêu đề "MỤC TIÊU" / "NGHỀ NGHIỆP" ngắt 2 dòng (cỡ chữ OCR lệch nhau) được ghép; tiêu đề + tên công ty thì không
def test_split_upper_heading_joined_even_if_first_half_matches():
    lines = [
        _line("MỤC TIÊU", 20, 240, 120, 17.1),
        _line("NGHỀ NGHIỆP", 20, 262, 166, 19.1),
        _line("Mục tiêu ngắn hạn: tích luỹ kinh nghiệm thực tế.", 20, 300, 210, 9.5, bullet=True),
        _line("KINH NGHIỆM", 20, 400, 150, 18.0),
        _line("CÔNG TY ABC", 20, 425, 150, 16.5),
        _line("Phụ trách nội dung kênh mạng xã hội của công ty.", 20, 450, 210, 9.5, bullet=True),
    ]
    _, raws = sections.split_sections(lines)
    assert raws[0].key == "objective" and raws[0].title == "MỤC TIÊU NGHỀ NGHIỆP"
    assert any(r.key == "experience" and r.title == "KINH NGHIỆM" for r in raws)


# F6: họ tên IN HOA ngắt 2 dòng (cỡ chữ OCR lệch ~15%) được ghép; chức danh 2 dòng bên dưới thành chức danh
def test_two_line_upper_name_and_title():
    lines = [
        _line("TRẦN THỊ", 295, 55, 521, 36.8),
        _line("MINH ANH", 260, 100, 560, 31.2),
        _line("CONTENT MARKETING", 266, 160, 512, 12.3),
        _line("FREELANCER", 319, 178, 460, 12.0),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 9.0, ident)
    assert ident.full_name == "Trần Thị Minh Anh"
    assert ident.target_title == "Content Marketing Freelancer"


# F6 (ca không kích hoạt): tên + chức danh IN HOA cỡ gần nhau không bị ghép thành họ tên
def test_upper_name_not_merged_with_upper_job_title():
    lines = [
        _line("NGUYỄN VĂN AN", 200, 55, 500, 30.0),
        _line("KẾ TOÁN TRƯỞNG", 220, 95, 480, 25.0),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 9.0, ident)
    assert ident.full_name == "Nguyễn Văn An"
    assert ident.target_title == "Kế Toán Trưởng"


# Chức danh căn giữa ngay trên dòng "Công ty | thời gian" (CV thiết kế) là phần đầu công việc, không phải ý của việc trước
def test_centered_role_line_opens_next_job():
    lines = [
        _line("KINH NGHIỆM LÀM VIỆC", 235, 355, 525, 18.9),
        _line("Content Marketing", 324, 393, 476, 11.3),
        _line("Cửa hàng Hoa Mai | T6/2025 - nay", 281, 415, 497, 8.9),
        _line("Quản lý kênh TikTok, lên ý tưởng và quay dựng video.", 235, 437, 566, 7.8, bullet=True),
        _line("Phối hợp với team thiết kế để sản xuất hình ảnh.", 235, 455, 556, 8.4, bullet=True),
        _line("Video editor freelance", 309, 584, 494, 10.3),
        _line("Kênh Sức Khoẻ Việt | T11/2024 - T3/2026", 247, 610, 556, 8.4),
        _line("Dựng hoàn chỉnh video theo kịch bản có sẵn.", 228, 629, 573, 7.1, bullet=True),
        _line("Theo dõi hiệu quả nội dung theo từng video.", 228, 650, 568, 8.7, bullet=True),
    ]
    _, raws = sections.split_sections(lines)
    exp = next(r for r in raws if r.key == "experience")
    jobs = content.build_section(exp, date(2026, 12, 11), set()).section["jobs"]
    assert [(j["role"], j["period"]) for j in jobs] == [
        ("Content Marketing", "T6/2025 – nay"),
        ("Video editor freelance", "T11/2024 – T3/2026"),
    ]
    assert all(not j["sub_roles"] and len(j["groups"][0]["bullets"]) == 2 for j in jobs)


# Ảnh chân dung trong mảng nền tối (đã đảo màu) bị xoá để Tesseract đọc được các dòng chữ quanh ảnh;
# chữ nhỏ và khung viền mảng (phủ mực rất thưa) giữ nguyên
def test_mask_pictures_removes_portrait_keeps_text_and_frame():
    page = np.full((1600, 1000), 255, np.uint8)
    page[:, :6] = 0                                                  # khung viền mép mảng
    page[150:230, 200:800] = 0                                       # dòng tên chữ to
    cv2.circle(page, (500, 900), 230, 0, 40)                         # viền ảnh tròn
    cv2.ellipse(page, (500, 930), (120, 160), 0, 0, 360, 0, -1)      # khuôn mặt (phần tối của ảnh)
    out = np.asarray(ocr._mask_pictures(Image.fromarray(page), 1000))
    assert out[930, 500] == 255 and out[690, 500] == 255
    assert out[190, 500] == 0 and out[800, 2] == 0


# Mảng cắt riêng (thanh bên) quá ít chữ để tự đoán ngôn ngữ: nhận kết quả "trang tiếng Anh" của phần còn lại,
# đọc thêm bằng mô hình eng và lấy bản tin cậy hơn ("VU" thay vì "VŨ" do mô hình tiếng Việt thêm dấu)
def test_region_of_english_page_is_read_with_english_model(monkeypatch):
    def fake_ocr(img, page_w, deadline, langs=None, recover=True):
        return [{"text": "VU" if langs == ocr.ENGLISH_LANG else "VŨ", "conf": 93 if langs == ocr.ENGLISH_LANG else 88}]

    monkeypatch.setattr(ocr, "_ocr_with_recovery", fake_ocr)
    monkeypatch.setattr(ocr, "clean_words", lambda words: words)
    monkeypatch.setattr(ocr, "_installed_langs", lambda: frozenset({"vie", ocr.ENGLISH_LANG}))
    img = Image.new("L", (100, 50), 255)
    assert ocr._read_page(img, None, english=True) == ([{"text": "VU", "conf": 93}], True)
    assert ocr._read_page(img, None) == ([{"text": "VŨ", "conf": 88}], False)      # 1 từ: không đủ để đoán tiếng Anh


# Dải tiêu đề nền màu trung bình (xám ~140, chữ trắng) nhỏ hơn ngưỡng mảng nền vẫn được nhận để đảo màu trước khi đọc
def test_mid_tone_heading_pill_detected():
    page = np.full((2200, 1555), 255, np.uint8)
    page[800:870, 600:1100] = 140
    cv2.putText(page, "Kinh nghiem lam viec", (630, 848), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 255, 3)
    boxes = ocr._dark_panels(page)
    assert len(boxes) == 1
    x0, y0, x1, y1 = boxes[0]
    assert abs(x0 - 600) <= 6 and abs(x1 - 1100) <= 6 and abs(y0 - 800) <= 6 and abs(y1 - 870) <= 6


# VietOCR có hạn riêng (OCR_LINE_TIMEOUT) tính sau Tesseract: Tesseract chậm không ăn hết thời gian đọc lại
def test_line_ocr_gets_own_deadline_after_tesseract(monkeypatch):
    import pytest

    from services.extraction.rules.ocr import line_ocr
    clock = [1000.0]
    got = {}

    # Tesseract giả: tốn 55 giây đồng hồ giả, trả các từ tiếng Việt
    def fake_regions(img, boxes, deadline, color=None):
        got["tess_deadline"] = deadline
        clock[0] += 55
        return [_word(t, 10 + 80 * i, 10, 70) for i, t in enumerate(["Kinh", "nghiệm", "làm", "việc", "tại", "Hà", "Nội"])], None

    # VietOCR giả: ghi lại hạn chót rồi dừng luồng đọc
    def fake_reread(img, words, group_lines, deadline, read=None):
        got["line_deadline"] = deadline
        raise RuntimeError("stop")

    monkeypatch.setenv("OCR_TIMEOUT", "60")
    monkeypatch.setenv("OCR_LINE_TIMEOUT", "60")
    monkeypatch.setattr(ocr.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(ocr, "_page_images", lambda data, filename, max_pages: [b"png"])
    monkeypatch.setattr(ocr, "prepare_page", lambda png, with_color=False: (Image.new("L", (600, 200), 255), [],
                                                                           np.full((200, 600, 3), 255, np.uint8)))
    monkeypatch.setattr(ocr, "_read_regions", fake_regions)
    monkeypatch.setattr(line_ocr, "reread", fake_reread)
    with pytest.raises(RuntimeError, match="stop"):
        ocr.read_lines_ocr(b"x", "cv.png")
    assert got["tess_deadline"] == 1060.0
    assert got["line_deadline"] == 1055.0 + 60


# Từ rác độ tin cậy thấp chen đè lên chữ chắc của dòng khác ("NOP" giữa "Shop," và "New") bị bỏ, chữ thật giữ
def test_low_confidence_word_buried_in_other_line_dropped():
    words = [_word("Beauty", 774, 1366, 63, 17), _word("Shop,", 867, 1365, 64, 21), _word("New", 941, 1366, 54, 17),
             _word("NOP", 912, 1370, 16, 18, conf=33.0, line=2), _word("2023", 1397, 1383, 50, 16, line=2),
             _word("2025", 1468, 1383, 45, 16, line=2)]
    texts = [w["text"] for w in ocr.clean_words(words)]
    assert "NOP" not in texts
    assert {"Beauty", "Shop,", "New", "2023", "2025"} <= set(texts)


# Dấu "-" có khung cao vống (43px giữa chữ 16px) được thu về cỡ chữ cùng dòng, không làm khung dòng đè dòng dưới
def test_tall_dash_box_shrunk_to_line_height():
    words = [_word("2023", 1397, 1383, 50, 16), _word("-", 1450, 1367, 12, 43), _word("2025", 1468, 1383, 45, 16)]
    dash = next(w for w in ocr.clean_words(words) if w["text"] == "-")
    assert dash["h"] == 16 and dash["y"] == 1383


# Ô tiêu đề màu bo tròn có biểu tượng tròn nhô lên trên ("HỌC VẤN" có mũ tốt nghiệp): khung tìm được vẫn là ô tiêu đề
def test_banner_with_protruding_icon_detected():
    page = np.full((2200, 1467), 255, np.uint8)
    page[1850:1900, 60:460] = 80                                     # ô tiêu đề nền màu đậm
    cv2.circle(page, (100, 1850), 38, 80, -1)                        # biểu tượng tròn nhô lên trên ô
    cv2.putText(page, "EDUCATION", (160, 1888), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 250, 3)
    boxes = ocr._dark_panels(page)
    assert any(y0 <= 1860 and y1 >= 1890 and x0 <= 80 and x1 >= 440 for x0, y0, x1, y1 in boxes)


# Ô tiêu đề đã đảo màu: nền xám thành trắng, góc bo (chạm mép) và biểu tượng cao gần bằng ô thành trắng, chữ giữ đen
def test_binarize_banner_clears_corners_and_icon():
    gray = np.full((1000, 600), 255, np.uint8)                       # ô cao 50 < 6% trang
    gray[100:150, 50:550] = 127                                      # nền ô sau khi đảo màu
    gray[100:110, 50:60] = 0                                         # góc bo: nền trang trắng bị đảo thành đen
    cv2.circle(gray, (75, 125), 22, 0, -1)                           # biểu tượng tròn cao gần bằng ô
    gray[118:132, 150:160] = 0                                       # nét chữ
    out = ocr._binarize_banners(gray, [(50, 100, 550, 150)])
    assert out[105, 55] == 255 and out[125, 75] == 255
    assert out[125, 155] == 0 and out[140, 300] == 255
    assert gray[125, 75] == 0                                        # không sửa ảnh đầu vào


# Họ tên IN HOA 2 dòng, dòng sau to hơn hẳn và mỗi dòng dính vài ký tự rác sau tab (hình trang trí) -> vẫn ghép đủ tên
def test_two_line_name_with_junk_tab_and_bigger_tail():
    lines = [
        Line('TRẦN THỊ\t"Ti', [Span("TRẦN THỊ"), Span("\t"), Span('"Ti')], 220, 20, 560, 43, 0, 23.2, 1),
        Line("MINH ANH\tSu.", [Span("MINH ANH"), Span("\t"), Span("Su.")], 218, 54, 560, 84, 0, 29.7, 1),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 6.0, ident)
    assert ident.full_name == "Trần Thị Minh Anh"


# Hàng ô số liệu in hoa (>= 3 ô) bắt đầu bằng từ khoá tiêu đề không bị tách thành tiêu đề mục
def test_tile_row_not_split_into_heading():
    lines = [
        _line("MỤC TIÊU", 20, 100, 120, 9.4),
        _line("Phát triển hệ thống vận hành bền vững.", 20, 115, 300, 5.5),
        _line("KINH NGHIỆM\tQUY TRÌNH (SOP)\tDỰ ÁN VẬN HÀNH\tHIỆU SUẤT", 20, 140, 400, 5.5),
        _line("KINH NGHIỆM LÀM VIỆC", 20, 170, 200, 9.4),
        _line("Quản lý toàn bộ hoạt động vận hành.", 20, 190, 300, 5.5, bullet=True),
    ]
    _, raws = sections.split_sections(lines)
    assert [r.title for r in raws if r.key == "experience"] == ["KINH NGHIỆM LÀM VIỆC"]


# Cụm 2 dòng chữ thường (tên người tham chiếu cuối CV) giữ cỡ dòng đầu: không thắng họ tên thật chỉ vì dòng sau to hơn
def test_mixed_case_two_line_group_keeps_head_size():
    lines = [
        _line("Lê Văn Bình", 30, 40, 200, 7.35),
        _line("Trần Minh", 40, 760, 150, 7.3),
        _line("Thư", 40, 774, 80, 7.4),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 6.0, ident)
    assert ident.full_name == "Lê Văn Bình"
    assert sections.heading_of(_line("Reference Check", 40, 740, 150, 7.3))[0] == "references"


# Dòng OCR "năm<Tab>nội dung" của cột mốc thời gian, kèm khung từng ô như words_to_lines ghi
def _tl_line(year, rest, y, size=8.0):
    ln = Line(f"{year}\t{rest}", [Span(f"{year}\t{rest}")], 216, y, 420, y + size, 0, size, 1)
    ln._tab_xs = [(216, 240, 6.0, y, y + 6), (273, 420, size, y, y + size)]
    return ln


# Phần A: cột năm dính cùng hàng nội dung (OCR) được tách, 2 năm liền nhau thành khoảng, "HƠN"/"7 NĂM" thành thời lượng
def test_ocr_timeline_years_lifted_into_periods():
    from services.extraction.rules.reading import timeline
    raw = [
        _tl_line("2023", "CÔNG TY ALPHA", 100),
        _tl_line("2025", "QUẢN LÝ ĐIỀU HÀNH", 112),
        _line("Quản lý vận hành chuỗi cửa hàng.", 275, 126, 500, 5.5, col=1),
        _tl_line("2018 @", "CÔNG TY BETA", 200),
        _tl_line("2019", "TRỢ LÝ GIÁM ĐỐC", 212),
        _line("Xây dựng quy trình làm việc.", 275, 226, 500, 5.5, col=1),
        _tl_line("HƠN", "QUẢN LÝ KINH DOANH", 300),
        _tl_line("7 NĂM", "NGÀNH VẬT LIỆU XÂY DỰNG", 312),
        _line("Phát triển thị trường toàn quốc.", 275, 326, 500, 5.5, col=1),
    ]
    texts = [ln.text for ln in sorted(timeline.lift_timeline_dates(raw), key=lambda ln: ln.y0)]
    assert {"2023 – 2025", "2018 – 2019", "Hơn 7 năm"} <= set(texts)
    assert "CÔNG TY ALPHA" in texts and "TRỢ LÝ GIÁM ĐỐC" in texts
    assert not any("\t" in t for t in texts)
    assert texts.index("2023 – 2025") < texts.index("CÔNG TY ALPHA")


# Phần A (ca không kích hoạt): chỉ 2 dòng có năm ở ô đầu thì không phải cột mốc thời gian -> giữ nguyên
def test_few_year_cells_not_split():
    from services.extraction.rules.reading import timeline
    raw = [_tl_line("2023", "CÔNG TY ALPHA", 100), _tl_line("2024", "CÔNG TY BETA", 200)]
    assert [ln.text for ln in timeline.lift_timeline_dates(raw)] == ["2023\tCÔNG TY ALPHA", "2024\tCÔNG TY BETA"]


# Phần B: vai trò con không tên được gộp về công việc của nó kèm cảnh báo; công việc khác giữ nguyên
def test_unnamed_sub_role_folded_into_its_job():
    from services.extraction.rules.content import dispatch as content
    from services.extraction.rules.content.items import Built

    jobs = [
        {"company": "Công ty A", "role": "Thực tập sinh", "groups": [{"title": None, "bullets": ["Viết bài"]}],
         "sub_roles": []},
        {"company": "Công ty B", "role": "Biên tập viên", "groups": [{"title": None, "bullets": ["Biên tập"]}],
         "sub_roles": [{"name": "", "period": "2024", "meta": [], "groups": [{"title": None, "bullets": ["Tình nguyện"]}]}]},
    ]
    b = Built({"type": "experience", "title": "Kinh nghiệm", "jobs": jobs},
              notes=[("jobs[1].sub_roles[0]", "vị trí con")], confidence={"jobs[1].sub_roles[0]": 0.6})
    content._fold_unnamed_sub_roles(b)
    assert b.section["jobs"][1]["sub_roles"] == []
    assert [x for g in b.section["jobs"][1]["groups"] for x in g["bullets"]] == ["Biên tập", "Tình nguyện"]
    assert [p for p, _ in b.notes] == ["jobs[1]"] and "jobs[1].sub_roles[0]" not in b.confidence
    assert b.section["jobs"][0]["groups"][0]["bullets"] == ["Viết bài"]


# Phần C: tên tổ chức chữ thường nằm trong mục Kinh nghiệm, câu văn đầu CV không thành họ tên -> để trống
def test_name_not_taken_from_inside_section_or_sentence():
    lines = [
        _line("Passionate about continuous learning and creating meaningful", 260, 60, 560, 7.4, col=1),
        _line("KINH NGHIỆM LÀM VIỆC", 30, 300, 200, 8.4),
        _line("Pacific Links Foundation", 40, 320, 200, 7.4),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 6.0, ident)
    assert not ident.full_name


# Phần C (ca vẫn nhận): tiêu đề "THÔNG TIN CÁ NHÂN" ở trên cùng rồi mới đến họ tên chữ to -> vẫn lấy được tên
def test_big_name_below_first_heading_still_found():
    lines = [
        _line("THÔNG TIN CÁ NHÂN", 30, 40, 200, 8.4),
        _line("Trần Thị Minh Anh", 30, 70, 300, 20.0),
        _line("Ngày sinh: 01/01/2000", 30, 100, 300, 6.0),
    ]
    ident = personal.Identity()
    personal.find_name_and_title(lines, 6.0, ident)
    assert ident.full_name == "Trần Thị Minh Anh"


# Ý in hoa thụt vào trong mục và dòng ngay dưới tiêu đề vừa mở không thành mục lạ mới
def test_indented_upper_item_and_line_under_fresh_heading_stay_content():
    lines = [
        _line("ĐIỂM MẠNH", 50, 100, 150, 7.4),
        _line("TƯ DUY HỆ THỐNG", 68, 115, 200, 7.4),
        _line("Thiết kế quy trình bài bản.", 68, 128, 250, 5.5),
        _line("HỌC VẤN", 50, 160, 150, 7.4),
        _line("ĐẠI HỌC KINH TẾ", 50, 175, 200, 7.4),
        _line("Chuyên ngành: Quản trị kinh doanh", 50, 188, 250, 5.5),
    ]
    _, raws = sections.split_sections(lines)
    assert [r.title for r in raws] == ["ĐIỂM MẠNH", "HỌC VẤN"]
    assert raws[1].lines[0].text == "ĐẠI HỌC KINH TẾ"


# Vẽ một từ lên ảnh màu và trả từ OCR giả có khung bao đúng chỗ vẽ
def _paint_word(img, text, x, y, color, scale=1.2):
    (w, h), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 3)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 3)
    return {"text": text, "x": x - 2, "y": y - h - 4, "w": w + 4, "h": h + base + 8}


# Màu chữ: tiêu đề hồng là màu nổi bật; thân bài đen, chữ xám nhạt, chữ trắng trên ô màu đậm thì không
def test_accent_words_by_ink_color():
    from services.extraction.rules.ocr import color as ocr_color
    img = np.full((900, 1200, 3), 255, np.uint8)
    words = [_paint_word(img, "Education", 40, 60, (230, 90, 170))]
    for k in range(8):                                               # thân bài đen chiếm đa số ký tự
        words.append(_paint_word(img, "University", 40, 140 + 60 * k, (20, 20, 20)))
    words.append(_paint_word(img, "Faded", 600, 140, (170, 170, 170)))
    img[600:680, 560:1000] = (20, 60, 80)                             # ô nền màu đậm
    words.append(_paint_word(img, "Banner", 600, 660, (255, 255, 255)))
    ocr_color.mark_accent_words(words, img)
    flags = {w["text"]: w["accent"] for w in words}
    assert flags["Education"] and not flags["University"] and not flags["Faded"] and not flags["Banner"]
    banner = next(w for w in words if w["text"] == "Banner")
    assert banner["ink"][0] > 80                                     # mực của chữ trắng đo ra màu sáng, không lấy nền


# Một link xanh lẻ trong câu không làm cả dòng thành màu nổi bật; dòng toàn chữ màu thì có
def test_accent_share_needs_most_of_line():
    from services.extraction.rules.ocr import color as ocr_color
    sentence = [{"text": "Portfolio", "accent": False}, {"text": "at", "accent": False},
                {"text": "example.com", "accent": True}, {"text": "and", "accent": False},
                {"text": "LinkedIn", "accent": False}, {"text": "profile", "accent": False}]
    heading = [{"text": "Work", "accent": True}, {"text": "Experience", "accent": True}, {"text": "•", "accent": False}]
    assert not ocr_color.accent_share(sentence) and ocr_color.accent_share(heading)


# Tiêu đề màu (OCR) cỡ gần bằng thân bài không bị hạ cấp; dòng thân bài cùng cỡ không thành mục lạ
def test_accent_headings_kept_and_body_lines_not_new_sections():
    def acc(text, y, size, accent):
        ln = _line(text, 40, y, 300, size)
        ln.accent = accent
        return ln

    lines = [
        acc("Education", 100, 7.4, True),
        acc("University of Economics", 115, 6.4, False),
        acc("Marketing, Intro to Psychology, Design", 128, 7.4, False),
        acc("Achievements", 150, 7.1, True),
        acc("Scholarship for academic excellence", 165, 6.4, False),
        acc("Tools", 190, 7.1, True),
        acc("Canva, CapCut, Microsoft Excel", 205, 6.4, False),
        acc("Extracurricular Activities", 230, 7.1, True),
        acc("President of the English Club", 245, 6.4, False),
    ]
    _, raws = sections.split_sections(lines)
    assert [r.title for r in raws] == ["Education", "Achievements", "Tools", "Extracurricular Activities"]


# Thanh bên màu xanh dương trung bình có ảnh chân dung sáng ở trên (tỉ lệ nền màu giảm còn ~65%) vẫn phải nhận ra để đảo màu OCR
def test_dark_panels_detects_colored_sidebar_with_bright_portrait():
    import numpy as np

    from services.extraction.rules.ocr import tesseract

    gray = np.full((800, 600), 255, dtype=np.uint8)
    gray[:, :210] = 105                                     # thanh bên màu xanh dương trung bình (xám ~105 > PANEL_DARK_LEVEL)
    gray[30:210, 30:180] = 225                              # ảnh chân dung sáng chiếm phần trên thanh bên
    gray[260:280, 25:185] = 250                             # chữ trắng trên thanh bên
    gray[310:325, 25:175] = 250
    boxes = tesseract._dark_panels(gray)
    assert any(x1 <= 225 and y1 - y0 >= 500 for x0, y0, x1, y1 in boxes)


# Biểu tượng (huy chương) OCR đọc thành MỘT chữ cái đứng riêng một dòng, cao vống so với chữ của trang: bỏ;
# chữ cái/số đơn cỡ thường, hay chữ cái cao nhưng đứng chung dòng với chữ khác thì giữ
def test_lone_tall_letter_is_dropped_as_icon():
    words = [_word("Chứng", 200, 745, 90, line=1), _word("chỉ", 300, 745, 40, line=1), _word("B2", 350, 745, 30, line=1),
             _word("Ñ", 100, 730, 60, h=110, conf=90.0, line=2),
             _word("A", 100, 900, 20, h=30, line=3),
             _word("Q", 100, 1000, 60, h=110, line=4), _word("Lead", 180, 1000, 90, line=4)]
    kept = [w["text"] for w in ocr._drop_icon_letters(words)]
    assert kept == ["Chứng", "chỉ", "B2", "A", "Q", "Lead"]

    # Họ tên cỡ lớn xuống dòng còn đúng một chữ: có dòng chữ lớn ngay trên thì là chữ thật, giữ lại
    name = [_word("NGUYỄN", 100, 100, 300, h=90, line=1), _word("NHƯ", 420, 100, 150, h=90, line=1),
            _word("Ý", 100, 205, 40, h=100, line=2), _word("Chuyên", 100, 400, 90, line=3), _word("viên", 200, 400, 60, line=3),
            _word("kinh", 270, 400, 60, line=3), _word("doanh", 340, 400, 90, line=3)]
    assert "Ý" in [w["text"] for w in ocr._drop_icon_letters(name)]


# Thanh bên nền màu trung bình đọc yếu (quầng nền làm nhoè chữ): đọc lại bản chỉ đảo màu từ ảnh màu, nhận khi tốt hơn
# hẳn và dán bản đó vào ảnh trang (để bước đọc lại từng dòng cắt đúng ảnh); thanh bên đọc tốt thì không đọc lại
def test_weak_sidebar_is_reread_from_plain_inverted_colour(monkeypatch):
    img = Image.new("L", (1000, 1400), 200)
    color = np.zeros((1400, 1000, 3), np.uint8)
    color[:, :400] = (40, 110, 170)                                    # thanh bên xanh dương
    box = (0, 0, 400, 1400)
    calls = []

    # Giả Tesseract: phần còn lại của trang luôn đọc tốt; thanh bên đọc kém trên ảnh đã làm phẳng, tốt trên bản đảo màu
    def fake_read(im, deadline, page_w=None, langs=None, recover=True, english=None):
        calls.append(im.size)
        if im.size == (1000, 1400):
            return [_word("Kinh", 600, 50, 80)], False
        plain = np.asarray(im)[ocr.BORDER + 5, ocr.BORDER + 5] == 255 - 40
        n_good, n_bad = (30, 0) if plain else (sure, 8)
        return [_word(f"w{k}", 40, 40 * k, 50, conf=95.0, line=k) for k in range(n_good)] + \
               [_word("x", 40, 40 * k, 20, conf=20.0, line=k + 100) for k in range(n_bad)], False

    monkeypatch.setattr(ocr, "_read_page", fake_read)
    monkeypatch.setattr(ocr, "_mask_pictures", lambda crop, page_w: crop)
    for sure, expect_reread in ((3, True), (40, False)):
        calls.clear()
        page = img.copy()
        words, gutter = ocr._read_regions(page, [box], None, color=color)
        side = [w for w in words if w.get("region") == 1]
        assert (len(calls) == 3) is expect_reread
        if expect_reread:
            assert len(side) == 30 and page.getpixel((10, 10)) == 255 - 40     # bản đảo màu đã dán vào ảnh trang
        else:
            assert len(side) == 48 and page.getpixel((10, 10)) == 200
        assert gutter == 400.0


# Lượt đọc lại thanh bên là dự phòng: sắp hết hạn chót thì không đọc lại; đọc lại mà hết giờ thì giữ lượt đọc đầu,
# không để lỗi "quá lâu" làm cả CV rơi về nhập tay
def test_weak_sidebar_reread_never_breaks_the_page(monkeypatch):
    import time

    img = Image.new("L", (1000, 1400), 200)
    color = np.zeros((1400, 1000, 3), np.uint8)
    color[:, :400] = (40, 110, 170)
    calls = []

    # Giả Tesseract: thanh bên đọc yếu; lượt đọc lại (bản đảo màu) thì hết giờ
    def fake_read(im, deadline, page_w=None, langs=None, recover=True, english=None):
        calls.append(deadline)
        if im.size == (1000, 1400):
            return [_word("Kinh", 600, 50, 80)], False
        if np.asarray(im)[ocr.BORDER + 5, ocr.BORDER + 5] == 255 - 40:
            raise ocr.TextQualityError(ocr.TIMEOUT_MESSAGE)
        return [_word("w", 40, 40, 50, conf=95.0)] + [_word("x", 40, 80, 20, conf=20.0, line=2)], False

    monkeypatch.setattr(ocr, "_read_page", fake_read)
    monkeypatch.setattr(ocr, "_mask_pictures", lambda crop, page_w: crop)
    words, _gutter = ocr._read_regions(img.copy(), [(0, 0, 400, 1400)], time.monotonic() + 60, color=color)
    assert len(calls) == 3 and calls[2] < calls[1]                    # lượt đọc lại có hạn riêng, ngắn hơn
    assert [w["text"] for w in words if w.get("region") == 1] == ["w", "x"]

    calls.clear()
    ocr._read_regions(img.copy(), [(0, 0, 400, 1400)], time.monotonic() + 3, color=color)
    assert len(calls) == 2                                             # còn 3 giây: không đọc lại


"""Kiểm thử đọc CV dạng ảnh có bố cục thiết kế (docs/specs/ocr-cv-anh-thiet-ke.md) — chỉ dữ liệu tổng hợp, không cần
Tesseract: ảnh vẽ bằng OpenCV/Pillow, từ OCR và dòng chữ dựng tay."""
from datetime import date

import cv2
import numpy as np
from PIL import Image, ImageDraw

from services.extraction.rules import content, ocr, personal, sections
from services.extraction.rules.pdf_text import Line, Span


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

"""Kiểm tra các hàm định dạng ký tự trong infra.text_utils, mẫu regex trong text_patterns.py, và nhãn personal.py."""
from infra import text_utils as tu
from services.extraction.rules import personal
from services.extraction.rules import text_patterns as tp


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

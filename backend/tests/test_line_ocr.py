"""Kiểm thử luật ghép chữ VietOCR vào từ Tesseract (docs/specs/vietocr-doc-lai-dong.md, mục 3) — dùng bộ đọc giả,
không cần file mô hình hay onnxruntime."""
from PIL import Image

from services.extraction.rules.ocr import line_ocr
from services.extraction.rules.ocr import tesseract as ocr


# Một từ OCR giả của dòng (block 1, par 1, `line`)
def _w(text, x, w, y=100, h=30, line=1, conf=95.0):
    return {"block": 1, "par": 1, "line": line, "word": x, "x": x, "y": y, "w": w, "h": h, "conf": conf,
            "text": text, "pass": 0}


# Cùng số từ: thay từng từ, giữ toạ độ; "|" và khác hoa/thường giữ theo Tesseract
def test_same_word_count_replaces_word_by_word():
    ws = [_w("Tốt", 0, 40), _w("nghiệp", 50, 80), _w("loại", 140, 50), _w("Giỏi", 200, 50), _w("|", 260, 8),
          _w("GPA:", 280, 50), _w("5.59", 340, 50)]
    out = line_ocr.merge_segment(ws, "Tốt nghiệp loại giỏi [ GPA: 3.59")
    assert [w["text"] for w in out] == ["Tốt", "nghiệp", "loại", "Giỏi", "|", "GPA:", "3.59"]
    assert [w["x"] for w in out] == [w["x"] for w in ws]


# Ngoặc kép bị VietOCR đọc thành "?" / "'", gạch nối giữa hai số đọc thành "?" thì giữ ký hiệu của Tesseract
def test_quotes_kept_from_tesseract():
    ws = [_w("Tiktok", 0, 80), _w("“Ô", 90, 30), _w("mai", 130, 40), _w("Lam”,", 180, 60)]
    out = line_ocr.merge_segment(ws, "Tiktok ?Ô mai Lam',")
    assert [w["text"] for w in out] == ["Tiktok", "“Ô", "mai", "Lam”,"]
    ws = [_w("Phuc", 0, 60), _w("vu", 70, 30), _w("150–250", 110, 90), _w("lượt", 210, 50)]
    out = line_ocr.merge_segment(ws, "Phục vụ 150?250 lượt")
    assert [w["text"] for w in out] == ["Phục", "vụ", "150–250", "lượt"]


# Khác số từ: khối lệch rất giống thì gộp thành một từ (khung bao chung); từ thừa/thiếu, chèn chữ, mất "_" hay rơi
# dấu thì giữ Tesseract
def test_different_word_count_aligns_by_word():
    ws = [_w("Quỏn", 0, 60), _w("lú", 70, 20), _w("kênhTiktok", 100, 150)]
    out = line_ocr.merge_segment(ws, "Quản lý kênh Tiktok")
    assert len(out) == 1 and out[0]["text"] == "Quản lý kênh Tiktok"
    assert (out[0]["x"], out[0]["w"]) == (0, 250)
    for tess, viet in [("Ngắn hạn :", "Ngắn :"), ("lại yêu cầu", "lại thuyêu cầu"), ("TP_Budget, TP_FA", "TP Budget, TP FA"),
                       ("ngày nghỉ lễ", "ngày nghi lễ"),
                       ("dự án (QLNS).", "dự án (QLNS)")]:
        ws = [_w(t, i * 60, 50) for i, t in enumerate(tess.split())]
        assert " ".join(w["text"] for w in line_ocr.merge_segment(ws, viet)) == tess


# Thông tin liên hệ (email/điện thoại/link) giữ bản Tesseract — bước xoá thông tin liên hệ dựa vào "@", chữ số
def test_contact_segments_keep_tesseract():
    mail = [_w("ung.vien@example.com", 0, 300)]
    assert line_ocr.merge_segment(mail, "ung.vien Oexample.com") == mail
    phone = [_w("0912", 0, 60), _w("345", 70, 40), _w("678", 120, 40)]
    assert line_ocr.merge_segment(phone, "0912 846 678") == phone


# Hai bản đọc khác quá xa (đọc nhầm hình vẽ) hoặc VietOCR trả rỗng: giữ Tesseract
def test_dissimilar_or_empty_keeps_tesseract():
    ws = [_w("Kỹ", 0, 40), _w("năng", 50, 70)]
    assert line_ocr.merge_segment(ws, "") == ws
    assert line_ocr.merge_segment(ws, "xxxxxxxxxxxx") == ws


# Đoạn ngăn bởi "•" và khoảng trống lớn; "•" không đưa đi đọc lại
def test_segments_split_by_bullet_and_gap():
    words = [_w("•", 0, 10, h=10), _w("Quản", 20, 60), _w("lý", 90, 30), _w("2025", 400, 60)]
    segs = line_ocr.segments(ocr._group_lines(words))
    assert [[w["text"] for w in ws] for _k, ws in segs] == [["Quản", "lý"], ["2025"]]


# reread: thay chữ theo bộ đọc giả, giữ "•" và thứ tự; không có mô hình thì trả nguyên
def test_reread_with_fake_reader_and_without_model(monkeypatch, tmp_path):
    img = Image.new("L", (600, 300), 255)
    words = [_w("•", 0, 10, h=10), _w("Quỏn", 20, 60), _w("trị", 90, 30), _w("5", 130, 15), _w("fanpage", 155, 90),
             _w("Tin", 20, 40, y=200, line=2), _w("học", 70, 40, y=200, line=2)]
    reads = iter([["Quản trị 3 fanpage", "Tin học"]])
    out = line_ocr.reread(img, words, ocr._group_lines, None, read=lambda crops: next(reads))
    assert [w["text"] for w in out] == ["•", "Quản", "trị", "3", "fanpage", "Tin", "học"]

    monkeypatch.setenv("OCR_LINE_MODEL_DIR", str(tmp_path))            # thư mục rỗng: không có mô hình
    line_ocr._load.cache_clear()
    try:
        assert line_ocr.available() is False
        assert line_ocr.reread(img, words, ocr._group_lines, None) == words
    finally:
        line_ocr._load.cache_clear()


# Nạp mô hình lỗi một lần (thiếu bộ nhớ thoáng qua) thì lượt sau nạp lại được, không tắt VietOCR tới khi khởi động lại
def test_load_failure_is_retried(monkeypatch, tmp_path):
    (tmp_path / "cnn.onnx").write_bytes(b"x")
    monkeypatch.setenv("OCR_LINE_MODEL_DIR", str(tmp_path))
    calls = []

    # Mô hình giả: lần đầu ném OSError, lần sau nạp được
    def fake_model(folder):
        calls.append(folder)
        if len(calls) == 1:
            raise OSError("tạm hết bộ nhớ")
        return "model"

    monkeypatch.setattr(line_ocr, "_Model", fake_model)
    line_ocr._load.cache_clear()
    try:
        assert line_ocr._model() is None
        assert line_ocr._model() == "model"
        assert line_ocr._model() == "model" and len(calls) == 2
    finally:
        line_ocr._load.cache_clear()

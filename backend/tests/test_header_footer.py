"""Kiểm thử chế độ chỉ chèn header & footer Light Human (giữ nguyên CV gốc)."""
import io
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image
from starlette.testclient import TestClient

from api.server import app
from services.pdf import header_footer, render
from services.privacy import checks


# Tạo PDF giả 2 trang có thông tin liên hệ ứng viên
def _make_sample_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 90), "NGUYEN VAN A", fontsize=18)
    p1.insert_text((72, 120), "Phone: 0912345678", fontsize=11)
    p1.insert_text((72, 140), "Email: nguyenvana@example.com", fontsize=11)
    p1.insert_text((72, 160), "LinkedIn: https://linkedin.com/in/nguyenvana", fontsize=11)
    p1.insert_text((72, 200), "Kinh nghiem lam viec: Ke toan truong tai Cong ty ABC", fontsize=11)
    p1.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 130, 260, 145), "uri": "mailto:nguyenvana@example.com"})

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 90), "Hoc van: Dai hoc Kinh te", fontsize=11)
    return doc.tobytes()


# Tạo ảnh PNG giả làm CV dạng ảnh
def _make_sample_png() -> bytes:
    img = Image.new("RGB", (600, 800), color=(250, 250, 250))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.slow
def test_build_header_footer_pdf_strip_and_keep_contact(tmp_path: Path):
    sample_pdf = _make_sample_pdf()

    # 1. Cắt bỏ thông tin liên hệ (mặc định)
    out_strip = header_footer.build_header_footer_pdf(
        sample_pdf,
        "CV_Nguyen_Van_A.pdf",
        project="Du an Alpha",
        position="Ke toan",
        out_dir=tmp_path / "strip",
        lang="vi",
        keep_contact=False,
    )
    assert out_strip.exists()
    with fitz.open(out_strip) as doc:
        assert doc.page_count == 2
        text = "\n".join(p.get_text() for p in doc)
        assert "HỒ SƠ ỨNG VIÊN" in text
        assert "Du an Alpha" in text
        assert "Kinh nghiem lam viec" in text
        assert "0912345678" not in text
        assert "nguyenvana@example.com" not in text
        assert "linkedin.com/in/nguyenvana" not in text
        # Link mailto đã bị xoá khỏi trang
        assert not any(
            (lnk.get("uri") or "").startswith("mailto:")
            for p in doc
            for lnk in p.get_links()
        )

    cl_strip = checks.scan_pdf(out_strip, lang="vi", keep_contact=False)
    pii_item = next(r for r in cl_strip if r["code"] == "pii")
    assert pii_item["ok"] is True

    # 2. Giữ nguyên thông tin liên hệ
    out_keep = header_footer.build_header_footer_pdf(
        sample_pdf,
        "CV_Nguyen_Van_A.pdf",
        project="Du an Alpha",
        position="Ke toan",
        out_dir=tmp_path / "keep",
        lang="en",
        keep_contact=True,
    )
    assert out_keep.name.endswith(" - EN.pdf")
    with fitz.open(out_keep) as doc:
        assert doc.page_count == 2
        text = "\n".join(p.get_text() for p in doc)
        assert "CANDIDATE PROFILE" in text
        assert "0912345678" in text
        assert "nguyenvana@example.com" in text

    cl_keep = checks.scan_pdf(out_keep, lang="en", keep_contact=True)
    pii_keep = next(r for r in cl_keep if r["code"] == "pii")
    assert pii_keep["ok"] is True


@pytest.mark.slow
def test_build_header_footer_from_image(tmp_path: Path):
    png_bytes = _make_sample_png()
    out_pdf = header_footer.build_header_footer_pdf(
        png_bytes,
        "cv_anh.png",
        project="Test Image",
        position="Designer",
        out_dir=tmp_path,
        lang="vi",
        keep_contact=False,
    )
    assert out_pdf.exists()
    with fitz.open(out_pdf) as doc:
        assert doc.page_count == 1
        assert "HỒ SƠ ỨNG VIÊN" in doc[0].get_text()


@pytest.mark.slow
def test_api_header_footer_and_rebuild(monkeypatch):
    client = TestClient(app)
    sample_pdf = _make_sample_pdf()

    # Khi chưa có LibreOffice, từ chối DOCX với thông báo rõ ràng
    from services.extraction import docx_convert
    monkeypatch.setattr(docx_convert, "_find_soffice", lambda: None)
    res_docx = client.post(
        "/api/cv/header-footer",
        files={"file": ("cv.docx", b"PK\x03\x04dummy", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert res_docx.status_code == 400
    assert "DOCX" in res_docx.json()["error"]

    # Gửi PDF ở chế độ header_footer (cắt contact)
    res = client.post(
        "/api/cv/header-footer",
        files={"file": ("CV_Nguyen_Van_A.pdf", sample_pdf, "application/pdf")},
        data={"project": "Message Coffee", "position": "Ke toan", "lang": "vi", "keep_contact": "false"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["format_mode"] == "header_footer"
    assert data["page_count"] == 2
    assert data["cv"] is None
    assert data["status"]["pdf_dirty"] is False
    run_id = data["run_id"]

    # Đổi sang giữ contact và tiếng Anh qua /api/pdf/build
    res_rebuild = client.post(
        "/api/pdf/build",
        json={
            "run_id": run_id,
            "project": "Message Coffee",
            "position": "Ke toan",
            "lang": "en",
            "keep_contact": True,
            "format_mode": "header_footer",
        },
    )
    assert res_rebuild.status_code == 200
    rebuilt = res_rebuild.json()
    assert rebuilt["lang"] == "en"
    assert rebuilt["filename"].endswith(" - EN.pdf")
    assert rebuilt["status"]["pdf_dirty"] is False


# Kiểm tra endpoint trả về nguyên bản file PDF gốc để trình xem PDF trên web cho phép copy chữ
def test_api_preview_original_pdf_file():
    from api.state import RunData, run_store

    client = TestClient(app)
    sample_pdf = _make_sample_pdf()
    run_id = "test_orig_pdf_file"
    run_store.set(RunData(run_id=run_id, original_bytes=sample_pdf, original_name="cv_goc.pdf"))
    try:
        res = client.get(f"/api/preview/original/{run_id}/file")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/pdf")
        assert "inline" in res.headers.get("content-disposition", "")
        assert res.content == sample_pdf

        run_store.set(RunData(run_id="test_orig_img_file", original_bytes=b"img", original_name="cv.png"))
        res_img = client.get("/api/preview/original/test_orig_img_file/file")
        assert res_img.status_code == 400
    finally:
        run_store.remove(run_id)
        run_store.remove("test_orig_img_file")


# SĐT có +84 kèm 7 chữ số (vd +845 023 001) phải được nhận diện; địa chỉ đầu trang được chọn lọc, không xoá nhầm tên trường/ý công việc
def test_contact_words_detection_for_header_address_and_short_plus84():
    assert checks.scan_text("+845 023 001", keep_contact=False) == [("Số điện thoại", "+845 023 001")]
    assert checks.scan_text("+945 033 001", keep_contact=False) == [("Số điện thoại", "+945 033 001")]
    assert checks.scan_text("11/06/1991", keep_contact=False) == [("Ngày sinh đầy đủ", "11/06/1991")]
    assert checks.scan_text("11/06/1991", keep_contact=True) == []

    page_rect = fitz.Rect(0, 0, 595, 842)
    words = [
        # Dải liên hệ đầu trang (cùng hàng ngang y=170..182), gồm cả email bị OCR rơi dấu chấm
        (180, 170, 210, 182, "+945"),
        (213, 170, 232, 182, "033"),
        (235, 170, 255, 182, "001"),
        (300, 170, 415, 182, "ungvien@gmailcom"),
        (450, 170, 478, 182, "Quận"),
        (481, 170, 505, 182, "Bình"),
        (508, 170, 530, 182, "Tân,"),
        (533, 170, 548, 182, "Hồ"),
        (551, 170, 570, 182, "Chí"),
        (573, 170, 592, 182, "Minh"),
        # Dòng kinh nghiệm bên dưới chứa "quận 10": không được che nhầm
        (220, 420, 232, 432, "•"),
        (236, 420, 260, 432, "Kết"),
        (264, 420, 285, 432, "nối"),
        (289, 420, 315, 432, "khách"),
        (319, 420, 345, 432, "hàng"),
        (349, 420, 360, 432, "ở"),
        (364, 420, 385, 432, "khu"),
        (389, 420, 410, 432, "vực"),
        (414, 420, 440, 432, "quận"),
        (444, 420, 458, 432, "10,"),
        (462, 420, 475, 432, "12"),
        # Tên trường ở mục Học vấn chứa "Thành phố Hồ Chí Minh": không được che nhầm
        (42, 700, 82, 712, "Trường"),
        (86, 700, 110, 712, "Đại"),
        (114, 700, 138, 712, "học"),
        (142, 700, 178, 712, "Thành"),
        (182, 700, 205, 712, "phố"),
        (209, 700, 226, 712, "Hồ"),
        (230, 700, 248, 712, "Chí"),
        (252, 700, 276, 712, "Minh"),
    ]
    rects = header_footer._find_contact_rects_from_words(words, page_rect, page_idx=0)
    # Chỉ có đúng 3 vùng liên hệ ở dải đầu trang; không đụng dòng kinh nghiệm y=420 hay tên trường y=700
    assert len(rects) == 3
    assert all(r.y1 < 200 for r in rects)


# Số liệu có dấu "+" (mức tăng, số tiền) không phải SĐT; SĐT quốc tế và SĐT Việt Nam vẫn được nhận diện
def test_plus_amounts_are_not_phone_numbers():
    for amount in ("Doanh thu tăng +20.000.000 VNĐ mỗi tháng", "Đạt +12.500.000.000 VND", "Ngân sách +1 200 000 000 đồng",
                   "KPI +3 000 000", "KPI +120000000", "Tăng +2.000.000 USD", "Lợi nhuận +84.000.000 VNĐ",
                   "Tăng +12 345 678 VNĐ"):
        assert checks.scan_text(amount, keep_contact=False) == [], amount

    phones = {
        "Liên hệ +84 912 345 678": "+84 912 345 678",
        "+84.912.345.678": "+84.912.345.678",
        "ĐT: +84 28 3999 1234": "+84 28 3999 1234",
        "+61 412 345 678": "+61 412 345 678",
        "+1 415 555 2671": "+1 415 555 2671",
        "+945 033 001 Đồng Nai": "+945 033 001",
        "(+84) 912 345 678": "(+84) 912 345 678",
        "0900 000 000": "0900 000 000",
    }
    for text, value in phones.items():
        assert checks.scan_text(text, keep_contact=False) == [("Số điện thoại", value)], text


# Mốc thời gian ở đầu trang 1 ("03/2020 – Nay") không bị coi là địa chỉ; địa chỉ thật và số nhà "12/5" vẫn được che
def test_date_ranges_at_page_top_are_not_contact_addresses():
    for period in ("03/2020 – Nay", "06/2016 – 02/2020", "01/2019 - 12/2021", "Tháng 3/2020 – nay", "15/08/2020 – 20/12/2021"):
        assert not header_footer._is_contact_address_segment(period, 0, 0.27, False), period
    assert header_footer._is_contact_address_segment("12/5 Nguyễn Trãi, Quận 1", 0, 0.27, False)
    assert header_footer._is_contact_address_segment("Quận Bình Tân, Hồ Chí Minh", 0, 0.2, False)

    page_rect = fitz.Rect(0, 0, 595, 842)
    words = [
        # Tên công ty bên trái và mốc thời gian bên phải, cùng hàng ở 1/3 trên của trang 1
        (50, 220, 90, 232, "Công"), (94, 220, 110, 232, "ty"), (114, 220, 140, 232, "Mẫu"), (144, 220, 170, 232, "Việt"),
        (430, 220, 470, 232, "03/2020"), (474, 220, 480, 232, "–"), (484, 220, 505, 232, "Nay"),
        # Dòng mô tả có số liệu dấu "+" ngay bên dưới
        (50, 260, 90, 272, "Doanh"), (94, 260, 115, 272, "thu"), (119, 260, 145, 272, "tăng"),
        (149, 260, 215, 272, "+20.000.000"), (219, 260, 245, 272, "VNĐ"),
    ]
    assert header_footer._find_contact_rects_from_words(words, page_rect, page_idx=0) == []


# PDF scan/ảnh nền tối: che liên hệ bằng OCR và tô đúng màu nền tối quanh vùng chữ
def test_redact_pdf_contacts_uses_ocr_on_picture_pdf(monkeypatch):
    from PIL import ImageDraw

    from services.extraction.rules.ocr import tesseract as ocr
    img = Image.new("RGB", (600, 800), (250, 250, 250))
    draw = ImageDraw.Draw(img)
    # Dải nền tối (34, 38, 43) chứa ô chữ trắng giả lập SĐT/email trên ảnh scan
    draw.rectangle((120, 140, 560, 200), fill=(34, 38, 43))
    draw.rectangle((180, 162, 260, 178), fill=(255, 255, 255))
    draw.rectangle((320, 162, 440, 178), fill=(255, 255, 255))
    # Dòng nội dung nền trắng phía dưới không thuộc liên hệ -> phải giữ nguyên
    draw.rectangle((180, 400, 260, 416), fill=(20, 20, 20))

    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")

    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_image(page.rect, stream=img_buf.getvalue())

    captured_calls: list[tuple[str | None, bool]] = []

    def _fake_read_words(_png, langs=None, recover=True):
        captured_calls.append((langs, recover))
        return (
            [
                {"x": 180, "y": 162, "w": 80, "h": 16, "text": "+945033001", "conf": 95.0},
                {"x": 320, "y": 162, "w": 120, "h": 16, "text": "ungvien@gmailcom", "conf": 96.0},
                {"x": 180, "y": 400, "w": 80, "h": 16, "text": "Kinhnghiem", "conf": 95.0},
            ],
            600,
            800,
        )

    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "_installed_langs", lambda: frozenset({"vie", "eng"}))
    monkeypatch.setattr(ocr, "read_words_exact", _fake_read_words)

    header_footer._redact_pdf_contacts(doc, lang="en")
    assert captured_calls == [("eng", False)]
    pix = doc[0].get_pixmap(dpi=72, alpha=False)
    # Vùng chữ trắng trên dải tối đã bị tô thành màu nền tối (gần 34, 38, 43)
    r1, g1, b1 = pix.pixel(220, 170)
    r2, g2, b2 = pix.pixel(380, 170)
    assert max(r1, g1, b1) < 60
    assert max(r2, g2, b2) < 60
    # Vùng chữ nội dung thường phía dưới vẫn còn mực tối (20, 20, 20)
    r_body, g_body, b_body = pix.pixel(220, 408)
    assert max(r_body, g_body, b_body) < 40
    doc.close()


# Cache phiên Header/Footer: bật/tắt keep_contact lặp lại dùng cache RAM, đổi ngôn ngữ vẫn tái dùng bản đã che contact
def test_header_footer_session_cache_and_skip_redact(monkeypatch):
    from api.state import run_store
    from core import pipeline

    sample_pdf = _make_sample_pdf()
    calls: list[dict] = []

    def _fake_make_hf(file_bytes, filename, project, position, on_wait=None, lang="vi",
                      keep_contact=False, skip_redact=False):
        calls.append({"lang": lang, "keep_contact": keep_contact, "skip_redact": skip_redact, "bytes": file_bytes})
        return pipeline.PdfResult(
            pdf_bytes=sample_pdf,
            filename=f"LH - CV - {lang}.pdf",
            checklist=[],
            summary="OK",
            lang=lang,
            redacted_pdf_bytes=b"REDACTED_PDF" if (not keep_contact and not skip_redact) else None,
        )

    monkeypatch.setattr(pipeline, "make_header_footer_pdf", _fake_make_hf)
    client = TestClient(app)

    res1 = client.post(
        "/api/cv/header-footer",
        files={"file": ("cv.pdf", sample_pdf, "application/pdf")},
        data={"project": "P1", "position": "Dev", "lang": "vi", "keep_contact": "false"},
    )
    assert res1.status_code == 200
    run_id = res1.json()["run_id"]
    try:
        # 1. Đổi keep_contact=true -> dựng 1 lần
        res2 = client.post("/api/pdf/build", json={
            "run_id": run_id, "project": "P1", "position": "Dev", "lang": "vi",
            "keep_contact": True, "format_mode": "header_footer",
        })
        assert res2.status_code == 200
        # 2. Tích lại keep_contact=false -> trúng run.hf_cache, KHÔNG gọi lại make_header_footer_pdf
        res3 = client.post("/api/pdf/build", json={
            "run_id": run_id, "project": "P1", "position": "Dev", "lang": "vi",
            "keep_contact": False, "format_mode": "header_footer",
        })
        assert res3.status_code == 200
        assert len(calls) == 2
        # 3. Đổi sang lang="en" với keep_contact=false -> tái dùng bản đã che contact với skip_redact=True
        res4 = client.post("/api/pdf/build", json={
            "run_id": run_id, "project": "P1", "position": "Dev", "lang": "en",
            "keep_contact": False, "format_mode": "header_footer",
        })
        assert res4.status_code == 200
        assert len(calls) == 3
        assert calls[2]["skip_redact"] is True
        assert calls[2]["bytes"] == b"REDACTED_PDF"
    finally:
        run_store.remove(run_id)


# Cache PDF nền Header/Footer: cùng (project, title, page_count, lang) chỉ gọi Chromium 1 lần
def test_header_footer_base_pdf_lru_cache(monkeypatch, tmp_path: Path):
    base_doc_calls = []

    def _fake_batch(htmls, pdfs, lang="vi"):
        base_doc_calls.append((lang, len(htmls)))
        doc = fitz.open()
        doc.new_page(width=595, height=842)
        pdfs[0].write_bytes(doc.tobytes())
        doc.close()

    header_footer._hf_base_cache.clear()
    monkeypatch.setattr(render, "html_to_pdf_batch", _fake_batch)
    p1 = header_footer._get_header_footer_base_pdf("P1", "LH - CV - Test", 1, "vi")
    p2 = header_footer._get_header_footer_base_pdf("P1", "LH - CV - Test", 1, "vi")
    assert p1 == p2
    assert len(base_doc_calls) == 1


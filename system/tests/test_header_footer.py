"""Kiểm thử chế độ chỉ chèn header & footer Light Human (giữ nguyên CV gốc)."""
import io
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image
from starlette.testclient import TestClient

from api.server import app
from services.pdf import render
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
    out_strip = render.build_header_footer_pdf(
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
    out_keep = render.build_header_footer_pdf(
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
    out_pdf = render.build_header_footer_pdf(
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
def test_api_header_footer_and_rebuild():
    client = TestClient(app)
    sample_pdf = _make_sample_pdf()

    # Từ chối DOCX với thông báo rõ ràng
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


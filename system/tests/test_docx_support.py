# Kiểm tra luồng chuyển đổi DOCX -> PDF, trích xuất RulesExtractor, xem trước CV gốc và chế độ header & footer.
import io
import subprocess
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest
from starlette.testclient import TestClient

from api.server import app
from api.state import RunData, run_store
from services.extraction import base, docx_convert
from services.extraction.rules.extractor import RulesExtractor


# Tạo bytes file DOCX tối giản hợp lệ (ZIP có word/document.xml)
def _make_minimal_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


# Tạo bytes PDF 1 trang có nội dung CV tiếng Việt để giả lập kết quả LibreOffice
def _make_sample_cv_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    lines = [
        "NGUYEN VAN A",
        "Nhan vien Kinh doanh",
        "MUC TIEU NGHE NGHIEP",
        "Phat trien doanh so va mo rong khach hang B2B.",
        "KINH NGHIEM LAM VIEC",
        "01/2022 - 12/2025 | Cong ty ABC | Nhan vien Kinh doanh",
        "- Cham soc khach hang doanh nghiep.",
        "HOC VAN",
        "2017 - 2021 | Dai hoc Kinh te TP.HCM | Cu nhan Quan tri Kinh doanh",
    ]
    y = 60
    for text in lines:
        page.insert_text((50, y), text, fontsize=12)
        y += 22
    out = doc.tobytes()
    doc.close()
    return out


# Kiểm tra phát hiện LibreOffice và xử lý lỗi đầu vào của docx_convert
def test_docx_convert_availability_and_errors(monkeypatch):
    monkeypatch.setattr("services.extraction.docx_convert.shutil.which", lambda _name: None)
    assert docx_convert.available() is False
    try:
        docx_convert.to_pdf(_make_minimal_docx(), "cv.docx")
        raise AssertionError("Phải báo lỗi ExtractionError khi thiếu LibreOffice")
    except base.ExtractionError as exc:
        assert "LibreOffice" in str(exc)

    monkeypatch.setattr("services.extraction.docx_convert.shutil.which", lambda name: "/usr/bin/soffice" if name == "soffice" else None)
    assert docx_convert.available() is True
    try:
        docx_convert.to_pdf(b"", "cv.docx")
        raise AssertionError("Phải báo lỗi ExtractionError khi file rỗng")
    except base.ExtractionError as exc:
        assert "rỗng" in str(exc)


# Kiểm tra docx_convert gọi LibreOffice với profile riêng và đọc file PDF đầu ra
def test_docx_convert_runs_soffice_and_reads_pdf(monkeypatch):
    sample_pdf = _make_sample_cv_pdf()
    captured: dict[str, list[str]] = {}

    def fake_run(cmd, **_kwargs):
        captured["cmd"] = cmd
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        (outdir / "input.pdf").write_bytes(sample_pdf)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr("services.extraction.docx_convert.shutil.which", lambda name: "/usr/bin/soffice" if name == "soffice" else None)
    monkeypatch.setattr("services.extraction.docx_convert.subprocess.run", fake_run)

    result = docx_convert.to_pdf(_make_minimal_docx(), "CV_Ung_Vien.docx")
    assert result == sample_pdf
    assert "--headless" in captured["cmd"]
    assert "--convert-to" in captured["cmd"]
    assert any(arg.startswith("-env:UserInstallation=file://") for arg in captured["cmd"])


# Kiểm tra RulesExtractor trích xuất được CV DOCX khi đã chuyển sang PDF
def test_rules_extractor_reads_converted_docx(monkeypatch):
    sample_pdf = _make_sample_cv_pdf()
    monkeypatch.setattr(docx_convert, "available", lambda: True)
    monkeypatch.setattr(docx_convert, "to_pdf", lambda _data, _name: sample_pdf)

    extractor = RulesExtractor()
    doc = base.SourceDoc(data=_make_minimal_docx(), filename="CV_Ung_Vien.docx")
    res = extractor.extract(doc, lambda _stage: None)

    assert res.cv["full_name"] == "Nguyen Van A"
    assert len(res.cv["sections"]) >= 2


# Kiểm tra RulesExtractor fallback lịch sự khi chưa có LibreOffice
def test_rules_extractor_docx_fallback_without_libreoffice(monkeypatch):
    monkeypatch.setattr(docx_convert, "available", lambda: False)

    extractor = RulesExtractor()
    doc = base.SourceDoc(data=_make_minimal_docx(), filename="CV_Ung_Vien.docx")
    res = extractor.extract(doc, lambda _stage: None)

    assert res.warnings
    assert "LibreOffice" in res.warnings[0].message


# Kiểm tra xem trước CV gốc (.docx) trả về số trang, file PDF và ảnh trang đầu
def test_preview_original_docx_after_conversion(monkeypatch):
    sample_pdf = _make_sample_cv_pdf()
    monkeypatch.setattr(docx_convert, "available", lambda: True)
    monkeypatch.setattr(docx_convert, "to_pdf", lambda _data, _name: sample_pdf)

    run = RunData(
        run_id="test_docx_preview_01",
        original_bytes=_make_minimal_docx(),
        original_name="CV_Ung_Vien.docx",
    )
    run_store.set(run)
    try:
        client = TestClient(app)
        info_res = client.get(f"/api/preview/original/{run.run_id}/info")
        assert info_res.status_code == 200
        assert info_res.json() == {
            "page_count": 1,
            "file_type": "pdf",
            "can_preview": True,
            "message": None,
        }
        assert run.original_pdf_bytes == sample_pdf

        file_res = client.get(f"/api/preview/original/{run.run_id}/file")
        assert file_res.status_code == 200
        assert file_res.content.startswith(b"%PDF")

        page_res = client.get(f"/api/preview/original/{run.run_id}/1")
        assert page_res.status_code == 200
        assert page_res.content.startswith(b"\x89PNG")
    finally:
        run_store._runs.pop(run.run_id, None)


# Kiểm tra chế độ header & footer nhận file DOCX khi chuyển đổi PDF thành công (dựng khung bằng Chromium thật -> slow)
@pytest.mark.slow
def test_header_footer_accepts_docx_when_converted(monkeypatch):
    sample_pdf = _make_sample_cv_pdf()
    monkeypatch.setattr(docx_convert, "to_pdf", lambda _data, _name: sample_pdf)

    client = TestClient(app)
    res = client.post(
        "/api/cv/header-footer",
        files={
            "file": (
                "CV_Ung_Vien.docx",
                _make_minimal_docx(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"project": "Du an A", "position": "Nhan vien Kinh doanh", "lang": "vi", "keep_contact": "true"},
    )
    assert res.status_code == 200
    payload = res.json()
    assert payload.get("run_id")
    assert payload.get("format_mode") == "header_footer"
    assert payload.get("filename", "").endswith(".pdf")

"""Kiểm tra log lỗi có mã nhận biết: file JSON, mã trả về cho giao diện, không lộ thông điệp kỹ thuật."""
import json
import logging

from starlette.testclient import TestClient

from api import routes, server
from infra import logging_setup
from services.pdf import render


# Gắn handler JSON vào một thư mục tạm, trả đường dẫn file lỗi; gỡ handler khi xong
def _json_log(tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    before = list(logging.getLogger().handlers)
    logging_setup.setup_logging("app.log")
    added = [h for h in logging.getLogger().handlers if h not in before]
    return logging_setup.error_log_path("app.log"), added


# Đọc các bản ghi JSON đã ghi
def _records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# log_error ghi một dòng JSON có error_code, error_id, vết gọi; dòng log thường có tiền tố [CODE#id]
def test_log_error_writes_json_record(tmp_path, monkeypatch):
    path, added = _json_log(tmp_path, monkeypatch)
    try:
        try:
            raise ValueError("chi tiết kỹ thuật")
        except ValueError:
            error_id = logging_setup.log_error(logging.getLogger("app"), "TEST_FAILED", "Thử ghi lỗi %s", "pdf#1a2b3c4d")
        for h in added:
            h.flush()
        rec = _records(path)[-1]
        assert rec["error_code"] == "TEST_FAILED" and rec["error_id"] == error_id and len(error_id) == 8
        assert rec["level"] == "ERROR" and rec["exception"] == "ValueError" and "Traceback" in rec["traceback"]
        assert rec["message"] == f"[TEST_FAILED#{error_id}] Thử ghi lỗi pdf#1a2b3c4d"
        assert rec["where"].startswith("test_error_logging.")       # vị trí nơi gọi, không phải bên trong log_error
        assert f"[TEST_FAILED#{error_id}]" in (tmp_path / "app.log").read_text(encoding="utf-8")
    finally:
        for h in added:
            logging.getLogger().removeHandler(h)
            h.close()


# Lỗi chưa được endpoint bắt: trả JSON tiếng Việt có mã, và có bản ghi UNHANDLED trong file JSON
def test_unhandled_error_returns_json_with_id(tmp_path, monkeypatch):
    path, added = _json_log(tmp_path, monkeypatch)
    try:
        client = TestClient(server.app, raise_server_exceptions=False)

        # Giả lập lỗi bất ngờ bên trong endpoint (không dựa vào dữ liệu xấu, vì dữ liệu xấu đã trả 400)
        def boom(**_kwargs):
            raise AttributeError("lỗi giả lập")

        monkeypatch.setattr(routes.pdf_status, "compute_status", boom)
        res = client.post("/api/pdf/status", json={"has_pdf": False})
        assert res.status_code == 500
        data = res.json()
        assert data["error_code"] == "UNHANDLED" and len(data["error_id"]) == 8
        assert "AttributeError" not in data["error"] and "giả lập" not in data["error"]
        for h in added:
            h.flush()
        rec = next(r for r in _records(path) if r["error_id"] == data["error_id"])
        assert rec["exception"] == "AttributeError" and "/api/pdf/status" in rec["message"]
    finally:
        for h in added:
            logging.getLogger().removeHandler(h)
            h.close()


# Thân request không phải object JSON (mảng, số, chuỗi) hoặc không phải JSON: trả 400 tiếng Việt, không phải 500
def test_non_object_json_body_returns_400():
    client = TestClient(server.app, raise_server_exceptions=False)
    for path in ("/api/pdf/status", "/api/cv/validate", "/api/cv/translate", "/api/pdf/build"):
        for payload in ([1, 2, 3], 42, "abc", None):
            res = client.post(path, json=payload)
            assert res.status_code == 400, (path, payload, res.status_code)
            assert res.json()["error"] == "Dữ liệu JSON không hợp lệ."
        res = client.post(path, content=b"{khong phai json", headers={"content-type": "application/json"})
        assert res.status_code == 400, path


# Câu báo lỗi dựng PDF: chỉ lỗi RenderError mới được hiện nguyên văn; lỗi khác dùng câu chung (không lộ chi tiết)
def test_render_message_hides_technical_details():
    fallback = "Dựng PDF thất bại."
    assert routes._render_message(KeyError("full_name"), fallback) == fallback
    assert routes._render_message(OSError("/srv/data/output/Nguyen Van A.pdf"), fallback) == fallback
    assert routes._render_message(render.RenderError("Trình dựng PDF gặp lỗi."), fallback) == "Trình dựng PDF gặp lỗi."


# Đọc CV lâu (ảnh) không im lặng: luồng SSE gửi dòng ": ping" để Cloudflare không cắt kết nối
def test_extract_stream_sends_heartbeat_while_reading(monkeypatch):
    import time

    import pymupdf as fitz

    from api.routes import cv as cv_routes
    from core import pipeline

    # Đọc CV giả: chậm 2,5 giây rồi báo lỗi đọc có câu tiếng Việt
    def slow_read(*args, **kwargs):
        time.sleep(2.5)
        raise pipeline.CVReadError("Không đọc được CV giả.")

    monkeypatch.setattr(cv_routes, "HEARTBEAT_SECONDS", 1)
    monkeypatch.setattr(pipeline, "read_cv", slow_read)
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "CV gia")
        pdf = doc.tobytes()
    client = TestClient(server.app, raise_server_exceptions=False)
    res = client.post("/api/cv/extract", files={"file": ("cv.pdf", pdf, "application/pdf")})
    assert res.status_code == 200
    assert ": ping\n\n" in res.text
    assert "event: error" in res.text and "Không đọc được CV giả." in res.text

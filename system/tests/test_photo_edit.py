"""Kiểm tra luồng thay thế / xoá ảnh chân dung khi chỉnh sửa CV (crop -> lưu phiên -> validate -> build PDF)."""
import io

from PIL import Image
from starlette.testclient import TestClient

from api import server
from api.state import RunData, run_store
from core import pipeline


# Tạo ảnh JPEG hợp lệ tối thiểu trong bộ nhớ để gửi kiểm thử
def _make_photo_bytes(color: tuple[int, int, int], fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 80), color).save(buf, format=fmt)
    return buf.getvalue()


# Tạo dữ liệu hồ sơ tối thiểu không chứa thông tin nhạy cảm
def _sample_cv() -> dict:
    return {
        "language": "vi",
        "full_name": "Trần Văn B",
        "target_title": "Kế toán",
        "facts": [],
        "stats": [],
        "sections": [],
        "model_notes": {"removed": [], "self_created": [], "recruiting_flags": [], "other": []},
    }


# Tạo một file PDF tối thiểu hợp lệ trong bộ nhớ
def _sample_pdf_bytes() -> bytes:
    import pymupdf as fitz

    with fitz.open() as doc:
        doc.new_page()
        return doc.tobytes()


# Thay ảnh có gửi run_id: lưu ảnh đã cắt vào run.photo, trả data URI JPEG và build PDF dùng đúng ảnh mới
def test_crop_photo_updates_run_and_build_pdf_uses_new_photo(monkeypatch):
    old_photo = _make_photo_bytes((200, 10, 10), fmt="JPEG")
    new_upload = _make_photo_bytes((10, 180, 30), fmt="PNG")
    run_id = "test_crop_save_photo"
    run_store.set(RunData(run_id=run_id, photo=old_photo))

    built_photos: list[bytes | None] = []
    sample_pdf = _sample_pdf_bytes()

    # Ghi nhận đúng photo_bytes truyền vào pipeline.make_pdf để tránh chạy Chromium thật
    def _fake_make_pdf(cv, project, position, photo, on_wait=None, lang="vi", keep_contact=False):
        built_photos.append(photo)
        return pipeline.PdfResult(
            pdf_bytes=sample_pdf,
            filename="LH - CV Ke toan - Tran Van B - 02122026.pdf",
            checklist=[],
            summary="OK",
            lang=lang,
        )

    monkeypatch.setattr(pipeline, "make_pdf", _fake_make_pdf)
    client = TestClient(server.app)

    try:
        val_before = client.post(
            "/api/cv/validate",
            json={"cv": _sample_cv(), "position": "Kế toán", "run_id": run_id},
        ).json()

        res_crop = client.post(
            "/api/photo/crop",
            data={"run_id": run_id},
            files={"file": ("avatar.png", new_upload, "image/png")},
        )
        assert res_crop.status_code == 200
        body = res_crop.json()
        assert body["saved"] is True
        assert body["photo_b64"].startswith("data:image/jpeg;base64,")
        assert body["photo_id"].startswith("photo_")

        stored = run_store.get(run_id)
        assert stored is not None and stored.photo is not None
        assert stored.photo != old_photo

        res_prev = client.get(f"/api/photo/preview/{run_id}")
        assert res_prev.status_code == 200
        assert res_prev.headers["content-type"].startswith("image/jpeg")
        assert res_prev.content == stored.photo

        val_after = client.post(
            "/api/cv/validate",
            json={"cv": _sample_cv(), "position": "Kế toán", "run_id": run_id},
        ).json()
        assert val_after["fingerprint"] != val_before["fingerprint"]

        res_build = client.post(
            "/api/pdf/build",
            json={"run_id": run_id, "cv": _sample_cv(), "project": "", "position": "Kế toán", "lang": "vi"},
        )
        assert res_build.status_code == 200
        assert len(built_photos) == 1
        assert built_photos[0] == stored.photo
        assert res_build.json()["fingerprint"] == val_after["fingerprint"]
    finally:
        run_store.remove(run_id)


# Cắt ảnh không truyền run_id vẫn trả về photo_b64 hợp lệ với saved=False
def test_crop_photo_without_run_id_still_works():
    client = TestClient(server.app)
    img = _make_photo_bytes((30, 60, 200), fmt="JPEG")
    res = client.post("/api/photo/crop", files={"file": ("avatar.jpg", img, "image/jpeg")})
    assert res.status_code == 200
    data = res.json()
    assert data["saved"] is False
    assert data["photo_b64"].startswith("data:image/jpeg;base64,")


# Khi gửi manual_crop=1 (người dùng đã tự cắt trên UI), giữ nguyên tỉ lệ/vùng đã cắt và lưu vào phiên
def test_crop_photo_manual_crop_preserves_dimensions():
    run_id = "test_manual_crop_photo"
    run_store.set(RunData(run_id=run_id))
    # Ảnh tỉ lệ vuông 120x120: nếu tự cắt theo khuôn mặt/29:38 sẽ bị đổi sang 92x120; manual_crop=1 phải giữ 120x120
    square_png = io.BytesIO()
    Image.new("RGBA", (120, 120), (40, 120, 200, 180)).save(square_png, format="PNG")
    client = TestClient(server.app)

    try:
        res = client.post(
            "/api/photo/crop",
            data={"run_id": run_id, "manual_crop": "1"},
            files={"file": ("cropped.png", square_png.getvalue(), "image/png")},
        )
        assert res.status_code == 200
        assert res.json()["saved"] is True
        stored = run_store.get(run_id)
        assert stored is not None and stored.photo is not None
        with Image.open(io.BytesIO(stored.photo)) as out_im:
            assert out_im.size == (120, 120)
            assert out_im.format == "JPEG"
    finally:
        run_store.remove(run_id)


# Khi phiên trên RAM bị mất/hết hạn nhưng client vẫn gửi kèm photo_b64 -> khôi phục lại ảnh khi build PDF
def test_build_pdf_restores_photo_from_photo_b64_when_run_missing(monkeypatch):
    import base64

    photo_bytes = _make_photo_bytes((15, 90, 180), fmt="JPEG")
    photo_b64 = "data:image/jpeg;base64," + base64.b64encode(photo_bytes).decode("ascii")
    built_photos: list[bytes | None] = []
    sample_pdf = _sample_pdf_bytes()

    def _fake_make_pdf(cv, project, position, photo, on_wait=None, lang="vi", keep_contact=False):
        built_photos.append(photo)
        return pipeline.PdfResult(
            pdf_bytes=sample_pdf,
            filename="LH - CV Ke toan - Tran Van B - 02122026.pdf",
            checklist=[],
            summary="OK",
            lang=lang,
        )

    monkeypatch.setattr(pipeline, "make_pdf", _fake_make_pdf)
    client = TestClient(server.app)
    res = client.post(
        "/api/pdf/build",
        json={
            "run_id": "expired_run_id",
            "cv": _sample_cv(),
            "project": "",
            "position": "Kế toán",
            "lang": "vi",
            "photo_b64": photo_b64,
        },
    )
    assert res.status_code == 200
    assert built_photos == [photo_bytes]
    new_run_id = res.json()["run_id"]
    try:
        stored = run_store.get(new_run_id)
        assert stored is not None and stored.photo == photo_bytes
    finally:
        run_store.remove(new_run_id)


# Endpoint /api/photo/raw/{run_id} trả ảnh gốc chưa cắt (hoặc fallback về photo), 404 nếu chưa có
def test_preview_raw_photo_returns_raw_or_fallback():
    cropped = _make_photo_bytes((10, 20, 30), fmt="JPEG")
    raw = _make_photo_bytes((200, 210, 220), fmt="JPEG")
    run_id = "test_raw_photo_preview"
    run_store.set(RunData(run_id=run_id, photo=cropped, raw_photo=raw))
    client = TestClient(server.app)

    try:
        res_raw = client.get(f"/api/photo/raw/{run_id}")
        assert res_raw.status_code == 200
        assert res_raw.content == raw

        run_store.set(RunData(run_id=run_id, photo=cropped, raw_photo=None))
        res_fb = client.get(f"/api/photo/raw/{run_id}")
        assert res_fb.status_code == 200
        assert res_fb.content == cropped

        res_404 = client.get("/api/photo/raw/nonexistent_run")
        assert res_404.status_code == 404
    finally:
        run_store.remove(run_id)


# Trích ảnh từ PDF giữ đủ khung gốc trong raw_photo thay vì bị cắt sẵn 29:38
def test_extract_photo_with_raw_preserves_full_embedded_image():
    import pymupdf as fitz

    from services import portrait

    buf = io.BytesIO()
    Image.new("RGB", (240, 260), (40, 120, 200)).save(buf, format="PNG")
    img_bytes = buf.getvalue()

    with fitz.open() as doc:
        page = doc.new_page(width=595, height=842)
        page.insert_image(fitz.Rect(40, 40, 160, 170), stream=img_bytes)
        pdf_bytes = doc.tobytes()

    cropped, raw = portrait.extract_photo_with_raw(pdf_bytes, "cv.pdf")
    assert cropped is not None and raw is not None
    with Image.open(io.BytesIO(raw)) as raw_im:
        assert raw_im.size == (240, 260)
    with Image.open(io.BytesIO(cropped)) as crop_im:
        assert abs(crop_im.width / crop_im.height - portrait.PHOTO_ASPECT) < 0.02




# Avatar tròn trên trang CV dựng thành ảnh: bộ dò mặt chỉ bắt được vùng miệng-cằm (mặt nghiêng, tóc che) -> khung cắt
# lấy theo mép trong của viền tròn chứa "mặt" đó, không cắt quanh vùng miệng
def test_round_frame_around_partial_face():
    import cv2
    import numpy as np

    from services import portrait

    page = np.zeros((1200, 900, 3), np.uint8)
    page[:] = (40, 80, 50)                                           # nền xanh rêu
    cv2.circle(page, (450, 500), 240, (200, 200, 200), -1)           # viền tròn sáng
    cv2.circle(page, (450, 500), 210, (90, 60, 50), -1)              # ảnh bên trong viền
    cv2.circle(page, (450, 470), 90, (180, 150, 140), -1)            # gương mặt
    cx, cy, r = portrait._round_frame_around(Image.fromarray(page), (420, 560, 80, 80))
    assert abs(cx - 450) < 6 and abs(cy - 500) < 6 and 205 <= r <= 216
    assert portrait._round_frame_around(Image.fromarray(page), (20, 20, 60, 60)) is None   # "mặt" ngoài khung tròn

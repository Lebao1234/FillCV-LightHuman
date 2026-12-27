# Test bộ "hybrid" (luật + AI rà soát cuối, trả lệnh sửa): che dữ liệu, kiểm từng lệnh, quay về bộ luật — KHÔNG gọi mạng
import copy
import json
from datetime import date

import pymupdf as fitz
import pytest

from services.extraction import ai_assist
from services.extraction import base as ext_base
from services.extraction.rules.reading.lines import Line

TODAY = date(2026, 12, 21)
_REPLY = {"ok": False, "patches": [{"op": "set", "path": "target_title", "value": "Giao vien"}]}


# Dựng CV PDF giả một cột: tên, liên hệ, mục kinh nghiệm dạng timeline (ngày nằm cột trái của khối công việc)
def _fake_pdf() -> bytes:
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 55), "LE THI MAI", fontname="hebo", fontsize=20)
    p.insert_text((42, 80), "Dien thoai: 0912345678", fontname="helv", fontsize=10)
    p.insert_text((42, 96), "Email: maile.fake@example.com", fontname="helv", fontsize=10)
    p.insert_text((42, 140), "KINH NGHIEM", fontname="hebo", fontsize=12)
    p.insert_text((42, 162), "03/2025-04/2025", fontname="helv", fontsize=10)
    p.insert_text((180, 162), "Thuc tap giang day tai Truong THCS Hoa Binh", fontname="helv", fontsize=10)
    p.insert_text((190, 178), "• Soan giao an va tai lieu giang day", fontname="helv", fontsize=10)
    p.insert_text((42, 230), "HOC VAN", fontname="hebo", fontsize=12)
    p.insert_text((42, 250), "Dai hoc Van Hoa, Ngon ngu Anh", fontname="helv", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


# Che tên, SĐT, email, bỏ dòng địa chỉ đầu CV; dòng công việc có số + tỉnh trong thân bài vẫn giữ
def test_mask_lines_hides_name_contacts_and_address():
    lines = [Line("LE THI MAI"), Line("Dien thoai: 0912345678"), Line("Email: maile.fake@example.com"),
             Line("12 Nguyen Trai, Quan 1, TP. Ho Chi Minh"), Line("Kinh nghiem day hoc cua Le Thi Mai"),
             Line("Soan giao an")]
    personal_line = Line("Ngay sinh: 01/02/1999")
    job_line = Line("03/2025-04/2025 Truong THCS Hoa Binh")         # thân bài: có số + tên tỉnh nhưng KHÔNG phải địa chỉ
    header = {id(ln) for ln in lines[:4]}
    out = [t for _ln, t in ai_assist.mask_lines(lines + [personal_line, job_line], {id(personal_line)}, "Le Thi Mai",
                                                header)]
    sent = "\n".join(out)
    assert out[0] == ai_assist.MASK_NAME
    assert "0912345678" not in sent and "example.com" not in sent and "01/02/1999" not in sent
    assert "Nguyen Trai" not in sent                              # dòng địa chỉ bị bỏ hẳn
    assert "Le Thi Mai" not in sent and "Soan giao an" in sent
    assert "03/2025-04/2025 Truong THCS Hoa Binh" in sent


# Địa chỉ nhà không nhãn dính giữa dòng thân bài cũng bị che, ở cả dòng gốc lẫn hồ sơ gửi kèm; chữ quanh nó còn nguyên
def test_home_address_inside_body_line_is_masked():
    text = "Lap ke hoach tuan 45/6 Đường Hoa Mai, Quận 2, TP. Hồ Chí Minh"
    for sent in (ai_assist.mask_lines([Line(text)], set(), None)[0][1], ai_assist._mask_text(text, None)):
        assert "Hoa Mai" not in sent and ai_assist.MASK_PII in sent
        assert sent.startswith("Lap ke hoach tuan")


# AI lỗi -> giữ nguyên kết quả bộ luật, bước AI báo "warn"
def test_hybrid_falls_back_to_rules_when_ai_fails(monkeypatch):
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")

    # AI giả luôn lỗi
    def boom(text):
        raise ai_assist.AIError("không kết nối được dịch vụ AI hoặc quá thời gian chờ")

    monkeypatch.setattr(ai_assist, "call_model", boom)
    doc = ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY)
    rules = ai_assist.RulesExtractor().extract(doc, lambda k: None)
    res = ai_assist.HybridExtractor().extract(doc, lambda k: None)
    assert res.cv == rules.cv
    assert res.stages[-1].status == "warn"


# Chưa có khoá AI -> chỉ chạy bộ luật, bước AI "skip"
def test_hybrid_without_key_is_rules_only(monkeypatch):
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "")
    monkeypatch.setattr(ai_assist, "call_model", lambda text: (_ for _ in ()).throw(AssertionError("không được gọi")))
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY), lambda k: None)
    assert res.stages[-1].status == "skip"


# Đọc được JSON AI bọc trong khối ```json
def test_call_model_parses_fenced_json(monkeypatch):
    body = {"choices": [{"message": {"content": "```json\n" + json.dumps(_REPLY) + "\n```"}}]}

    # Phản hồi HTTP giả
    class Resp:
        # Mở ngữ cảnh
        def __enter__(self):
            return self

        # Đóng ngữ cảnh
        def __exit__(self, *a):
            return False

        # Thân phản hồi
        def read(self):
            return json.dumps(body).encode("utf-8")

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", lambda req, timeout: Resp())
    assert ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM")["patches"][0]["op"] == "set"


# Che họ tên ngắt hai dòng và năm sinh
def test_mask_lines_hides_two_line_name_and_birth_year():
    l1, l2 = Line("CAO QUANG"), Line("TOAN")
    l_yob = Line("Năm sinh: 1995")
    l_work = Line("Quan ly du an phan mem")
    out = [t for _ln, t in ai_assist.mask_lines(
        [l1, l2, l_yob, l_work],
        personal_ids=set(),
        full_name="Cao Quang Toan",
        name_ids={id(l1), id(l2)},
    )]
    sent = "\n".join(out)
    assert out[0] == ai_assist.MASK_NAME and out[1] == ai_assist.MASK_NAME
    assert "CAO" not in sent and "TOAN" not in sent
    assert "1995" not in sent
    assert "Quan ly du an phan mem" in sent


# Không nhận ra họ tên -> không gửi AI (tránh lộ tên)
def test_hybrid_skips_ai_when_name_not_found(monkeypatch):
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 100), "KINH NGHIEM", fontname="hebo", fontsize=12)
    p.insert_text((42, 120), "03/2025-04/2025 Lap trinh vien tai Cong ty ABC", fontname="helv", fontsize=10)
    p.insert_text((42, 138), "• Phat trien ung dung web va kiem thu", fontname="helv", fontsize=10)
    p.insert_text((42, 156), "• Phoi hop voi nhom san pham", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", lambda _t: (_ for _ in ()).throw(AssertionError("không được gọi AI")))
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(pdf_bytes, "noname.pdf", today=TODAY), lambda k: None)
    assert res.stages[-1].status == "skip"
    assert "họ tên" in res.stages[-1].detail


# Mục người tham chiếu không gửi AI nhưng vẫn giữ trong hồ sơ
def test_hybrid_never_sends_references_and_keeps_them(monkeypatch):
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 55), "LE THI MAI", fontname="hebo", fontsize=20)
    p.insert_text((42, 100), "KINH NGHIEM", fontname="hebo", fontsize=12)
    p.insert_text((42, 120), "03/2025-04/2025 Thuc tap giang day tai Truong THCS Hoa Binh", fontname="helv", fontsize=10)
    p.insert_text((42, 140), "• Soan giao an va tai lieu giang day", fontname="helv", fontsize=10)
    p.insert_text((42, 180), "NGUOI THAM CHIEU", fontname="hebo", fontsize=12)
    p.insert_text((42, 200), "Ong Tran Van Minh - Hieu truong Truong THCS Hoa Binh", fontname="helv", fontsize=10)
    p.insert_text((42, 215), "Dien thoai: 0909111222", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    sent = {}

    # AI giả: ghi lại prompt rồi trả lời mẫu
    def fake_call(text):
        sent["text"] = text
        return {"ok": True}

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(pdf_bytes, "ref.pdf", today=TODAY), lambda k: None)
    assert "Tran Van Minh" not in sent["text"] and "0909111222" not in sent["text"]
    assert any(s["type"] == "references" for s in res.cv["sections"])


# Chế độ giữ liên hệ + hybrid: SĐT/email vẫn còn trong hồ sơ
def test_hybrid_keep_contact_preserves_phone_and_email(monkeypatch):
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", lambda _t: {"ok": True})
    doc = ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY, keep_contact=True)
    res = ai_assist.HybridExtractor().extract(doc, lambda k: None)
    fact_vals = " | ".join(f["value"] for f in res.cv.get("facts") or [])
    assert "0912345678" in fact_vals and "maile.fake@example.com" in fact_vals


# Đọc JSON có câu dẫn phía trước; trả lời bị cắt -> AIError
def test_call_model_extracts_json_with_preamble_and_reports_truncated(monkeypatch):
    body_preamble = {
        "choices": [{"finish_reason": "stop", "message": {"content": "Day la ket qua JSON:\n" + json.dumps(_REPLY) + "\nChuc ban thanh cong!"}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 80},
    }

    # Phản hồi HTTP giả
    class Resp:
        # Khởi tạo
        def __init__(self, payload):
            self.payload = payload

        # Mở ngữ cảnh
        def __enter__(self):
            return self

        # Đóng ngữ cảnh
        def __exit__(self, *a):
            return False

        # Thân phản hồi
        def read(self):
            return json.dumps(self.payload).encode("utf-8")

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", lambda req, timeout: Resp(body_preamble))
    out = ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM")
    assert out["patches"][0]["op"] == "set"

    body_cut = {"choices": [{"finish_reason": "length", "message": {"content": "{\"sections\": [{\"type\":"}}]}
    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", lambda req, timeout: Resp(body_cut))
    try:
        ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM")
        assert False, "Phải báo lỗi bị cắt"
    except ai_assist.AIError as e:
        assert "bị cắt" in str(e)


# Lỗi HTTP từ API AI -> đóng phản hồi lỗi rồi báo AIError
def test_call_model_closes_http_error(monkeypatch):
    closed = {"flag": False}

    # Lỗi HTTP giả (ghi nhận đã đóng)
    class FakeHTTPError(ai_assist.urllib.error.HTTPError):
        # Khởi tạo
        def __init__(self):
            super().__init__("http://localhost", 502, "Bad Gateway", {}, None)

        # Đánh dấu đã đóng
        def close(self):
            closed["flag"] = True
            super().close()

    # urlopen giả ném lỗi HTTP
    def raise_http(req, timeout):
        raise FakeHTTPError()

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", raise_http)
    try:
        ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM")
        assert False, "Phải báo AIError"
    except ai_assist.AIError as e:
        assert "502" in str(e)
        assert closed["flag"] is True


# Mạng đứt giữa lúc đọc câu trả lời (IncompleteRead) -> AIError (để dịch AI chuyển sang EnViT5, không trả lỗi 500);
# hết hạn tổng trước khi gọi -> AIError ngay, không gửi gì
def test_call_model_wraps_incomplete_read_and_expired_deadline(monkeypatch):
    import http.client

    import pytest

    # Phản hồi giả: đọc giữa chừng thì đứt
    class Cut:
        # Vào khối with
        def __enter__(self):
            return self

        # Ra khối with
        def __exit__(self, *exc):
            return False

        # Đọc thân phản hồi -> đứt
        def read(self):
            raise http.client.IncompleteRead(b"{")

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", lambda req, timeout: Cut())
    with pytest.raises(ai_assist.AIError):
        ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM")

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(AssertionError("không được gửi")))
    with pytest.raises(ai_assist.AIError):
        ai_assist.call_model("0|p0 c-1 x0 y0 s10.0| KINH NGHIEM", timeout=0)


# ----- AI rà soát cuối: kiểm và áp dụng từng lệnh sửa (set / join / move) -----

SOURCE = ["KINH NGHIEM", "09/2021-06/2024", "Nhan vien ban hang - Cham soc khach hang tai Cua hang ABC",
          "Ho tro giao vien trong cac hoat dong", "lop hoc", "Soan giao an", "Hoc sinh lam bai",
          "HOC VAN", "Dai hoc Van Hoa", "Ngon ngu Anh", "KY NANG", "Tu van", "Lam viec nhom"]


# Hồ sơ bộ luật giả có các lỗi bóc điển hình: chức danh bị cắt, câu bị ngắt, ngày lọt vào kỹ năng, ngành + trường gộp
def _rules_cv() -> dict:
    from services.ai.models import CVData
    return CVData.model_validate({
        "language": "vi", "full_name": "Le Thi Mai", "target_title": None, "facts": [], "stats": [],
        "sections": [
            {"type": "experience", "title": "KINH NGHIEM", "jobs": [
                {"company": "Cua hang ABC", "role": "Nhan vien ban hang", "period": None,
                 "groups": [{"title": None, "bullets": ["Ho tro giao vien trong cac hoat dong", "lop hoc",
                                                        "Soan giao an", "Hoc sinh lam bai"]}]}]},
            {"type": "education", "title": "HOC VAN",
             "education": [{"title": "Dai hoc Van Hoa, Ngon ngu Anh", "detail": None}]},
            {"type": "tags", "title": "KY NANG", "tags": ["Tu van", "09/2021-06/2024", "Lam viec nhom"]},
            {"type": "references", "title": "NGUOI THAM CHIEU", "references": [{"name": "Ong Tran Van Minh"}]},
        ],
    }).model_dump()


# Lệnh đúng được áp dụng: thay chức danh, nối câu bị ngắt, chuyển ngày sang công việc, tách ngành/trường
def test_apply_patches_applies_valid_set_join_move():
    patches = [
        {"op": "set", "path": "sections[0].jobs[0].role", "value": "Nhan vien ban hang - Cham soc khach hang"},
        {"op": "join", "path": "sections[0].jobs[0].groups[0].bullets", "from": 0, "to": 1},
        {"op": "move", "from": "sections[2].tags[1]", "to": "sections[0].jobs[0].period"},
        {"op": "set", "path": "sections[1].education[0].title", "value": "Ngon ngu Anh"},
        {"op": "set", "path": "sections[1].education[0].detail", "value": "Dai hoc Van Hoa"},
    ]
    cv, changed, applied, rejected = ai_assist.apply_patches(_rules_cv(), patches, SOURCE)
    job = cv["sections"][0]["jobs"][0]
    assert (applied, rejected) == (5, 0)
    assert job["role"] == "Nhan vien ban hang - Cham soc khach hang" and job["period"] == "09/2021-06/2024"
    assert job["groups"][0]["bullets"] == ["Ho tro giao vien trong cac hoat dong lop hoc", "Soan giao an",
                                           "Hoc sinh lam bai"]
    assert cv["sections"][2]["tags"] == ["Tu van", "Lam viec nhom"]
    assert cv["sections"][1]["education"][0] == {"title": "Ngon ngu Anh", "detail": "Dai hoc Van Hoa",
                                                 "period": None, "note": None}
    assert changed == {"sections[0]", "sections[1]", "sections[2]"}
    assert cv["sections"][3]["references"][0]["name"] == "Ong Tran Van Minh"     # mục AI không xem: giữ nguyên


# Lệnh sai bị bỏ riêng: chữ bịa, số lạ, chỗ đã che, trường ngoài phạm vi, nối hai ý riêng, nối thẻ, chuyển đè trường
def test_apply_patches_rejects_each_bad_patch_separately():
    patches = [
        {"op": "set", "path": "sections[0].jobs[0].company", "value": "Google Vietnam"},          # bịa
        {"op": "set", "path": "sections[0].jobs[0].role", "value": "Nhan vien ban hang 2019"},     # số không có
        {"op": "set", "path": "target_title", "value": "[HỌ TÊN]"},                               # chỗ đã che
        {"op": "set", "path": "full_name", "value": "Ngon ngu Anh"},                              # ngoài phạm vi
        {"op": "join", "path": "sections[0].jobs[0].groups[0].bullets", "from": 2, "to": 3},       # "Hoc sinh" viết hoa
        {"op": "join", "path": "sections[2].tags", "from": 0, "to": 1},                           # không nối thẻ
        {"op": "move", "from": "sections[2].tags[0]", "to": "sections[0].jobs[0].role"},          # role đang có chữ
        {"op": "delete", "path": "sections[0]"},                                                   # lệnh lạ
        "khong phai lenh",
        {"op": "set", "path": ["target_title"], "value": "Giao vien"},                           # đường dẫn sai kiểu
        {"op": "move", "from": {"x": 1}, "to": "target_title"},                                   # nguồn sai kiểu
        {"op": "set", "path": "sections[1].education[0].detail", "value": "Dai hoc Van Hoa"},     # lệnh đúng duy nhất
    ]
    rules = _rules_cv()
    cv, changed, applied, rejected = ai_assist.apply_patches(rules, patches, SOURCE)
    assert (applied, rejected) == (1, 11)
    assert cv["sections"][0] == rules["sections"][0] and cv["sections"][2] == rules["sections"][2]
    assert changed == {"sections[1]"}


# AI đếm lệch một dòng khi nối: app tự dịch khoảng nối nếu chỉ một cách khớp; hai lệnh cùng một chỗ -> lệnh sau bị bỏ
def test_apply_patches_recovers_off_by_one_join_and_blocks_conflicts():
    patches = [
        {"op": "join", "path": "sections[0].jobs[0].groups[0].bullets", "from": 1, "to": 2},   # đúng ra 0..1
        {"op": "set", "path": "sections[0].jobs[0].groups[0].bullets[1]", "value": "Soan giao an"},  # đụng chỗ đã nối
    ]
    cv, _changed, applied, rejected = ai_assist.apply_patches(_rules_cv(), patches, SOURCE)
    assert (applied, rejected) == (1, 1)
    assert cv["sections"][0]["jobs"][0]["groups"][0]["bullets"][0] == "Ho tro giao vien trong cac hoat dong lop hoc"


# Lệnh nối đụng phần tử lệnh trước đã nối -> bỏ hẳn, không tự dịch sang khoảng bên cạnh
def test_apply_patches_join_clash_is_not_shifted():
    rules = _rules_cv()
    rules["sections"][0]["jobs"][0]["groups"][0]["bullets"] = ["Ho tro giao vien", "trong cac hoat dong", "lop hoc",
                                                               "va tai lieu"]
    path = "sections[0].jobs[0].groups[0].bullets"
    patches = [{"op": "join", "path": path, "from": 0, "to": 1}, {"op": "join", "path": path, "from": 1, "to": 2}]
    cv, _changed, applied, rejected = ai_assist.apply_patches(rules, patches, SOURCE)
    assert (applied, rejected) == (1, 1)
    assert cv["sections"][0]["jobs"][0]["groups"][0]["bullets"] == ["Ho tro giao vien trong cac hoat dong", "lop hoc",
                                                                     "va tai lieu"]


# Kết quả bộ luật gửi AI dạng `đường_dẫn = "giá trị"`, đã che, không có mục người tham chiếu
def test_render_fields_lists_paths_and_masks():
    cv = _rules_cv()
    cv["sections"][0]["jobs"][0]["groups"][0]["bullets"][2] = "Lien he Le Thi Mai 0912345678"
    text = ai_assist._render_fields(cv, "Le Thi Mai")
    assert 'sections[0].jobs[0].role = "Nhan vien ban hang"' in text
    assert "sections[2].tags[1]" in text and "sections[3]" not in text and "Tran Van Minh" not in text
    assert "0912345678" not in text and "Le Thi Mai" not in text


# AI trả {"ok": true}: hồ sơ giữ nguyên kết quả bộ luật, không cảnh báo thêm
def test_hybrid_ai_ok_keeps_rules_result(monkeypatch):
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", lambda _t: {"ok": True})
    doc = ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY)
    rules = ai_assist.RulesExtractor().extract(doc, lambda k: None)
    res = ai_assist.HybridExtractor().extract(doc, lambda k: None)
    assert res.cv == rules.cv and res.stages[-1].status == "ok" and "ổn" in res.stages[-1].detail
    assert not any("AI (" in w.message for w in res.warnings)


# AI trả lệnh sửa: áp dụng, đánh dấu "Cần xem" mục đã sửa, ghi chú số chỗ sửa; prompt có cả CV gốc và kết quả bộ đọc
def test_hybrid_applies_patches_and_marks_review(monkeypatch):
    sent = {}

    # AI giả: ghi lại prompt rồi trả lời mẫu
    def fake_call(text):
        sent["text"] = text
        return {"ok": False, "patches": [{"op": "set", "path": "target_title", "value": "Thuc tap giang day"}]}

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY), lambda k: None)
    assert "CV GỐC:" in sent["text"] and "KẾT QUẢ BỘ ĐỌC:" in sent["text"] and "target_title = " in sent["text"]
    assert "0912345678" not in sent["text"] and "example.com" not in sent["text"]
    assert res.cv["target_title"] == "Thuc tap giang day"
    assert res.confidence["target_title"] == ai_assist.REVIEW_CONFIDENCE
    assert any("đã sửa 1 chỗ" in w.message for w in res.warnings)
    assert res.stages[-1].detail == "AI sửa 1 chỗ"


# Cảnh báo công việc của bộ luật bị ẩn khi AI đã điền đủ chỗ thiếu; cảnh báo khác giữ nguyên
def test_stale_note_drops_only_fixed_job_warnings():
    cv = _rules_cv()
    note = ext_base.ReviewNote
    assert not ai_assist._stale_note(cv, note("sections[0].jobs[0]", "chưa thấy mốc thời gian làm việc — kiểm tra lại"))
    cv["sections"][0]["jobs"][0]["period"] = "09/2021-06/2024"
    assert ai_assist._stale_note(cv, note("sections[0].jobs[0]", "chưa thấy mốc thời gian làm việc — kiểm tra lại"))
    assert ai_assist._stale_note(cv, note("sections[0].jobs[0]", "chưa tách được chức danh"))
    cv["sections"][0]["jobs"][0]["role"] = None
    assert not ai_assist._stale_note(cv, note("sections[0].jobs[0]", "chưa tách được chức danh"))
    assert not ai_assist._stale_note(cv, note("sections[0].jobs[5]", "chưa tách được chức danh"))
    assert not ai_assist._stale_note(cv, note(None, "CV dạng 2 cột"))


# Lỗi bất ngờ khi xử lý câu trả lời AI -> giữ kết quả bộ luật, không làm hỏng lượt bóc
def test_hybrid_unexpected_error_falls_back_to_rules(monkeypatch):
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", lambda _t: {"ok": False, "patches": {"op": "set"}})
    monkeypatch.setattr(ai_assist, "apply_patches", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    doc = ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY)
    rules = ai_assist.RulesExtractor().extract(doc, lambda k: None)
    res = ai_assist.HybridExtractor().extract(doc, lambda k: None)
    assert res.cv == rules.cv and res.stages[-1].status == "warn"


# Lượt gọi gửi max_tokens và mức suy luận (mặc định medium); AI_REASONING_EFFORT=none thì không gửi trường này
def test_call_model_sends_reasoning_effort(monkeypatch):
    bodies = []

    # Phản hồi HTTP giả
    class Resp:
        # Mở ngữ cảnh
        def __enter__(self):
            return self

        # Đóng ngữ cảnh
        def __exit__(self, *a):
            return False

        # Thân phản hồi
        def read(self):
            return json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}]}).encode()

    # urlopen giả: ghi thân yêu cầu
    def fake_open(req, timeout):
        bodies.append(json.loads(req.data))
        return Resp()

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", fake_open)
    monkeypatch.delenv("AI_REASONING_EFFORT", raising=False)
    assert ai_assist.call_model("x") == {"ok": True}
    monkeypatch.setenv("AI_REASONING_EFFORT", "none")
    ai_assist.call_model("x")
    assert bodies[0]["reasoning_effort"] == "medium" and bodies[0]["max_tokens"] > 256
    assert "reasoning_effort" not in bodies[1]


# Dựng PDF giả: tên + các dòng đầu trang cho trước, rồi (tuỳ chọn) một mục kinh nghiệm
def _header_pdf(header: list[str], with_sections: bool = True) -> bytes:
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 55), "LE THI MAI", fontname="hebo", fontsize=20)
    y = 80
    for text in header:
        p.insert_text((42, y), text, fontname="helv", fontsize=10)
        y += 16
    if with_sections:
        p.insert_text((42, y + 30), "KINH NGHIEM", fontname="hebo", fontsize=12)
        p.insert_text((42, y + 50), "03/2025-04/2025 Thuc tap giang day tai Truong THCS Hoa Binh", fontname="helv",
                      fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


# Ngày sinh ở đầu CV (có nhãn, kể cả dạng tháng/năm) không bao giờ được gửi cho AI
def test_hybrid_masks_header_birth_dates(monkeypatch):
    sent = {}

    # AI giả: ghi lại prompt, trả "ổn"
    def fake_call(text):
        sent["text"] = text
        return {"ok": True}

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    pdf = _header_pdf(["Ngay sinh: 1995", "DOB: 08/1995"])
    ai_assist.HybridExtractor().extract(ext_base.SourceDoc(pdf, "x.pdf", today=TODAY), lambda k: None)
    assert "1995" not in sent["text"]
    assert "Thuc tap giang day" in sent["text"]


# CV rơi về khung nhập tay (không có tiêu đề mục) -> không gọi AI, không gửi chữ ra ngoài
def test_hybrid_skips_ai_on_manual_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", lambda t: calls.append(t) or {"ok": True})
    pdf = _header_pdf(["Toi la giao vien tieng Anh"], with_sections=False)
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(pdf, "x.pdf", today=TODAY), lambda k: None)
    assert calls == [] and res.stages[-1].status == "skip"



# AI trả nội dung dạng "content parts" (danh sách) -> ghép phần chữ rồi đọc JSON
def test_call_model_accepts_content_parts(monkeypatch):
    # Phản hồi HTTP giả với content dạng danh sách
    class Resp:
        # Mở ngữ cảnh
        def __enter__(self):
            return self

        # Đóng ngữ cảnh
        def __exit__(self, *a):
            return False

        # Thân phản hồi JSON
        def read(self):
            parts = [{"type": "text", "text": '{"ok": '}, {"type": "text", "text": "true}"}]
            return json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": parts}}]}).encode()

    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", lambda req, timeout: Resp())
    assert ai_assist.call_model("x") == {"ok": True}


# Bảng dòng giả cho một mục (mục 0) để thử dựng lại: dòng có tab, gạch đầu dòng, dòng ký hiệu
def _rebuild_table():
    from services.extraction.ai_rewrite import SourceLine

    texts = ["Ke toan\tCong ty ABC", "01/2020 - 03/2022", "• Lap bao cao thue", "hang thang cho cong ty",
             "Nhan vien kinh doanh", "Cong ty XYZ", "04/2022 - nay", "- Cham soc khach hang", "◆ ◆"]
    table = {n: SourceLine(0, Line(t), t.replace("\t", " | ")) for n, t in enumerate(texts)}
    table[9] = SourceLine(None, Line("Dong dau CV"), "Dong dau CV")
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIEM", "bullets": [t for t in texts]}]}
    return cv, table


# Một bản dựng lại hợp lệ: 2 công việc, một dòng chứa 2 trường, 2 dòng nối thành 1 gạch đầu dòng, bỏ dòng ký hiệu
def _good_spec():
    return {"section": 0, "type": "experience", "drop": [8], "jobs": [
        {"role": {"line": 0, "text": "Ke toan"}, "company": {"line": 0, "text": "Cong ty ABC"}, "period": 1,
         "groups": [{"title": None, "bullets": [[2, 3]]}]},
        {"role": 4, "company": 5, "period": 6, "groups": [{"bullets": [7]}]}]}


# AI chỉ đưa số dòng: app chép chữ từ dòng gốc, bỏ ký hiệu đầu dòng, nối câu bị ngắt, dựng thành mục kinh nghiệm
def test_rebuild_sections_builds_jobs_from_line_refs():
    from services.extraction import ai_rewrite

    cv, table = _rebuild_table()
    done, rejected, notes = ai_rewrite.rebuild_sections(cv, [_good_spec()], table,
                                                        {0: ("experience", "bullets", "text")})
    assert not rejected and not notes
    jobs = done[0]["jobs"]
    assert done[0]["type"] == "experience" and done[0]["title"] == "KINH NGHIEM"
    assert (jobs[0]["role"], jobs[0]["company"], jobs[0]["period"]) == ("Ke toan", "Cong ty ABC", "01/2020 - 03/2022")
    assert jobs[0]["groups"][0]["bullets"] == ["Lap bao cao thue hang thang cho cong ty"]
    assert jobs[1]["groups"][0]["bullets"] == ["Cham soc khach hang"]
    assert cv["sections"][0]["type"] == "bullets"                     # hồ sơ bộ luật không bị sửa tại chỗ


# Mỗi kiểu dựng sai bị bỏ cả mục với đúng mã lý do: dòng ngoài mục, dùng lặp, đoạn không có trong dòng, thiếu dòng,
# bỏ dòng có chữ, loại không được phép, công việc không tên, chữ tự viết thay vì tham chiếu
def test_rebuild_sections_rejects_whole_section_on_any_bad_ref():
    from services.extraction import ai_rewrite

    cv, table = _rebuild_table()
    allowed = {0: ("experience", "bullets", "text")}

    # Bản dựng hợp lệ đã bị sửa một chỗ
    def broken(change):
        spec = _good_spec()
        change(spec)
        return ai_rewrite.rebuild_sections(cv, [spec], table, allowed)

    cases = {
        "line_outside": lambda s: s["jobs"][1].update(period=9),
        "line_reused": lambda s: s["jobs"][1]["groups"][0].update(bullets=[7, 2]),
        "not_in_line": lambda s: s["jobs"][0].update(company={"line": 0, "text": "Cong ty ABC Viet Nam"}),
        "bad_drop": lambda s: s.update(drop=[8, 99]),
        "type_not_allowed": lambda s: s.update(type="education"),
        "job_without_name": lambda s: s["jobs"][1].update(role=None, company=None),
        "bad_ref": lambda s: s["jobs"][1].update(role=True),
        # hai đoạn chồng nhau của một dòng: tên công ty bị chép vào hai trường
        "line_reused ": lambda s: s["jobs"][0].update(role={"line": 0, "text": "Ke toan | Cong ty ABC"}),
        # đoạn cắt giữa từ ("Cong ty AB" trong "Cong ty ABC")
        "not_in_line ": lambda s: s["jobs"][0].update(company={"line": 0, "text": "Cong ty AB"}),
        # chỉ lấy năm đầu của khoảng thời gian: mất năm kết thúc
        "missing_number": lambda s: s["jobs"][0].update(period={"line": 1, "text": "01/2020"}),
        # thời gian trỏ vào dòng có cả chức danh: bước chuẩn hoá ngày sẽ xoá chức danh
        "period_not_date": lambda s: s["jobs"][1].update(role=None, company=None, period=[4, 5, 6]),
        # phần tử drop không phải số dòng: chỉ bỏ mục này, không làm hỏng cả lượt AI
        "bad_drop  ": lambda s: s.update(drop=[[8]]),
    }
    for code, change in cases.items():
        code = code.strip()
        done, rejected, _ = broken(change)
        assert not done and rejected == {code: 1}, code
    assert ai_rewrite.rebuild_sections(cv, [_good_spec(), _good_spec()], table, allowed)[1] == {"bad_section": 1}
    assert ai_rewrite.rebuild_sections(cv, {"section": 0}, table, allowed)[1] == {"bad_spec": 1}


# AI bọc số dòng thêm một lớp ({"ref": n}, {"line": [n, n+1]}): vẫn hiểu là cả dòng; lớp bọc lạ hoặc chữ tự viết thì vẫn bỏ
def test_rebuild_accepts_wrapped_line_refs():
    from services.extraction import ai_rewrite

    cv, table = _rebuild_table()
    allowed = {0: ("experience", "bullets", "text")}
    spec = _good_spec()
    spec["jobs"][1].update(role={"ref": 4}, company={"line": 5}, period={"ref": {"line": 6}})
    spec["jobs"][0]["groups"][0]["bullets"] = [{"line": [2, 3]}]
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, allowed)
    assert not rejected
    job = done[0]["jobs"][1]
    assert (job["role"], job["company"], job["period"]) == ("Nhan vien kinh doanh", "Cong ty XYZ", "04/2022 - nay")
    assert done[0]["jobs"][0]["groups"][0]["bullets"] == ["Lap bao cao thue hang thang cho cong ty"]
    for bad in ({"ref": "Nhan vien kinh doanh"}, {"id": 4}):
        spec = _good_spec()
        spec["jobs"][1]["role"] = bad
        assert ai_rewrite.rebuild_sections(cv, [spec], table, allowed)[1] == {"bad_ref": 1}


# Đoạn chép trải nhiều dòng ({"line": [n, n+1], "text"}) chỉ nhận khi chép đủ các dòng; học vấn thiếu tên bằng thì
# tên trường làm tiêu đề
def test_rebuild_multi_line_piece_and_school_only_education():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    texts = ["Dai hoc Mau - Dai", "hoc Quoc gia", "THANG 9/2018", "Nganh Sinh hoc"]
    table = {n: SourceLine(0, Line(t), t) for n, t in enumerate(texts)}
    cv = {"sections": [{"type": "education", "title": "HOC VAN", "education": [{"title": t} for t in texts]}]}
    allowed = {0: ("education",)}
    spec = {"section": 0, "type": "education", "education": [
        {"title": None, "detail": {"line": [0, 1], "text": "Dai hoc Mau - Dai hoc Quoc gia"},
         "period": {"line": 2, "text": "THANG 9/2018"}},
        {"title": 3}]}
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, allowed)
    assert not rejected
    assert done[0]["education"][0] == {"title": "Dai hoc Mau - Dai hoc Quoc gia", "detail": None,
                                       "period": "THANG 9/2018", "note": None}
    spec["education"][0]["detail"] = {"line": [0, 1], "text": "Dai hoc Mau"}          # chỉ chép một phần
    assert ai_rewrite.rebuild_sections(cv, [spec], table, allowed)[1] == {"not_in_line": 1}
    spec["education"][0].update(detail=None, title=None)                                # không tên bằng lẫn trường
    assert ai_rewrite.rebuild_sections(cv, [spec], table, allowed)[1] == {"missing_field": 1}


# Loại được dựng lại: theo tiêu đề mục + loại hiện tại + dạng danh sách; tiêu đề lạ thì mọi loại; lộ trình thì không
def test_rebuild_allowed_types():
    from services.extraction.ai_rewrite import allowed_types

    assert allowed_types("experience", "bullets") == ("text", "bullets", "experience")
    assert allowed_types("auto", "bullets") == ai_assist.ai_rewrite.REBUILD_TYPES
    assert allowed_types("tags", "tags") == ("text", "bullets", "tags", "cards")
    assert allowed_types("experience", "cards") == ("text", "bullets", "cards", "experience")
    assert allowed_types("cards", "cards") == ("text", "bullets", "cards")
    assert allowed_types("career_path", "career_path") == ()


# Lấy số dòng của dòng chữ có chứa `piece` trong prompt gửi AI
def _line_no(prompt: str, piece: str) -> int:
    return next(int(r.split("|", 1)[0]) for r in prompt.splitlines() if "| " in r and piece in r.split("| ", 1)[1])


# Luồng hybrid: AI dựng lại mục kinh nghiệm theo số dòng -> thay mục, đánh dấu cần xem; lệnh sửa trỏ vào mục đó bị bỏ
def test_hybrid_rebuilds_section_from_line_numbers(monkeypatch):
    sent = {}

    # AI giả: đọc số dòng trong prompt rồi dựng lại mục kinh nghiệm (mục 0) thành một công việc
    def fake_call(text):
        sent["text"] = text
        n_job, n_bullet = _line_no(text, "Thuc tap giang day"), _line_no(text, "Soan giao an")
        return {"ok": False, "rebuild": [{"section": 0, "type": "experience", "jobs": [
            {"role": {"line": n_job, "text": "Thuc tap giang day"},
             "company": {"line": n_job, "text": "Truong THCS Hoa Binh"},
             "period": {"line": n_job, "text": "03/2025-04/2025"},
             "groups": [{"bullets": [n_bullet]}]}]}],
            "patches": [{"op": "set", "path": "sections[0].title", "value": "KINH NGHIEM"}]}

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    doc = ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY)
    rules = ai_assist.RulesExtractor().extract(doc, lambda k: None)
    res = ai_assist.HybridExtractor().extract(doc, lambda k: None)
    assert "== MỤC 0 (bộ đọc dựng: experience; dựng lại được: text|bullets|experience) ==" in sent["text"]
    assert "0912345678" not in sent["text"] and "example.com" not in sent["text"] and "LE THI MAI" not in sent["text"]
    job = res.cv["sections"][0]["jobs"][0]
    assert rules.cv["sections"][0]["type"] == "experience" and len(res.cv["sections"]) == len(rules.cv["sections"])
    assert (job["role"], job["company"]) == ("Thuc tap giang day", "Truong THCS Hoa Binh")
    assert job["groups"][0]["bullets"] == ["Soan giao an va tai lieu giang day"]
    assert res.confidence["sections[0]"] == ai_assist.REVIEW_CONFIDENCE
    assert not any(k.startswith("sections[0].") for k in res.confidence)
    assert any(w.path == "sections[0]" and w.message == ai_assist.ai_rewrite.NOTE_REBUILT for w in res.warnings)
    assert "dựng lại 1 mục" in res.stages[-1].detail and "bỏ 1 lệnh sai" in res.stages[-1].detail


# Link dự án bị che khi gửi AI nhưng chữ dựng lại lấy từ dòng gốc nên link vẫn giữ; AI cắt đoạn chứa chỗ che -> bỏ mục
def test_rebuild_keeps_project_link_from_source_line():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    texts = ["Website ban hang", "Demo: github.com/fakeuser/shop-app"]
    table = {0: SourceLine(0, Line(texts[0]), texts[0]), 1: SourceLine(0, Line(texts[1]), "Demo: [ĐÃ CHE]")}
    cv = {"sections": [{"type": "bullets", "title": "DU AN", "bullets": ["Website ban hang Demo"]}]}
    allowed = {0: ("experience", "bullets", "text")}
    spec = {"section": 0, "type": "experience", "jobs": [{"company": 0, "groups": [{"bullets": [1]}]}]}
    done, _, _ = ai_rewrite.rebuild_sections(cv, [spec], table, allowed)
    assert done[0]["jobs"][0]["groups"][0]["bullets"] == ["Demo: github.com/fakeuser/shop-app"]
    spec["jobs"][0]["groups"][0]["bullets"] = [{"line": 1, "text": "Demo: [ĐÃ CHE]"}]
    assert ai_rewrite.rebuild_sections(cv, [spec], table, allowed) == ({}, {"not_in_line": 1}, [])


# Bảng dòng giả cho một mục (mục 0) từ danh sách chữ
def _table_of(texts):
    from services.extraction.ai_rewrite import SourceLine

    return {n: SourceLine(0, Line(t), t.replace("\t", " | ")) for n, t in enumerate(texts)}


# Tách "<chức danh> tại <nơi làm>" và lấy giá trị sau nhãn trường là hợp lệ (từ nối, nhãn không bắt buộc phủ)
def test_rebuild_accepts_split_around_link_word_and_labels():
    from services.extraction import ai_rewrite

    table = _table_of(["Ke toan tai Cong ty ABC", "Thoi gian: 01/2018 - 12/2020", "Chuc vu: Truong phong",
                       "Cong ty: XYZ", "Thoi gian: 01/2021 - 12/2022"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIEM", "bullets": ["x"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [
        {"role": {"line": 0, "text": "Ke toan"}, "company": {"line": 0, "text": "Cong ty ABC"}, "period": 1},
        {"role": {"line": 2, "text": "Truong phong"}, "company": {"line": 3, "text": "XYZ"}, "period": 4}]}
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience",)})
    assert not rejected
    jobs = done[0]["jobs"]
    assert [(j["role"], j["company"], j["period"]) for j in jobs] == [
        ("Ke toan", "Cong ty ABC", "01/2018 - 12/2020"), ("Truong phong", "XYZ", "01/2021 - 12/2022")]


# AI đổi mục thường thành kinh nghiệm không được giữ lại link cá nhân bộ luật đã xoá
def test_rebuild_cannot_bring_back_links_by_changing_type():
    from services.extraction import ai_rewrite

    table = _table_of(["Ho so truc tuyen", "facebook.com/fake.user.123", "LinkedIn: linkedin.com/in/fakeuser"])
    cv = {"sections": [{"type": "bullets", "title": "THONG TIN THEM", "bullets": ["Ho so truc tuyen", "LinkedIn"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [{"role": 0, "meta": [1, 2]}]}
    done, _, _ = ai_rewrite.rebuild_sections(cv, [spec], table, {0: ai_rewrite.REBUILD_TYPES})
    dumped = json.dumps(done, ensure_ascii=False)
    assert 0 in done and "facebook.com" not in dumped and "linkedin.com" not in dumped


# Mục dựng lại có chuỗi giống địa chỉ nhà: trả cảnh báo đúng đường dẫn mục để người duyệt kiểm
def test_rebuild_returns_address_warning_with_section_path():
    from services.extraction import ai_rewrite

    table = _table_of(["Hien o tai 12 Nguyen Trai, Quan 1, TP Ho Chi Minh", "Thich doc sach"])
    cv = {"sections": [{"type": "bullets", "title": "GIOI THIEU", "bullets": ["x"]}]}
    table = {n: ai_rewrite.SourceLine(2, sl.line, sl.masked) for n, sl in table.items()}
    spec = {"section": 2, "type": "text", "paragraphs": [[0, 1]]}
    cv["sections"] = [{"type": "tags", "title": "A", "tags": ["a"]}] * 2 + cv["sections"]
    done, _, notes = ai_rewrite.rebuild_sections(cv, [spec], table, {2: ("text", "bullets")})
    assert 2 in done and notes and all(path.startswith("sections[2].paragraphs[0]") for path, _ in notes)


# Dòng gửi AI theo mục được chép TRƯỚC khi bộ luật dựng mục (dựng mục sửa chữ dòng tại chỗ)
def test_ai_source_sections_copied_before_build(monkeypatch):
    from services.extraction.rules import extractor as rules_extractor

    real = rules_extractor.content.build_section

    # Dựng mục như thật nhưng sửa chữ dòng đầu tại chỗ (như ghép dòng chức danh bị ngắt)
    def mutating(r, *a, **k):
        if r.lines:
            r.lines[0].text += " DA GHEP"
        return real(r, *a, **k)

    monkeypatch.setattr(rules_extractor.content, "build_section", mutating)
    rules = ai_assist.RulesExtractor()
    rules.extract(ext_base.SourceDoc(_fake_pdf(), "x.pdf", today=TODAY), lambda k: None)
    texts = [ln.text for _t, lines in rules.ai_source["sections"] for ln in lines]
    assert texts and not any("DA GHEP" in t for t in texts)


# Lệnh sửa bị bỏ được đếm theo mã lý do (chỉ mã, không có chữ CV) để biết AI sai kiểu gì
def test_apply_patches_counts_rejection_reasons():
    from collections import Counter

    patches = [
        {"op": "set", "path": "sections[0].jobs[0].meta[0]", "value": "Cua hang ABC"},
        {"op": "set", "path": "sections[0].jobs[0].role", "value": "Giam doc kinh doanh toan quoc"},
        {"op": "set", "path": "sections[0].jobs[0].company", "value": "Cua hang ABC"},
        {"op": "join", "path": "sections[0].jobs[0].groups[0].bullets", "from": 2, "to": 3},
        {"op": "rewrite"},
        "x",
    ]
    reasons = Counter()
    _cv, _changed, applied, rejected = ai_assist.apply_patches(_rules_cv(), patches, SOURCE, reasons)
    assert (applied, rejected) == (0, 6)
    assert reasons == {"set_not_allowed": 1, "set_ungrounded": 1, "set_same": 1, "join_bad": 1, "bad_op": 1,
                       "bad_patch": 1}


# Lệnh "sửa" chỉ bỏ dấu định dạng (chữ y hệt) không được áp dụng: giữ chữ đậm của bộ luật, ghi lý do set_same
def test_apply_patches_ignores_format_only_change():
    from collections import Counter

    cv = _rules_cv()
    cv["sections"][0]["jobs"][0]["company"] = "**Cua hang ABC**"
    reasons = Counter()
    out, _changed, applied, rejected = ai_assist.apply_patches(
        cv, [{"op": "set", "path": "sections[0].jobs[0].company", "value": "Cua hang ABC"}], SOURCE, reasons)
    assert (applied, rejected) == (0, 1) and reasons == {"set_same": 1}
    assert out["sections"][0]["jobs"][0]["company"] == "**Cua hang ABC**"


# Lệnh set không được làm mất ý của chữ cũ: bỏ từ phủ định, bỏ hẳn tên trường (không chuyển sang detail) -> bỏ lệnh
def test_apply_patches_rejects_set_that_drops_words():
    from collections import Counter

    cv = _rules_cv()
    cv["sections"][0]["jobs"][0]["groups"][0]["bullets"][2] = "Khong tham gia soan giao an"
    patches = [
        {"op": "set", "path": "sections[0].jobs[0].groups[0].bullets[2]", "value": "Tham gia soan giao an"},
        {"op": "set", "path": "sections[1].education[0].title", "value": "Ngon ngu Anh"},
    ]
    reasons = Counter()
    out, _changed, applied, rejected = ai_assist.apply_patches(
        cv, patches, SOURCE + ["Khong tham gia soan giao an"], reasons)
    assert (applied, rejected) == (0, 2) and reasons == {"set_drops_words": 2}
    assert out["sections"][0]["jobs"][0]["groups"][0]["bullets"][2] == "Khong tham gia soan giao an"
    assert out["sections"][1]["education"][0]["title"] == "Dai hoc Van Hoa, Ngon ngu Anh"


# ----- Mức 2: AI tự viết chữ vào mục chuẩn, app soát từng từ (có dấu, không nhân đôi, đủ số/dòng) -----

# AI viết chữ tách đúng "Kế toán | Công ty ABC" thành chức danh và công ty -> nhận
def test_rebuild_accepts_written_text_split():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "01/2022 - 06/2024", "Lập báo cáo thuế 12 tháng"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    spec = {
        "section": 0,
        "type": "experience",
        "jobs": [{
            "role": "**Kế toán**",
            "company": "Công ty ABC",
            "period": "01/2022 - 06/2024",
            "groups": [{"title": None, "bullets": ["Lập báo cáo thuế 12 tháng"]}],
        }],
    }
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience", "bullets")})
    assert not rejected
    job = done[0]["jobs"][0]
    assert job["role"] == "Kế toán" and job["company"] == "Công ty ABC"       # bỏ **đậm** khi AI viết chữ
    assert job["period"] == "01/2022 - 06/2024"


# Thêm một từ không có trong mục hoặc bỏ dấu tiếng Việt -> text_ungrounded
def test_rebuild_rejects_ungrounded_and_accent_dropped_text():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "Lập báo cáo thuế"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    allowed = {0: ("experience", "bullets")}

    # Thêm từ "trưởng" không có trong mục
    spec_extra = {"section": 0, "type": "experience", "jobs": [
        {"role": "Kế toán trưởng", "company": "Công ty ABC", "groups": [{"bullets": ["Lập báo cáo thuế"]}]},
    ]}
    assert ai_rewrite.rebuild_sections(cv, [spec_extra], table, allowed)[1] == {"text_ungrounded": 1}

    # Bỏ dấu ("Ke toan") -> Spec B: nắn về đúng chữ gốc ("Kế toán"), không bị loại
    spec_no_accent = {"section": 0, "type": "experience", "jobs": [
        {"role": "Ke toan", "company": "Công ty ABC", "groups": [{"bullets": ["Lập báo cáo thuế"]}]},
    ]}
    rw_snap = ai_rewrite.rebuild_all(cv, [spec_no_accent], table, allowed)
    assert not rw_snap.rejected and rw_snap.snapped == 1
    assert rw_snap.done[0]["jobs"][0]["role"] == "Kế toán"


# Chép một câu hai lần -> text_repeated
def test_rebuild_rejects_repeated_written_text():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "Lập báo cáo thuế"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [{
        "role": "Kế toán",
        "company": "Công ty ABC",
        "groups": [{"bullets": ["Lập báo cáo thuế", "Lập báo cáo thuế"]}],
    }]}
    assert ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience", "bullets")})[1] == {"text_repeated": 1}


# AI viết chữ nhưng làm rơi một con số -> missing_number
def test_rebuild_rejects_written_text_missing_number():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "Quản lý 50 nhân sự"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [{
        "role": "Kế toán",
        "company": "Công ty ABC",
        "groups": [{"bullets": ["Quản lý nhân sự"]}],
    }]}
    assert ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience", "bullets")})[1] == {"missing_number": 1}


# Trộn trỏ số dòng với viết chữ thẳng trong cùng một mục -> nhận
def test_rebuild_accepts_mixed_line_refs_and_written_text():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "01/2022 - 06/2024", "Lập báo cáo thuế"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [{
        "role": "Kế toán",
        "company": "Công ty ABC",
        "period": 1,
        "groups": [{"bullets": [2]}],
    }]}
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience", "bullets")})
    assert not rejected
    assert done[0]["jobs"][0]["role"] == "Kế toán"
    assert done[0]["jobs"][0]["groups"][0]["bullets"] == ["Lập báo cáo thuế"]


# AI tách từ bị dính khoảng trắng trong PDF ("BIDashboard" -> "BI Dashboard") -> vẫn nhận và đủ độ phủ
def test_rebuild_accepts_split_glued_pdf_words():
    from services.extraction import ai_rewrite

    table = _table_of(["Data Analyst | Công ty ABC", "Phát triển BIDashboard và supportdeveloping"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    spec = {"section": 0, "type": "experience", "jobs": [{
        "role": "Data Analyst",
        "company": "Công ty ABC",
        "groups": [{"bullets": ["Phát triển BI Dashboard và support developing"]}],
    }]}
    done, rejected, _ = ai_rewrite.rebuild_sections(cv, [spec], table, {0: ("experience", "bullets")})
    assert not rejected
    assert done[0]["jobs"][0]["groups"][0]["bullets"] == ["Phát triển BI Dashboard và support developing"]


# Lệnh set sửa lỗi chính tả OCR rõ ràng, bỏ ký tự rác cuối dòng và tách chức danh bị dính ở company -> nhận
def test_apply_patches_fixes_ocr_typos_and_company_role_split():
    from collections import Counter

    source = [
        "CÔNG TY DU LỊCH TLT TRAVEL - ĐIỀU HÀNH",
        "Thực tập sinh Du lịch / Marketing",
        "Vâm việc độc lập, chủ động chịu trách nhiệm với công việc được giao.",
        "Chứng chỉ Tiếng Anh B2 – Ñ",
    ]
    cv = {
        "language": "vi",
        "full_name": "Bùi Trần Ngọc Hân",
        "stats": [],
        "sections": [
            {
                "type": "experience",
                "title": "KINH NGHIỆM LÀM VIỆC",
                "jobs": [{
                    "company": "CÔNG TY DU LỊCH TLT TRAVEL - ĐIỀU HÀNH",
                    "role": "Thực tập sinh Du lịch / Marketing",
                    "period": "T5/2026 – T7/2026",
                    "meta": [],
                    "groups": [{"title": None, "bullets": [
                        "Vâm việc độc lập, chủ động chịu trách nhiệm với công việc được giao.",
                    ]}],
                    "sub_roles": [],
                }],
            },
            {
                "type": "education",
                "title": "CHỨNG CHỈ",
                "education": [{"title": "Chứng chỉ Tiếng Anh B2 – Ñ", "detail": None, "period": None, "note": None}],
            },
        ],
        "model_notes": {"removed": [], "self_created": [], "recruiting_flags": [], "other": []},
    }
    patches = [
        {"op": "set", "path": "sections[0].jobs[0].company", "value": "CÔNG TY DU LỊCH TLT TRAVEL"},
        {"op": "set", "path": "sections[0].jobs[0].role", "value": "Thực tập sinh Du lịch / Marketing – Điều hành"},
        {"op": "set", "path": "sections[0].jobs[0].groups[0].bullets[0]",
         "value": "Làm việc độc lập, chủ động chịu trách nhiệm với công việc được giao."},
        {"op": "set", "path": "sections[1].education[0].title", "value": "Chứng chỉ Tiếng Anh B2"},
    ]
    reasons = Counter()
    out, _changed, applied, rejected = ai_assist.apply_patches(cv, patches, source, reasons)
    assert (applied, rejected) == (4, 0) and not reasons
    assert out["sections"][0]["jobs"][0]["company"] == "CÔNG TY DU LỊCH TLT TRAVEL"
    assert out["sections"][0]["jobs"][0]["role"] == "Thực tập sinh Du lịch / Marketing – Điều hành"
    assert out["sections"][0]["jobs"][0]["groups"][0]["bullets"][0].startswith("Làm việc độc lập")
    assert out["sections"][1]["education"][0]["title"] == "Chứng chỉ Tiếng Anh B2"


# ----- Spec A + B: chuyển dòng giữa các mục (take/remove) & nhận từng phần đúng (snapped/reattached) -----

# Lấy dòng công việc nằm nhầm trong Học vấn sang Kinh nghiệm, dựng lại cả hai mục -> nhận cả hai
def test_rebuild_take_between_sections_and_orphan_rejected():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    lines = [
        Line("Kế toán | Công ty ABC"), Line("01/2022 - 06/2024"), Line("Lập báo cáo thuế"),
        Line("Đại học Kinh tế"), Line("Phát triển hệ thống báo cáo"),
    ]
    table = {
        0: SourceLine(0, lines[0], lines[0].text),
        1: SourceLine(0, lines[1], lines[1].text),
        2: SourceLine(0, lines[2], lines[2].text),
        3: SourceLine(1, lines[3], lines[3].text),
        4: SourceLine(1, lines[4], lines[4].text),
    }
    cv = {"sections": [
        {"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]},
        {"type": "education", "title": "HỌC VẤN", "education": [{"title": "Đại học Kinh tế"}]},
    ]}
    allowed = {0: ("experience", "bullets"), 1: ("education", "bullets")}

    # Không dựng lại mục nguồn (mục 1) -> bỏ với take_orphan
    orphan = [{"section": 0, "type": "experience", "take": [4], "jobs": [
        {"role": "Kế toán", "company": "Công ty ABC", "period": 1, "groups": [{"bullets": [2, 4]}]},
    ]}]
    assert ai_rewrite.rebuild_all(cv, orphan, table, allowed).rejected == {"take_orphan": 1}

    # Dựng lại cả hai mục -> nhận cả hai, không mất hay trùng dòng nào
    both = orphan + [{"section": 1, "type": "education", "education": [{"title": 3}]}]
    rw = ai_rewrite.rebuild_all(cv, both, table, allowed)
    assert not rw.rejected and rw.taken == 1 and set(rw.done) == {0, 1}
    assert rw.done[0]["jobs"][0]["groups"][0]["bullets"] == ["Lập báo cáo thuế", "Phát triển hệ thống báo cáo"]
    assert rw.done[1]["education"][0]["title"] == "Đại học Kinh tế"


# Lấy hết dòng của một mục và ghi remove -> mục biến mất, cảnh báo của mục sau dời đúng chỉ số mới
def test_rebuild_remove_empty_source_and_remap_warnings(monkeypatch):
    import re

    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((42, 55), "LE THI MAI", fontname="hebo", fontsize=20)
    p.insert_text((42, 100), "KINH NGHIEM", fontname="hebo", fontsize=12)
    p.insert_text((42, 120), "03/2025-04/2025 Thuc tap tai Truong THCS Hoa Binh", fontname="helv", fontsize=10)
    p.insert_text((42, 136), "• Soan giao an", fontname="helv", fontsize=10)
    p.insert_text((42, 170), "MUC TIEU", fontname="hebo", fontsize=12)
    p.insert_text((42, 190), "• Phat trien ky nang giang day", fontname="helv", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    def fake_call(prompt):
        # Tìm số mục và số dòng của mục CAREER OBJECTIVE (bullets) để lấy hết sang mục experience và remove mục bullets
        m_src = re.search(r"== MỤC (\d+) \(bộ đọc dựng: bullets[^\n]*\n(\d+)\|", prompt)
        m_dst = re.search(r"== MỤC (\d+) \(bộ đọc dựng: experience", prompt)
        src_sec, n_take = int(m_src.group(1)), int(m_src.group(2))
        dst_sec = int(m_dst.group(1))
        return {"ok": False, "rebuild": [
            {"section": dst_sec, "type": "experience", "take": [n_take], "jobs": [
                {"role": "Thuc tap", "company": "Truong THCS Hoa Binh", "period": "03/2025-04/2025",
                 "groups": [{"bullets": ["Soan giao an", n_take]}]},
            ]},
            {"section": src_sec, "remove": True},
        ]}

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist, "call_model", fake_call)
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(pdf_bytes, "rm.pdf", today=TODAY), lambda k: None)
    assert len(res.cv["sections"]) == 1
    assert "Phat trien ky nang giang day" in res.cv["sections"][0]["jobs"][0]["groups"][0]["bullets"]
    assert any(w.path == "sections[0]" for w in res.warnings)


# Lấy dòng đầu CV chưa xếp mục (free=True) -> nhận; lấy dòng tên/liên hệ (free=False) -> take_not_allowed
def test_rebuild_take_free_header_vs_protected_header():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    table = {
        0: SourceLine(None, Line("LE THI MAI"), "[HỌ TÊN]", free=False),
        1: SourceLine(None, Line("Muc tieu ngan han: tro thanh giao vien"), "Muc tieu ngan han: tro thanh giao vien", free=True),
        2: SourceLine(0, Line("Phat trien chuyen mon"), "Phat trien chuyen mon"),
    }
    cv = {"sections": [{"type": "bullets", "title": "MỤC TIÊU", "bullets": ["Phat trien chuyen mon"]}]}
    allowed = {0: ("text", "bullets")}

    ok = ai_rewrite.rebuild_all(cv, [{"section": 0, "type": "bullets", "take": [1], "bullets": [1, 2]}], table, allowed)
    assert not ok.rejected and ok.taken == 1
    assert ok.done[0]["bullets"] == ["Muc tieu ngan han: tro thanh giao vien", "Phat trien chuyen mon"]

    bad = ai_rewrite.rebuild_all(cv, [{"section": 0, "type": "bullets", "take": [0], "bullets": [0, 2]}], table, allowed)
    assert bad.rejected == {"take_not_allowed": 1}


# AI quên một gạch đầu dòng (hoặc bỏ vào drop) -> gắn lại đúng công việc, kèm cảnh báo; mất nửa dòng/số -> vẫn bỏ
def test_rebuild_reattaches_forgotten_bullet_and_rejects_half_line():
    from services.extraction import ai_rewrite

    table = _table_of([
        "Kế toán | Công ty ABC",
        "01/2022 - 06/2024",
        "Lập báo cáo thuế hàng tháng",
        "Kiểm tra chứng từ nội bộ",
    ])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    allowed = {0: ("experience", "bullets")}

    # Quên dòng 3 -> tự gắn lại vào đúng công việc kèm cảnh báo
    spec_forgot = {"section": 0, "type": "experience", "jobs": [{
        "role": 0, "period": 1, "groups": [{"bullets": [2]}],
    }]}
    rw = ai_rewrite.rebuild_all(cv, [spec_forgot], table, allowed)
    assert not rw.rejected and rw.reattached == 1
    assert rw.done[0]["jobs"][0]["groups"][0]["bullets"] == ["Lập báo cáo thuế hàng tháng", "Kiểm tra chứng từ nội bộ"]
    assert any("bỏ sót 1 dòng" in msg for _p, msg in rw.notes)

    # Dùng nửa dòng 2 (thiếu chữ giữa dòng) -> vẫn bị bỏ với missing_words
    spec_half = {"section": 0, "type": "experience", "jobs": [{
        "role": 0, "period": 1, "groups": [{"bullets": [{"line": 2, "text": "Lập báo cáo"}, 3]}],
    }]}
    assert ai_rewrite.rebuild_all(cv, [spec_half], table, allowed).rejected == {"missing_words": 1}







# Dựng lại mục: chép chữ của dòng rồi lại trỏ chính dòng đó -> nhân đôi (bỏ); bỏ "Không" ở dòng dài vẫn đủ 90% số
# từ -> đảo nghĩa (bỏ); "remove" mục không có dòng gửi AI (Người tham chiếu) -> không cho bỏ
def test_rebuild_rejects_duplicate_negation_loss_and_foreign_remove():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    lines = [Line("Lập báo cáo thuế"), Line("Kiểm tra chứng từ"),
             Line("Không tham gia dự án ngoài giờ hành chính của công ty")]
    table = {0: SourceLine(0, lines[0], lines[0].text), 1: SourceLine(0, lines[1], lines[1].text),
             2: SourceLine(1, lines[2], lines[2].text)}
    cv = {"sections": [
        {"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["Lập báo cáo", "thuế", "Kiểm tra chứng từ"]},
        {"type": "bullets", "title": "GHI CHÚ", "bullets": ["Không tham gia", "dự án ngoài giờ hành chính của công ty"]},
        {"type": "references", "title": "NGƯỜI THAM CHIẾU", "references": [{"name": "Ông A"}]},
    ]}
    allowed = {0: ("bullets",), 1: ("bullets",)}

    dup = [{"section": 0, "type": "bullets", "bullets": ["Lập báo cáo thuế", 0, 1]}]
    assert ai_rewrite.rebuild_all(cv, dup, table, allowed).rejected == {"text_repeated": 1}

    neg = [{"section": 1, "type": "bullets", "bullets": ["tham gia dự án ngoài giờ hành chính của công ty"]}]
    assert ai_rewrite.rebuild_all(cv, neg, table, allowed).rejected == {"missing_negation": 1}

    rw = ai_rewrite.rebuild_all(cv, [{"section": 2, "remove": True}], table, allowed)
    assert rw.rejected == {"remove_not_allowed": 1} and not rw.removed


# Từ nối "tại" không bắt phải nằm trong trường nào, nhưng "tài/tải" là chữ thật; CV viết không dấu thì "tai" = "tại"
def test_need_words_link_word_keeps_accented_tai():
    from services.extraction import ai_rewrite

    assert ai_rewrite._need_words("Kế toán tài chính tại Công ty A") == ["ke", "toan", "tai", "chinh", "cong", "ty", "a"]
    assert ai_rewrite._need_words("Ke toan tai Cong ty A") == ["ke", "toan", "cong", "ty", "a"]


# Dòng AI bỏ sót gắn lại đúng thứ tự gốc: ngay sau chức danh -> đầu danh sách; nhiều dòng cùng/khác chỗ không lệch nhau
def test_rebuild_reattaches_lines_in_source_order():
    from services.extraction import ai_rewrite

    table = _table_of(["Kế toán | Công ty ABC", "Lập báo cáo thuế", "Kiểm tra chứng từ", "Đối chiếu công nợ",
                       "Theo dõi kho hàng", "Lưu trữ hồ sơ"])
    cv = {"sections": [{"type": "bullets", "title": "KINH NGHIỆM", "bullets": ["x"]}]}
    allowed = {0: ("experience", "bullets")}
    rw = ai_rewrite.rebuild_all(cv, [{"section": 0, "type": "experience", "jobs": [
        {"role": 0, "groups": [{"bullets": [3]}]}]}], table, allowed)
    assert rw.reattached == 4
    assert rw.done[0]["jobs"][0]["groups"][0]["bullets"] == [
        "Lập báo cáo thuế", "Kiểm tra chứng từ", "Đối chiếu công nợ", "Theo dõi kho hàng", "Lưu trữ hồ sơ"]

    # AI đảo thứ tự gạch đầu dòng: dòng sót vẫn đứng ngay sau dòng gốc liền trước nó
    rw = ai_rewrite.rebuild_all(cv, [{"section": 0, "type": "bullets", "bullets": [0, 4, 1, 3]}], table, allowed)
    assert rw.done[0]["bullets"][1:] == ["Theo dõi kho hàng", "Lưu trữ hồ sơ", "Lập báo cáo thuế", "Kiểm tra chứng từ",
                                         "Đối chiếu công nợ"]


# Bỏ một mục rỗng làm số mục lùi lại: cảnh báo "chưa tách được" của công việc còn thiếu không bị xét nhầm công việc khác
def test_stale_note_checked_after_section_removal(monkeypatch):
    from services.extraction import ai_rewrite

    note_msg = "chưa tách được chức danh"

    # Bộ luật giả: mục 0 rỗng (sẽ bỏ), mục 1 công việc đủ chức danh, mục 2 công việc thiếu chức danh
    def fake_extract(self, doc, progress):
        full = _rules_cv()
        exp = full["sections"][0]
        lack = copy.deepcopy(exp)
        lack["jobs"][0]["role"] = None
        first = {**copy.deepcopy(exp), "type": "bullets", "jobs": [], "bullets": ["x"]}
        full["sections"] = [first, lack, copy.deepcopy(exp)]
        self.ai_source = {"name": "A", "lines": [], "personal": set()}
        return ext_base.ExtractionResult(cv=ext_base.validate(full), backend="rules", confidence={},
                                         warnings=[ext_base.ReviewNote("sections[1].jobs[0]", note_msg)], stages=[])

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist.RulesExtractor, "extract", fake_extract)
    monkeypatch.setattr(ai_assist, "_render_by_sections", lambda src, cv: ("", {}, {}))
    monkeypatch.setattr(ai_assist, "call_model", lambda _t: {"rebuild": []})
    monkeypatch.setattr(ai_assist.ai_rewrite, "rebuild_all", lambda *a: ai_rewrite.RebuildResult(removed={0}))
    res = ai_assist.HybridExtractor().extract(ext_base.SourceDoc(b"", "x.pdf", today=TODAY), lambda k: None)
    assert [w.path for w in res.warnings if w.message == note_msg] == ["sections[0].jobs[0]"]


# AI_BASE_URL phải là https (http chỉ cho máy này); khoá không đi theo khi dịch vụ chuyển hướng
def test_call_model_requires_https_and_keeps_key_off_redirects(monkeypatch):
    sent = []

    # urlopen giả: ghi yêu cầu rồi báo mất mạng
    def fake_open(req, timeout):
        sent.append(req)
        raise OSError

    monkeypatch.setattr(ai_assist.settings, "ai_api_key", lambda: "test-key")
    monkeypatch.setattr(ai_assist.urllib.request, "urlopen", fake_open)
    for url, count in (("http://ai.example.com/v1", 0), ("http://localhost:11434/v1", 1), ("https://ai.example.com/v1", 2)):
        monkeypatch.setattr(ai_assist.settings, "ai_base_url", lambda url=url: url)
        with pytest.raises(ai_assist.AIError):
            ai_assist.call_model("x")
        assert len(sent) == count
    assert sent[-1].get_header("Authorization") == "Bearer test-key"
    assert "Authorization" not in sent[-1].headers              # urllib chỉ chép `headers` sang yêu cầu chuyển hướng


# ----- Thẻ kỹ năng, dòng phụ, chỗ nghi sai và hai chốt chặn đổi nghĩa -----

# AI dựng lại mục thẻ theo số dòng; dòng quên trong thẻ được gắn lại đúng thẻ, không mất chữ
def test_rebuild_cards_and_reattach_forgotten_line():
    from services.extraction import ai_rewrite

    table = _table_of(["Tin hoc", "Word", "Excel nang cao", "Ky nang mem", "Lam viec nhom"])
    cv = {"sections": [{"type": "tags", "title": "KY NANG", "tags": ["Tin hoc Word", "Ky nang mem"]}]}
    spec = {"section": 0, "type": "cards", "cards": [{"title": 0, "items": [1]}, {"title": 3, "items": [4]}]}
    out = ai_rewrite.rebuild_all(cv, [spec], table, {0: ai_rewrite.allowed_types("tags", "tags")})
    assert not out.rejected
    assert [(c["title"], c["items"]) for c in out.done[0]["cards"]] == [
        ("Tin hoc", ["Word", "Excel nang cao"]), ("Ky nang mem", ["Lam viec nhom"])]


# AI lấy (take) dòng vốn đã thuộc mục: vô hại; lấy hết dòng của mục khác mà quên xoá mục đó: tự xoá
def test_rebuild_own_line_take_is_harmless_and_emptied_section_is_removed():
    from services.extraction import ai_rewrite
    from services.extraction.ai_rewrite import SourceLine

    table = {0: SourceLine(0, Line("Soan giao an"), "Soan giao an"), 1: SourceLine(1, Line("Cham bai"), "Cham bai")}
    cv = {"sections": [{"type": "bullets", "title": "A", "bullets": ["Soan giao an"]},
                       {"type": "bullets", "title": "B", "bullets": ["Cham bai"]}]}
    spec = {"section": 0, "type": "bullets", "take": [0, 1], "bullets": [0, 1]}
    out = ai_rewrite.rebuild_all(cv, [spec], table, {0: ("bullets",), 1: ("bullets",)})
    assert not out.rejected and out.done[0]["bullets"] == ["Soan giao an", "Cham bai"]
    assert 1 in out.done or 1 in out.removed


# Dòng phụ không nhãn chuyển được sang trường đang trống (dòng phụ biến mất); dòng phụ có nhãn thì không
def test_apply_patches_moves_unlabelled_meta_only():
    for label, moved in ((None, True), ("Dia diem", False)):
        rules = _rules_cv()
        rules["sections"][0]["jobs"][0].update(company="", meta=[{"label": label, "text": "Cua hang ABC"}])
        patch = {"op": "move", "from": "sections[0].jobs[0].meta[0].text", "to": "sections[0].jobs[0].company"}
        cv, _changed, applied, _rejected = ai_assist.apply_patches(rules, [patch], SOURCE)
        job = cv["sections"][0]["jobs"][0]
        assert applied == int(moved)
        assert (job["company"], len(job["meta"])) == (("Cua hang ABC", 0) if moved else ("", 1))


# AI không được lấy công ty của việc khác điền vào chỗ trống khi CV gốc chỉ ghi tên đó một lần
def test_apply_patches_rejects_company_of_other_job():
    from collections import Counter

    rules = _rules_cv()
    rules["sections"][0]["jobs"].append({**rules["sections"][0]["jobs"][0], "company": "", "role": "Soan giao an"})
    patch = {"op": "set", "path": "sections[0].jobs[1].company", "value": "Cua hang ABC"}
    reasons = Counter()
    _cv, _c, applied, _r = ai_assist.apply_patches(rules, [patch], SOURCE, reasons)
    assert applied == 0 and reasons == {"set_other_job": 1}
    _cv, _c, applied, _r = ai_assist.apply_patches(rules, [patch], [*SOURCE, "Cua hang ABC"])
    assert applied == 1                                              # gốc ghi hai lần: hai việc cùng nơi làm


# Sửa chính tả lệch dấu/1 chữ cái thì nhận; thay hẳn thành từ khác nghĩa thì bỏ
def test_swaps_word_blocks_new_meaning_but_allows_spelling():
    source = ai_assist._accented("Mỗn Toán tùng vị trí")
    assert ai_assist._swaps_word("tùng vị trí", "tuyển vị trí", source)
    assert not ai_assist._swaps_word("Mỗn Toán", "Môn Toán", source)


# Cảnh báo của bộ luật được đưa vào prompt (đã che tên); cảnh báo không gắn với mục nào thì không
def test_render_doubts_lists_section_warnings_masked():
    notes = [ext_base.ReviewNote("sections[0].jobs[0]", "thiếu công ty của Le Thi Mai"), ext_base.ReviewNote(None, "chung")]
    text = ai_assist._render_doubts(notes, "Le Thi Mai")
    assert "sections[0].jobs[0]: thiếu công ty" in text and "Le Thi Mai" not in text and "chung" not in text
    assert ai_assist._render_doubts([], "Le Thi Mai") == ""


# AI không được chép tên công ty/dự án vào ô chức danh của cùng công việc (hai ô lặp nhau) khi CV gốc chỉ ghi một lần
def test_apply_patches_rejects_company_copied_into_role():
    from collections import Counter

    rules = _rules_cv()
    rules["sections"][0]["jobs"][0].update(company="Cua hang ABC", role=None)
    patch = {"op": "set", "path": "sections[0].jobs[0].role", "value": "Cua hang ABC"}
    reasons = Counter()
    cv, _c, applied, _r = ai_assist.apply_patches(rules, [patch], SOURCE, reasons)
    assert applied == 0 and reasons == {"set_other_job": 1} and cv["sections"][0]["jobs"][0]["role"] is None

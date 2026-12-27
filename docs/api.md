# Hợp đồng API (API Contract) — FillCV Light Human

Tài liệu này là **nguồn sự thật duy nhất** về hợp đồng giao tiếp giữa Server (Starlette API) và Client (`frontend/src/api/client.js`).
Mọi endpoint đều tuân thủ các quy tắc bảo mật từ [CLAUDE.md](file:///e:/FillCV-LightHuman/CLAUDE.md):
- Không ghi nội dung CV, tên file, họ tên ứng viên vào log hay câu báo lỗi.
- Thông báo lỗi trả về cho client là các câu tiếng Việt viết sẵn, lịch sự, dễ hiểu.
- Không tự sinh tài liệu/schema (không `/docs`, không `/openapi.json`).

---

## 1. Hệ thống & Cấu hình

### 1.1. Health Check
* **Endpoint:** `GET /health`
* **Mô tả:** Kiểm tra sức khoẻ ứng dụng (quyền ghi `OUTPUT_DIR`/`LOG_DIR`, Playwright, OCR, dịch máy). Dùng cho Docker HEALTHCHECK, Nginx và giám sát.
* **Headers:** Không yêu cầu.
* **Response `200 OK` (`503 Service Unavailable` nếu thư mục ghi hoặc Playwright lỗi):**
```json
{
  "status": "ok",
  "checks": {
    "output_writable": true,
    "logs_writable": true,
    "playwright_ready": true,
    "ocr_ready": true,
    "translation_ready": true
  }
}
```

### 1.2. Cấu hình ứng dụng
* **Endpoint:** `GET /api/config`
* **Mô tả:** Cung cấp thông số vận hành ban đầu cho client (giới hạn upload, đuôi file hỗ trợ, danh sách ngôn ngữ xuất, logo header dạng base64, các nhãn bước mặc định).
* **Response `200 OK`:**
```json
{
  "max_upload_mb": 20,
  "allowed_extensions": [".pdf", ".docx", ".png", ".jpg", ".jpeg"],
  "image_extensions": [".png", ".jpg", ".jpeg"],
  "pdf_languages": {
    "vi": "Tiếng Việt",
    "en": "English"
  },
  "logo_header_b64": "iVBORw0KGgo...",
  "default_stage_labels": [
    "Đọc CV gốc",
    "Lấy ảnh chân dung từ CV gốc",
    "Kiểm tra thông tin nhạy cảm, dựng PDF và checklist chất lượng"
  ],
  "translation": {
    "available": true,
    "source": "vi",
    "target": "en",
    "engine": "envit5",
    "targets": ["en", "vi"],
    "online": false
  }
}
```

---

### 1.3. Cấu trúc JSON báo lỗi

Mọi lỗi trả về dạng `{"error": "<câu tiếng Việt viết sẵn>"}`. Lỗi **phía máy chủ** (đã ghi log) có thêm hai trường để tra cứu:

```json
{
  "error": "Dựng PDF thất bại. Hãy thử lại; nếu vẫn lỗi hãy báo quản trị viên.",
  "error_code": "PDF_BUILD_FAILED",
  "error_id": "3fa9c1d2"
}
```

* `error_code`: loại lỗi cố định, viết HOA. `error_id`: mã riêng của lần lỗi đó (8 ký tự). Sự kiện `error` của SSE `/api/cv/extract` cũng mang hai trường này.
* Giao diện ghép `(mã lỗi: <error_id>)` vào câu báo lỗi. Quản trị viên tìm mã đó trong `data/logs/app_errors.jsonl` (mỗi dòng một JSON: `time`, `level`, `run_id`, `error_code`, `error_id`, `where`, `message`, `exception`, `traceback`) hoặc tìm `#<error_id>` trong `app.log`.
* Lỗi do dữ liệu gửi lên (thiếu trường, sai định dạng, hết lượt chờ) không ghi log nên không có hai trường này.
* Câu báo lỗi không bao giờ chứa thông điệp kỹ thuật của ngoại lệ, nội dung CV, họ tên hay tên file.

| `error_code` | Khi nào | Mã HTTP |
|---|---|---|
| `UNHANDLED` | Lỗi chưa được endpoint nào bắt (chốt chặn chung của server) | 500 |
| `CV_READ_FAILED`, `CV_FILE_UNREADABLE`, `OCR_READ_FAILED`, `EXTRACT_SCHEMA_INVALID`, `CV_FILE_INVALID` | Đọc CV thất bại (sự kiện `error` của SSE, hoặc 400 khi file tải lên không mở được) | SSE / 400 |
| `PDF_BUILD_FAILED`, `HEADER_FOOTER_FAILED` | Dựng PDF hoặc chèn đầu/chân trang thất bại | 500 |
| `TRANSLATE_FAILED` | Dịch máy lỗi | 500 |
| `PREVIEW_ORIGINAL_FAILED`, `PREVIEW_PDF_FAILED`, `PHOTO_READ_FAILED` | Không tạo được ảnh xem trước / không đọc được ảnh chân dung | 400 |

Các mã chỉ xuất hiện trong log (không trả cho giao diện): `RENDER_TIMEOUT`, `RENDER_WORKER_FAILED`, `TRANSLATE_MODEL_LOAD_FAILED`, `OCR_UNAVAILABLE`, `PICTURE_PDF_CHECK_FAILED`, `PDF_DRAWINGS_FAILED`, `REDACT_CLIP_FAILED`, `REDACT_COLOR_FAILED`, `PHOTO_EXTRACT_FAILED`, `STORE_COPY_FAILED`, `EXPIRED_FILE_DELETE_FAILED`, `CONFIG_LOGO_FAILED`, `PREVIEW_ORIGINAL_INFO_FAILED`, `PREVIEW_PDF_INFO_FAILED`.

## 2. Trích xuất CV (Upload & Extraction)

### 2.1. Đọc và trích xuất CV
* **Endpoint:** `POST /api/cv/extract`
* **Mô tả:** Nhận file CV từ người dùng, sinh `run_id`, đưa vào hàng đợi đọc CV (`_extract_slots`) và stream tiến độ/kết quả qua Server-Sent Events (SSE).
* **Content-Type:** `multipart/form-data`
* **Request Form Fields:**
  * `file`: File nhị phân (bắt buộc, <= `max_upload_mb`).
  * `project`: Chuỗi (không bắt buộc, tên dự án).
  * `position`: Chuỗi (không bắt buộc, vị trí ứng tuyển).
  * `keep_contact`: `"true"` (không bắt buộc, mặc định cắt bỏ): giữ SĐT/email/địa chỉ/link của ứng viên và đưa vào `facts` (nhãn "Điện thoại", "Email", "Địa chỉ", "Website", "Mạng xã hội"; tiếng Anh: "Phone", "Address"...) thay vì cắt bỏ. Các loại đã giữ không còn nằm trong `model_notes.removed`.
* **Accept:** `text/event-stream`
* **Response Stream (`text/event-stream`):**
  * *Khi phải xếp hàng:*
    ```text
    event: wait
    data: {"queue_pos": 1, "what": "đọc CV"}
    ```
  * *Khi bắt đầu từng giai đoạn trích xuất thật:*
    ```text
    event: progress
    data: {"step": 0, "label": "Đọc CV gốc", "labels": ["Đọc CV gốc", "Lấy ảnh chân dung từ CV gốc", "..."]}
    ```
  * *Khi hoàn thành trích xuất thành công:*
    ```text
    event: done
    data: {
      "run_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
      "cv": {
        "full_name": "Nguyễn Văn A",
        "target_title": "Kế toán trưởng",
        "birth_year": 1990,
        "gender": "Nam",
        "expected_salary": "30 triệu",
        "facts": [{"label": "Mong muốn", "value": "Làm việc tại TP.HCM"}],
        "stats": [{"value": "10+", "label": "Năm kinh nghiệm"}],
        "sections": [],
        "model_notes": {
          "removed": ["Số điện thoại", "Email"],
          "self_created": ["Số năm kinh nghiệm"],
          "recruiting_flags": [],
          "other": []
        }
      },
      "has_photo": true,
      "photo_url": "/api/photo/preview/run_20261119_153000_abc123",
      "photo_b64": "data:image/jpeg;base64,...",
      "raw_photo_url": "/api/photo/raw/run_20261119_153000_abc123",
      "raw_photo_b64": "data:image/jpeg;base64,...",
      "warnings": [
        {"path": "sections[0]", "message": "Tiêu đề mục chưa rõ ràng"}
      ],
      "confidence": {
        "full_name": 0.95
      },
      "original_filename": "CV_NguyenVanA.pdf",
      "elapsed_seconds": 0.85
    }
    ```
  * *Khi xảy ra lỗi:*
    ```text
    event: error
    data: {"error": "File CV bị hỏng hoặc không đúng định dạng. Hãy mở file, lưu lại thành PDF hoặc DOCX rồi gửi lại."}
    ```
* **Mã lỗi HTTP (nếu gửi request sai hoặc vượt dung lượng/tần suất trước khi stream):**
  * `400 Bad Request`: `{"error": "Chị vui lòng đính kèm file CV trước khi gửi."}` hoặc file rỗng / sai định dạng / sai magic bytes.
  * `413 Content Too Large`: file vượt giới hạn `MAX_UPLOAD_MB`.
  * `429 Too Many Requests`: `{"error": "Bạn đang gửi CV quá nhanh. Vui lòng chờ ít phút rồi thử lại."}` khi gửi vượt quá `EXTRACT_RATE_LIMIT_PER_MIN` (mặc định 15) yêu cầu / phút trên một IP.

### 2.2. Chỉ chèn header & footer Light Human (giữ nguyên CV gốc)
* **Endpoint:** `POST /api/cv/header-footer`
* **Mô tả:** Nhận file CV gốc (PDF hoặc ảnh PNG/JPG), giữ nguyên bố cục/kiểu CV gốc, chỉ chèn header & footer thương hiệu Light Human (tuỳ chọn giữ hoặc cắt bỏ thông tin liên hệ bằng redaction trên PDF gốc).
* **Content-Type:** `multipart/form-data`
* **Request Form Fields:**
  * `file`: File nhị phân (PDF hoặc ảnh PNG/JPG, <= `max_upload_mb`).
  * `project`: Chuỗi (không bắt buộc, tên dự án hiển thị trên header).
  * `position`: Chuỗi (không bắt buộc, vị trí ứng tuyển dùng cho tên file).
  * `lang`: `"vi"` (mặc định) hoặc `"en"` — ngôn ngữ của header & footer Light Human.
  * `keep_contact`: `"true"` (không bắt buộc, mặc định `"false"` — cắt bỏ SĐT, email, link, mạng xã hội, ngày sinh đầy đủ trên PDF gốc).
* **Response `200 OK`:** Cùng cấu trúc với `POST /api/pdf/build` kèm `"format_mode": "header_footer"`, `"original_filename"`, `"elapsed_seconds"` và `"cv": null`.
* **Mã lỗi HTTP:** `400 Bad Request` (file rỗng, sai định dạng, hoặc DOCX), `429 Too Many Requests` (hết giờ hàng đợi dựng PDF).

---

## 3. Kiểm tra tính hợp lệ & PII (Validation)

### 3.1. Xác thực cấu trúc hồ sơ và thông tin nhạy cảm
* **Endpoint:** `POST /api/cv/validate`
* **Mô tả:** Kiểm tra hồ sơ đang sửa xem có hợp lệ theo schema `CVData` hay không và quét các vi phạm PII (SĐT, email, link, ngày sinh đầy đủ). Trước khi kiểm tra, hồ sơ được **dọn** (`pipeline.clean_cv`): cắt khoảng trắng hai đầu, bỏ dòng trống trong danh sách, bỏ hàng/ô/công việc trống hoàn toàn. `normalized_cv` và `fingerprint` tính trên bản đã dọn.
* **Content-Type:** `application/json`
* **Request JSON:**
```json
{
  "cv": {
    "full_name": "Nguyễn Văn A",
    "target_title": "Kế toán trưởng",
    "sections": []
  },
  "project": "Message Coffee",
  "position": "Kế toán trưởng"
}
```
* **Response `200 OK`:**
```json
{
  "valid": true,
  "structure_errors": [],
  "violations": [],
  "normalized_cv": {
    "full_name": "Nguyễn Văn A"
  },
  "fingerprint": "a1b2c3d4..."
}
```
* **Khi có lỗi:**
```json
{
  "valid": false,
  "structure_errors": ["full_name: Họ tên không được để trống"],
  "violations": [
    {"field": "sections[0].jobs[0].meta[0]", "kind": "Số điện thoại", "value": "0901234567"}
  ],
  "normalized_cv": null
}
```

### 3.2. Dịch nội dung hồ sơ Việt ↔ Anh (dịch máy offline hoặc AI khi bật thử)
* **Endpoint:** `POST /api/cv/translate`
* **Mô tả:** Dịch phần chữ tự do của hồ sơ giữa tiếng Việt và tiếng Anh (theo `target`) bằng dịch máy **chạy ngay trên máy chủ** (CTranslate2 + EnViT5, không gọi dịch vụ ngoài); khi máy chủ đặt `TRANSLATE_ENGINE=ai` thì các đoạn cần dịch (đã che họ tên ứng viên và liên hệ) được gửi tới dịch vụ AI, AI lỗi thì dùng EnViT5. `translation.online` của `/api/config` là `true` khi máy chủ bật chế độ AI. Hồ sơ được dọn + kiểm tra cấu trúc (như 3.1) trước khi dịch. Chỉ dịch: chức danh mục tiêu, đoạn văn, gạch đầu dòng, thẻ năng lực (tên + ý), chức danh trong lộ trình/công việc/người tham chiếu, tên vị trí con, dòng phụ, nhóm việc, tên văn bằng. **Không dịch:** họ tên, tên công ty (chỉ đổi loại hình doanh nghiệp), tên trường, người tham chiếu (tên/công ty), thời gian (chỉ đổi "Nay" ↔ "Present"), thông tin liên hệ, tên công cụ kỹ thuật. Thẻ kỹ năng, tiêu đề mục, dòng thông tin, giá trị ô số liệu: tra bảng cố định (`pdf_labels.toml`, `translation_glossary.toml`) trước, không có trong bảng và còn ở ngôn ngữ nguồn thì dịch máy. Thuật ngữ trong bảng cố định được tra trước; đoạn không có dấu tiếng Việt bị bỏ qua. Mỗi đoạn dịch xong phải qua kiểm tra (số liệu giữ nguyên, không rỗng, độ dài hợp lý) — không đạt thì **giữ tiếng Việt** và báo trong `items`. Có đoạn được dịch thì `model_notes.self_created` được thêm một dòng nhắc phải đọc lại.
* **Content-Type:** `application/json`
* **Request JSON:** `{"cv": { ... }, "run_id": "tuỳ chọn, chỉ để gắn log", "target": "en"}`
  * `target`: ngôn ngữ đích, `"en"` (mặc định, dịch Việt → Anh) hoặc `"vi"` (dịch Anh → Việt). Phải nằm trong `translation.targets` của `/api/config` (EnViT5 và AI đều dịch hai chiều: `["en", "vi"]`). `translation.online` là `true` khi dịch bằng AI (gửi ra ngoài máy chủ), `false` khi dịch máy offline. Chiều `"vi"`: đoạn đã có dấu tiếng Việt bị bỏ qua; bảng thuật ngữ được tra ngược; đoạn bộ dịch trả y nguyên (tên riêng, thuật ngữ) tính là `skipped`.
* **Lỗi thêm:** `400` khi `target` không phải `en`/`vi`; `503` khi chưa có bộ dịch, mô hình không nạp được, hoặc AI lỗi mà không có EnViT5 dự phòng.
* **Response `200 OK`:**
```json
{
  "cv": { ... },
  "engine": "envit5 (CTranslate2 int8)",
  "target": "en",
  "summary": {"translated": 31, "glossary": 4, "kept": 2, "skipped": 6},
  "items": [
    {"path": "sections[0].jobs[0].groups[0].bullets[1]", "status": "kept", "reason": "số liệu không khớp bản gốc"},
    {"path": "sections[0].jobs[1].role", "status": "skipped", "reason": "không có dấu tiếng Việt (đã là tiếng Anh hoặc gõ không dấu)"}
  ]
}
```
  `items` chỉ liệt kê đoạn `kept` / `skipped` và **không chứa nội dung CV**. `status` đầy đủ: `translated` (dịch máy), `glossary` (bảng thuật ngữ), `kept`, `skipped`.
* **Mã lỗi:**
  * `400 Bad Request`: thiếu `cv`, hoặc `{"error": "Hồ sơ chưa hợp lệ nên chưa dịch được: ..."}`
  * `429 Too Many Requests`: chờ quá `TRANSLATE_QUEUE_TIMEOUT` giây tới lượt dịch
  * `503 Service Unavailable`: chưa bật dịch máy / chưa cài mô hình (`CV_TRANSLATOR=none` hoặc thiếu `data/models/...`); giao diện chỉ hiện nút dịch khi `/api/config` có `translation.available = true`
  * `500 Internal Server Error`: `{"error": "Dịch máy gặp lỗi. ..."}`

---

## 4. Dựng PDF & Trạng thái (PDF & Status)

### 4.1. Dựng file PDF
* **Endpoint:** `POST /api/pdf/build`
* **Mô tả:** Nhận dữ liệu hồ sơ và thông tin dự án, **dọn + kiểm tra cấu trúc** (cùng luật với `/api/cv/validate`), rồi đưa vào hàng đợi dựng PDF (`_render_slots`), gọi Playwright headless shell, quét checklist và tính toán trạng thái ban đầu. PDF luôn dựng từ hồ sơ đã chuẩn hoá; đây cũng là thao tác "Lưu" của tab Chỉnh sửa nội dung (bản đã lưu nằm trong phiên `run_id`). Response trả lại hồ sơ đã chuẩn hoá trong `cv` để giao diện đồng bộ lại form.
* **Content-Type:** `application/json`
* **Request JSON:**
```json
{
  "run_id": "run_20261119_153000_abc123",
  "cv": { ... },
  "project": "Message Coffee",
  "position": "Kế toán trưởng",
  "lang": "vi"
}
```
* **Accept:** `application/json`
* **Response `200 OK`:**
```json
{
  "run_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "format_mode": "template",
  "filename": "LH - CV Ke toan truong - Nguyen Van A - 19112026.pdf",
  "fingerprint": "8f3b2c1a...",
  "lang": "vi",
  "page_count": 2,
  "summary": "Hồ sơ ứng viên: Nguyễn Văn A – Kế toán trưởng...",
  "checklist": [
    {"code": "pii", "item": "Không còn SĐT, email, link, ngày sinh của ứng viên", "ok": true, "detail": "Sạch"},
    {"code": "last_page", "item": "Trang cuối không gần trống", "ok": true, "detail": "2 trang, trang cuối dùng 85%"}
  ],
  "cv": { ... },
  "status": {
    "outdated": false,
    "pdf_dirty": false,
    "can_download": false,
    "pill_kind": "idle",
    "pill_text": "Chờ duyệt"
  }
}
```
* **Mã lỗi:**
  * `429 Too Many Requests`: `{"error": "Đang có nhiều hồ sơ dựng cùng lúc, đã chờ quá 60 giây. Vui lòng bấm Cập nhật PDF lại sau ít phút."}`
  * `500 Internal Server Error`: `{"error": "Dựng PDF thất bại. ...", "error_code": "PDF_BUILD_FAILED", "error_id": "..."}` (xem mục 1.3)
  * `400 Bad Request` (hồ sơ sai cấu trúc, không dựng PDF): `{"error": "Hồ sơ chưa hợp lệ nên chưa lưu và dựng PDF được: full_name: Họ tên ứng viên đang trống"}`

### 4.2. Tính toán trạng thái khung PDF
* **Endpoint:** `POST /api/pdf/status`
* **Mô tả:** Tính toán trạng thái thanh status bar và quyền tải PDF dựa trên luật của `core/pdf_status.compute_status()`. Frontend chỉ hiển thị kết quả, không viết lại luật.
* **Content-Type:** `application/json`
* **Request JSON:**
```json
{
  "has_pdf": true,
  "pdf_fingerprint": "8f3b2c1a...",
  "current_fingerprint": "8f3b2c1a...",
  "checklist": [ ... ],
  "has_violations": false,
  "has_structure_errors": false,
  "reviewed": true
}
```
* **Response `200 OK`:**
```json
{
  "outdated": false,
  "pdf_dirty": false,
  "can_download": true,
  "pill_kind": "ok",
  "pill_text": "Sẵn sàng tải"
}
```

---

## 5. Xem trước & Tải về (Preview & Download)

### 5.1. Xem trước trang CV gốc
* **Endpoint:** `GET /api/preview/original/{run_id}/{page}`
* **Mô tả:** Trả về hình ảnh PNG trang thứ `page` (bắt đầu từ 1) của CV gốc.
* **Response `200 OK`:** `image/png`
* **Mã lỗi:**
  * `404 Not Found`: Không tìm thấy phiên hoặc trang yêu cầu.
  * `400 Bad Request`: File không xem trước được (như DOCX) hoặc file bị lỗi.

### 5.1b. Xem trực tiếp file PDF gốc
* **Endpoint:** `GET /api/preview/original/{run_id}/file`
* **Mô tả:** Trả về nguyên bản file PDF gốc với `Content-Disposition: inline` để trình duyệt mở trong trình xem PDF (cho phép bôi đen, copy chữ).
* **Response `200 OK`:** `application/pdf`
* **Mã lỗi:**
  * `404 Not Found`: Không tìm thấy phiên xử lý hoặc file gốc.
  * `400 Bad Request`: File gốc không phải định dạng PDF.

### 5.2. Thông tin số trang CV gốc
* **Endpoint:** `GET /api/preview/original/{run_id}/info`
* **Response `200 OK`:**
```json
{
  "page_count": 3,
  "file_type": "pdf",
  "can_preview": true,
  "message": null
}
```

### 5.3. Xem trước trang PDF đã dựng
* **Endpoint:** `GET /api/preview/pdf/{run_id}/{page}`
* **Tham số query tuỳ chọn:** `v` — phiên bản bản PDF (giao diện gửi `fingerprint`), chỉ để URL ảnh đổi sau mỗi lần dựng lại, tránh trình duyệt hiện ảnh cũ; máy chủ bỏ qua giá trị này.
* **Mô tả:** Trả về hình ảnh PNG trang thứ `page` của bản PDF vừa dựng xong.
* **Response `200 OK`:** `image/png`

### 5.4. Thông tin số trang PDF đã dựng
* **Endpoint:** `GET /api/preview/pdf/{run_id}/info`
* **Response `200 OK`:**
```json
{
  "page_count": 2
}
```

### 5.5. Tải file PDF về máy
* **Endpoint:** `GET /api/pdf/download/{run_id}`
* **Query Params:** `?save_copy=true` (mặc định: `true`).
* **Mô tả:** Tải file PDF đã dựng về máy. Nếu `save_copy=true`, server lưu bản sao PDF và file JSON cùng tên trong `data/output/`.
* **Response `200 OK`:**
  * `Content-Type`: `application/pdf`
  * `Content-Disposition`: `attachment; filename="LH - CV ... .pdf"`
  * `X-Save-Copy-Error`: (nếu có lỗi ghi đĩa trên server, kèm thông báo lỗi; không làm hỏng lượt tải về của người dùng).
* **Mã lỗi:** `404 Not Found` nếu chưa có bản PDF cho `run_id`.

---

## 6. Xử lý Ảnh Chân dung (Portrait)

### 6.1. Cắt ảnh chân dung tỉ lệ 29:38
* **Endpoint:** `POST /api/photo/crop`
* **Mô tả:** Nhận file ảnh tải lên, cắt khuôn mặt tỉ lệ chuẩn 29:38 (hoặc chỉ chuẩn hoá kích thước/nền trắng nếu `manual_crop=1` khi người dùng đã tự cắt trên giao diện). Nếu gửi kèm `run_id` của phiên đang tồn tại, máy chủ lưu ảnh đã cắt vào phiên để dùng khi xác thực và dựng lại PDF.
* **Content-Type:** `multipart/form-data` (`file`, tuỳ chọn `run_id`, tuỳ chọn `manual_crop`)
* **Response `200 OK`:**
```json
{
  "photo_b64": "data:image/jpeg;base64,/9j/4AAQ...",
  "photo_id": "photo_1732001234",
  "saved": true
}
```
* **Mã lỗi:** `400 Bad Request` nếu file không phải ảnh hợp lệ hoặc không cắt được.

### 6.2. Lấy ảnh chân dung của phiên
* **Endpoint:** `GET /api/photo/preview/{run_id}` (ảnh đã cắt) và `GET /api/photo/raw/{run_id}` (ảnh gốc chưa cắt trích từ CV)
* **Response `200 OK`:** `image/jpeg` (hoặc `image/png` nếu ảnh gốc dạng PNG)
* **Mã lỗi:** `404 Not Found` nếu phiên chưa có ảnh chân dung.

### 6.3. Bỏ ảnh chân dung khỏi phiên
* **Endpoint:** `DELETE /api/photo/{run_id}`
* **Response `200 OK`:**
```json
{
  "ok": true
}
```


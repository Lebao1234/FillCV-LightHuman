# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Dự án là gì

Web app nội bộ của Light Human (công ty tuyển dụng nhân sự): kiến trúc tách biệt gồm backend API Starlette mỏng tự viết và frontend React + Vite viết bằng JavaScript/JSX thuần (không TypeScript). Luồng xử lý: tải CV ứng viên (PDF/ảnh/DOCX) → bộ trích xuất chạy trên máy chủ dựng JSON hồ sơ → nhân viên xem/sửa → xuất PDF "Hồ sơ ứng viên" theo mẫu thương hiệu, đã bỏ thông tin liên hệ của ứng viên. **Không gọi AI/API bên ngoài — kể cả khi dịch**: đọc CV bằng bộ trích xuất theo luật chạy trên máy chủ; dịch Việt ↔ Anh bằng **dịch máy offline chạy ngay trên máy chủ** (`services/translation/`, CTranslate2 + cặp Opus-MT `opus-mt-vi-en` / `opus-mt-en-vi`, mô hình nằm ở `data/models/`), tuyệt đối không dịch qua mạng. Không dùng NLLB-200 (giấy phép CC-BY-NC 4.0 cấm thương mại).

Tài liệu nghiệp vụ & kỹ thuật:
- `docs/SKILL.md` — **quy chuẩn PDF** (bố cục, thứ phải bỏ, tên file `LH - CV <Vị trí> - <Họ tên> - <ddmmyyyy>.pdf`, checklist). Template và bộ kiểm tra hiện thực hoá file này.
- `docs/api.md` — **hợp đồng API độc lập**, là nguồn duy nhất định nghĩa endpoint, method, tham số và cấu trúc response giữa backend và frontend.
- `docs/design-system.md` — hệ thống design tokens (nguồn duy nhất từ `system/infra/tokens.py`, sinh ra `web/src/tokens.css`).
- `docs/prompts/system_prompt.txt` — prompt OpenAI cuối cùng (lưu trữ), là đặc tả chi tiết cho bộ trích xuất theo luật.
- `docs/de_xuat_bo_openai.md` — kế hoạch thay OpenAI. `docs/data-privacy-policy.md` — chính sách dữ liệu. `docs/proposals.md`, `docs/deployment-cloudflare-tunnel.md` — triển khai.

Người dùng giao tiếp bằng tiếng Việt. Định danh viết tiếng Anh (PEP 8: hàm, biến, lớp, khoá dict, khoá trong `config/*.toml`, tên file); chuỗi hiển thị, chữ trong PDF, comment/docstring viết tiếng Việt. Mỗi hàm/lớp Python và mỗi hàm/component JavaScript có một dòng comment `#` hoặc `//` tiếng Việt ngay phía trên — giữ quy ước này cho code mới.

## Nguyên tắc làm việc & tối ưu code

1. **Nghĩ trước khi sửa (Think Before Coding)**: Nêu rõ giả định trước khi viết code; nếu yêu cầu còn điểm mơ hồ hoặc có nhiều hướng hiểu, trình bày rõ phương án đánh đổi và hỏi lại thay vì tự chọn âm thầm. Nếu có cách đơn giản hơn, đề xuất thẳng.
2. **Đơn giản trước hết (Simplicity First)**: Viết lượng code tối thiểu giải quyết đúng vấn đề; không thêm tính năng, cấu hình hay lớp trừu tượng cho phần chỉ dùng một lần; tránh dồn nhiều trách nhiệm khác nhau vào một file quá dài.
3. **Sửa đúng điểm chạm (Surgical Changes)**: Chỉ sửa phần liên quan trực tiếp đến yêu cầu, giữ nguyên phong cách và code lân cận không hỏng; tự dọn sạch import/biến/hàm thừa do chính thay đổi của mình tạo ra.
4. **Thực thi theo mục tiêu kiểm chứng (Goal-Driven Execution)**: Quy đổi tác vụ thành tiêu chí kiểm chứng cụ thể (ví dụ `ruff check`, `pytest`, `npm run test`, `docker compose up -d --build`) rồi chạy kiểm tra trước và sau khi sửa đến khi đạt.

## Bố cục repo

- Thư mục gốc: `README.md`, `CLAUDE.md`, `docs/`, `.github/` (CI + dependabot), `data/` (không bao giờ commit), và phần triển khai:
  - `Dockerfile` + `.dockerignore` ở gốc — (build context = gốc repo), multi-stage build: stage 1 dùng Node 22 build `web/` ra `web/dist`, stage 2 cài Python 3.13 + Chromium, stage 3 runtime non-root `appuser`. Dùng chung cho Docker Compose, CI/CD và PaaS.
  - `web/` — frontend React + Vite + Tailwind CSS + Vitest. Build ra `web/dist`. Toàn bộ giao tiếp mạng đi qua MỘT module `web/src/api/client.js`; không rải `fetch()` trong component.
  - `system/` — backend Starlette API (`api/`) và toàn bộ lõi xử lý (`core/`, `services/`, `infra/`, `config/`, `tests/`), `requirements*.txt`.
  - `docker-compose.yml` — build từ gốc repo (`build: .`), mount `data/output`, `data/logs`, `data/models` (mô hình dịch máy, chỉ đọc) và `system/config`, `system/assets`; app chỉ `expose` 8000, service `nginx` mở cổng 80 (`nginx/conf.d/fillcv.conf`: tắt buffering cho SSE `/api/cv/extract`, `client_max_body_size` ↔ `MAX_UPLOAD_MB`).
- `system/` — thư mục làm việc cho mọi lệnh Python và job CI backend. Đường dẫn bên dưới (`infra/…`, `services/…`, `config/…`, `api/…`) tính từ `system/`; `docs/…` và `web/…` tính từ gốc repo.

## Lệnh

### Backend (Python & API)

```powershell
cd system                                         # chạy từ system/
python -m pip install -r requirements-dev.txt     # thư viện app + dev/test
python -m playwright install chromium             # bắt buộc: PDF được dựng bằng Chromium
python -B -m api.server                              # chạy API server tại http://127.0.0.1:8000

python -B -m pytest -q                               # toàn bộ test backend
python -B -m pytest -q -m "not slow"                 # bỏ qua test dựng PDF bằng Chromium thật
python -B -m pytest -q tests/test_api_contract.py    # test hợp đồng API theo docs/api.md
python -B -m pytest -q tests/test_smoke_e2e.py       # smoke test E2E với Playwright và fake_candidate.json
python -B -m infra.tokens --write                    # sinh web/src/tokens.css và in bảng markdown
```

### Frontend (React & Vite)

```powershell
cd web                                            # chạy từ web/
npm install                                       # cài đặt dependencies
npm run dev                                       # chạy dev server Vite tại http://localhost:5173 (proxy sang 8000)
npm run lint                                      # kiểm tra ESLint
npm run test                                      # chạy kiểm thử unit/component bằng Vitest
npm run build                                     # build giao diện tĩnh ra web/dist
```

Chạy một file test: `npx vitest run src/test/routes.test.jsx` (từ PowerShell, không dùng Git Bash).

### Docker

```powershell
# Chạy từ gốc repo
docker compose up -d --build                      # truy cập http://localhost (cổng 80 qua nginx)
```

- Sau khi bổ sung tính năng hoặc sửa code hoàn tất, luôn chạy `docker compose up -d --build` từ gốc repo để build lại và khởi chạy container mới nhất.

- **Kiểm thử**:
  - Backend: `system/tests/test_api_contract.py` (kiểm tra toàn bộ hợp đồng API với `docs/api.md`, monkeypatch extractor và render), `system/tests/test_smoke_e2e.py` (smoke test E2E Playwright trên `fake_candidate.json`), `system/tests/test_export_language_logging.py`, `system/tests/test_rules_layout.py`.
  - Frontend: `web/src/test/` (Vitest + Testing Library: `ExtractionPanel`, `ProfileForm`, `StatusBar`, `routes`, `client.js`). Chạy Vitest từ PowerShell (trong Git Bash bị lỗi `reading 'config'`); chạy một file: `npx vitest run src/test/routes.test.jsx`.
  - Khi sửa code backend mới, chạy `ruff check` từ `system/` (cấu hình sẵn `cache-dir = "../.ruff_cache"` trong `system/ruff.toml`; nếu dùng `--isolated` thì truyền `--cache-dir ../.ruff_cache`) và luôn chạy Python với `-B` (`PYTHONDONTWRITEBYTECODE=1`) để không sinh thư mục `__pycache__` trong mã nguồn, dùng chung `.pytest_cache` và `.ruff_cache` ở thư mục gốc (không tạo thêm bản sao bên trong `system/`). `system/conftest.py` cũng tự động tắt `dont_write_bytecode` và trỏ `cache_dir` ra `../.pytest_cache`.
- Trên Windows, đặt `PYTHONIOENCODING=utf-8` khi script in tiếng Việt nếu console báo `UnicodeEncodeError`. Script chạy ngoài `system/` cần `PYTHONPATH=.` (từ `system/`).
- Cấu hình: mọi giá trị có mặc định trong `infra/settings.py` (hoặc `config/company.toml`) và chỉ ghi đè được bằng **biến môi trường** (`HOST`, `PORT`, `CORS_ORIGINS`, `TRUSTED_PROXY_HEADERS`, `CV_EXTRACTOR`, `CV_TRANSLATOR`, `TRANSLATE_MODEL_DIR`, `TRANSLATE_MODEL_DIR_EN_VI`, `TRANSLATE_MAX_CONCURRENT`, `TRANSLATE_QUEUE_TIMEOUT`, `TRANSLATE_THREADS`, `TRANSLATE_PRELOAD`, `EXTRACT_MAX_CONCURRENT`, `EXTRACT_QUEUE_TIMEOUT`, `EXTRACT_RATE_LIMIT_PER_MIN`, `RATE_LIMIT_PER_MIN`, `MAX_UPLOAD_MB`, `MAX_CV_PAGES`, `MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`, `PREVIEW_CACHE_MAX`, `OCR_ENABLED`, `OCR_LANGS`, `OCR_TIMEOUT`, `OCR_MIN_CONFIDENCE`, `OUTPUT_DIR`, `LOG_DIR`, `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`, `OUTPUT_RETENTION_DAYS`, `RENDER_*`, `COMPANY_CONFIG`, `LOGO_PATH`, `LOGO_HEADER_PATH`, `CHROMIUM_NO_SANDBOX`). Không có `.env` / `python-dotenv`.

## Kiến trúc

Monolith phân tầng, một tiến trình Python, giữ nguyên semaphore điều phối tài nguyên:

- `system/api/` — lớp API mỏng tự viết tay:
  - `server.py`: Starlette app, mount static files `web/dist`, CORS middleware, startup/lifespan dọn dẹp file hết hạn. Tắt hoàn toàn auto-docs (`/docs`, `/openapi.json`).
  - `routes/`: tách endpoint theo nhóm chức năng (`system.py`, `cv.py`, `pdf.py`, `preview.py`, `photo.py`, `common.py`), tổng hợp qua `__init__.py` đúng hợp đồng `docs/api.md`. Gọi `core/pipeline.py`, KHÔNG chứa logic nghiệp vụ. Chuỗi lỗi trả về tiếng Việt viết sẵn.
  - `state.py`: `RunStore` lưu trữ trong bộ nhớ tạm thời (`RunData`) cho các phiên xử lý (ảnh gốc, PDF bytes, photo bytes).
  - Endpoint map (xem `docs/api.md` mục 1–6): health, config, extract (SSE), header-footer, validate, translate, pdf/build, pdf/status, preview/original, preview/pdf, pdf/download, photo/crop, photo/preview, photo/delete.
- `web/` — frontend React + Vite + Tailwind CSS v4:
  - `src/api/client.js`: nguồn gọi API duy nhất của client (không rải `fetch()` trong component).
  - `src/App.jsx`: giữ toàn bộ state phiên (CV, PDF, dirty/đã lưu, dịch) và chia sẻ cho trang qua `Outlet context`; `BrowserRouter` ở `main.jsx`, chỉ có route `/` (mọi đường dẫn khác chuyển về `/`). Backend phục vụ SPA qua `SpaStaticFiles` (`api/server.py`).
  - `src/pages/HomePage.jsx`: cột trái nạp CV (`ExtractionPanel`), đọc xong thì hiện luôn form chỉnh sửa (`ProfileForm`, truyền vào làm `children`) cùng mục cần kiểm tra; cột phải 2 tab (`TABS` ở `constants.js`): Bản PDF, CV gốc. Lưu thành công → dựng lại PDF và tự về tab Bản PDF.
  - `src/components/`: các component giao diện (`Header`, `OriginalCvPreview`, `PdfPanel`, `StatusBar`, `StageScreen`, `Field`).
  - `src/components/profile/`: form chỉnh sửa hồ sơ (`ProfileForm`, `TranslatePanel`, `GeneralInfoEditor`, `PortraitEditor`, `StatsEditor`, `SectionEditors`, `PortraitCropModal`, `parts.jsx`).
  - `src/styles/`: CSS thành phần tách theo nhóm (`base.css`, `panel.css`, `pipeline.css`, `profile.css`), nạp đúng thứ tự trong `src/index.css` dưới `@layer components`. Tailwind v4 theme mapping ở `src/index.css` (`@theme` ánh xạ token từ `tokens.css`).
- `core/pipeline.py` — luồng nghiệp vụ giữ nguyên: `read_cv()` (kiểm tra file → trích xuất → kiểm schema → ảnh chân dung), `clean_cv()` + `validate_structure()` (dọn và chuẩn hoá hồ sơ người dùng vừa sửa; `/api/pdf/build` luôn dựng từ bản này), `make_pdf()` (dựng + checklist), `save_copy()` (ghi PDF + `.json` khi tải), `content_fingerprint()`, `stage_labels()`.
- `core/pdf_status.py` — `compute_status()`: luật khoá/mở nút "Tải PDF" và nhãn trạng thái nằm ở backend. Frontend chỉ hiển thị kết quả, không viết lại luật.
- `services/extraction/` — bộ trích xuất theo luật (`rules/`: `extractor.py` điều phối, `content_base.py`/`content_tables.py`/`content_experience.py`/`content_education.py` dựng nội dung, cùng `ocr.py`, `pdf_text.py`, `personal.py`, `sections.py`, `rulebook.py`, `text_patterns.py`, `dates.py`, `analysis.py`, `translation.py`, `measure.py`) hoặc khung trống nhập tay (`manual.py`). CV ảnh (PNG/JPG) và PDF scan/lỗi font đọc bằng OCR offline `rules/ocr.py` (gọi chương trình `tesseract` cài trong Docker, đọc TSV, tiền xử lý OpenCV/Pillow, ghép thành `Line` rồi dùng chung `pdf_text.layout_page`/`finalize_lines`); không dùng lớp OCR của PyMuPDF (làm mất khoảng trắng sau chữ có dấu). File `.docx` được chuyển sang PDF qua `docx_convert.py` (LibreOffice headless `soffice`) để đi chung luồng đọc, xem trước CV gốc và header/footer.
- `services/portrait.py` — nhận diện khuôn mặt Haar cascade (OpenCV), cắt khung `29:38` (`crop_portrait`, `normalize_portrait`) và trích ảnh chân dung từ PDF/DOCX/ảnh gốc (`extract_photo`).
- `services/pdf/` — chia tách theo trách nhiệm: `render.py` (logo, tên file, dựng HTML → Chromium PDF theo mẫu chuẩn), `header_footer.py` (chế độ chỉ chèn header & footer lên CV gốc: che thông tin liên hệ bằng redaction, chèn Header & Footer Light Human), `render_worker.py` (Chromium Playwright độc lập), `pdf_utils.py` (đo bố cục trang cuối), `labels.py`, `template/` (`template.html`, `header_footer.html`, `template.css`).
- `services/translation/nmt.py` — dịch nội dung hồ sơ vi ↔ en **offline**: `Ct2Engine` (Opus-MT, mỗi mô hình một chiều) ghép bằng `PairEngine` (`TRANSLATE_MODEL_DIR` = vi→en, `TRANSLATE_MODEL_DIR_EN_VI` = en→vi); `Ct2MbartEngine` (VinAI, AGPL) và `Ct2NllbEngine` (NLLB, CC-BY-NC) chỉ để thử nghiệm; `translate_cv(cv, target)`, `supported_targets()` (xem `docs/dich-may-offline.md`); script chuyển mô hình/đo: `system/scripts/`.
- `services/privacy/checks.py` — phát hiện PII + checklist chất lượng PDF.
- `infra/` — `settings.py`, `tokens.py`, `logging_setup.py`, `storage.py`.

## Tên phải đồng bộ giữa các file

- **Hợp đồng API**: `docs/api.md` ↔ `system/api/routes/` ↔ `web/src/api/client.js`.
- **Design tokens**: `system/infra/tokens.py` ↔ `web/src/tokens.css` ↔ `docs/design-system.md`.
- Biến trong `template.html` ↔ kwargs của `render.render_html()`.
- Placeholder `{name}` trong `footer_intro` ↔ `render_worker.footer_html()`.
- Khoá `[text.vi]`/`[text.en]` trong `pdf_labels.toml` ↔ `t.*` trong template và `labels.texts()`.
- Dict checklist `{code, item, ok, detail}` và dict PII `{field, kind, value}`.
- Giới hạn upload 20 MB phải khớp ở `MAX_UPLOAD_MB` và `client_max_body_size` của nginx.

## Ràng buộc

- **Không gọi AI/API ngoài**: không OpenAI, không dịch qua mạng (không deep-translator / Google Translate), toàn bộ dữ liệu CV không rời máy chủ. Dịch máy offline (`/api/cv/translate`) được phép vì chạy cục bộ; đoạn `kind="text"` của `collect_slots` vào dịch máy; thẻ kỹ năng, giá trị số liệu, dòng thông tin, giới tính, tiêu đề mục tra bảng thuật ngữ trước, không có trong bảng và còn ở ngôn ngữ nguồn thì mới dịch máy (`nmt._machine_ok`) để PDF không lẫn hai thứ tiếng; thời gian chỉ đổi "Nay" ↔ "Present"; tên công ty chỉ đổi loại hình doanh nghiệp theo luật cố định `translate_company()` — "Công ty Cổ phần X" ↔ "X Joint Stock Company" — tên riêng X giữ nguyên; họ tên, trường, thông tin liên hệ, tên công cụ kỹ thuật không dịch. Bản dịch chỉ là **bản nháp** (đoạn nào kiểm tra không đạt giữ nguyên bản gốc, ghi vào `model_notes`), người dùng phải đọc lại; không ghi nội dung đoạn dịch vào log. Không được âm thầm tạo PDF lẫn hai thứ tiếng: không dịch được thì giữ ngôn ngữ gốc hoặc hỏi lại người dùng. Mô hình mới phải có giấy phép cho phép dùng thương mại.
- **Bảo vệ quyền riêng tư**: Không bao giờ ghi nội dung CV, họ tên hay tên file gốc vào log hoặc response lỗi. Dùng `mask_filename()` (`pdf#<sha8>`).
- **Ghi log lỗi**: mọi khối `except` phía `system/` phải để lại dấu vết bằng `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` — không nuốt lỗi im lặng, không dùng `log.exception` trần. Hàm này ghi `[MÃ_LỖI#error_id]` vào `app.log` và một dòng JSON vào `data/logs/app_errors.jsonl`; API trả `error_code` + `error_id` trong JSON lỗi (`routes._server_error`, mục 1.3 `docs/api.md`). Không trả `str(e)` cho người dùng; đặt `exc_info=False` khi thông điệp ngoại lệ có thể chứa nội dung CV hoặc tên file (pydantic `ValidationError`, `OSError` có đường dẫn).
- **Giữ nguyên từng điểm ảnh**: PDF xuất ra phải khớp từng điểm ảnh với mẫu mốc SKILL.md.
- **Tiến trình đơn**: App chạy 1 tiến trình duy nhất (Starlette + uvicorn trên 127.0.0.1:8000; container bind 0.0.0.0:8000 nhưng không publish trực tiếp ra ngoài máy chủ).
- Ghim `opencv-python-headless<5` — bản 5.x bỏ Haar cascade dùng để cắt ảnh chân dung.
- Dữ liệu thử nghiệm chỉ dùng dữ liệu giả trong `system/tests/fixtures/fake_candidate.json`.

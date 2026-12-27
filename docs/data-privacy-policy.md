# Chính sách xử lý dữ liệu cá nhân của ứng viên — công cụ "Hồ sơ ứng viên"

> **BẢN NHÁP — CẦN PHÁP CHẾ XÁC NHẬN TRƯỚC KHI ÁP DỤNG.**
> Tài liệu do đội kỹ thuật soạn để mô tả **công cụ đang xử lý dữ liệu thế nào** và gợi ý các điểm cần có theo
> pháp luật Việt Nam. Đây không phải ý kiến pháp lý. Các điểm đánh dấu **[cần xác minh]** phải được pháp chế kiểm tra.

## 1. Căn cứ pháp lý cần đối chiếu [cần xác minh]

- **Luật Bảo vệ dữ liệu cá nhân** (Luật số 91/2025/QH15, hiệu lực từ 01/01/2026) và các văn bản hướng dẫn thi hành.
- **Nghị định 13/2023/NĐ-CP** về bảo vệ dữ liệu cá nhân — cần xác định phần nào còn hiệu lực sau khi Luật có hiệu lực.
- Pháp chế cần xác nhận: văn bản nào đang áp dụng và nghĩa vụ lập hồ sơ đánh giá tác động xử lý dữ liệu.
  Từ 11/2026 công cụ **không còn gửi CV ra dịch vụ bên ngoài** (cả đọc lẫn dịch, xem mục 3), nên không phát sinh việc
  chuyển dữ liệu ra nước ngoài qua công cụ này.

## 2. Dữ liệu nào, đi đâu, giữ bao lâu (theo hành vi hiện tại của công cụ)

| Dữ liệu | Nơi xử lý / lưu | Thời gian giữ | Ghi chú |
|---|---|---|---|
| File CV gốc (có SĐT, email, địa chỉ, ngày sinh, ảnh…) | Bộ nhớ phiên làm việc của app | Đến khi đóng trình duyệt / bấm "Làm mới" / app khởi động lại | Không ghi ra ổ đĩa |
| File CV gốc (nội dung đầy đủ) | Bộ trích xuất chạy **ngay trên máy chủ của app** | Như dòng trên | Không gửi ra dịch vụ bên ngoài (xem mục 3) |
| Hồ sơ PDF + JSON đã xuất (họ tên, năm sinh, quá trình làm việc — **đã bỏ** SĐT/email/địa chỉ/ngày sinh đầy đủ) | `data/output` trên máy chạy app | **Tự xoá sau 30 ngày** (`OUTPUT_RETENTION_DAYS`) | Bản gửi khách hàng |
| Lương mong muốn, ghi chú tuyển dụng | Chỉ hiển thị trong app và tin nhắn tóm tắt nội bộ | Như CV gốc | Không đưa vào PDF |
| Log kỹ thuật | `data/logs` | Xoay vòng ~6 MB | **Không** chứa nội dung CV, họ tên hay tên file (tên file ghi dạng mã băm) |

Biện pháp kỹ thuật đã có: app chỉ mở trên máy chạy (localhost), giới hạn 20 MB/file, chặn xuất PDF khi còn thông tin
liên hệ của ứng viên (quét cả dữ liệu lẫn chính file PDF), Chromium chạy có sandbox, log không chứa dữ liệu cá nhân.

## 3. Không còn chuyển dữ liệu cho bên thứ ba

- Từ 11/2026 công cụ **đã gỡ OpenAI**: CV được đọc bằng bộ trích xuất chạy trên chính máy chủ của app, không gọi
  dịch vụ AI hay API bên ngoài (`services/extraction/`).
- **Dịch Việt ↔ Anh** mặc định dùng dịch máy **offline** (CTranslate2 + EnViT5) chạy ngay trên máy chủ: nội
  dung CV không gửi đi đâu, mô hình chỉ là file nằm trong `data/models/`. Dịch qua AI là thử nghiệm riêng, xem §3b. Họ tên, công ty, trường, thời gian, thông
  tin liên hệ không đưa vào dịch máy; bản dịch chỉ là bản nháp, nhân viên phải đọc lại; log không ghi nội dung đoạn
  dịch (`services/translation/`, `docs/dich-may-offline.md`). (Ngày 25/11/2026 có thử dịch online qua Google Translate
  bằng deep-translator trên máy phát triển với hồ sơ giả; đã gỡ, không triển khai.)
- CV đã gửi tới OpenAI **trước thời điểm này** vẫn chịu điều khoản lưu trữ của OpenAI lúc đó [cần xác minh: thời hạn
  lưu phía OpenAI, có cần yêu cầu xoá không].

## 3a. Thử nghiệm AI hỗ trợ bóc CV (12/2026 — chỉ ở máy phát triển, chưa triển khai lên VPS)

Ngày 21/12/2026 người dùng quyết định **thử** cho AI bên ngoài hỗ trợ bóc CV để đánh giá chất lượng trước khi cân
nhắc đưa lên VPS. Phạm vi và ràng buộc:

- Bộ trích xuất `hybrid` (`services/extraction/ai_assist.py`) **mặc định tắt**; chỉ chạy khi có khoá
  `AI_API_KEY`/`OPENROUTER_API_KEY` (khoá chỉ nằm trong `.env` hoặc biến môi trường, không commit) và đặt
  `CV_EXTRACTOR=hybrid`. Khi đó AI là **bước rà soát cuối** trong quy trình bóc của mọi CV: AI nhận chữ CV đã che và kết
  quả bộ luật, trả "ổn" (không sửa), lệnh sửa nhỏ, hoặc **sắp xếp lại các dòng của một mục có sẵn** (từ 22/12/2026,
người dùng duyệt): AI có thể trỏ số dòng hoặc chép thẳng chữ từ chính mục đó của CV gốc (hoặc chuyển dòng sang từ
mục khác / dòng đầu CV chưa xếp mục có cờ `free` qua `take`, và bỏ mục rỗng bằng `remove`), app kiểm từng từ (chữ
chép lệch nhẹ được nắn về đúng chữ gốc; dòng bị quên trọn được app tự gắn lại theo thứ tự gốc kèm cảnh báo); chỉ được
bỏ dòng toàn ký hiệu. Không đạt thì giữ mục của bộ luật (cả nhóm mục liên quan nếu có `take`). Module
  `ai_assist.py` là chỗ **duy nhất** trong app gửi dữ liệu CV ra ngoài, dùng cho hai việc thử nghiệm: bóc CV (mục này)
  và dịch bằng AI (§3b). VPS vẫn chạy `rules`, dịch offline và không có khoá.
- Dữ liệu gửi đi: **chỉ chữ** đã đọc từ CV và các trường chữ bộ luật đã bóc (cùng mức che), đã che họ tên (`[HỌ TÊN]` — nếu bộ luật không nhận diện được họ tên thì
  **không gửi** ra AI), SĐT/email/link/ngày sinh/năm sinh (`[ĐÃ CHE]`), bỏ dòng địa chỉ phần đầu CV, che địa chỉ nhà viết đủ (số nhà + đường + tỉnh/thành) ở mọi chỗ khác,
  bỏ mọi dòng bộ luật đã lọc là thông tin cá nhân, mục thông tin cá nhân và mục Người tham chiếu. CV rơi về khung nhập
  tay thì không gọi AI. Không gửi ảnh, không gửi file gốc. Quá trình làm việc, học vấn,
  kỹ năng và danh sách chỗ bộ luật nghi sai (cùng mức che) **vẫn được gửi đi** (địa chỉ không có số nhà trong thân bài có thể vẫn còn).
- Nơi nhận (theo `AI_BASE_URL`): đang thử **Cloudflare Workers AI** (`@cf/openai/gpt-oss-120b`, chạy trên hạ tầng
  Cloudflare — bên vốn đã nhận dữ liệu qua Cloudflare Tunnel) [cần xác minh điều khoản dữ liệu của Workers AI]; trước
  đó thử OpenRouter và nhà cung cấp mô hình (`nvidia/nemotron-3.5-super-vl:free`, từng dùng `google/gemma-4-31b-it:free`).
  **Gói `:free` có thể bị nhà cung cấp lưu/ghi log hoặc dùng để huấn luyện** [cần xác minh theo chính sách dữ liệu của
  model trên OpenRouter]. Trước khi dùng với khách thật phải chuyển sang gói có cam kết không lưu dữ liệu (zero data
  retention) và có sự đồng ý của ứng viên cho việc chuyển dữ liệu ra nước ngoài (mục 1, mục 4).
- Dữ liệu thử: CV thật trong thư mục QA ngoài repo, đã che như trên (người dùng đồng ý ngày 21/12/2026).
- Log: dòng `AI_REVIEW` chỉ có con số (ổn hay không, số lệnh áp dụng/bỏ, số mục dựng lại và mã lý do bị bỏ, số token,
  thời gian) và mã lỗi
  `AI_ASSIST_FAILED`; **không** ghi prompt hay câu trả lời của AI.
- AI không tự viết nội dung mới; mọi chữ AI đưa vào phải có trong CV gốc. Các thao tác AI được làm:
  - `set`: thay một trường bằng chữ có trong CV gốc. Không được bỏ từ phủ định ("không", "chưa", "no", "not"...) và
    không được bỏ quá một từ của chữ cũ, trừ khi các từ đó vẫn còn ở trường bên cạnh (vd tách "Ngành, Trường" thành
    ngành + trường);
  - `join`: nối các dòng liền nhau của cùng một câu; `move`: chuyển một dòng sang trường đang trống (kể cả dòng thông tin
    không nhãn của một công việc);
  - `rebuild`: sắp xếp lại các dòng của một mục có sẵn như mô tả ở trên (gồm cả thẻ kỹ năng), kể cả chuyển dòng giữa các mục (`take`) và bỏ
    mục đã hết dòng (`remove`); dòng bị quên được gắn lại, chỉ dòng toàn ký hiệu được bỏ.

  App kiểm từng lệnh, lệnh sai bị bỏ riêng (vd thay bằng từ khác, lấy công ty/chức danh/thời gian của công việc khác, hoặc chép tên công ty vào ô chức danh). Họ tên/liên hệ/ảnh luôn do bộ luật lấy; mục AI đã sửa có nhãn "Cần xem" và
  ghi chú "AI đã sửa N chỗ — đối chiếu CV gốc", nhân viên duyệt trước khi xuất PDF.


## 3b. Thử nghiệm dịch bằng AI (12/2026 — chỉ ở máy phát triển, chưa triển khai lên VPS)

- Bật bằng `TRANSLATE_ENGINE=ai` (mặc định `mt` = dịch máy offline). Dùng cùng dịch vụ và cùng cổng gọi với §3a
  (`services/extraction/ai_assist.call_model`, cấu hình `AI_*`).
- Chỉ gửi các đoạn bảng thuật ngữ không dịch được (gạch đầu dòng, đoạn văn, chức danh...). Không gửi họ tên ứng viên, tên
  người tham chiếu, thông tin liên hệ, thời gian, tên trường (chức danh và công ty của người tham chiếu vẫn có thể được
  gửi); trong đoạn được gửi, họ tên ứng viên và SĐT/email/link/ngày
  sinh được thay bằng chỗ giữ `[[n]]` trước khi gửi và chỉ được trả lại trên máy chủ. Bản dịch làm mất chỗ giữ thì giữ bản gốc.
- Log chỉ ghi số đoạn, số ký tự, thời gian và số token; không ghi đoạn gửi đi hay bản dịch nhận về.
- AI lỗi thì dịch bằng EnViT5 offline; không có EnViT5 thì báo lỗi và hồ sơ giữ nguyên ngôn ngữ gốc.
- Bật trên VPS cần được duyệt riêng.

## 4. Sự đồng ý của ứng viên [cần xác minh]

Trước khi Light Human xử lý CV bằng công cụ này, ứng viên cần được thông báo và đồng ý. Mẫu gợi ý (đưa vào email
nhận CV / form ứng tuyển):

> Bằng việc gửi CV, tôi đồng ý để Light Human xử lý thông tin cá nhân trong CV nhằm mục đích giới thiệu tôi tới
> khách hàng tuyển dụng, bao gồm: (1) đọc và chuẩn hoá CV bằng công cụ nội bộ của Light Human (không gửi CV cho
> bên thứ ba); (2) lập hồ sơ giới thiệu **không chứa** số điện thoại, email, địa chỉ, ngày sinh
> đầy đủ của tôi để gửi khách hàng; (3) lưu hồ sơ giới thiệu tối đa 30 ngày. Tôi có quyền yêu cầu xem, sửa, xoá dữ
> liệu hoặc rút lại sự đồng ý bằng cách liên hệ info@lighthuman.vn.

Yêu cầu khi lấy đồng ý: rõ ràng, cụ thể, tự nguyện, lưu lại được bằng chứng; ứng viên rút đồng ý thì phải ngừng xử lý.

## 5. Quyền của ứng viên và cách đáp ứng

| Yêu cầu | Cách làm với công cụ hiện tại |
|---|---|
| Xem / sửa dữ liệu | Hồ sơ PDF + file `.json` cùng tên trong `data/output` |
| Xoá dữ liệu | Xoá file PDF và `.json` của ứng viên trong `data/output` (hoặc chờ tự xoá 30 ngày); log không chứa dữ liệu cá nhân |
| Rút đồng ý | Ngừng làm hồ sơ; xoá PDF đã xuất; nếu đã gửi khách hàng thì thông báo theo quy trình của công ty |

## 6. Việc cần quyết định

1. Pháp chế xác nhận văn bản áp dụng và nghĩa vụ hồ sơ đánh giá tác động xử lý dữ liệu.
2. Duyệt mẫu đồng ý ở mục 4 và nơi lấy đồng ý.
3. Dữ liệu đã gửi OpenAI trước 11/2026: có cần yêu cầu OpenAI xoá không?
4. Thời hạn lưu PDF: giữ 30 ngày hay đổi số khác.
5. Ai được dùng công cụ (xem đề xuất đăng nhập trong `docs/proposals.md`).

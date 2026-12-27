# SPEC: Đọc lại chữ từng dòng bằng VietOCR (CV ảnh / PDF scan)

Trạng thái: đang thử trên nhánh `test/cv-image-processing` (chưa lên `main`, chưa deploy VPS) · Ngày: 11/12/2026
Tiếp nối: [ocr-cv-anh-thiet-ke.md](ocr-cv-anh-thiet-ke.md) (R7: lỗi font tròn, Tesseract không sửa được).

## 1. Vấn đề

Với font tròn kiểu Quicksand, Tesseract đọc sai chữ và số mà vẫn báo độ tin cậy cao:

| Kiểu lỗi | Ví dụ |
|---|---|
| "a" một nét đọc thành o, d, g | Quỏn, cóc, cdo, Canvg |
| "y" đọc thành "u" | chuuên, tụ |
| "3" đọc thành "5" | GPA 5.59, T5/2026 |

Đã thử phóng ảnh, đổi `--psm`, đổi sang model `tessdata_best`, làm đậm/mảnh nét chữ: không cách nào sửa ổn định.

## 2. Giải pháp

Tesseract giữ vai trò tìm bố cục và vị trí dòng/từ (phần này đang đúng). Sau đó **VietOCR** (`vgg_transformer`, mô hình chuyên chữ tiếng Việt) đọc lại chữ trong từng đoạn dòng và thay chữ của Tesseract theo luật an toàn ở mục 3.

Cách chạy, không cần torch trên máy chủ:
- Phần CNN của VietOCR chạy bằng onnxruntime (`cnn.onnx`, khoảng 80 MB).
- Phần transformer viết lại bằng numpy (`transformer.npz`, trọng số float16, khoảng 35 MB). Bộ giải mã có bộ nhớ đệm khoá/giá trị và giải mã nhiều dòng cùng lúc; phần đệm được che (mask) nên kết quả **giống hệt** bản torch gốc (đã đối chiếu 50/50 dòng).
- Model tạo một lần trên máy dev bằng `backend/scripts/convert_vietocr.py` (cần torch + vietocr, chỉ ở bước này) và đặt ở `data/models/vietocr/`. Thư mục `data/` không commit.

Tốc độ đo trên CV mẫu (50 dòng), container giới hạn 2 CPU:

| Cách chạy | Thời gian |
|---|---|
| torch nguyên bản | 85 giây |
| torch, đặt 2 luồng | 20 giây |
| **onnxruntime + numpy, giải mã theo lô** | **khoảng 10 giây** |

Giấy phép:
- Mã nguồn VietOCR: Apache-2.0.
- File trọng số `vgg_transformer.pth` do tác giả phát hành: tài liệu không ghi giấy phép riêng. **Phải xác nhận trước khi dùng thật** (quy định giấy phép model trong CLAUDE.md).
- onnxruntime: MIT.

## 3. Luật thay chữ (an toàn trước)

Đơn vị xử lý là một **đoạn**: các từ liền nhau trong một dòng Tesseract. Đoạn được ngăn bởi khoảng trống lớn (`TAB_GAP`) hoặc dấu "•", và bị cắt ở ranh giới từ khi dài quá 20 lần chiều cao chữ (`MAX_RATIO`). Lý do cắt: VietOCR ép ảnh về cao 32, rộng tối đa 512 điểm ảnh; dòng dài bị nén dẹp thì đọc cụt hoặc sai ("Backend" thành "Backe", "môi" thành "mỗi"). Dấu "•" giữ nguyên. Với mỗi đoạn:

1. **Giữ chữ Tesseract** khi đoạn có thông tin liên hệ: "@", "http", "www." hoặc chuỗi từ 8 chữ số. Bước xoá thông tin liên hệ dựa vào các dấu hiệu này, mà VietOCR từng đọc mất "@" của email.
2. **Giữ chữ Tesseract** khi VietOCR trả rỗng, hoặc hai bản quá khác nhau: độ giống sau khi bỏ dấu và hạ chữ thường < 0.5. Trường hợp này thường là hình vẽ hoặc biểu tượng bị đọc nhầm thành chữ.
3. Hai bản đọc được **căn theo từ** (difflib trên chữ đã bỏ dấu). Cặp từ khớp 1-1 thì lấy chữ VietOCR, giữ toạ độ từng từ. Riêng các trường hợp sau giữ theo Tesseract:
   - từ không có chữ/số ("|", "-", "&"), vì VietOCR hay đọc "|" thành "[" hoặc "I";
   - từ chỉ khác chữ hoa/thường ("Giỏi" so với "giỏi");
   - ký tự ngoặc kép bị VietOCR đọc thành "?" hoặc "'";
   - cùng chữ khi bỏ dấu nhưng VietOCR ít dấu hoặc ít ký hiệu hơn ("nghỉ" thành "nghi", "(QLNS)." thành "(QLNS)");
   - độ dài lệch quá 2 chữ (`MAX_LEN_DIFF`), nghi chèn/mất chữ ("yêu" thành "thuyêu").
4. **Khối lệch số từ** (Tesseract dính/tách từ khác VietOCR) chỉ được thay, gộp thành một từ có khung bao chung, khi độ giống ≥ 0.75 (`MIN_BLOCK_SIMILARITY`) và giữ nguyên các ký hiệu ("Quỏn lú kênhTiktok" thành "Quản lý kênh Tiktok"; "TP_Budget" không thành "TP Budget"). Từ thừa/thiếu còn lại giữ Tesseract ("Ngắn hạn" không thành "Ngắn").
5. Hết hạn thời gian OCR của trang (`OCR_TIMEOUT`) thì dừng đọc lại, các đoạn còn lại giữ chữ Tesseract.

Phạm vi áp dụng:
- Chỉ áp dụng cho bước dựng hồ sơ (`read_lines_ocr`).
- Chế độ "giữ CV gốc + header/footer" (`read_words_exact`) vẫn dùng Tesseract, vì cần toạ độ từng từ để che thông tin liên hệ.

Cấu hình:
- `OCR_LINE_MODEL_DIR`: thư mục model, mặc định `data/models/vietocr`.
- `OCR_LINE_MODEL=0`: tắt tính năng.
- Thiếu model, hoặc không có onnxruntime: tự tắt; app chạy như trước, chỉ dùng Tesseract.

## 4. Tiêu chí chấp nhận

- **AC1:** CV mẫu đọc đúng các chữ hiện đang sai:
  - Quản, các, kỹ, chuyên, nâng cao, tỷ lệ tương tác;
  - Đại học, Digital, Canva, Chat GPT, Quay;
  - LIÊN HỆ, KHÁNH HUYỀN.
- **AC2:** CV mẫu đọc đúng số: GPA 3.59, 3 fanpage, T3/2026.
- **AC3:**
  - Bố cục giữ như bản trước: 2 công việc, 5 mục, đủ họ tên và chức danh.
  - Email vẫn bị phát hiện và xoá.
  - Dấu "|" giữa dòng không bị đổi thành "[".
- **AC4:**
  - Ảnh thanh bên tối, ảnh một cột, ảnh chụp nghiêng: số mục, số công việc, họ tên không kém trước.
  - PDF có chữ: đầu ra không đổi (không đi qua OCR).
- **AC5:**
  - Unit test cho luật thay chữ: dùng bộ đọc giả, không cần file model.
  - Unit test cho việc tự tắt khi thiếu model.
  - `ruff check` sạch; toàn bộ test qua.
- **AC6:** Thời gian đọc thêm của CV mẫu ≤ 15 giây trong container giới hạn 2 CPU.

## 5. Kết quả (container 2 CPU, 4 ảnh CV thật để ngoài repo)

| Ảnh | Tắt VietOCR | Bật | Ghi chú |
|---|---|---|---|
| CV mẫu (2 cột, font tròn) | ~2 s | ~12 s | AC1, AC2 đạt; còn "sắn" (sẵn), "Chuyển ngành" (Chuyên) |
| Thanh bên tối, 2 cột | ~2 s | ~10–18 s | khác 1 chữ rác ("3#" thành "3t") |
| Một cột, font chân | ~3 s | ~16 s | sửa: hệ thống, để, chuyển, phần, danh, duyệt, dõi, 11/2025; không còn lỗi lùi |
| Một cột, chụp nghiêng | ~2 s | ~17 s | như trên |

- Lần thử đầu (chưa cắt đoạn dài, gộp cả đoạn khi lệch số từ) làm hỏng ảnh một cột: "môi" thành "mỗi", "Backend" thành "Backe", mất từ, chèn từ. Hai luật cắt đoạn và căn theo từ ở mục 3 sửa các lỗi này.
- Số mục, số công việc, họ tên của cả 4 ảnh không kém trước (AC3, AC4). E2E qua API: checklist 5/5.
- AC6: thêm khoảng 10–16 s một trang; ảnh nhiều chữ có thể vượt 15 s một chút.
- Cấu hình bắt buộc: `OPENBLAS_NUM_THREADS=1` (Dockerfile). Không đặt thì numpy mở 12 luồng trên 2 CPU, cả bài chạy 131 s và quá hạn OCR.
- Giấy phép: mã VietOCR Apache-2.0, onnxruntime MIT; **trọng số `vgg_transformer` chưa ghi giấy phép**, cần xác nhận với tác giả trước khi dùng thật.

## 6. Bổ sung sau khi thử CV tiếng Anh (ảnh chụp của một CV tiếng Anh thật)

- **Trang tiếng Anh không đọc lại bằng VietOCR.** Đó là trang có tỉ lệ từ có dấu < `ENGLISH_MAX_VI_RATIO`, đã được Tesseract đọc lại bằng mô hình "eng". Trên trang tiếng Anh, VietOCR làm dính từ ("of goods" thành "ofgoods", "DEVELOPER AT" thành "DEVELOPERAT"), làm sai công việc và học vấn, và chậm 7 s thành 26 s. Khi không đọc lại, kết quả giống hệt bản chỉ dùng Tesseract.
- **Giữ lượt đọc lại bằng mô hình tiếng Anh của Tesseract.** Bỏ lượt này thì địa chỉ nhà không bị phát hiện và xoá, mất chữ "I", "time" thành "tỉme".
- Không gửi cho VietOCR các đoạn thông tin liên hệ và các đoạn không có chữ/số. Luật ở mục 3 đã giữ Tesseract cho các đoạn này, nên đọc chỉ tốn thời gian. Đoạn chỉ có số vẫn đọc lại, vì font tròn hay đọc nhầm số ("3" thành "5").
- Nạp mô hình lỗi không bị nhớ (`_load` chỉ nhớ lần nạp thành công). Một lỗi thoáng qua, ví dụ máy tạm thiếu bộ nhớ, không tắt VietOCR tới khi khởi động lại app.

# SPEC — Đọc CV dạng ảnh (JPG/PNG) có bố cục thiết kế

Trạng thái: đã cài đặt, chờ duyệt · Nhánh: `test/cv-image-processing` · Ngày: 11/12/2026

## 1. Bối cảnh

Nhân viên tải lên CV dạng ảnh JPG thiết kế (Canva) và nhận được bản PDF sai:
- không đọc được mục "Mục tiêu nghề nghiệp" và "Kinh nghiệm làm việc";
- họ tên và chức danh bị lệch;
- nhiều chữ bị sai.

Bố cục mẫu:
- 2 cột: thanh bên trái nền be, cột phải nền trắng;
- font tròn kiểu Quicksand;
- họ tên in hoa cỡ lớn ngắt 2 dòng, chức danh in hoa ngắt 2 dòng;
- tiêu đề mục ngắt 2 dòng ("MỤC TIÊU" / "NGHỀ NGHIỆP");
- tên vị trí của từng công việc nằm trên dải nền tối chữ trắng (banner);
- dấu đầu dòng là chấm tròn đặc.

CV thật chỉ nằm ngoài repo. Mọi test dùng dữ liệu tổng hợp (quy định trong CLAUDE.md).

## 2. Hiện trạng đo được (trước khi sửa)

| Chỉ số | Kết quả |
|---|---|
| OCR | 1 trang, 50 dòng, 2 cột, độ tin cậy 88% |
| Họ tên | chỉ lấy dòng 1 (2/4 từ); dòng 2 của họ tên bị lấy làm chức danh |
| Chức danh | mất (2 dòng in hoa ngay dưới họ tên) |
| Mục tiêu nghề nghiệp | mục `summary` rỗng; nội dung rơi vào mục lạ "NGHỀ NGHIỆP" dạng gạch đầu dòng |
| Kinh nghiệm | **0 công việc**; cả mục thành danh sách gạch đầu dòng |
| Học vấn | thiếu chữ ("Tốt nghiệp\tGiỏi" thay vì "Tốt nghiệp loại Giỏi") |
| Kỹ năng | tách sai thẻ ("… sử", "dụng cơ bản Ps") |

## 3. Nguyên nhân gốc

| Mã | Nguyên nhân | Vị trí code |
|---|---|---|
| R1 | Họ tên in hoa ngắt 2 dòng. OCR đo cỡ chữ 2 dòng lệch nhau (36.8 so với 31.2, do dấu tiếng Việt làm cao hộp chữ) nên vượt ngưỡng ghép `±1.5`. Dòng 1 thắng; dòng 2 thành chức danh; chức danh thật bị bỏ. | `structure/personal.find_name_and_title` |
| R2 | Tiêu đề ngắt 2 dòng không được ghép: nửa đầu "MỤC TIÊU" tự khớp bảng tiêu đề, mà hàm ghép chỉ chạy khi nửa đầu KHÔNG khớp. Cỡ chữ OCR lệch (17.1 so với 19.1) cũng vượt ngưỡng `±0.5`. | `structure/sections._join_split_headings` |
| R3 | Banner nền tối chữ trắng (khoảng 2.6% diện tích trang) nhỏ hơn ngưỡng mảng tối `PANEL_MIN_AREA = 4%` nên không được đảo màu → Tesseract không đọc tên vị trí. | `ocr/tesseract._dark_panels` |
| R4 | Từ đọc bù (`--psm 7`) được lưu thành dòng riêng. `_drop_overlapping_lines` thấy dòng đó nằm trong khung dòng chính nên **bỏ**, kéo theo từ đọc đúng (vd "loại", conf 93). Còn từ conf thấp của dòng chính thì đã bị xoá trước đó → chữ biến mất, khoảng trống thành `\t` làm vỡ câu và vỡ tách thẻ. | `ocr/tesseract._ocr_with_recovery`, `ocr/tesseract._drop_overlapping_lines` |
| R5 | Tesseract hoàn toàn không trả về dấu chấm tròn đầu dòng ở cột phải → dòng mô tả bị nối vào dòng "Công ty \| T11/2024 - T3/2026" thành một ý hơn 30 từ, không còn là mốc công việc → 0 công việc. | `ocr` (thiếu bước nhận dấu đầu dòng theo hình) |
| R6 | Font tròn: chữ "nay" ở cuối khoảng thời gian bị đọc thành "ngụ" → "T6/2025 - nay" không còn là khoảng thời gian. | `ocr/tesseract.clean_words` |
| R7 | Font tròn: "3"→"5", "a"→"o/ó/d", "y"→"u" với độ tin cậy cao (>90%). | giới hạn của mô hình Tesseract |
| R8 | *(phát hiện khi sửa)* `_mask_icons` xoá nhầm từ ngắn có dấu chồng ("về"): khối mực gần vuông, cao hơn chữ bên phải nên bị coi là biểu tượng đầu dòng → chữ mất, câu vỡ bởi `\t`. | `ocr/tesseract._mask_icons` |
| R9 | *(phát hiện khi sửa)* Sau khi đọc được banner: dòng chức danh **căn giữa** thụt vào hơn dòng "Công ty \| thời gian" nên không được nhận là phần đầu công việc → công việc 2 thành "vị trí con" của công việc 1. Mép banner còn bị đọc thành "\|" đầu/cuối dòng. | `content/experience.build_experience`, `ocr/tesseract.clean_words` |

Các thử nghiệm cho R7 (đều không cải thiện ổn định):
- phóng ảnh ×1.5 và ×2;
- `--psm 3`, `--psm 6`, `--psm 11`;
- mô hình `tessdata_best` (đúng 5/33 từ khó, so với 6/33 của bản fast);
- làm đậm/mảnh nét, nhị phân hoá, ảnh gốc chưa tiền xử lý.

## 4. Thay đổi (phạm vi)

| Mã | Thay đổi | Sửa cho |
|---|---|---|
| F1 | `_dark_panels` nhận thêm **dải banner**: khối tối dạng thanh ngang (rộng ≥ 4 lần cao, rộng ≥ 25% trang), diện tích ≥ 0.4% trang, có chữ sáng bên trong (2–40% điểm ảnh sáng). Thanh tiến độ kỹ năng đặc (không có chữ sáng) không bị nhận. | R3 |
| F2 | Từ đọc bù được **gắn vào dòng chính** mà nó nằm cùng hàng (chồng dọc ≥ 50% và cách khung dòng ≤ 3 lần cao chữ), xếp theo toạ độ x. Từ không thuộc dòng nào giữ dòng riêng như cũ. | R4 |
| F3 | **Nhận dấu đầu dòng theo hình**: chấm đặc gần tròn, cao 20–55% chữ, nằm sát bên trái từ đầu dòng, giữa vùng trống. Gắn ký hiệu "•" vào đầu dòng đó nếu Tesseract chưa đọc ra. | R5 |
| F4 | `clean_words`: "ngụ", "ngu", "nau", "noy", "nqy", "ndy", "nòy", "nơy" đứng ngay sau "ngày + dấu gạch" → sửa thành "nay". Chỉ sửa trong ngữ cảnh khoảng thời gian. | R6 |
| F5 | `_join_split_headings`: cho ghép cả khi nửa đầu đã khớp nhưng nửa sau là dòng in hoa ngắn không tự khớp, đứng ngay dưới, và cụm ghép cũng khớp bảng tiêu đề. Ngưỡng cỡ chữ khi cả hai nửa in hoa: `max(0.5, 15% cỡ chữ)`. | R2 |
| F6 | `find_name_and_title`: ghép họ tên 2 dòng in hoa khi lệch cỡ chữ ≤ 20%, nhưng chỉ khi mỗi dòng ≤ 3 từ, dòng 2 ≤ 2 từ, dòng 2 không chứa từ chỉ vị trí/chức danh. Tránh ghép "NGUYỄN VĂN A" với "KẾ TOÁN TRƯỞNG". | R1 |

| F7 | `_mask_icons`: khối có chữ sát bên trái (trong `ICON_NEIGHBOR` lần cao) không phải biểu tượng đầu dòng → giữ. | R8 |
| F8 | Dòng chức danh căn giữa thẳng tâm với dòng mốc thời gian (`_centered_on`) được nhận làm phần đầu công việc dù thụt vào. `clean_words` bỏ "\|" đứng đầu/cuối dòng ("\|" giữa dòng vẫn giữ). | R9 |

Đã thử và bỏ: đánh dấu chữ trong banner là "in đậm". Cách này làm `_companyish` coi chức danh là tên công ty (đảo công ty/vị trí), nên thay bằng F8.

**Ngoài phạm vi.** R7 không sửa bằng luật được, vì không có ngữ cảnh để biết "5" là "3", và không được dùng AI hay API ngoài. Cách xử lý: nhân viên rà soát trong form, đối chiếu với tab "CV gốc".

## 5. Tiêu chí chấp nhận

Trên CV mẫu (đo bằng script ngoài repo, không ghi nội dung CV vào log hay commit):

- **AC1:** họ tên đủ 4 từ; chức danh = "Content Marketing Freelancer".
- **AC2:** có mục `summary` chứa cả mục tiêu ngắn hạn và dài hạn; không còn mục lạ "NGHỀ NGHIỆP".
- **AC3:** mục kinh nghiệm có **2 công việc**:
  - công việc 1: thời gian `T6/2025 – Nay`, vị trí "Content Marketing";
  - công việc 2: thời gian `T11/2024 – T…/2026`, vị trí "Video editor freelance";
  - mỗi công việc có ≥ 3 gạch đầu dòng.
- **AC4:** học vấn chứa "loại Giỏi" (không còn `\t` giữa câu).

Trên toàn bộ:

- **AC5:** mỗi thay đổi F1–F6 có unit test dữ liệu tổng hợp, gồm cả ca **không được** kích hoạt:
  - thanh kỹ năng đặc không phải banner;
  - dấu "." cuối câu không phải dấu đầu dòng;
  - "ngụ" không sau ngày thì giữ nguyên;
  - tên + chức danh in hoa không bị ghép.
- **AC6:** `ruff check` sạch; `pytest -m "not slow"` và test chậm (Chromium) đều qua; `docker compose up -d --build` chạy, `/health` OK.
- **AC7:** chạy lại các CV ảnh và PDF ảnh khác (bố cục khác: một cột, thanh bên tối, ảnh chụp nghiêng). Số công việc, mục và họ tên không kém hơn trước khi sửa.

## 6. Kết quả

CV mẫu (ảnh JPG, 2 cột, banner):

| | Trước | Sau |
|---|---|---|
| Họ tên / chức danh | 2/4 từ, sai chức danh | 4/4 từ, "Content Marketing Freelancer" |
| Mục | 6 (có mục lạ, mục tiêu rỗng) | 5 đúng loại: mục tiêu, kinh nghiệm, học vấn, kỹ năng, liên hệ |
| Kinh nghiệm | 0 công việc | 2 công việc; công ty, vị trí, thời gian đúng; 4 + 4 ý |
| Mục tiêu nghề nghiệp | rỗng | 2 ý (ngắn hạn, dài hạn), không còn `\t` |
| Học vấn | "Tốt nghiệp\tGiỏi" | "Tốt nghiệp loại Giỏi" |

Còn sai do R7, ngoài phạm vi: "5.59", "T5/2026", "Quỏn", "credtive"…

Bố cục khác:
- ảnh thanh bên tối có ảnh chân dung, ảnh một cột có bảng nhãn, ảnh chụp nghiêng 2.5°: không kém trước; bản nghiêng nhận thêm đúng dòng vị trí;
- 2 PDF có chữ: đầu ra **giống hệt** trước khi sửa.

Test:
- 10 unit test mới trong `tests/test_ocr_image_cv.py`; 9 test fail trên code cũ, test còn lại là ca "không được ghép";
- toàn bộ 88 test qua; `ruff check` sạch.

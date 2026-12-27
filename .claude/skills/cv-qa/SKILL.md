---
name: cv-qa
description: Vòng QA bóc CV FillCV theo Google Sheet "Danh sách CV Kiểm thử (Test)" - lấy CV "chưa test", chạy qua giao diện, soát lỗi, sửa rulebook/extractor, kiểm thử lại, đánh dấu "test thành công". Dùng khi người dùng gõ /cv-qa hoặc nhờ chạy quy trình test CV theo sheet.
---

# Quy trình QA bóc CV

Chạy trong phiên chính (subagent không gọi được subagent khác). Làm lần lượt TỪNG CV một, không song song, vì cv-fixer sửa chung một bộ luật.

## Nguồn

- Sheet: id lấy từ biến môi trường `CV_QA_SHEET_ID` hoặc từ memory/người dùng (không ghi id vào repo vì repo public), tab `Sheet1`. Tiêu đề ở dòng 9, dữ liệu từ dòng 10.
- Cột B = vị trí ứng tuyển, C = `=HYPERLINK("<link Drive>","Xem CV")`, D = trạng thái (`chưa test` / `test thành công`).
- Đọc `Sheet1!B10:D` bằng Google Sheets `get_values`. Cột C chỉ trả chữ "Xem CV": lấy link qua `get_spreadsheet` (dữ liệu ô có `hyperlink`/công thức) hoặc hỏi người dùng. Id file Drive nằm trong `/d/<id>/` hoặc `id=<id>`.
- Sửa trạng thái bằng `update_values` (range `Sheet1!D<dòng>`, values `[["test thành công"]]`).
- Đối số `/cv-qa <dòng> [<dòng> ...]`: chỉ chạy đúng các dòng người dùng chỉ định (mỗi đợt khoảng 5 CV). KHÔNG tự quét mọi dòng `chưa test`; không có đối số thì hỏi người dùng muốn chạy dòng nào.
- Nếu Google Sheets connector không dùng được: đọc bằng CSV export (`/export?format=csv&gid=0`), ghi bằng Playwright (Name Box `#t-name-box` → `D<dòng>` → gõ `test thành công` → Enter), rồi kiểm lại qua CSV.

## Spec-driven khi cần cấu trúc mới

Trước khi tạo file `.py` mới, file/bảng rules mới hay folder mới (kể cả hỗ trợ setup), hoặc khi sắp thêm một nhánh đặc biệt nữa vào hàm đã nhiều nhánh (`assign_head`, `_split_head`, `_find_anchors`, ...): DỪNG, viết spec ngắn cho người dùng duyệt:
vấn đề (dòng CV nào), vì sao không sửa gọn ở chỗ có sẵn, file/hàm sẽ tạo, input/output, test, code cũ nào được thay thế/gỡ. Chỉ làm sau khi được duyệt. Sửa nhỏ (thêm từ khoá TOML, chỉnh một điều kiện) thì làm thẳng.

## Trước khi bắt đầu

1. `curl -s http://127.0.0.1/health` phải ok. Nếu Docker chưa chạy: khởi động `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`, đợi `docker info`, rồi `docker compose up -d --build` từ gốc repo.
2. Nếu chưa có `%LOCALAPPDATA%/fillcv-qa/fingerprint_baseline.json`: từ `backend/` chạy `PYTHONIOENCODING=utf-8 PYTHONPATH=. python -B -m scripts.cv_qa.fingerprint save`.

## Với mỗi dòng `chưa test`

1. Tải CV ra NGOÀI repo: `Q="$LOCALAPPDATA/fillcv-qa/<dòng>"; mkdir -p "$Q"; curl -sL -o "$Q/cv.bin" "https://drive.google.com/uc?export=download&id=<id>"`, dùng `file` để biết loại rồi đổi tên thành `cv.pdf` / `cv.jpg` / `cv.png` / `cv.docx`. Không mở nội dung CV trong hội thoại ngoài ảnh xem trước.
2. Gọi agent `cv-inspector` với: file CV, vị trí (cột B), thư mục `$Q/run1`.
3. Nếu kết luận `SẠCH` → bước 6.
4. Gọi agent `cv-fixer` với `findings.md` vừa có. Sau đó gọi lại `cv-inspector` với `$Q/run<N+1>`.
5. Lặp bước 4 tối đa 3 vòng. Còn lỗi nặng/vừa sau 3 vòng: giữ `chưa test`, ghi lại lỗi còn lại cho người dùng, sang dòng kế.
6. Đánh dấu xong ở cột D (xem mục Nguồn). Chỉ làm khi inspector kết luận `SẠCH`.
7. Giữ file CV trong `$Q` đến hết đợt (fingerprint dùng làm kho hồi quy); xoá các thư mục `run*` (ảnh CV thật) sau khi xong dòng.

## Kết thúc đợt

- Báo người dùng bảng: dòng, vị trí, số vòng, trạng thái, lỗi còn lại (không ghi tên ứng viên).
- Chạy lại `ruff check` và `python -B -m pytest -q -W error::ResourceWarning` lần cuối.
- Không commit, không push, không deploy nếu người dùng chưa yêu cầu.
- Hỏi người dùng có muốn xoá `%LOCALAPPDATA%/fillcv-qa/` (chứa CV thật) không.

## Riêng tư

Không đưa CV thật, ảnh, tên ứng viên vào repo, commit, log, hay tin nhắn. Báo cáo chỉ trích đoạn ngắn để chỉ lỗi.

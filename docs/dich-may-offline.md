# Dịch máy offline (vi ↔ en)

> **Cập nhật 22/12/2026: AI là bộ dịch chính khi bật thử, EnViT5 là dịch máy duy nhất, đã bỏ Opus-MT.**
> - `TRANSLATE_ENGINE=mt` (mặc định, VPS): dịch bằng EnViT5 (`T5Engine`) như mô tả bên dưới.
> - `TRANSLATE_ENGINE=ai` (chỉ máy local): `AiEngine` gửi các đoạn cần dịch qua `ai_assist.call_model` (cấu hình `AI_*`),
>   mỗi lần tối đa `AI_CHUNK_CHARS` ký tự, dạng JSON `{"số": "đoạn"}`. Họ tên ứng viên và liên hệ thay bằng `[[n]]` trước
>   khi gửi, trả lại sau; mất chỗ giữ hoặc AI bỏ sót đoạn thì đoạn đó giữ bản gốc. Bảng thuật ngữ và mọi bước kiểm tra
>   (số liệu, độ dài, thương hiệu, tên trường) áp dụng y như dịch máy. AI lỗi (mạng, hết hạn mức, sai khuôn) thì dịch bằng
>   EnViT5; không có EnViT5 thì báo lỗi, hồ sơ giữ nguyên ngôn ngữ gốc. Chính sách dữ liệu: `docs/data-privacy-policy.md` §3b.
> - Opus-MT (`Ct2Engine`, `PairEngine`, `TRANSLATE_MODEL_DIR`, `TRANSLATE_MODEL_DIR_EN_VI`) đã gỡ khỏi code. Các mục
>   "Cập nhật" cũ bên dưới giữ lại làm lịch sử đo đạc.

> **Cập nhật 11/12/2026 (nhánh `test/cv-image-processing`): ưu tiên EnViT5.** App dùng
> [VietAI/envit5-translation](https://huggingface.co/VietAI/envit5-translation) (T5-base, giấy phép OpenRAIL, một mô hình dịch
> cả hai chiều) khi có thư mục `TRANSLATE_T5_MODEL_DIR` (mặc định `data/models/envit5`, tạo bằng
> `python scripts/convert_opus_mt.py --preset envit5`, cần `transformers<5`). Thiếu thư mục thì dùng cặp Opus-MT như cũ;
> đặt `TRANSLATE_T5_MODEL_DIR=off` để buộc dùng Opus-MT.
>
> Đo trên một CV tiếng Anh thật (44 đoạn, container 2 CPU): EnViT5 dịch Anh → Việt đúng nghĩa gần như mọi gạch đầu dòng,
> trong khi Opus-MT en-vi dịch sai hẳn nghĩa ("Solve production issues" thành "Đang có tiến triển", "FOOTWEAR DEVELOPER" thành
> "Lâu lắm rồi"). Cả CV dịch trong 2 giây, RAM khoảng 0,5 GB, mô hình int8 khoảng 265 MB.
>
> Xử lý riêng cho EnViT5 (`T5Engine` trong `nmt.py`):
> - Luôn dịch **từng câu**. Đưa cả đoạn nhiều câu thì mô hình hay bỏ mất câu đầu. Câu dính nhau do thiếu dấu cách
>   ("environments.With") cũng được tách.
> - Câu **IN HOA** đổi sang Hoa Đầu Từ trước khi dịch. Để nguyên IN HOA thì dịch sai nghĩa.
> - Bỏ tiền tố ngôn ngữ ("vi:", "en:") trong kết quả, và bỏ chữ "Hãy" mô hình tự thêm vào câu mệnh lệnh của CV.
> - Cụm rất ngắn (chức danh, thẻ kỹ năng) vẫn có lúc sai ("Payroll Department Staff" thành "Biên chế Vụ"), nên đã thêm
>   vào bảng thuật ngữ (`config/translation_glossary.toml`). Bảng này được tra trước dịch máy.
>
> Giấy phép: mô hình OpenRAIL cho dùng thương mại, kèm danh sách mục đích bị cấm (dịch CV không thuộc các mục đó). Dữ liệu
> huấn luyện còn chỗ chưa rõ: MTet ghi CC BY 4.0 ở kho gốc nhưng CC BY-NC-SA 4.0 ở một bản chép; PhoMT ghi "cho nghiên cứu
> hoặc giáo dục". **Cần công ty xác nhận** trước khi đưa lên production.
>
> Tên dự án: mục DỰ ÁN dựng như kinh nghiệm nên tên dự án nằm ở trường `company`. Trước đây trường này luôn được coi là tên
> công ty (không dịch). Nay trong mục có tiêu đề khớp `headings.projects`, tên dự án được dịch như chữ thường (loại `project`).
> Tên song ngữ "Hệ thống thi trực tuyến (Online Exam System)" lấy luôn vế đã đúng ngôn ngữ đích, trừ khi vế đó là tên hay
> danh sách công nghệ ("(ReactJS)", "(Spring Boot, MySQL)").
>
> Số viết thành chữ: EnViT5 hay viết "3 năm" thành "three years", "tháng 2" thành "February", "1 năm" thành "a year".
> Trước đây bước kiểm tra số liệu loại các bản dịch này, nên đoạn đó giữ tiếng Việt và PDF lẫn hai thứ tiếng. Nay bản tiếng
> Anh được phép thiếu chữ số nếu có từ thay đúng số ấy, và "three" được đổi lại thành "3" khi bản gốc có số 3. Số thừa
> hoặc số bị đổi giá trị vẫn không đạt.
>
> Tên đơn vị kiểu mô tả: tên không có loại hình doanh nghiệp, còn chữ tiếng Việt và có thương hiệu viết HOA ("Hệ thống cho
> thuê phòng GOHOME") được dịch máy thành "GOHOME Suite Rental System". Bản dịch phải giữ nguyên thương hiệu, nếu không thì
> giữ tên gốc. Tên riêng thuần Việt ("Nhà hàng Hương Sen") vẫn giữ nguyên.
>
> Viết lại câu trước khi đưa vào EnViT5 (chỉ chữ đưa vào mô hình, chữ hiển thị giữ nguyên):
>
> - "em" tự xưng đổi thành "tôi", không thì mô hình dịch thành "he";
> - "kỳ 1" đổi thành "học kỳ 1", "năm nhất" đổi thành "năm thứ nhất", không thì mất ý học kỳ.
>
> - chữ viết tắt ngành y "BV", "BVĐK", "PKĐK", "TBYT" viết đầy đủ ("BV Da Liễu" từng ra "Dermacentor Hospital");
> - câu mở đầu "Mong muốn…" thêm chủ ngữ "Tôi" (không thì ra "The enterprise wishes…");
> - câu tiếng Việt viết IN HOA hoặc Hoa Đầu Mọi Từ đổi về viết thường kiểu câu, giữ chữ viết tắt ("KPI", "GOHOME").
>   "Cử Nhân Kinh Doanh Xuất Bản Phẩm" từng ra "BASES OF PROBABILITY"; bản dịch của cụm ngắn như vậy được viết Hoa
>   Đầu Từ lại.
>
> Không đưa vào mô hình: thang điểm cuối đoạn "(3/5)" (từng ra "May 3") và mốc thời gian đầu đoạn
> "03/2023 - 05/2026, …" (từng ra "March 2023"); hai phần này giữ nguyên chữ gốc. Câu ngắn dịch chung lô với câu dài
> có lúc ra chữ HOA vô nghĩa ("FIFTY-FIRST-YEARS"); câu như vậy được dịch lại riêng.
>
> Bản dịch thì: bỏ "- " mô hình tự thêm ở đầu câu, gộp "First - year" thành "First-year". Chức danh ghép
> "A - B" được dịch từng vế.
>
> Tiêu đề mục cụ thể ("CHỨNG CHỈ", "Khóa học", "Bằng cấp") tra bảng `[section_title_pairs]` trong `config/pdf_labels.toml`
> trước tên chuẩn của nhóm, nên không còn bị đổi thành "EDUCATION".
>
> Còn lại: tên ngành trong văn bằng chỉ đổi phần loại bằng ("BA in Business Administration" thành "Cử nhân Business
> Administration"); bản dịch vẫn là bản nháp, cần người duyệt.

> **Cập nhật 25/11/2026:** dịch **hai chiều, hoàn toàn offline** bằng cặp Opus-MT chạy trên máy chủ:
> `data/models/opus-mt-vi-en` (Việt → Anh, CC-BY 4.0, `TRANSLATE_MODEL_DIR`) và `data/models/opus-mt-en-vi` (Anh → Việt,
> Apache-2.0, `TRANSLATE_MODEL_DIR_EN_VI`; tạo bằng `python scripts/convert_opus_mt.py --preset opus-en-vi`). Thiếu
> mô hình en-vi thì chỉ dịch được Việt → Anh (`/api/config` → `translation.targets`).
> Đổi ngôn ngữ ở cột **Bản PDF**: khác ngôn ngữ CV gốc thì dịch, quay lại ngôn ngữ gốc thì khôi phục bản trước khi dịch;
> không dịch được thì hệ thống hỏi lại, không tự tạo bản lẫn hai thứ tiếng.
> **Không dùng:** dịch online (deep-translator / Google Translate — gửi CV ra ngoài, bị chặn `TooManyRequests` khi thử);
> **NLLB-200** (`facebook/nllb-200-distilled-600M`, giấy phép **CC-BY-NC 4.0: cấm thương mại**, kiểm tra trên HuggingFace
> ngày 25/11/2026). VinAI vi2en (AGPL-3.0) vẫn chờ duyệt giấy phép.

Tính năng "Dịch sang tiếng Anh" ở trang Chỉnh sửa nội dung (`/edit`) dùng **dịch máy chạy ngay trên máy chủ**:
CTranslate2 (bộ chạy mô hình, CPU, int8) + EnViT5 (một mô hình, dịch cả hai chiều). CV không gửi ra ngoài, không cần internet khi chạy.

Code: `backend/services/translation/nmt.py`, endpoint `POST /api/cv/translate` (xem [api.md](api.md) mục 3.2).

## Cách hoạt động

1. Nhân viên bấm **Dịch sang tiếng Anh** ở trang `/edit` (nút chỉ hiện khi máy chủ đã cài mô hình).
2. Máy chủ dọn hồ sơ, rồi với từng đoạn chữ tự do:
   - đoạn không có dấu tiếng Việt → bỏ qua (đã là tiếng Anh hoặc gõ không dấu);
   - thuật ngữ có trong bảng cố định (`config/pdf_labels.toml`, bằng cấp) → tra bảng;
   - còn lại → dịch máy, sau đó **kiểm tra**: không rỗng, độ dài hợp lý, **số liệu giữ nguyên**. Không đạt → giữ tiếng Việt.
3. Kết quả thay vào form. Ngôn ngữ xuất PDF tự chuyển sang English; ô "Tôi đã đọc và duyệt toàn bộ hồ sơ" bị bỏ đánh dấu
   (vì `model_notes.self_created` có thêm dòng "Dịch máy ... cần đọc lại").
4. Nhân viên đọc, sửa, bấm **Lưu & cập nhật PDF**. Muốn bỏ bản dịch: **Về bản đọc ban đầu**.

**Tên công ty** chỉ đổi loại hình doanh nghiệp theo luật cố định (`translate_company`): "CÔNG TY CỔ PHẦN MISA" → "MISA JOINT STOCK COMPANY", "Công ty TNHH X" → "X Co., Ltd." và ngược lại; tên riêng giữ nguyên.
**Không đưa vào dịch máy:** họ tên, tên công ty, tên trường, người tham chiếu (tên/công ty), thời gian, thông tin liên hệ (email, đường link, số điện thoại), tên công cụ/viết tắt kỹ thuật ("Excel", "MS Office", "SQL").
**Tên trường** không bao giờ dịch máy: chỉ đổi sang tên tiếng Anh **chính thức** trong bảng `[schools]` của `config/translation_glossary.toml` ("ĐẠI HỌC KINH TẾ TP. HCM" → "UNIVERSITY OF ECONOMICS HO CHI MINH CITY"; nhận cả "Trường ĐH …", "TPHCM", "Thành phố Hồ Chí Minh"). Trường chưa có trong bảng giữ nguyên tên tiếng Việt — muốn thêm trường thì thêm một dòng tên chính thức (lấy từ website của trường, không tự dịch).
**Nhãn "Nhãn: nội dung"** có trong bảng thuật ngữ được dịch riêng và giữ in đậm, chỉ phần nội dung đưa vào dịch máy; phần nội dung không dịch được thì trả lại nguyên dòng gốc (không để nhãn tiếng Anh + nội dung tiếng Việt).
**Tra bảng thuật ngữ trước, không có mới dịch máy** (`config/translation_glossary.toml` + `pdf_labels.toml`; luật ở `nmt._machine_ok`): giới tính, nhãn và giá trị dòng thông tin ("Mong muốn"), giá trị ô số liệu, thẻ kỹ năng, tiêu đề mục. Đoạn không có trong bảng mà vẫn ở ngôn ngữ nguồn thì đưa vào dịch máy để PDF không lẫn hai thứ tiếng. Dòng thông tin "a · b" và tiêu đề ghép "A & B" được xét từng vế. Chiều Anh → Việt: thẻ 1 từ giữ nguyên (mô hình en-vi dịch sai từ đơn lẻ). Nhãn ô số liệu (câu ngắn) được dịch máy.
Dấu định dạng `**đậm**`, `*nghiêng*`, `++gạch chân++` được bỏ trước khi đưa vào dịch máy (`strip_marks`), nên đoạn đã dịch máy mất định dạng (mô hình làm hỏng các ký hiệu này).

Bản dịch máy chỉ là **bản nháp**. Quy tắc riêng tư giữ nguyên: log không ghi nội dung đoạn dịch, báo cáo chỉ có đường dẫn trường + lý do.

## Cài đặt trên máy chủ

Thư viện `ctranslate2` và `sentencepiece` đã nằm trong `backend/requirements.txt` (có sẵn trong image Docker).
**Mô hình không nằm trong image**, đặt ở `data/models/envit5/` (thư mục `data/` không commit, đã mount vào container):

```
data/models/envit5/
  model.bin  spiece.model  (+ config.json, shared_vocabulary...)
```

Tạo mô hình (một lần, trên máy dev; cần thêm `transformers<5` và `torch`, **không** cần trên máy chủ). Nếu máy dev chặn
DLL của `torch`/`ctranslate2` (chính sách Application Control của Windows), chạy lệnh này trong container Linux
(`docker run --rm -v "<repo>:/work" -w /work/system python:3.13-slim ...`):

```powershell
cd backend
python -m pip install "transformers<5" torch
python scripts/convert_opus_mt.py                    # EnViT5: data/models/envit5 (int8, ~265 MB)
```

App chỉ nhận thư mục có `model.bin` + `spiece.model` (EnViT5). Đổi chỗ đặt mô hình bằng `TRANSLATE_T5_MODEL_DIR` (mặc định
`data/models/envit5`; `off` = không dùng dịch máy). Các preset khác của script (`opus`, `vinai`...) chỉ để đo so sánh, app không nạp.

Rồi chép thư mục `envit5` lên VPS vào `/opt/fillcv-lighthuman/data/models/` và khởi động lại container:

```bash
scp -r data/models/envit5 root@<IP-VPS>:/opt/fillcv-lighthuman/data/models/
chown -R 1000:1000 /opt/fillcv-lighthuman/data/models     # appuser của container
docker compose restart app
```

Kiểm tra: `GET /api/config` có `"translation": {"available": true, ...}`. Tắt hẳn: đặt `CV_TRANSLATOR=none`.

Mô hình được **nạp sẵn ở nền ngay khi app khởi động** (lần dịch đầu không phải chờ nạp 15-45 giây, tránh Cloudflare Tunnel cắt kết nối ở 100 giây); đặt `TRANSLATE_PRELOAD=0` để tắt (tiết kiệm ~0,5 GB RAM). Khi đang dịch, giao diện hiện thanh tiến độ + số giây đã chờ.

Biến môi trường: `CV_TRANSLATOR`, `TRANSLATE_ENGINE`, `TRANSLATE_PRELOAD`, `TRANSLATE_T5_MODEL_DIR`, `TRANSLATE_MAX_CONCURRENT` (mặc định 1), `TRANSLATE_QUEUE_TIMEOUT`,
`TRANSLATE_THREADS` (mặc định 2, chừa CPU cho Chromium) — bảng đầy đủ ở [README](../README.md).

## Kết quả thử nghiệm (23/11/2026 — lịch sử, trước khi chuyển sang EnViT5)

Đo bằng chính code của app trong container Linux Python 3.13, giới hạn **2 CPU / 3 GB RAM, 2 luồng dịch** (mô phỏng VPS),
trên 2 hồ sơ **giả** (khoảng 70 đoạn chữ mỗi hồ sơ). Chất lượng do người viết code đọc, **chưa phải đánh giá của nhân viên**.

| | Opus-MT `vi-en` | VinAI `vi2en-v2` |
|---|---|---|
| Thời gian dịch một CV | 0,8 giây | 3,5 giây (lần nạp mô hình đầu: ~15 giây) |
| RAM tăng thêm | ~180 MB | ~700 MB |
| Dung lượng mô hình (int8) | 75 MB | 414 MB |
| Đoạn bị loại bởi bước kiểm tra | 2/68 | 0/68 |
| Chất lượng đọc thử | **Kém**: khoảng 1/3 đoạn dùng được, nhiều câu sai nghĩa ("Cử nhân Kế toán" → "Organize Accounting", "hạch toán" → "fusion", "Excel" → "OSL"), từng đổi "800 tỷ đồng" thành "$800 billion" | **Tốt**: gần hết đoạn dùng được; lỗi còn lại nhỏ ("Quản lý tài chính" → "Financial management services") |
| Giấy phép | CC-BY 4.0 | **AGPL-3.0** (theo thông tin trên trang mô hình) |

Kết luận tạm thời: **Opus-MT không đủ chất lượng** cho hồ sơ gửi khách; **VinAI đủ nhanh, đủ nhẹ và dịch tốt**, nhưng cần
**duyệt giấy phép AGPL-3.0** (và điều khoản bộ dữ liệu PhoMT, chưa kiểm tra) trước khi dùng thật.

Hai lỗi đã gặp và sửa trong quá trình thử (ghi lại để khỏi lặp lại):

- Opus-MT: câu đầu vào **bắt buộc** có `</s>` cuối câu, thiếu thì dịch lặp từ đến hết độ dài tối đa (sai và chậm gấp 30 lần).
- Bước kiểm tra số liệu không bắt được lỗi đổi tiền tệ (chữ số vẫn đúng) nên đã thêm kiểm tra riêng (đồng ↔ ngoại tệ).

Dịch máy dù tốt vẫn có thể sai nghĩa mà qua được mọi kiểm tra tự động: **luôn cần người đọc lại**.

## Đánh giá chất lượng trước khi dùng rộng

Script `backend/scripts/benchmark_translation.py` đo thời gian, RAM và xuất bảng đối chiếu để người đọc chấm
(dùng ngay / sửa nhẹ / dịch lại):

```powershell
cd backend
$env:PYTHONPATH='.'
python scripts/benchmark_translation.py data/benchmark/*.json --dump data/benchmark/review.tsv
```

CV thật chỉ để trong `data/` (không commit). Ngưỡng đề xuất để duyệt dùng chính thức:

- ít nhất 80% đoạn ở mức "dùng ngay" hoặc "sửa nhẹ";
- không có lỗi nào làm sai số hoặc ngày;
- dịch cả CV dưới 15 giây trên cấu hình giống VPS (4 vCPU);
- RAM tăng thêm dưới 1 GB.

## Giấy phép

- EnViT5 (VietAI): OpenRAIL; dữ liệu huấn luyện MTet/PhoMT cần xác nhận (xem đầu tài liệu).
- Opus-MT (không còn dùng): CC-BY 4.0 (cần ghi công Helsinki-NLP).
- VinAI Translate (chỉ từng đo thử, huấn luyện trên PhoMT): **AGPL-3.0** theo thông tin trên trang mô hình HuggingFace. AGPL có điều khoản về
  cung cấp mã nguồn cho người dùng truy cập qua mạng; áp dụng thế nào cho một công cụ nội bộ chạy mô hình này, và điều khoản
  của bộ dữ liệu PhoMT, cần **người có chuyên môn pháp lý duyệt** trước khi dùng thật. Chưa có kết luận trong tài liệu này.

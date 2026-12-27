# Hướng dẫn triển khai VPS & Kiểm tra Cloudflare Access — FillCV Light Human

Tài liệu này hướng dẫn đưa ứng dụng **FillCV Light Human** lên VPS Ubuntu theo kiến trúc bảo mật nhiều lớp (`Cloudflare Access → Cloudflare Tunnel → Nginx (127.0.0.1:80) → Starlette App`), kèm quy trình kiểm tra Cloudflare Access, sao lưu, cập nhật và xử lý sự cố.

---

## 1. Cấu hình VPS tối thiểu đề xuất (từ số đo thực tế)

Số đo thực tế trên container đang chạy (`docker stats`):
- `fillcv-nginx`: **~11 MiB** RAM khi chạy.
- `fillcv-lighthuman` (API + dịch máy preload, số đo cũ với Opus-MT; EnViT5 thêm khoảng 0,5 GB): **~255 MiB** RAM khi rảnh.
- Khi có 2 lượt dựng PDF đồng thời (`RENDER_MAX_CONCURRENT=2`): mỗi tiến trình Chromium tốn **~300–400 MB RAM** (tổng ~600–800 MB).
- `RunStore` giới hạn mặc định `RUN_STORE_MAX_MB=512`, kèm Tesseract OCR (~150–250 MB khi đọc ảnh/scan).
- Tổng đỉnh RAM lúc tải cao: **~1.5–2.2 GB** cho app + OS + `cloudflared`.

| Mức | Hệ điều hành | CPU / RAM / Swap | Ổ đĩa | Ghi chú |
|---|---|---|---|---|
| **Tối thiểu** | Ubuntu 24.04 LTS (KVM) | 2 vCPU · 4 GB RAM · 2 GB Swap | 40 GB SSD | Đủ cho 1–5 nhân viên dùng đồng thời (`mem_limit: 3g`) |
| **Khuyến nghị** | Ubuntu 24.04 LTS (KVM) | 4 vCPU · 8 GB RAM · 2 GB Swap | 60+ GB SSD | Thoải mái khi vừa dịch máy, OCR và dựng PDF nhiều người |

---

## 2. Chuẩn bị VPS, Firewall & Docker

Đăng nhập vào VPS bằng SSH key (không dùng mật khẩu):

```bash
# 1. Cập nhật hệ thống & cài công cụ bảo mật cơ bản
apt-get update && apt-get -y upgrade
apt-get -y install ufw fail2ban ca-certificates curl git

# 2. Firewall: CHỈ mở cổng SSH (22). Không mở 80/443/8000 khi dùng Cloudflare Tunnel
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw --force enable
systemctl enable --now fail2ban

# 3. Tạo Swap 2 GB (chống OOM khi nhiều người dựng PDF cùng lúc)
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf && sysctl -p /etc/sysctl.d/99-swappiness.conf

# 4. Cài Docker Engine & Docker Compose plugin từ kho chính thức
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
apt-get update && apt-get -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
```

---

## 3. Clone repo, đặt biến môi trường & copy mô hình dịch

```bash
cd /opt
git clone --branch main https://github.com/Lebao1234/FillCV-LightHuman.git fillcv-lighthuman
cd /opt/fillcv-lighthuman
```

### 3.1. Copy mô hình dịch máy offline (`data/models/`)
Dịch máy chỉ dùng **EnViT5** (`data/models/envit5`, Opus-MT đã bỏ từ 12/2026), **không** đưa `data/models/` lên git. Chép từ máy dev sang VPS bằng `scp`:

```powershell
# Chạy trên máy Windows (PowerShell)
scp -r E:\FillCV-LightHuman\data\models\envit5 root@<IP-VPS>:/opt/fillcv-lighthuman/data/models/
```

Thư mục mô hình phải có đủ `model.bin`, `spiece.model`. VPS giữ `TRANSLATE_ENGINE` mặc định (`mt`); dịch qua AI chỉ bật khi được duyệt riêng. Tương tự, không đặt `CV_EXTRACTOR` hay các biến `AI_*` trên VPS (kể cả trong `.env` cạnh `docker-compose.yml`): bỏ trống thì compose dùng `rules`. Nếu thiếu, app vẫn chạy bình thường nhưng nút dịch trên giao diện sẽ ẩn.

### 3.2. Cấu hình biến môi trường qua `docker-compose.override.yml`
Dự án **không đọc file `.env`**. Tạo file `docker-compose.override.yml` ngay trên VPS (không commit):

```bash
cat > /opt/fillcv-lighthuman/docker-compose.override.yml <<'EOF'
services:
  app:
    mem_limit: 3g
    environment:
      - CORS_ORIGINS=https://cv.lighthuman.vn
      - TRUSTED_PROXY_HEADERS=1
      - OUTPUT_RETENTION_DAYS=30
      - RUN_TTL_MINUTES=120
      - RUN_STORE_MAX_MB=512
      - EXTRACT_RATE_LIMIT_PER_MIN=15
      - RATE_LIMIT_PER_MIN=30
EOF
echo "docker-compose.override.yml" >> /opt/fillcv-lighthuman/.git/info/exclude
```

### 3.3. Cấp quyền volume cho `appuser` (UID 1000) & khởi chạy
Container chạy bằng non-root user `appuser` (`uid=1000`). **Bắt buộc** cấp quyền ghi cho `data/output` và `data/logs` trước hoặc ngay sau khi tạo thư mục:

```bash
mkdir -p /opt/fillcv-lighthuman/data/output /opt/fillcv-lighthuman/data/logs /opt/fillcv-lighthuman/data/models
chown -R 1000:1000 /opt/fillcv-lighthuman/data/output /opt/fillcv-lighthuman/data/logs
chmod 750 /opt/fillcv-lighthuman/data/output /opt/fillcv-lighthuman/data/logs

cd /opt/fillcv-lighthuman
docker compose up -d --build
docker compose ps
```

---

## 4. Bật HTTPS & Cloudflare Tunnel + Cloudflare Access

Kiến trúc chuẩn của dự án dùng **Cloudflare Tunnel** (`cloudflared`) kết nối đi ra từ VPS tới `http://127.0.0.1:80` (nginx), kèm **Cloudflare Access** bắt buộc đăng nhập OTP / email công ty trước khi request chạm vào VPS.

1. Trên **Cloudflare Dashboard**: thêm domain → bật **SSL/TLS → Edge Certificates → Always Use HTTPS** và **Minimum TLS Version = 1.2**.
2. Vào **Cloudflare Zero Trust (`one.dash.cloudflare.com`) → Networks → Tunnels → Create a tunnel (Cloudflared)**:
   - Tạo **Published application route / Public hostname**: ví dụ `cv.lighthuman.vn` → Service: `http://127.0.0.1:80`.
   - Copy tunnel token.
3. Tạo **Access Application** (xem mục 5 ngay dưới) **trước khi** bật `cloudflared` trên VPS.
4. Cài `cloudflared` trên VPS:

```bash
curl -fsSL -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
dpkg -i /tmp/cloudflared.deb && rm /tmp/cloudflared.deb

install -d -m 700 /etc/cloudflared
read -rs -p "Dan tunnel token: " T && printf '%s' "$T" > /etc/cloudflared/tunnel-token && unset T && echo
chmod 600 /etc/cloudflared/tunnel-token

cat > /etc/systemd/system/cloudflared.service <<'EOF'
[Unit]
Description=Cloudflare Tunnel - FillCV
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=notify
ExecStart=/usr/bin/cloudflared --no-autoupdate tunnel run --token-file /etc/cloudflared/tunnel-token
Restart=on-failure
RestartSec=5s
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cloudflared
```

> [!IMPORTANT]
> Nếu không dùng Cloudflare mà mở cổng `80`/`443` trực tiếp trên VPS: **bắt buộc** bật `auth_basic` trong `nginx/conf.d/fillcv.conf`, mount `nginx/.htpasswd` trong `docker-compose.yml`, cài chứng chỉ TLS (Let's Encrypt) cho port `443`, và mở cổng `80`/`443` trong `ufw`. Tuyệt đối không mở cổng `8000` ra ngoài.

---

## 5. Hướng dẫn kiểm tra Cloudflare Access (quan trọng)

Rất nhiều lỗi lộ app nội bộ xảy ra vì cấu hình sai **Application domain**, **Policy** hoặc quên tắt tunnel cũ ở máy dev. Hãy kiểm tra lần lượt đủ **5 bước** sau:

### Bước 1 — Kiểm tra cấu hình trên Dashboard Zero Trust (`one.dash.cloudflare.com`)
Vào **Access controls → Applications →** chọn ứng dụng FillCV:
1. **Application domain / Public Hostname:** phải **trùng khớp chính xác** với domain trỏ vào Tunnel (ví dụ `cv.lighthuman.vn`), để trống Path (hoặc `/*`) để bảo vệ toàn bộ site kể cả `/api/*`.
   - *Sai hay gặp:* đặt path là `/login` hoặc gõ sai subdomain → người lạ vào thẳng `/api/config` hoặc `/` mà không qua Access.
2. **Policies (chỉ cho phép từng email bạn duyệt):** kiểm tra có duy nhất policy **Action = Allow** cấu hình đúng như sau:
   - **Include rule:** chọn **Emails** → nhập **chính xác từng địa chỉ email** được bạn cấp quyền (vd `nhanvien1@lighthuman.vn`, `nhanvien2@gmail.com`).
   - **Không** dùng `Emails ending in` (nếu bạn muốn kiểm soát từng người chứ không mở cho cả tên miền) và **tuyệt đối không** dùng `Everyone` hay policy `Bypass` cho `/` hoặc `/api/*`.
3. **Login methods (bắt buộc qua mã OTP):**
   - Trong tab **Login methods** (hoặc **Settings → Authentication → Login methods**): **chỉ bật `One-time PIN`**, tắt các phương thức khác (như Google/Microsoft SSO) nếu bạn muốn mọi lượt vào đều phải nhận mã OTP gửi về email.
   - Cơ chế hoạt động của Cloudflare Access khi chỉ bật `One-time PIN` + whitelist `Emails`: khi người lạ nhập email **không** có trong danh sách `Emails`, Cloudflare **không gửi mã OTP** và chặn ngay ở màn hình Access (không bao giờ tới được trang FillCV).
4. **Settings / Cookie:** bật `HttpOnly` và `SameSite=Lax` (mặc định của Cloudflare Access).
5. **Cách thêm/thu hồi quyền truy cập sau này:** vào **Access controls → Policies →** sửa danh sách `Emails` rồi **Save** (áp dụng tức thì sau vài giây, không cần động tới VPS). Nếu cần đá phiên đang đăng nhập của một người vừa bị xóa quyền, bấm **Revoke existing tokens** trên trang Application.

### Bước 2 — Kiểm tra chặn truy cập chưa đăng nhập bằng `curl`
Chạy từ máy ngoài (không phải VPS):

```bash
# 1. Trang chủ phải chuyển hướng (302) tới trang đăng nhập *.cloudflareaccess.com
curl -I https://cv.lighthuman.vn/
# Kết quả đúng: HTTP/2 302  |  location: https://<team>.cloudflareaccess.com/cdn-cgi/access/login/...

# 2. API nội bộ cũng PHẢI bị chặn (302 hoặc 401/403), KHÔNG ĐƯỢC trả 200 OK
curl -i https://cv.lighthuman.vn/api/config
curl -i https://cv.lighthuman.vn/health
```

> [!CAUTION]
> Nếu `curl -i https://cv.lighthuman.vn/api/config` trả về `HTTP/2 200` kèm JSON cấu hình → **Cloudflare Access CHƯA bảo vệ đúng domain/path đó**. Phải kiểm tra lại Application Domain và xóa ngay rule Bypass nếu có!

### Bước 3 — Kiểm tra bằng trình duyệt ẩn danh (Incognito)
1. **Thử với email CHƯA được bạn cấp quyền** (kể cả email công ty chưa thêm vào danh sách `Emails` hoặc email `@gmail.com` lạ): nhập ở màn hình One-time PIN → Cloudflare **không gửi mã OTP** về email đó và không thể vượt qua màn hình Access.
2. **Thử với email ĐÃ được bạn thêm vào danh sách `Emails`:** nhập email → nhận mã OTP 6 số gửi về hộp thư → nhập mã OTP hợp lệ → mới tới được giao diện FillCV.
3. **Kiểm tra cookie phiên:** mở DevTools (`F12`) → **Application → Cookies → `https://cv.lighthuman.vn`** → phải thấy cookie `CF_Authorization`.

### Bước 4 — Kiểm tra không lọt cổng trực tiếp trên VPS & không trùng Tunnel cũ
```bash
# Trên máy khác, kiểm tra IP VPS không mở cổng web nào ngoài SSH (22)
nc -zv <IP-VPS> 80     # Phải timeout / refused
nc -zv <IP-VPS> 443    # Phải timeout / refused
nc -zv <IP-VPS> 8000   # Phải timeout / refused

# Trên Cloudflare Zero Trust → Networks → Tunnels:
# Kiểm tra chỉ có DUY NHẤT connector của VPS đang Healthy (không còn connector máy Windows cũ chạy song song!)
```

### Bước 5 — Kiểm tra Access Logs trên Cloudflare
Vào **Zero Trust → Logs → Access**:
- Thực hiện đăng nhập thành công bằng email nhân viên và 1 lần thử bằng email `@gmail.com`.
- Trong **Access Logs**, phải thấy bản ghi `Allowed` cho email công ty và `Blocked` (hoặc không cấp token) cho email lạ, kèm đúng IP người dùng.
- Kiểm tra trên VPS xem nginx có nhận đúng IP thật không:
  ```bash
  docker logs --since 10m fillcv-nginx
  ```

---

## 6. Kiểm tra sau deploy (Smoke test)

Chạy ngay trên VPS sau khi container `fillcv-lighthuman` đạt trạng thái `healthy`:

```bash
cd /opt/fillcv-lighthuman

# 1. Kiểm tra container và tài nguyên
docker compose ps
docker stats --no-stream fillcv-lighthuman fillcv-nginx

# 2. Kiểm tra /health chi tiết
curl -fsS http://127.0.0.1/health
# Kỳ vọng: {"status":"ok","checks":{"output_writable":true,"logs_writable":true,"playwright_ready":true,"ocr_ready":true,"translation_ready":true}}

# 3. Kiểm tra luồng dựng & tải PDF bằng dữ liệu giả (fake_candidate.json)
python3 - <<'EOF'
import json, urllib.request
cv = json.loads(open("backend/tests/fixtures/fake_candidate.json", encoding="utf-8").read())
req = urllib.request.Request(
    "http://127.0.0.1/api/pdf/build",
    data=json.dumps({"cv": cv, "project": "SmokeTest", "position": "Ke toan truong", "lang": "vi"}).encode(),
    headers={"Content-Type": "application/json"},
)
res = json.loads(urllib.request.urlopen(req, timeout=60).read().decode())
print("Run ID:", res["run_id"], "| File:", res["filename"], "| Checklist OK:", all(c["ok"] for c in res["checklist"]))
pdf = urllib.request.urlopen(f"http://127.0.0.1/api/pdf/download/{res['run_id']}?save_copy=false").read()
assert pdf.startswith(b"%PDF-"), "PDF không hợp lệ"
print("PDF bytes:", len(pdf))
EOF
```

---

## 7. Sao lưu, giám sát & quy trình cập nhật / rollback

### 7.1. Lịch sao lưu (Backup)
Dữ liệu cần sao lưu gồm: `data/output/` (PDF + JSON đã xuất trong 30 ngày), `backend/config/` (thông tin công ty, từ khóa, từ điển), `backend/assets/` (logo). Thiết lập cron chạy lúc `02:00` mỗi ngày (`crontab -e`):

```cron
0 2 * * * tar -czf /var/backups/fillcv-$(date +\%F).tar.gz -C /opt/fillcv-lighthuman data/output backend/config backend/assets && find /var/backups -name "fillcv-*.tar.gz" -mtime +14 -delete
```

### 7.2. Giám sát cơ bản
- **Uptime:** tạo monitor gọi `https://cv.lighthuman.vn/health` (hoặc script cron nội bộ trên VPS gọi `curl -fsS http://127.0.0.1/health`) mỗi 1–5 phút.
- **Ổ đĩa:** kiểm tra `df -h` và dung lượng `data/` (`du -sh /opt/fillcv-lighthuman/data/*`). Log Docker đã được giới hạn `10m × 3` trong `docker-compose.yml`; log app xoay vòng `1 MB × 5` tại `data/logs/`.

### 7.3. Quy trình cập nhật & Rollback
```bash
cd /opt/fillcv-lighthuman

# Lưu mã commit hiện tại trước khi kéo code mới (để rollback nếu lỗi)
git rev-parse --short HEAD > /tmp/fillcv_prev_commit

git pull origin main
docker compose up -d --build
curl -fsS http://127.0.0.1/health

# Nếu sau cập nhật gặp sự cố -> Rollback về commit cũ:
# git checkout "$(cat /tmp/fillcv_prev_commit)" && docker compose up -d --build
```

---

## 8. Xử lý sự cố thường gặp

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| Container `fillcv-lighthuman` liên tục restart hoặc `/health` báo `output_writable: false` | `data/output` hoặc `data/logs` trên VPS đang thuộc quyền `root` thay vì `appuser` (UID 1000) | Chạy `chown -R 1000:1000 /opt/fillcv-lighthuman/data/output /opt/fillcv-lighthuman/data/logs` rồi `docker compose restart app`. |
| Chromium dựng PDF bị timeout / sập (`RENDER_WORKER_FAILED`) | Thiếu RAM hoặc `shm_size` nhỏ khi dựng nhiều bản song song | Kiểm tra `free -h` và `docker stats`; đảm bảo có Swap 2 GB, giữ `shm_size: 512m`, hạ `RENDER_MAX_CONCURRENT=1` trong `docker-compose.override.yml`. |
| Tiến trình đọc CV (SSE) bị đứt giữa chừng | Proxy/nginx bật buffering hoặc timeout ngắn hơn thời gian OCR | Kiểm tra `proxy_buffering off;` trong `nginx/conf.d/fillcv.conf` và `proxy_read_timeout 300s;` (đã cấu hình sẵn); trên Cloudflare kiểm tra giới hạn timeout 100s đối với trang OCR quá nặng (giảm `MAX_CV_PAGES`). |
| Vào domain không thấy hỏi đăng nhập Cloudflare Access | Sai Application Domain, có policy Bypass, hoặc tunnel cũ ở máy dev vẫn bật | Rà lại đủ 5 bước ở **Mục 5**; tắt `cloudflared` trên máy dev cũ nếu từng cài thử. |
| Báo `502 Bad Gateway` qua domain | Container `app` hoặc `nginx` đang khởi động lại, hoặc `cloudflared` trỏ nhầm cổng | Chạy `docker compose ps` và `curl -i http://127.0.0.1/health` trên VPS; đảm bảo Tunnel trỏ về `http://127.0.0.1:80`. |
| Ổ đĩa VPS đầy dần | Tích lũy Docker image cũ hoặc bật `OUTPUT_RETENTION_DAYS=0` | Chạy `docker image prune -f` và kiểm tra `du -sh /opt/fillcv-lighthuman/data/*`; giữ `OUTPUT_RETENTION_DAYS=30`. |


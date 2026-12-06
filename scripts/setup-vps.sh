#!/usr/bin/env bash
# ==============================================================================
# Script setup VPS FillCV Light Human - Chạy MỘT LẦN trên VPS Vinahost
# IP: 103.126.161.83 | Domain: toolsfillcv.id.vn
# ==============================================================================
# Cách dùng:
#   1. Copy file này lên VPS: scp scripts/setup-vps.sh root@103.126.161.83:/tmp/
#   2. SSH vào VPS: ssh root@103.126.161.83
#   3. Chạy: bash /tmp/setup-vps.sh
# ==============================================================================

set -euo pipefail

# --- CẤU HÌNH ---
REPO_URL="https://github.com/Lebao1234/FillCV-LightHuman.git"
REPO_BRANCH="main"
APP_DIR="/opt/fillcv-lighthuman"
MODEL_DIRS=("opus-mt-vi-en" "opus-mt-en-vi")

echo "=== [1/8] Cập nhật hệ thống & cài công cụ cơ bản ==="
apt-get update && apt-get -y upgrade
apt-get -y install ufw fail2ban ca-certificates curl git docker.io docker-compose-v2

echo "=== [2/8] Cấu hình Firewall (CHỈ mở SSH) ==="
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw --force enable
systemctl enable --now fail2ban

echo "=== [3/8] Tạo Swap 2GB (chống OOM khi dựng PDF) ==="
if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
    echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf
    sysctl -p /etc/sysctl.d/99-swappiness.conf
else
    echo "Swap đã tồn tại, bỏ qua"
fi

echo "=== [4/8] Cài Docker Engine & Docker Compose plugin ==="
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
apt-get update && apt-get -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

echo "=== [5/8] Clone repo & tạo thư mục dữ liệu ==="
mkdir -p "$APP_DIR"
cd "$APP_DIR"
if [ -d .git ]; then
    echo "Repo đã tồn tại, pull latest"
    git fetch origin
    git reset --hard "origin/$REPO_BRANCH"
else
    git clone --branch "$REPO_BRANCH" "$REPO_URL" .
fi

mkdir -p data/output data/logs data/models
chown -R 1000:1000 data/output data/logs
chmod 750 data/output data/logs

echo "=== [6/8] Tạo docker-compose.override.yml (config production) ==="
cat > docker-compose.override.yml <<'EOF'
services:
  app:
    mem_limit: 3g
    environment:
      - CORS_ORIGINS=https://toolsfillcv.id.vn
      - TRUSTED_PROXY_HEADERS=1
      - OUTPUT_RETENTION_DAYS=30
      - RUN_TTL_MINUTES=120
      - RUN_STORE_MAX_MB=512
      - EXTRACT_RATE_LIMIT_PER_MIN=15
      - RATE_LIMIT_PER_MIN=30
EOF
echo "docker-compose.override.yml" >> .git/info/exclude

echo "=== [7/8] HƯỚNG DẪN COPY MÔ HÌNH DỊCH MÁY (chạy từ MÁY WINDOWS) ==="
cat <<'MSG'

================================================================================
⚠️  BƯỚC BẮT BUỘC: Copy mô hình dịch máy từ máy dev sang VPS
================================================================================
Chạy trên máy Windows (PowerShell) - THAY THẾ IP NẾU KHÁC:

  scp -r E:\FillCV-LightHuman\data\models\opus-mt-vi-en root@103.126.161.83:/opt/fillcv-lighthuman/data/models/
  scp -r E:\FillCV-LightHuman\data\models\opus-mt-en-vi root@103.126.161.83:/opt/fillcv-lighthuman/data/models/

Mỗi thư mục mô hình phải có đủ: model.bin, source.spm, target.spm
================================================================================

MSG

echo "=== [8/8] Khởi chạy ứng dụng ==="
cd "$APP_DIR"
docker compose up -d --build

echo ""
echo "=== KIỂM TRA ==="
sleep 10
docker compose ps
echo ""
curl -fsS http://127.0.0.1/health || echo "⚠️ Health check chưa pass, container có thể vẫn đang khởi động"

echo ""
echo "================================================================================
✅ SETUP VPS HOÀN TẤT!
================================================================================
Tiếp theo bạn cần:
1. Copy mô hình dịch máy (xem hướng dẫn ở trên)
2. Cấu hình Cloudflare Tunnel + Access (xem docs/deploy_vps.md mục 4-5)
3. Thêm GitHub Secrets để bật auto-deploy (xem hướng dẫn dưới)
================================================================================
"
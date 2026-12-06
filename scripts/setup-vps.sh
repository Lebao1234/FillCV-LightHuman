#!/usr/bin/env bash
# =============================================================================
# VPS Setup Script for FillCV Light Human
# Chạy một lần trên VPS mới để chuẩn bị môi trường triển khai tự động qua GitHub Actions
# =============================================================================
#
# YÊU CẦU TRƯỚC KHI CHẠY:
#   1. Đã trỏ domain toolsfillcv.id.vn về Cloudflare (nameserver)
#   2. Đã tạo Cloudflare Tunnel và có TOKEN
#   3. Đã tạo GitHub Personal Access Token (scope: read:packages)
#   4. Đã tạo SSH key cho GitHub Actions (private key để vào GitHub Secret, public key đã add vào VPS)
#
# CÁCH CHẠY:
#   chmod +x scripts/setup-vps.sh
#   sudo ./scripts/setup-vps.sh
#
# =============================================================================

set -euo pipefail

# ========== CẤU HÌNH - SỬA THEO MÔI TRƯỜNG CỦA BẠN ==========
REPO_URL="https://github.com/Lebao1234/FillCV-LightHuman.git"
REPO_BRANCH="main"
APP_DIR="/opt/fillcv-lighthuman"
DOMAIN="toolsfillcv.id.vn"
GITHUB_USER="Lebao1234"
# ============================================================================

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info()  { echo -e "${BLUE}[INFO]${NC} $*"; }
log_ok()    { echo -e "${GREEN}[OK]${NC} $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

check_root() {
    if [[ $EUID -ne 0 ]]; then
        log_error "Script này phải chạy với sudo/root"
        exit 1
    fi
}

prompt_secret() {
    local var_name="$1"
    local prompt_msg="$2"
    local value=""
    while [[ -z "$value" ]]; do
        read -rsp "$prompt_msg: " value
        echo
        if [[ -z "$value" ]]; then
            log_warn "Giá trị không được để trống, vui lòng nhập lại"
        fi
    done
    printf -v "$var_name" '%s' "$value"
}

prompt_optional() {
    local var_name="$1"
    local prompt_msg="$2"
    local default="$3"
    read -rp "$prompt_msg [$default]: " value
    printf -v "$var_name" '%s' "${value:-$default}"
}

# ========== MAIN ==========
main() {
    check_root

    echo "==================================================================="
    echo "  FillCV Light Human - VPS Setup Automation"
    echo "  Domain: $DOMAIN"
    echo "  App dir: $APP_DIR"
    echo "==================================================================="
    echo

    # --- Thu thập secrets ---
    log_info "Cần nhập các thông tin bí mật (không hiển thị trên màn hình):"
    echo

    prompt_secret CF_TUNNEL_TOKEN "Cloudflare Tunnel Token"
    prompt_secret GHCR_TOKEN "GitHub Personal Access Token (scope: read:packages)"
    prompt_optional SWAP_SIZE "Swap size (GB)" "2"
    prompt_optional APP_MEM_LIMIT "App memory limit (GB)" "3"

    echo
    log_info "Bắt đầu cài đặt..."
    echo

    # --- 1. Cập nhật hệ thống & cài đặt cơ bản ---
    log_info "[1/10] Cập nhật hệ thống & cài đặt package cơ bản"
    apt-get update && apt-get -y upgrade
    apt-get -y install ufw fail2ban ca-certificates curl git gnupg lsb-release
    log_ok "Đã cài đặt package cơ bản"

    # --- 2. Cấu hình tường lửa ---
    log_info "[2/10] Cấu hình UFW (chỉ mở SSH)"
    ufw allow OpenSSH
    ufw --force enable
    systemctl enable --now fail2ban
    log_ok "Tường lửa đã bật (chỉ cổng 22)"

    # --- 3. Tạo swap ---
    log_info "[3/10] Tạo swap ${SWAP_SIZE}GB"
    if [[ ! -f /swapfile ]]; then
        fallocate -l "${SWAP_SIZE}G" /swapfile
        chmod 600 /swapfile
        mkswap /swapfile
        swapon /swapfile
        echo '/swapfile none swap sw 0 0' >> /etc/fstab
        echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf
        sysctl -p /etc/sysctl.d/99-swappiness.conf
        log_ok "Đã tạo swap ${SWAP_SIZE}GB"
    else
        log_warn "Swap đã tồn tại, bỏ qua"
    fi

    # --- 4. Cài Docker Engine + Compose ---
    log_info "[4/10] Cài Docker Engine + Compose"
    if ! command -v docker &> /dev/null; then
        install -m 0755 -d /etc/apt/keyrings
        curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
        chmod a+r /etc/apt/keyrings/docker.asc
        . /etc/os-release
        echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
            > /etc/apt/sources.list.d/docker.list
        apt-get update
        apt-get -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
        systemctl enable --now docker
        docker run --rm hello-world
        log_ok "Docker đã cài đặt"
    else
        log_warn "Docker đã có, bỏ qua"
    fi

    # --- 5. Clone / Update repo ---
    log_info "[5/10] Clone repository về $APP_DIR"
    if [[ -d "$APP_DIR/.git" ]]; then
        cd "$APP_DIR"
        git fetch origin
        git checkout "$REPO_BRANCH"
        git pull origin "$REPO_BRANCH"
        log_ok "Đã cập nhật repo"
    else
        git clone --branch "$REPO_BRANCH" "$REPO_URL" "$APP_DIR"
        log_ok "Đã clone repo"
    fi

    cd "$APP_DIR"

    # --- 6. Tạo docker-compose.override.yml ---
    log_info "[6/10] Tạo docker-compose.override.yml (giới hạn RAM)"
    cat > docker-compose.override.yml <<EOF
services:
  app:
    mem_limit: ${APP_MEM_LIMIT}g
EOF
    echo "docker-compose.override.yml" >> .git/info/exclude
    log_ok "Đã tạo override (mem_limit=${APP_MEM_LIMIT}g)"

    # --- 7. Login GHCR ---
    log_info "[7/10] Đăng nhập GHCR"
    echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GITHUB_USER" --password-stdin
    log_ok "Đã login GHCR"

    # --- 8. Build & chạy app lần đầu ---
    log_info "[8/10] Build và khởi chạy app (lần đầu có thể mất 5-10 phút)"
    docker compose up -d --build

    # Fix permission cho data/ (container chạy user 1000)
    log_info "Cấp quyền thư mục data/ cho user 1000 (appuser trong container)"
    chown -R 1000:1000 data/output data/logs 2>/dev/null || true
    chmod 750 data/output data/logs 2>/dev/null || true
    docker compose up -d
    log_ok "App đã chạy"

    # --- 9. Cài cloudflared & tạo systemd service ---
    log_info "[9/10] Cài đặt Cloudflare Tunnel (cloudflared)"
    if ! command -v cloudflared &> /dev/null; then
        curl -fsSL -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
        dpkg -i /tmp/cloudflared.deb && rm /tmp/cloudflared.deb
        log_ok "Đã cài cloudflared"
    else
        log_warn "cloudflared đã có, bỏ qua cài đặt"
    fi

    log_info "Tạo file token tunnel"
    install -d -m 700 /etc/cloudflared
    printf '%s' "$CF_TUNNEL_TOKEN" > /etc/cloudflared/tunnel-token
    chmod 600 /etc/cloudflared/tunnel-token

    log_info "Tạo systemd service cho cloudflared"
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
    log_ok "Cloudflare Tunnel service đã chạy"

    # --- 10. Kiểm tra ---
    log_info "[10/10] Kiểm tra triển khai"
    sleep 5

    echo
    echo "=== KIỂM TRA CONTAINER ==="
    docker compose ps

    echo
    echo "=== HEALTH CHECK ==="
    if curl -fsS http://127.0.0.1/health; then
        log_ok "Health check OK"
    else
        log_warn "Health check thất bại - kiểm tra log: docker logs fillcv-lighthuman"
    fi

    echo
    echo "=== CLOUDFLARED STATUS ==="
    systemctl status cloudflared --no-pager | head -20

    echo
    echo "==================================================================="
    log_ok "SETUP HOÀN TẤT!"
    echo "==================================================================="
    echo
    echo " TIẾP THEO (làm trên GitHub repo Settings → Secrets and variables → Actions):"
    echo
    echo "  Variables:"
    echo "    DEPLOY_ENABLED = true"
    echo
    echo "  Secrets:"
    echo "    DEPLOY_HOST = $(curl -s ifconfig.me || echo '61720.vpsvinahost.vn')"
    echo "    DEPLOY_USER = root"
    echo "    DEPLOY_SSH_KEY = <b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZWQyNTUxOQAAACApJfTLbaWj1wxqDJZUmXTrA8oAveCZev4bH4S4jKIXnwAAAKhm59lbZufZWwAAAAtzc2gtZWQyNTUxOQAAACApJfTLbaWj1wxqDJZUmXTrA8oAveCZev4bH4S4jKIXnwAAAED3jMwBEXqf75sss2yyutNSpJCql6dOd5JyVmF6U+OplSkl9MttpaPXDGoMllSZdOsDygC94Jl6/hsfhLiMohefAAAAJWdpdGh1Yi1hY3Rpb25zLWZpbGxjdi1kZXBsb3ktMjAyNjEyMDU=>"
    echo "    DEPLOY_KNOWN_HOSTS = $(ssh-keyscan $(curl -s ifconfig.me || echo '61720.vpsvinahost.vn') 2>/dev/null | tr '\n' ',' | sed 's/,$//')"
    echo
    echo "   QUAN TRỌNG: SSH key cho GitHub Actions KHÁC với key bạn dùng SSH vào VPS hiện tại."
    echo "   Tạo key mới: ssh-keygen -t ed25519 -C 'github-actions-deploy' -f ~/.ssh/id_ed25519_gha"
    echo "   Private key → GitHub Secret DEPLOY_SSH_KEY"
    echo "   Public key  → thêm vào VPS ~/.ssh/authorized_keys"
    echo
    echo "   CLOUDFLARE: Vào Zero Trust → Access → Applications → Policy 'FillCV - Nhân viên được phép'"
    echo "   Thêm email được phép truy cập $DOMAIN"
    echo
    echo "  TEST: Push code lên nhánh main → GitHub Actions sẽ tự deploy"
    echo "==================================================================="
}

main "$@"
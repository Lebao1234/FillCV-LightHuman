#!/usr/bin/env bash
# =============================================================================
# Generate SSH Key Pair for GitHub Actions Deployment
# Chạy trên máy CỦA BẠN (local), KHÔNG phải trên VPS
# =============================================================================

set -euo pipefail

KEY_NAME="id_ed25519_github_actions_deploy"
KEY_PATH="$HOME/.ssh/$KEY_NAME"
KEY_COMMENT="github-actions-fillcv-deploy-$(date +%Y%m%d)"

echo "==================================================================="
echo "  Tạo SSH key cho GitHub Actions deploy FillCV"
echo "==================================================================="
echo

if [[ -f "$KEY_PATH" ]]; then
    echo "Key đã tồn tại: $KEY_PATH"
    read -rp "Ghi đè? (y/N): " confirm
    if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
        echo "Hủy bỏ."
        exit 0
    fi
fi

echo "🔑 Tạo key ed25519..."
ssh-keygen -t ed25519 -C "$KEY_COMMENT" -f "$KEY_PATH"

echo
echo " Đã tạo:"
echo "   Private key: $KEY_PATH"
echo "   Public key:  $KEY_PATH.pub"
echo

echo "==================================================================="
echo "  BƯỚC 1: Thêm PRIVATE KEY vào GitHub Secrets"
echo "==================================================================="
echo "1. Copy nội dung dưới đây (bao gồm dòng BEGIN/END):"
echo
cat "$KEY_PATH"
echo
echo "2. Vào GitHub repo → Settings → Secrets and variables → Actions"
echo "   New repository secret:"
echo "   Name:  DEPLOY_SSH_KEY"
echo "   Value: <dán private key ở trên>"
echo

echo "==================================================================="
echo "  BƯỚC 2: Thêm PUBLIC KEY vào VPS"
echo "==================================================================="
echo "Chạy lệnh sau TRÊN VPS (ssh vào VPS rồi chạy):"
echo
echo "  mkdir -p ~/.ssh && echo \"$(cat "$KEY_PATH.pub")\" >> ~/.ssh/authorized_keys && chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys && echo 'DA_THEM_KEY'"
echo
echo "Hoặc copy public key này rồi dán thủ công vào VPS ~/.ssh/authorized_keys:"
echo
cat "$KEY_PATH.pub"
echo

echo "==================================================================="
echo "  BƯỚC 3: Lấy KNOWN_HOSTS cho GitHub Secret"
echo "==================================================================="
echo "Chạy trên máy local:"
echo
echo "  ssh-keyscan 61720.vpsvinahost.vn"
echo
echo "Kết quả (3 dòng) → dán vào GitHub Secret: DEPLOY_KNOWN_HOSTS"
echo

echo "==================================================================="
echo "  BƯỚC 4: Cấu hình GitHub Variables/Secrets còn lại"
echo "==================================================================="
echo "Variables:"
echo "  DEPLOY_ENABLED = true"
echo
echo "Secrets:"
echo "  DEPLOY_HOST = 61720.vpsvinahost.vn"
echo "  DEPLOY_USER = root"
echo "  DEPLOY_SSH_KEY = <b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW
QyNTUxOQAAACApJfTLbaWj1wxqDJZUmXTrA8oAveCZev4bH4S4jKIXnwAAAKhm59lbZufZ
WwAAAAtzc2gtZWQyNTUxOQAAACApJfTLbaWj1wxqDJZUmXTrA8oAveCZev4bH4S4jKIXnw
AAAED3jMwBEXqf75sss2yyutNSpJCql6dOd5JyVmF6U+OplSkl9MttpaPXDGoMllSZdOsD
ygC94Jl6/hsfhLiMohefAAAAJWdpdGh1Yi1hY3Rpb25zLWZpbGxjdi1kZXBsb3ktMjAyNj
EyMDU=>"
echo "  DEPLOY_KNOWN_HOSTS = <kết quả ssh-keyscan từ BƯỚC 3>"
echo

echo "==================================================================="
echo "  HOÀN TẤT! Push code lên main để test auto-deploy."
echo "==================================================================="
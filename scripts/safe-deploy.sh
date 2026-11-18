#!/bin/bash
# CRM 安全部署脚本：先备份，再部署
# 用法: ./safe-deploy.sh [frontend|backend|all，默认 all]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY_DIR="$SCRIPT_DIR/.."
TARGET="${1:-all}"

green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

echo "=== CRM 安全部署 ==="

# 0. 检查根目录 .env（docker compose 依赖它提供 SECRET_KEY）
if [ ! -f "$DEPLOY_DIR/.env" ]; then
    yellow "错误：缺少 $DEPLOY_DIR/.env"
    echo "请先创建根目录 .env，并写入至少 32 位的 SECRET_KEY："
    echo '  python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
    exit 1
fi
if ! grep -qE '^SECRET_KEY=.{32,}' "$DEPLOY_DIR/.env"; then
    yellow "错误：$DEPLOY_DIR/.env 中的 SECRET_KEY 缺失或过短（至少 32 位）"
    exit 1
fi

# 1. 自动备份（保留旧备份，部署过程不删除历史数据）
green "1/3 备份现有数据..."
"$SCRIPT_DIR/backup.sh" "" 3650

# 2. 构建镜像
green "2/3 构建 Docker 镜像 ($TARGET)..."
cd "$DEPLOY_DIR"
if [ "$TARGET" = "all" ] || [ "$TARGET" = "backend" ]; then
    docker compose build backend
fi
if [ "$TARGET" = "all" ] || [ "$TARGET" = "frontend" ]; then
    docker compose build frontend
fi

# 3. 重新创建容器（强制重建，确保挂载的新代码生效）
green "3/3 重启容器..."
if [ "$TARGET" = "all" ]; then
    docker compose up -d --force-recreate
elif [ "$TARGET" = "backend" ]; then
    docker compose up -d --force-recreate backend
elif [ "$TARGET" = "frontend" ]; then
    docker compose up -d --force-recreate frontend
fi

green "=== 部署完成 ==="

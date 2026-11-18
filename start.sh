#!/bin/bash

echo "================================"
echo "  小微企业 CRM 系统 - 启动脚本"
echo "================================"

# 检查 Python
if ! command -v python3 &> /dev/null; then
    echo "[错误] 未找到 Python3"
    exit 1
fi

# 检查 Node.js
if ! command -v node &> /dev/null; then
    echo "[错误] 未找到 Node.js"
    exit 1
fi

echo "[1/4] 启动后端服务..."
cd "$(dirname "$0")/backend"

if [ ! -d "venv" ]; then
    echo "[信息] 创建 Python 虚拟环境..."
    python3 -m venv venv
fi

source venv/bin/activate

if [ ! -f ".env" ]; then
    echo "[信息] 创建环境配置文件并生成随机密钥..."
    cp .env.example .env
    python3 - <<'PY'
import pathlib, re, secrets
path = pathlib.Path(".env")
text = path.read_text(encoding="utf-8")
text = re.sub(r"^SECRET_KEY=.*$", "SECRET_KEY=" + secrets.token_urlsafe(48), text, flags=re.M)
path.write_text(text, encoding="utf-8")
PY
fi

python3 - <<'PY' || exit 1
import pathlib, re, sys
text = pathlib.Path(".env").read_text(encoding="utf-8")
match = re.search(r"^SECRET_KEY=(.*)$", text, flags=re.M)
value = (match.group(1) if match else "").strip()
if not value or value == "your-secret-key-change-in-production" or len(value) < 32:
    print("[错误] backend/.env 的 SECRET_KEY 为空、过短或仍是已泄露的默认值。")
    print('       请生成并替换：python3 -c "import secrets; print(secrets.token_urlsafe(48))"')
    sys.exit(1)
PY

echo "[信息] 安装 Python 依赖..."
pip install -r requirements.txt -q

uvicorn app.main:app --reload --host 127.0.0.1 --port 8002 &
BACKEND_PID=$!

echo "[2/4] 启动前端服务..."
cd "$(dirname "$0")/frontend"

if [ ! -d "node_modules" ]; then
    echo "[信息] 安装 Node.js 依赖..."
    npm install
fi

npm run dev &
FRONTEND_PID=$!

echo ""
echo "================================"
echo "  服务已启动"
echo "================================"
echo ""
echo "后端 API: http://localhost:8002"
echo "API 文档：http://localhost:8002/docs"
echo "前端页面：http://localhost:5173"
echo ""
echo "首次部署请运行 init_db.py 生成随机管理员密码，登录后立即修改"
echo ""
echo "按 Ctrl+C 停止服务"

wait

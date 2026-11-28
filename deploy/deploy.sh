#!/usr/bin/env bash
# ForestCarbon.AI 一键部署（在阿里云 ECS 上跑）
#   cd deploy && cp .env.example .env && vim .env  # 改鉴权密钥
#   ./deploy.sh                                     # 构建 + 起服务
set -euo pipefail
cd "$(dirname "$0")"

echo "▶ 检查前置…"
command -v docker >/dev/null || { echo "✗ 未装 docker。ECS 上先装：curl -fsSL https://get.docker.com | sh"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "✗ 无 docker compose 插件"; exit 1; }
[ -f .env ] || { echo "✗ 缺 .env：先 cp .env.example .env 并改 FORESTCARBON_AUTH_SECRET"; exit 1; }
if grep -q "CHANGE_ME" .env; then echo "⚠ .env 里 FORESTCARBON_AUTH_SECRET 还是占位，务必改成随机串（openssl rand -hex 32）"; fi
ls ../google_key/*.json >/dev/null 2>&1 || echo "⚠ 未见仓库外挂载的 GEE 密钥——在线影像功能将降级"

echo "▶ 构建镜像（首次 conda 装依赖较久，约 5–15 分钟）…"
docker compose build

echo "▶ 启动…"
docker compose up -d

echo "▶ 等待后端就绪…"
for i in $(seq 1 60); do
  if docker compose exec -T app python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')" >/dev/null 2>&1; then
    echo "✅ 后端就绪"; break
  fi; sleep 3
done

echo
echo "════════════════════════════════════════════════"
echo "  部署完成："
echo "    官网    http://127.0.0.1:8000/site/"
echo "    工作台  http://127.0.0.1:8000/app/"
echo "  公网部署请在前面配置 HTTPS 反向代理。"
echo "  查看日志： docker compose logs -f app"
echo "════════════════════════════════════════════════"

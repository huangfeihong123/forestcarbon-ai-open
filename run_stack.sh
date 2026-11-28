#!/usr/bin/env bash
# 一条命令跑全栈：bun 构建前端一次 → 只跑 conda 后端（同源托管官网 + 工作台）。
# 运行期纯 conda，无需 bun dev、无 CORS、无跨端口 → 不会再出现"离线/404"。
#
#   官网      http://127.0.0.1:8000/site/
#   工作台    http://127.0.0.1:8000/app/     (账号由环境变量配置)
#   旧单文件  http://127.0.0.1:8000/platform
#
# 前端改动后重跑本脚本即可（会重新构建）。纯前端开发想要热更，另见「开发模式」注释。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV="${FORESTCARBON_CONDA_ENV:-forestcarbon}"

build() {  # 有 bun 就构建；没有则用已存在的 dist（并提示）
  if command -v bun >/dev/null 2>&1; then
    echo "▶ 构建 $1 (bun)…"; ( cd "$ROOT/$1" && bun install --silent && bun run build >/dev/null )
  elif [ -d "$ROOT/$1/dist" ]; then
    echo "⚠ 未装 bun，$1 用已有 dist（如需更新请装 bun 后重跑）"
  else
    echo "✗ 未装 bun 且 $1/dist 不存在——请先装 bun 或构建前端"; exit 1
  fi
}

build web
build saas

echo
echo "════════════════════════════════════════════════════════"
echo "  ForestCarbon.AI 全栈（conda: ${ENV} 同源托管）"
echo "  官网      http://127.0.0.1:8000/site/"
echo "  工作台    http://127.0.0.1:8000/app/   (账号由部署方配置)"
echo "  健康      http://127.0.0.1:8000/health"
echo "  提示：工作台先「跑变化检测」，再点「生成 DOE 专用版报告」看 PDF。"
echo "  Ctrl-C 停止。"
echo "════════════════════════════════════════════════════════"
echo

# 强制鉴权：设 FORESTCARBON_AUTH_ENABLED=true 再跑本脚本即可（默认关，便于本地）。
cd "$ROOT/backend"
exec env PYTHONPATH=. conda run --no-capture-output -n "$ENV" \
  python -m uvicorn app.main:app --port 8000

# ── 开发模式（前端热更，需 3 个终端）──
#   终端1: cd backend && PYTHONPATH=. conda run -n forestcarbon python -m uvicorn app.main:app --port 8000
#   终端2: cd web  && bun dev --port 5173
#   终端3: cd saas && bun dev --port 5174

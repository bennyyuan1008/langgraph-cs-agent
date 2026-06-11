#!/bin/bash
# 智能客服系统 — 前端启动引导
# 现在前端由 FastAPI 后端直接提供服务（静态文件）

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${PORT:-8001}"

echo "========================================================"
echo "  🤖 智能客服系统 — 前端"
echo "========================================================"
echo ""
echo "  前端已由 FastAPI 后端直接提供静态文件服务"
echo "  无需额外启动前端进程"
echo ""
echo "  请先启动后端:"
echo "    cd ${SCRIPT_DIR} && ./backend.sh"
echo ""
echo "  然后访问:  http://localhost:${PORT}"
echo ""
echo "  按 Ctrl+C 退出"
echo "========================================================"

# 尝试自动打开浏览器（非阻塞）
case "$(uname -s)" in
  Linux*)  xdg-open "http://localhost:${PORT}" 2>/dev/null & ;;
  Darwin*) open "http://localhost:${PORT}" 2>/dev/null & ;;
esac

# 保持终端窗口打开
trap 'echo "  Bye."; exit 0' INT TERM
while true; do sleep 3600 & wait; done

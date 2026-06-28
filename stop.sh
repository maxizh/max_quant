#!/bin/bash
# 停止 max_quant 开发模式

echo "🛑 停止 max_quant..."

# 杀掉 Flask 进程
pkill -f "app_server.py" 2>/dev/null && echo "✅ Flask 后端已停止" || echo "⚠️  未找到运行中的 Flask 进程"

# 杀掉可能的 Python 进程
pkill -f "max_quant" 2>/dev/null && echo "✅ max_quant 进程已停止" || true

echo "✅ 已全部停止"

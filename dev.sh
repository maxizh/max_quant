#!/bin/bash
# max_quant 开发模式快速启动脚本
# 用法: ./dev.sh

set -e

# 获取脚本所在目录的绝对路径
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# 如果脚本名是 dev.sh 且在 max_quant_proj 目录内，则项目根就是脚本所在目录
if [ -f "$SCRIPT_DIR/src/python/app_server.py" ]; then
    PROJECT_ROOT="$SCRIPT_DIR"
else
    # 否则取上一级（兼容软链接等情况）
    PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi

PYTHON_DIR="$PROJECT_ROOT/src/python"
RENDERER_DIR="$PROJECT_ROOT/src/renderer"

echo "🚀 启动 max_quant 开发模式..."
echo "   项目目录: $PROJECT_ROOT"
echo ""

# 检查依赖
echo "📦 检查 Python 依赖..."
PYTHON_CMD=""
PIP_CMD=""

# 检测 Python 命令
if command -v python3 &> /dev/null; then
    PYTHON_CMD="python3"
elif command -v python &> /dev/null; then
    PYTHON_CMD="python"
else
    echo "❌ 错误: 找不到 python 或 python3"
    echo "   请安装 Python 3.9+"
    exit 1
fi

# 检测 pip 命令
if command -v pip3 &> /dev/null; then
    PIP_CMD="pip3"
elif command -v pip &> /dev/null; then
    PIP_CMD="pip"
else
    # 尝试用 python3 -m pip
    PIP_CMD="$PYTHON_CMD -m pip"
fi

# 检查依赖
$PYTHON_CMD -c "import flask, pandas, numpy" 2>/dev/null || {
    echo "⚠️  缺少依赖，正在安装..."
    echo "   使用清华镜像源..."

    # 尝试多个国内镜像源
    MIRRORS=(
        "https://pypi.tuna.tsinghua.edu.cn/simple"
        "https://mirrors.aliyun.com/pypi/simple"
        "https://pypi.mirrors.ustc.edu.cn/simple"
    )

    INSTALL_SUCCESS=false
    for MIRROR in "${MIRRORS[@]}"; do
        echo "   尝试镜像: $MIRROR"
        if $PIP_CMD install -i $MIRROR --trusted-host pypi.tuna.tsinghua.edu.cn \
            --trusted-host mirrors.aliyun.com \
            --trusted-host pypi.mirrors.ustc.edu.cn \
            flask pandas numpy 2>&1; then
            INSTALL_SUCCESS=true
            echo "✅ 依赖安装成功"
            break
        fi
        echo "   ❌ 该镜像失败，尝试下一个..."
    done

    if [ "$INSTALL_SUCCESS" = false ]; then
        echo ""
        echo "❌ 所有镜像源都失败了！"
        echo ""
        echo "🔧 解决方案："
        echo "   1. 手动安装依赖："
        echo "      pip3 install -i https://pypi.tuna.tsinghua.edu.cn/simple flask pandas numpy"
        echo ""
        echo "   2. 或者使用代理："
        echo "      pip3 install --proxy http://127.0.0.1:7890 flask pandas numpy"
        echo ""
        exit 1
    fi
}

# ── 数据目录映射（核心修复）──
# Flask 的 DATA_DIR = app_server.py 所在目录的 ./data
# 开发模式下需要让 src/python/data 指向项目级 data/ 目录
echo "📂 配置数据目录..."
DATA_SRC="$PROJECT_ROOT/data"
DATA_TARGET="$PYTHON_DIR/data"

if [ ! -d "$DATA_SRC" ]; then
    echo "   ⚠️  项目数据目录不存在: $DATA_SRC"
    echo "   创建空数据目录..."
    mkdir -p "$DATA_SRC"
fi

# 如果 src/python/data 已经是符号链接则跳过
if [ -L "$DATA_TARGET" ]; then
    EXISTING_LINK="$(readlink "$DATA_TARGET")"
    if [ "$EXISTING_LINK" = "../../data" ] || [ "$EXISTING_LINK" = "$DATA_SRC" ]; then
        echo "   ✅ 数据链接已正确配置"
    else
        echo "   ⚠️  更新数据链接: $EXISTING_LINK -> $DATA_SRC"
        rm -f "$DATA_TARGET"
        ln -s ../../data "$DATA_TARGET"
    fi
elif [ -d "$DATA_TARGET" ]; then
    # 如果是普通目录且有内容（stock_pool.json），先迁移到项目 data/
    if [ "$(ls -A "$DATA_TARGET" 2>/dev/null)" ]; then
        echo "   📋 迁移现有数据到项目目录..."
        cp -rn "$DATA_TARGET/"* "$DATA_SRC/" 2>/dev/null || true
    fi
    rm -rf "$DATA_TARGET"
    ln -s ../../data "$DATA_TARGET"
    echo "   ✅ 已创建数据链接 (src/python/data → data/)"
else
    ln -s ../../data "$DATA_TARGET"
    echo "   ✅ 已创建数据链接 (src/python/data → data/)"
fi

# 确认数据文件数量
CSV_COUNT=$(find "$DATA_SRC" -name "daily_*_qfq.csv" 2>/dev/null | wc -l | tr -d ' ')
echo "   📊 数据文件: $CSV_COUNT 个日K CSV"

# 杀掉旧进程
echo "🛑 停止旧进程..."
pkill -f "app_server.py" 2>/dev/null || true
sleep 1

# 启动 Flask 后端
echo "🔧 启动 Flask 后端 (端口 58126)..."
cd "$PYTHON_DIR"
$PYTHON_CMD app_server.py --port 58126 &
FLASK_PID=$!
echo "   Flask PID: $FLASK_PID"

# 等待后端启动
echo "⏳ 等待后端启动..."
for i in {1..10}; do
    if curl -s http://127.0.0.1:58126/api/health > /dev/null 2>&1; then
        echo "✅ 后端已启动"
        break
    fi
    sleep 1
    echo "   ... $i"
done

# 打开前端
echo ""
echo "🌐 打开前端..."
echo "   本地访问: http://127.0.0.1:58126"
echo ""

# 尝试用默认浏览器打开
if command -v open &> /dev/null; then
    open "http://127.0.0.1:58126"
elif command -v xdg-open &> /dev/null; then
    xdg-open "http://127.0.0.1:58126"
else
    echo "   请手动打开: http://127.0.0.1:58126"
fi

echo ""
echo "✅ 开发模式已启动！"
echo "   后端 PID: $FLASK_PID"
echo "   停止: 按 Ctrl+C 或运行 ./stop.sh"
echo ""

# 保持运行
wait $FLASK_PID

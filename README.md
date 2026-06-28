# max_quant_proj

macOS 桌面量化交易系统 — 腾讯行情API + 多指标评分策略 + 回测引擎

## 项目结构

```
max_quant_proj/
├── src/                        # 源代码
│   ├── python/                 # 后端 (Flask API + 策略引擎)
│   │   ├── app_server.py       # Flask API 服务器
│   │   ├── data_fetcher.py     # 腾讯行情API数据获取
│   │   ├── indicators.py       # 技术指标计算 (MA/MACD/KDJ/BOLL/ATR)
│   │   ├── strategy.py         # 多指标趋势评分策略
│   │   ├── backtest.py         # 回测引擎
│   │   └── native_launcher.py  # Python原生启动器
│   ├── renderer/               # 前端 (HTML/CSS/JS + ECharts)
│   │   ├── index.html          # 主页面
│   │   ├── dashboard.js        # 看板逻辑 (v3.0.2)
│   │   ├── dashboard.css       # 看板样式
│   │   └── echarts.min.js      # ECharts图表库 (本地)
│   ├── electron/               # Electron 外壳
│   │   ├── main.js             # 主进程
│   │   ├── preload.js          # 预加载脚本
│   │   └── native_app.py       # 原生应用启动器
│   └── assets/                 # 图标资源
│       ├── icon.icns
│       └── icon.png
├── data/                       # 缓存行情数据
│   ├── daily_*.csv             # 日K线缓存
│   ├── bt_*.json               # 回测结果缓存
│   ├── stock_pool.json         # 股票池配置
│   └── embedded_data.json      # 内嵌数据
├── build/                      # 打包脚本
│   ├── build_manual.py         # macOS 手动打包（纯Python）
│   ├── build_app.py            # 跨平台打包（需要npm）
│   └── README.md               # 打包说明
├── docs/                       # 文档 (待补充)
├── dev.sh                      # 开发模式快速启动
├── stop.sh                     # 停止开发模式
├── package.json                # Node 依赖配置
├── .gitignore
└── README.md
```

## 技术栈

| 层 | 技术 | 说明 |
|----|------|------|
| 桌面外壳 | Electron 33 + Python | 双进程架构，Electron启动Flask |
| 后端 | Flask + Pandas + NumPy | RESTful API，127.0.0.1本地通信 |
| 前端 | 原生HTML/CSS/JS + ECharts | 无框架，WKWebView渲染 |
| 数据源 | 腾讯行情API | ifzq.gtimg.cn (K线) + qt.gtimg.cn (实时) |

## API 端点

| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/health` | GET | 健康检查 |
| `/api/stocks` | GET | 股票池列表 + 信号 |
| `/api/dashboard` | GET | 一次性看板数据 |
| `/api/kline/<code>` | GET | K线+指标数据 |
| `/api/signal/<code>` | GET | 策略信号 |
| `/api/backtest/<code>` | GET | 回测结果 |
| `/api/realtime` | GET | 实时行情 |
| `/api/refresh` | GET | 强制刷新数据 |
| `/api/search_stock` | GET | 搜索股票(腾讯smartbox) |
| `/api/add_stock` | POST | 添加股票到池 |
| `/api/remove_stock/<code>` | DELETE | 从池中删除股票 |

## 快速开始

### 方式一：开发模式（推荐，修改代码后立即生效）

```bash
# 一键启动（自动安装依赖 + 启动后端 + 打开浏览器）
./dev.sh

# 停止
./stop.sh
```

### 方式二：手动启动

```bash
# 安装依赖
pip install flask pandas numpy

# 启动后端
cd src/python
python3 app_server.py --port 58126

# 打开前端（浏览器访问）
open http://127.0.0.1:58126
```

### 方式三：打包成 .app（分发用）

```bash
# macOS 快速打包（纯 Python，无需 npm）
python3 build/build_manual.py

# 输出: dist/max_quant.app
```

详见 `build/README.md`

## 版本历史

- **v1.0.0** (2026-06-28): 项目重构，添加开发模式脚本，优化打包流程
- **v0.2.0** (2026-06-27): 股票搜索/删除功能，持仓编辑功能
- **v0.1.0** (2026-06-26): 初始版本，K线+MACD+回测

# 策略优化 & 回测升级 — 设计文档

> 状态：待实施
> 创建：2026-06-27

## 目标

1. 优化趋势策略（当前：多指标日线评分）
2. 回测4年分时数据（当前：仅日线回测）

## 当前架构

```
data_fetcher.py  →  fetch_daily_kline()  →  日K线CSV缓存
                                       ↓
indicators.py    →  compute_all_indicators()  →  MA/MACD/KDJ/BOLL/ATR
                                       ↓
strategy.py      →  generate_signal()  →  0-100评分 + 买卖建议
                                       ↓
backtest.py      →  run_backtest()  →  bar-by-bar模拟 (日线粒度)
```

## 待解决问题

### 1. 分时数据来源
- 腾讯 ifzq.gtimg.cn **不支持**历史分钟K线批量拉取
- 方案A：使用 5分钟/15分钟 K线（数据量可控）
- 方案B：4年日线 + 1年分钟混合回测

### 2. 策略适配
- 分钟级噪音大，需要调整评分阈值
- 信号频率会提高 100~240x，需要过滤机制

### 3. 回测引擎
- 当前 backtest.py 只处理日线 bar
- 需要支持分钟级 bar 的 bar-by-bar 模拟
- 交易成本模型需要调整（手续费 + 滑点）

## 影响范围

| 文件 | 改动 | 影响前端 |
|------|------|:--------:|
| data_fetcher.py | 新增 fetch_intraday_kline() | 否 |
| strategy.py | 适配分钟级信号 | 否 |
| backtest.py | 支持分钟级回测 | 否 |
| app_server.py | 可能新增API | 可能 |
| 前端 JS/CSS | 基本不改（除非展示分钟K线） | - |

# -*- coding: utf-8 -*-
"""
分钟级回测验证脚本 v1.0
用模拟分钟数据测试 N2 的分钟级回测引擎
"""

import pandas as pd
import numpy as np
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from indicators import compute_all_indicators
from backtest import BacktestEngine
from strategy import TrendStrategy as MeanReversionStrategy
from trend_following_strategy import TrendFollowingStrategy
from adaptive_strategy import AdaptiveStrategyRouter


def generate_minute_data(code: str = "002182",
                              days: int = 60,
                              bars_per_day: int = 240,
                              start_price: float = 20.0) -> pd.DataFrame:
    """
    生成模拟分钟K线数据（用于测试分钟级回测引擎）
    
    Args:
        code: 股票代码（仅用于标识）
        days: 模拟天数
        bars_per_day: 每天bar数（A股约240分钟）
        start_price: 起始价格
    
    Returns:
        DataFrame with columns: datetime, open, high, low, close, volume
    """
    total_bars = days * bars_per_day
    
    # 生成 datetime index（跳过非交易时间）
    datetimes = []
    for day in range(days):
        base_date = pd.Timestamp("2024-01-01") + pd.Timedelta(days=day)
        # 跳过周末
        if base_date.weekday() >= 5:
            continue
        for bar in range(bars_per_day):
            # 上午 9:30-11:30 (bar 0-119)
            # 下午 13:00-15:00 (bar 120-239)
            if bar < 120:
                hour = 9 + (bar + 30) // 60
                minute = (bar + 30) % 60
            else:
                hour = 13 + (bar - 120) // 60
                minute = (bar - 120) % 60
            dt = base_date.replace(hour=hour, minute=minute, second=0)
            datetimes.append(dt)
    
    # 生成价格序列（随机游走 + 趋势成分）
    np.random.seed(42)
    returns = np.random.normal(0, 0.001, len(datetimes))  # 分钟级波动
    # 加入趋势成分（前30天上涨，后30天下跌）
    trend = np.concatenate([
        np.linspace(0.0001, 0.0005, days // 2 * bars_per_day),
        np.linspace(-0.0005, -0.0001, days // 2 * bars_per_day),
    ])[:len(datetimes)]
    returns += trend
    
    closes = start_price * np.exp(np.cumsum(returns))
    
    # 生成 OHLC
    data = []
    for i, (dt, close) in enumerate(zip(datetimes, closes)):
        open_p = closes[i-1] if i > 0 else start_price
        high = max(open_p, close) * (1 + abs(np.random.normal(0, 0.0005)))
        low = min(open_p, close) * (1 - abs(np.random.normal(0, 0.0005)))
        volume = np.random.randint(1000, 10000)
        data.append({
            "datetime": dt,
            "open": round(open_p, 3),
            "high": round(high, 3),
            "low": round(low, 3),
            "close": round(close, 3),
            "volume": volume,
        })
    
    df = pd.DataFrame(data)
    return df


def run_minute_backtest(code: str = "002182",
                          bar_freq: str = "5min") -> dict:
    """
    运行分钟级回测（模拟数据）
    
    Args:
        code: 股票代码
        bar_freq:  bar频率（"1min"/"5min"/"15min"）
    """
    print(f"\n{'='*60}")
    print(f"📊 分钟级回测验证：{code} ({bar_freq})")
    print(f"{'='*60}")
    
    # 1. 生成模拟分钟数据
    print("  📊 生成模拟分钟数据...")
    df = generate_minute_data(code=code, days=60, bars_per_day=240)
    print(f"    生成 {len(df)} 根分钟K线")
    
    # 2. 降采样到目标频率（如 5min）
    if bar_freq == "5min":
        rule = "5min"
    elif bar_freq == "15min":
        rule = "15min"
    elif bar_freq == "1min":
        rule = "1min"
    else:
        rule = "5min"
    
    df = df.set_index("datetime")
    agg_dict = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }
    df_resampled = df.resample(rule).agg(agg_dict).dropna().reset_index()
    print(f"    降采样到 {bar_freq}：{len(df_resampled)} 根bar")
    
    # 3. 计算技术指标
    print("  📊 计算技术指标...")
    df_ind = compute_all_indicators(df_resampled)
    print(f"    计算完成，共 {len(df_ind)} 根bar")
    
    # 4. 生成策略信号
    print("  📊 生成策略信号...")
    strategies = {
        "mean_reversion": MeanReversionStrategy(),
        "trend_following": TrendFollowingStrategy(),
        "adaptive": AdaptiveStrategyRouter(),
    }
    
    results = {}
    for name, strategy in strategies.items():
        print(f"    策略: {name}...")
        signals = strategy.generate_historical_signals(df_ind, warmup=60)
        print(f"      信号数: {len(signals)}")
        
        # 5. 运行回测
        engine = BacktestEngine(
            initial_capital=100000.0,
            bar_freq=bar_freq,
        )
        result = engine.run_backtest(df_ind, signals, code, f"{name}测试")
        results[name] = result
        
        print(f"      收益: {result.total_return_pct:+.1f}%")
        print(f"      回撤: {result.max_drawdown_pct:.1f}%")
        print(f"      夏普: {result.sharpe_ratio:.2f}")
        print(f"      交易: {result.total_trades} 笔")
    
    return results


if __name__ == "__main__":
    print("🚀 分钟级回测引擎验证 v1.0")
    
    # 测试 5分钟线
    results_5min = run_minute_backtest(code="002182", bar_freq="5min")
    
    # 测试 15分钟线
    results_15min = run_minute_backtest(code="002182", bar_freq="15min")
    
    print("\n" + "="*60)
    print("📈 分钟级回测汇总")
    print("="*60)
    print(f"{'策略':<20} {'5min收益%':>12} {'15min收益%':>12}")
    print("-" * 50)
    for name in ["mean_reversion", "trend_following", "adaptive"]:
        r5 = results_5min[name]
        r15 = results_15min[name]
        print(f"{name:<20} {r5.total_return_pct:>+11.1f}% {r15.total_return_pct:>+11.1f}%")
    
    print("\n✅ 分钟级回测引擎验证完成")

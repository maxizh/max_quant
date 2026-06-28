# -*- coding: utf-8 -*-
"""
策略对比回测脚本 v2.0
对比：均值回归策略 vs 趋势跟踪策略
"""
import sys, os, json, logging
from datetime import datetime
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from data_fetcher import DataFetcher
from indicators import compute_all_indicators
from backtest import BacktestEngine
from strategy import TrendStrategy
from trend_following_strategy import TrendFollowingStrategy

logging.basicConfig(level=logging.WARNING)


def convert_np(obj):
    """递归转换 numpy 类型为 Python 原生类型（JSON 序列化用）"""
    if isinstance(obj, dict):
        return {k: convert_np(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [convert_np(i) for i in obj]
    elif isinstance(obj, np.integer):
        return int(obj)
    elif isinstance(obj, np.floating):
        return float(obj)
    else:
        return obj


def run_strategy_backtest(strategy_type, stock_codes, start_date, initial_capital=100000):
    fetcher = DataFetcher()

    if strategy_type == "mean_reversion":
        strategy = TrendStrategy()
        engine = BacktestEngine(
            initial_capital=initial_capital,
            buy_threshold=58, sell_threshold=42,
            atr_stop_multiplier=2.0, atr_take_profit_multiplier=3.0,
            trailing_stop=True, trailing_atr_mult=2.0,
        )
        name = "均值回归"
    else:  # trend_following
        strategy = TrendFollowingStrategy(
            adx_threshold=25, breakout_lookback=20,
            stop_atr_mult=3.0, take_profit_atr_mult=5.0,
            trailing_atr_mult=2.5,
            buy_score_threshold=60, sell_score_threshold=40,
        )
        engine = BacktestEngine(
            initial_capital=initial_capital,
            buy_threshold=60, sell_threshold=40,
            atr_stop_multiplier=3.0, atr_take_profit_multiplier=5.0,
            trailing_stop=True, trailing_atr_mult=2.5,
        )
        name = "趋势跟踪"

    results = {}
    for code in stock_codes:
        stock_name = fetcher.get_stock_name(code)
        print(f"  📊 {stock_name}({code})...", end=" ", flush=True)
        try:
            df = fetcher.fetch_daily_kline(code, start_date=start_date)
            if len(df) < 200:
                print(f"数据不足({len(df)}条)跳过")
                continue
            df = compute_all_indicators(df)
            signals = strategy.generate_historical_signals(df)
            bt = engine.run_backtest(df, signals, code, stock_name)
            results[code] = bt
            print(f"总收益{bt.total_return_pct:+.1f}% | 基准{bt.benchmark_return_pct:+.1f}% | 夏普{bt.sharpe_ratio:.2f} | 最大回撤{bt.max_drawdown_pct:.1f}%")
        except Exception as e:
            print(f"失败: {e}")
    return results, name


def compare_strategies(stock_codes, start_date="20220101"):
    print("\n" + "=" * 70)
    print("  策略对比回测")
    print(f"  股票池: {stock_codes}")
    print(f"  起始日期: {start_date}")
    print("=" * 70)

    results_old, name_old = run_strategy_backtest("mean_reversion", stock_codes, start_date)
    results_new, name_new = run_strategy_backtest("trend_following", stock_codes, start_date)

    # 打印对比表
    print("\n" + "=" * 70)
    print("  对比结果汇总")
    print("=" * 70)
    header = f"{'股票':<10} {'策略':<12} {'总收益':>10} {'年化':>8} {'基准':>8} {'超额':>8} {'回撤':>8} {'夏普':>6} {'胜率':>6}"
    print(header)
    print("-" * len(header))

    all_codes = sorted(set(list(results_old.keys()) + list(results_new.keys())))
    for code in all_codes:
        fetcher = DataFetcher()
        name = fetcher.get_stock_name(code)
        if code in results_old:
            bt = results_old[code]
            print(f"{name[:8]:<10} {name_old:<12} {bt.total_return_pct:>+10.1f}% {bt.annual_return_pct:>+8.1f}% {bt.benchmark_return_pct:>+8.1f}% {bt.excess_return_pct:>+8.1f}% {bt.max_drawdown_pct:>7.1f}% {bt.sharpe_ratio:>6.2f} {bt.win_rate:>5.1f}%")
        if code in results_new:
            bt = results_new[code]
            print(f"{'':<10} {name_new:<12} {bt.total_return_pct:>+10.1f}% {bt.annual_return_pct:>+8.1f}% {bt.benchmark_return_pct:>+8.1f}% {bt.excess_return_pct:>+8.1f}% {bt.max_drawdown_pct:>7.1f}% {bt.sharpe_ratio:>6.2f} {bt.win_rate:>5.1f}%")
        # 差异行
        if code in results_old and code in results_new:
            o, n = results_old[code], results_new[code]
            diff_ret = n.total_return_pct - o.total_return_pct
            diff_sharpe = n.sharpe_ratio - o.sharpe_ratio
            diff_dd = n.max_drawdown_pct - o.max_drawdown_pct
            diff_win = n.win_rate - o.win_rate
            print(f"{'':<10} {'差异':<12} {diff_ret:>+10.1f}% {'':>8} {'':>8} {'':>8} {diff_dd:>+7.1f}% {diff_sharpe:>+6.2f} {diff_win:>+5.1f}%")
        print()

    # 保存 JSON
    output = {
        "compare_date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "start_date": start_date,
        "strategies": {}
    }
    for code, bt in results_old.items():
        output["strategies"].setdefault(code, {})["mean_reversion"] = bt.to_dict()
    for code, bt in results_new.items():
        output["strategies"].setdefault(code, {})["trend_following"] = bt.to_dict()

    output = convert_np(output)
    output_path = "/Users/maxwork/WorkBuddy/2026-06-26-02-03-27/max_quant_proj/data/strategy_compare.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"📄 详细结果已保存: {output_path}")

    return results_old, results_new


if __name__ == "__main__":
    test_codes = ["002182", "601868", "300750", "600519"]
    compare_strategies(test_codes, start_date="20220101")

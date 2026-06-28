# -*- coding: utf-8 -*-
"""
三策略对比回测脚本 v1.0
对比：均值回归 / 趋势跟踪 / 自适应路由

用法：
  cd /Users/maxwork/WorkBuddy/2026-06-26-02-03-27/max_quant_proj/src/python
  /Users/maxwork/.workbuddy/binaries/python/versions/3.13.12/bin/python3 compare_three_strategies.py
"""

import pandas as pd
import numpy as np
import sys
import os
import json
from datetime import datetime
from typing import Dict, List, Tuple

# ── 路径设置 ──────────────────────────────────────────
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
sys.path.insert(0, __file__.rsplit(os.sep, 1)[0])

from indicators import compute_all_indicators
from strategy import TrendStrategy as MeanReversionStrategy
from trend_following_strategy import TrendFollowingStrategy
from adaptive_strategy import AdaptiveStrategyRouter


# ── A股交易成本 ────────────────────────────────────────
COMMISSION_RATE = 0.00025   # 万2.5
STAMP_TAX_RATE = 0.001       # 千1（仅卖出）
MIN_COMMISSION = 5.0          # 最低5元
SLIPPAGE_RATE = 0.001        # 0.1% 滑点


def calc_transaction_cost(buy_amount: float, sell_amount: float) -> float:
    """计算A股交易成本"""
    buy_commission = max(buy_amount * COMMISSION_RATE, MIN_COMMISSION)
    sell_commission = max(sell_amount * COMMISSION_RATE, MIN_COMMISSION)
    stamp_tax = sell_amount * STAMP_TAX_RATE
    return buy_commission + sell_commission + stamp_tax


def run_backtest_for_stock(
    code: str,
    df: pd.DataFrame,
    strategy_type: str,  # "mean_reversion" | "trend_following" | "adaptive"
    initial_capital: float = 100000.0,
    warmup: int = 60,
) -> Dict:
    """
    对单只股票运行回测（日线级，避免前视偏差）

    信号 → 次日开盘价成交
    """
    # 选择策略
    if strategy_type == "mean_reversion":
        strategy = MeanReversionStrategy()
    elif strategy_type == "trend_following":
        strategy = TrendFollowingStrategy()
    elif strategy_type == "adaptive":
        strategy = AdaptiveStrategyRouter()
    else:
        raise ValueError(f"未知策略: {strategy_type}")

    # 生成历史信号
    signals_df = strategy.generate_historical_signals(df, warmup=warmup)
    if signals_df.empty:
        return {"error": "无信号数据", "code": code, "strategy": strategy_type}

    # 合并信号到原始df（按date对齐）
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    signals_df["date"] = pd.to_datetime(signals_df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    signals_df = signals_df.sort_values("date").reset_index(drop=True)

    # 回放模拟
    cash = initial_capital
    shares = 0
    entry_price = 0.0
    entry_date = None
    trades = []
    equity_curve = []
    position = False

    # 用 dict 加速日期查找
    signal_by_date = {row["date"]: row for _, row in signals_df.iterrows()}

    for i in range(len(df)):
        row = df.iloc[i]
        date = row["date"]
        open_price = row["open"]
        close_price = row["close"]

        # 当日有信号 → 次日开盘价成交（避免前视偏差）
        # 实际实现：检测到信号后，在下一个交易日用开盘价成交
        # 这里用"当前bar收盘后检测信号，下一根bar开盘成交"的方式
        if i == 0:
            prev_date = None
            prev_signal = 0
        else:
            prev_date = df.iloc[i - 1]["date"]
            prev_signal = signal_by_date.get(prev_date, {}).get("signal_type", 0) if prev_date in signal_by_date else 0

        current_signal = signal_by_date.get(date, {}).get("signal_type", 0) if date in signal_by_date else 0

        # ── 成交逻辑：上一根bar的信号，本根bar开盘成交 ──
        signal_to_execute = prev_signal  # 用前一天的信号

        if not position and signal_to_execute == 1:
            # 买入：用今日开盘价
            buy_price = open_price * (1 + SLIPPAGE_RATE)
            affordable_shares = int(cash / (buy_price * 100)) * 100  # A股100股整数倍
            if affordable_shares >= 100:
                cost = affordable_shares * buy_price
                commission = max(cost * COMMISSION_RATE, MIN_COMMISSION)
                if cost + commission <= cash:
                    shares = affordable_shares
                    entry_price = buy_price
                    entry_date = date
                    cash -= (cost + commission)
                    position = True
                    trades.append({
                        "type": "buy",
                        "date": date.strftime("%Y-%m-%d"),
                        "price": round(buy_price, 3),
                        "shares": shares,
                        "cash_after": round(cash, 2),
                    })

        elif position and signal_to_execute == -1:
            # 卖出：用今日开盘价
            sell_price = open_price * (1 - SLIPPAGE_RATE)
            revenue = shares * sell_price
            commission = max(revenue * COMMISSION_RATE, MIN_COMMISSION)
            tax = revenue * STAMP_TAX_RATE
            net_revenue = revenue - commission - tax
            cash += net_revenue

            # 计算盈亏
            pnl = net_revenue - (shares * entry_price)
            pnl_pct = (sell_price / entry_price - 1) * 100  # 简化，不含手续费

            trades.append({
                "type": "sell",
                "date": date.strftime("%Y-%m-%d"),
                "price": round(sell_price, 3),
                "shares": shares,
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl_pct, 2),
                "hold_days": (date - entry_date).days if entry_date else 0,
                "cash_after": round(cash, 2),
            })

            shares = 0
            entry_price = 0.0
            entry_date = None
            position = False

        # 记录当日收盘权益
        market_value = shares * close_price if position else 0
        equity_curve.append({
            "date": date.strftime("%Y-%m-%d"),
            "equity": round(cash + market_value, 2),
            "cash": round(cash, 2),
            "position": position,
            "price": round(close_price, 3),
        })

    # 强制平仓（最后一天）
    if position and len(df) > 0:
        last_row = df.iloc[-1]
        sell_price = last_row["close"] * (1 - SLIPPAGE_RATE)
        revenue = shares * sell_price
        commission = max(revenue * COMMISSION_RATE, MIN_COMMISSION)
        tax = revenue * STAMP_TAX_RATE
        net_revenue = revenue - commission - tax
        cash += net_revenue

        pnl = net_revenue - (shares * entry_price)
        pnl_pct = (sell_price / entry_price - 1) * 100

        trades.append({
            "type": "sell",
            "date": df.iloc[-1]["date"].strftime("%Y-%m-%d"),
            "price": round(sell_price, 3),
            "shares": shares,
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "hold_days": (df.iloc[-1]["date"] - entry_date).days if entry_date else 0,
            "cash_after": round(cash, 2),
            "note": "强制平仓",
        })
        position = False

    # ── 计算指标 ──────────────────────────────────────
    equity_df = pd.DataFrame(equity_curve)
    if equity_df.empty:
        return {"error": "无权益数据", "code": code, "strategy": strategy_type}

    final_equity = equity_df["equity"].iloc[-1]
    total_return = (final_equity / initial_capital - 1) * 100

    # 最大回撤
    equity_series = equity_df["equity"]
    peak = equity_series.cummax()
    drawdown = (equity_series - peak) / peak * 100
    max_drawdown = drawdown.min()

    # 夏普比率（简化版，用日收益）
    daily_returns = equity_series.pct_change().dropna()
    sharpe = (daily_returns.mean() / daily_returns.std() * np.sqrt(252)) if daily_returns.std() > 0 else 0.0

    # 胜率
    sell_trades = [t for t in trades if t["type"] == "sell"]
    win_count = sum(1 for t in sell_trades if t.get("pnl", 0) > 0)
    win_rate = (win_count / len(sell_trades) * 100) if sell_trades else 0.0

    avg_hold_days = np.mean([t.get("hold_days", 0) for t in sell_trades]) if sell_trades else 0.0

    return {
        "code": code,
        "strategy": strategy_type,
        "initial_capital": initial_capital,
        "final_equity": round(final_equity, 2),
        "total_return_pct": round(total_return, 2),
        "max_drawdown_pct": round(max_drawdown, 2),
        "sharpe_ratio": round(sharpe, 2),
        "num_trades": len(sell_trades),
        "win_rate_pct": round(win_rate, 1),
        "avg_hold_days": round(avg_hold_days, 1),
        "trades": trades[:10],  # 前10笔
        "equity_curve": equity_curve[-60:],  # 最近60天
    }


def load_stock_data(code: str) -> pd.DataFrame:
    """加载单只股票数据并计算指标"""
    csv_path = os.path.join(DATA_DIR, f"daily_{code}_qfq.csv")
    if not os.path.exists(csv_path):
        return None

    df = pd.read_csv(csv_path)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # 计算技术指标
    df = compute_all_indicators(df)

    # 计算 vol_ratio（量比 = 今日成交量 / 5日均量）
    df["vol_ma5"] = df["volume"].rolling(5).mean()
    df["vol_ratio"] = df["volume"] / df["vol_ma5"]
    df["vol_ratio"] = df["vol_ratio"].fillna(1.0)

    # 计算 pct_change
    df["pct_change"] = df["close"].pct_change() * 100
    df["pct_change"] = df["pct_change"].fillna(0.0)

    return df


def run_comparison(all_codes: List[str], strategies: List[str]) -> pd.DataFrame:
    """运行全部股票 × 全部策略的对比回测"""
    results = []

    for code in all_codes:
        print(f"  📊 {code} ...", flush=True)
        df = load_stock_data(code)
        if df is None or len(df) < 80:
            print(f"    跳过（数据不足）")
            continue

        for strategy_name in strategies:
            try:
                result = run_backtest_for_stock(code, df, strategy_name)
                if "error" in result:
                    print(f"    {strategy_name}: {result['error']}")
                else:
                    results.append(result)
                    print(f"    {strategy_name}: 收益={result['total_return_pct']:+.1f}% "
                          f"回撤={result['max_drawdown_pct']:.1f}% "
                          f"交易={result['num_trades']}笔 "
                          f"胜率={result['win_rate_pct']:.0f}%")
            except Exception as e:
                print(f"    {strategy_name}: 异常 {e}")
                import traceback
                traceback.print_exc()

    return pd.DataFrame(results)


def print_summary(df_results: pd.DataFrame):
    """打印汇总对比表"""
    if df_results.empty:
        print("\n⚠️ 无有效回测结果")
        return

    print("\n" + "=" * 80)
    print("📈  三策略对比回测汇总")
    print("=" * 80)

    # 按策略分组统计
    for strategy in df_results["strategy"].unique():
        sub = df_results[df_results["strategy"] == strategy]
        print(f"\n【{strategy}】共 {len(sub)} 只股票")
        print(f"  平均收益:   {sub['total_return_pct'].mean():+.1f}%")
        print(f"  平均回撤:   {sub['max_drawdown_pct'].mean():.1f}%")
        print(f"  平均夏普:   {sub['sharpe_ratio'].mean():.2f}")
        print(f"  平均交易次数: {sub['num_trades'].mean():.0f} 笔")
        print(f"  平均胜率:   {sub['win_rate_pct'].mean():.0f}%")
        print(f"  平均持仓天数: {sub['avg_hold_days'].mean():.1f} 天")

    # 明细表
    print("\n── 明细 ──────────────────────────────────────────────────────────────")
    print(f"{'代码':<8} {'策略':<18} {'收益%':>8} {'回撤%':>8} {'夏普':>6} {'交易':>6} {'胜率%':>6}")
    print("─" * 70)
    for _, row in df_results.iterrows():
        print(f"{row['code']:<8} {row['strategy']:<18} {row['total_return_pct']:>+7.1f} "
              f"{row['max_drawdown_pct']:>7.1f} {row['sharpe_ratio']:>5.2f} "
              f"{row['num_trades']:>5} {row['win_rate_pct']:>5.0f}")


if __name__ == "__main__":
    print("🚀 三策略对比回测 v1.0")
    print(f"数据目录: {DATA_DIR}")

    # 扫描可用股票代码
    csv_files = [f for f in os.listdir(DATA_DIR) if f.startswith("daily_") and f.endswith("_qfq.csv")]
    all_codes = sorted([f.replace("daily_", "").replace("_qfq.csv", "") for f in csv_files])
    print(f"发现 {len(all_codes)} 只股票: {all_codes}")

    strategies = ["mean_reversion", "trend_following", "adaptive"]
    print(f"策略: {strategies}")

    results_df = run_comparison(all_codes, strategies)

    # 保存结果
    output_path = os.path.join(PROJECT_ROOT, "data", "strategy_comparison.json")
    results_df.to_json(output_path, orient="records", indent=2, force_ascii=False)
    print(f"\n💾 结果已保存: {output_path}")

    print_summary(results_df)

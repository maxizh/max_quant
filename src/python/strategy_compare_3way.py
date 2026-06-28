"""
三策略对比回测 v4.0 — 最小可运行版
均值回归 / 趋势跟踪 / 自适应切换
"""

import sys, os, json
from typing import Dict
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))

from strategy import TrendStrategy as MeanReversion
from trend_following_strategy import TrendFollowingStrategy
from adaptive_strategy import AdaptiveStrategyRouter


# ── 指标计算（与 strategy.py analyze_dmi 完全一致）────────────
def calc_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    c, h, l = df['close'], df['high'], df['low']

    for p in [5, 10, 20, 60]:
        df[f'ma{p}'] = c.rolling(p).mean()

    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    df['macd_dif'] = ema12 - ema26
    df['macd_dea'] = df['macd_dif'].ewm(span=9, adjust=False).mean()
    df['macd_hist'] = df['macd_dif'] - df['macd_dea']

    lo9 = l.rolling(9).min()
    hi9 = h.rolling(9).max()
    rsv = (c - lo9) / (hi9 - lo9 + 1e-9) * 100
    df['kdj_k'] = rsv.ewm(com=2, adjust=False).mean()
    df['kdj_d'] = df['kdj_k'].ewm(com=2, adjust=False).mean()
    df['kdj_j'] = 3 * df['kdj_k'] - 2 * df['kdj_d']

    df['boll_mid'] = c.rolling(20).mean()
    s20 = c.rolling(20).std()
    df['boll_upper'] = df['boll_mid'] + 2 * s20
    df['boll_lower'] = df['boll_mid'] - 2 * s20

    d = c.diff()
    g = d.clip(lower=0)
    lo = -d.clip(upper=0)
    df['rsi6'] = 100 - 100 / (1 + g.rolling(6).mean() / (lo.rolling(6).mean() + 1e-9))
    df['rsi12'] = 100 - 100 / (1 + g.rolling(12).mean() / (lo.rolling(12).mean() + 1e-9))

    # DMI/ADX（与 strategy.py analyze_dmi 完全一致，不用 .values）
    hi = h.diff()
    lo = l.diff()
    pos_dm = np.where((hi > 0) & (hi > -lo), hi, 0.0)
    neg_dm = np.where((-lo > 0) & (-lo > hi), -lo, 0.0)
    tr = pd.concat([
        h - l,
        (h - c.shift()).abs(),
        (l - c.shift()).abs()
    ], axis=1).max(axis=1)
    tr14 = tr.rolling(14).mean()
    pos_di14 = pd.Series(pos_dm).rolling(14).mean() / (tr14 + 1e-9) * 100
    neg_di14 = pd.Series(neg_dm).rolling(14).mean() / (tr14 + 1e-9) * 100
    dx = (pos_di14 - neg_di14).abs() / (pos_di14 + neg_di14 + 1e-9) * 100
    adx = dx.rolling(14).mean()
    df['dmi_pdi'] = pos_di14
    df['dmi_mdi'] = neg_di14
    df['dmi_adx'] = adx

    df['atr'] = tr14

    # OBV
    obv = [0.0]
    for i in range(1, len(df)):
        if c.iloc[i] > c.iloc[i-1]:
            obv.append(obv[-1] + df['volume'].iloc[i])
        elif c.iloc[i] < c.iloc[i-1]:
            obv.append(obv[-1] - df['volume'].iloc[i])
        else:
            obv.append(obv[-1])
    df['obv'] = obv

    df['vol_ratio'] = df['volume'] / (df['volume'].rolling(5).mean() + 1e-9)
    return df


# ── 单策略回测 ────────────────────────────────────────────────
def run_backtest(df: pd.DataFrame, strategy_obj,
                 buy_thr=58, sell_thr=42,
                 initial_capital=100000.0) -> Dict:

    df = calc_indicators(df)
    df = df.dropna(subset=['ma60', 'dmi_adx']).reset_index(drop=True)
    if len(df) < 60:
        return dict(total_return=0, trade_count=0, error='数据不足')

    cash = initial_capital
    position = None
    trades = []
    portfolio_value = []
    C = 0.00025   # 佣金
    M = 5.0        # 最低佣金

    for i in range(len(df)):
        hist = df.iloc[:i+1]
        price = df.iloc[i]['close']
        date = str(df.iloc[i]['date'])[:10]

        try:
            sig = strategy_obj.generate_signal(hist)
            signal = sig.signal
            score = sig.score
        except Exception:
            signal, score = 'hold', 50

        # 止损
        if position and price <= position['stop_loss']:
            proceeds = position['shares'] * price * (1 - C) - M
            cash += proceeds
            trades.append(dict(action='stop_loss', date=date, price=round(price, 3),
                              pnl_pct=round((price - position['cost']) / position['cost'] * 100, 2)))
            position = None

        # 买入
        if signal == 'buy' and not position and score >= buy_thr:
            atr = float(hist['atr'].iloc[-1]) if not np.isnan(hist['atr'].iloc[-1]) else price * 0.02
            stop_dist = atr * 2.0
            risk_amt = cash * 0.02
            shares = int(risk_amt / (stop_dist * 100)) * 100
            shares = min(shares, int(cash / (price * 100)) * 100)
            if shares >= 100:
                cash -= shares * price * (1 + C) + M
                position = dict(shares=shares, cost=price,
                                stop_loss=price - stop_dist, entry_date=date)
                trades.append(dict(action='buy', date=date, price=round(price, 3),
                                  shares=shares, score=round(score, 1)))

        # 卖出
        elif signal == 'sell' and position and score <= sell_thr:
            proceeds = position['shares'] * price * (1 - C) - M
            cash += proceeds
            pnl = (price - position['cost']) / position['cost'] * 100
            trades.append(dict(action='sell', date=date, price=round(price, 3),
                              shares=position['shares'], pnl_pct=round(pnl, 2),
                              score=round(score, 1)))
            position = None

        pos_val = position['shares'] * price if position else 0
        portfolio_value.append(dict(date=date, value=round(cash + pos_val, 2)))

    if not portfolio_value:
        return dict(total_return=0, trade_count=0)

    vals = [pv['value'] for pv in portfolio_value]
    total_ret = (vals[-1] - initial_capital) / initial_capital * 100

    peak = vals[0]
    max_dd = 0.0
    for v in vals:
        if v > peak:
            peak = v
        dd = (peak - v) / peak * 100
        if dd > max_dd:
            max_dd = dd

    rets = [(vals[i] - vals[i-1]) / vals[i-1] for i in range(1, len(vals)) if vals[i-1] > 0]
    sharpe = (np.mean(rets) / (np.std(rets) + 1e-9)) * 252**0.5 if rets else 0.0

    sell_trades = [t for t in trades if t.get('action') == 'sell']
    win_rate = sum(1 for t in sell_trades if t.get('pnl_pct', 0) > 0) / max(len(sell_trades), 1) * 100

    return dict(
        total_return=round(total_ret, 2),
        max_drawdown=round(max_dd, 2),
        sharpe_ratio=round(sharpe, 2),
        win_rate=round(win_rate, 2),
        trade_count=len(trades),
        final_value=round(vals[-1], 2)
    )


# ── 主流程 ───────────────────────────────────────────────────
def run_comparison(data_dir: str, output_path: str = None) -> Dict:
    import glob

    strategies = dict(
        mean_reversion=MeanReversion(),
        trend_following=TrendFollowingStrategy(),
        adaptive=AdaptiveStrategyRouter(),
    )
    labels = dict(mean_reversion='均值回归', trend_following='趋势跟踪', adaptive='自适应')

    csv_files = sorted(glob.glob(os.path.join(data_dir, 'daily_*.csv')))
    results = {k: {} for k in strategies}

    for csv_file in csv_files:
        code = os.path.basename(csv_file).split('_')[1].split('.')[0]
        print(f"  📊 {code} ...", end=' ')

        try:
            df = pd.read_csv(csv_file)
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)
            if len(df) < 60:
                print("⏭️  跳过（数据不足）")
                continue

            benchmark = (df['close'].iloc[-1] / df['close'].iloc[0] - 1) * 100

            for key, obj in strategies.items():
                r = run_backtest(df, obj)
                r['benchmark_return'] = round(benchmark, 2)
                results[key][code] = r
                print(f"{labels[key]}:{r['total_return']:+.1f}%", end='  ')

            print()

        except Exception as e:
            print(f"❌ {e}")

    if output_path:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"\n  💾 结果已保存: {output_path}")

    return results


# ── 入口 ───────────────────────────────────────────────────
if __name__ == '__main__':
    proj = '/Users/maxwork/WorkBuddy/2026-06-26-02-03-27/max_quant_proj'
    data_dir = os.path.join(proj, 'data')
    output_path = os.path.join(data_dir, 'strategy_compare_3way.json')

    print("🚀 三策略对比回测 v4.0 启动 ...")
    results = run_comparison(data_dir, output_path=output_path)

    # 打印汇总
    print("\n" + "=" * 72)
    print("  📊 三策略对比汇总")
    print("=" * 72)

    all_codes = sorted(set(k for r in results.values() for k in r.keys()))
    for code in all_codes:
        print(f"\n  【{code}】")
        for key in ['mean_reversion', 'trend_following', 'adaptive']:
            if code in results[key]:
                r = results[key][code]
                lbl = {'mean_reversion': '均值回归', 'trend_following': '趋势跟踪', 'adaptive': '自适应'}[key]
                print(f"    {lbl:8s}: 收益{r['total_return']:>+7.1f}%  基准{r.get('benchmark_return',0):>+7.1f}%  "
                      f"回撤{r.get('max_drawdown',0):5.1f}%  夏普{r.get('sharpe_ratio',0):5.2f}  "
                      f"胜率{r.get('win_rate',0):5.1f}%  交易{r.get('trade_count',0):3d}次")

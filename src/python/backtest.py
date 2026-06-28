# -*- coding: utf-8 -*-
"""
量化趋势预测系统 - 回测引擎 v2.0
修复:
  - ATR动态止损(2.0x ATR)替代固定7%
  - 风险预算仓位管理(单笔风险≤2%总资金)
  - 准确计入买入佣金
  - 无风险利率1.5%(中国10年国债)
"""

import numpy as np
import pandas as pd
import json
import logging
from datetime import datetime
from typing import Dict, List
from dataclasses import dataclass, field, asdict

logger = logging.getLogger(__name__)


@dataclass
class TradeRecord:
    trade_id: int
    stock_code: str = ""
    entry_date: str = ""
    exit_date: str = ""
    entry_price: float = 0.0
    exit_price: float = 0.0
    direction: int = 1
    shares: int = 0
    gross_entry: float = 0.0
    gross_exit: float = 0.0
    pnl: float = 0.0
    pnl_pct: float = 0.0
    signal_score: float = 0.0
    hold_days: int = 0
    exit_reason: str = ""
    commission: float = 0.0


@dataclass
class BacktestResult:
    stock_code: str = ""
    stock_name: str = ""
    start_date: str = ""
    end_date: str = ""

    total_return_pct: float = 0.0
    annual_return_pct: float = 0.0
    benchmark_return_pct: float = 0.0
    excess_return_pct: float = 0.0

    max_drawdown_pct: float = 0.0
    max_drawdown_start: str = ""
    max_drawdown_end: str = ""

    total_trades: int = 0
    win_trades: int = 0
    lose_trades: int = 0
    win_rate: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    avg_win_pct: float = 0.0
    avg_lose_pct: float = 0.0
    profit_loss_ratio: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    largest_win_pct: float = 0.0
    largest_lose_pct: float = 0.0

    avg_hold_days: float = 0.0
    longest_hold_days: int = 0

    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    annual_volatility: float = 0.0

    equity_curve: List[Dict] = field(default_factory=list)
    drawdown_curve: List[Dict] = field(default_factory=list)
    trades_list: List[Dict] = field(default_factory=list)
    monthly_returns: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class BacktestEngine:
    """回测引擎 v2.3 — 支持日线+分钟级回测"""

    # 日线默认交易成本
    COMMISSION_RATE = 0.00025
    STAMP_TAX_RATE = 0.001
    SLIPPAGE_PCT = 0.001   # 日线滑点 0.1%
    MIN_COMMISSION = 5.0
    RF_ANNUAL = 0.015

    # 分钟级滑点（点差基准，A股 tick=0.01）
    MINUTE_SLIPPAGE_TICKS = 2  # 2个tick滑点

    def __init__(self,
                 initial_capital: float = 100000.0,
                 buy_threshold: float = 58,
                 sell_threshold: float = 42,
                 risk_per_trade_pct: float = 2.0,
                 atr_stop_multiplier: float = 2.0,
                 atr_take_profit_multiplier: float = 3.0,
                 trailing_stop: bool = True,
                 trailing_atr_mult: float = 2.0,
                 max_positions: int = 3,
                 max_position_pct: float = 95.0,
                 strategy_type: str = "mean_reversion",
                 bar_freq: str = "1d"):  # "1d"|"5min"|"15min"|"1min"
        self.initial_capital = initial_capital
        self.buy_threshold = buy_threshold
        self.sell_threshold = sell_threshold
        self.risk_per_trade_pct = risk_per_trade_pct
        self.atr_stop_multiplier = atr_stop_multiplier
        self.atr_tp_multiplier = atr_take_profit_multiplier
        self.trailing_stop = trailing_stop
        self.trailing_atr_mult = trailing_atr_mult
        self.max_positions = max_positions
        self.max_position_pct = max_position_pct
        self.strategy_type = strategy_type
        self.bar_freq = bar_freq

        # 年化因子
        if bar_freq == "1d":
            self.annual_factor = 252
        elif bar_freq in ("5min", "15min"):
            # 每天~48个5min bar 或 ~16个15min bar，实际交易约240min/天
            self.annual_factor = 252 * (4 if bar_freq == "15min" else 12)  # 保守估计
        elif bar_freq == "1min":
            self.annual_factor = 252 * 60  # 保守：每天60个有效分钟bar
        else:
            self.annual_factor = 252

        self.trades: List[TradeRecord] = []

    def calc_roundtrip_cost(self, amount: float, is_buy: bool) -> float:
        """计算单边手续费"""
        comm = amount * self.COMMISSION_RATE
        if not is_buy:
            comm += amount * self.STAMP_TAX_RATE
        return max(comm, self.MIN_COMMISSION)

    def _exec_price(self, close: float, is_buy: bool) -> float:
        """
        根据 bar_freq 计算执行价（含滑点）
        - 日线：百分比滑点（SLIPPAGE_PCT）
        - 分钟线：固定点差滑点（MINUTE_SLIPPAGE_TICKS × 0.01）
        """
        if self.bar_freq == "1d":
            pct = self.SLIPPAGE_PCT
            return close * (1 + pct) if is_buy else close * (1 - pct)
        else:
            # 分钟线：tick级滑点（A股最小变动单位 0.01）
            tick_slippage = self.MINUTE_SLIPPAGE_TICKS * 0.01
            return close + tick_slippage if is_buy else close - tick_slippage

    def run_backtest(self, df: pd.DataFrame, signals_df: pd.DataFrame,
                     stock_code: str = "unknown", stock_name: str = "未知") -> BacktestResult:
        """执行回测"""

        # 兼容 date / datetime 列名（分钟线用 datetime）
        df = df.copy()
        if "date" not in df.columns and "datetime" in df.columns:
            df["date"] = df["datetime"]
        signals_df = signals_df.copy()
        if "date" not in signals_df.columns and "datetime" in signals_df.columns:
            signals_df["date"] = signals_df["datetime"]

        capital = self.initial_capital
        self.trades = []

        # 持仓 = {entry_price, shares, entry_date, entry_commission, signal_score}
        positions = []
        peak_equity = capital
        base_equity_arr = [capital]  # 初始基准权益

        daily_equity = []
        drawdown_data = []
        monthly_pnl = {}
        trade_id = 0

        if "date" in signals_df.columns:
            signals_df = signals_df.set_index("date")

        logger.info(f"Backtest {stock_code} ({stock_name}): {len(df)} bars, "
                     f"buy≥{self.buy_threshold}, sell≤{self.sell_threshold}, "
                     f"risk={self.risk_per_trade_pct}%, stop={self.atr_stop_multiplier}×ATR")

        for i, (idx, row) in enumerate(df.iterrows()):
            date_str = str(row["date"])[:10]
            close = row.get("close", 0)
            if pd.isna(close) or close <= 0:
                continue

            # 当前权益
            pos_value = sum(p["shares"] * close for p in positions)
            current_equity = capital + pos_value

            daily_equity.append({
                "date": date_str, "equity": round(current_equity, 2),
                "price": round(close, 3),
                "position": sum(p["shares"] for p in positions)
            })

            # 峰值回撤
            if current_equity > peak_equity:
                peak_equity = current_equity
            dd = (peak_equity - current_equity) / peak_equity * 100 if peak_equity > 0 else 0
            drawdown_data.append({"date": date_str, "drawdown": round(dd, 2)})

            # 月度
            month_key = date_str[:7]
            if i > 0 and len(daily_equity) >= 2:
                prev = daily_equity[-2]["equity"]
                day_ret = (current_equity - prev) / prev * 100 if prev > 0 else 0
                monthly_pnl[month_key] = monthly_pnl.get(month_key, 0) + day_ret

            # ── 信号 ──
            current_score = None
            if date_str in signals_df.index:
                sr = signals_df.loc[date_str]
                if isinstance(sr, pd.DataFrame):
                    sr = sr.iloc[0]
                current_score = sr.get("score", 50)

            # ── ATR ──
            atr = row.get("atr", 0)
            if pd.isna(atr) or atr <= 0:
                atr = close * 0.03  # fallback 3%

            # ── 检查现有持仓: 浮动止损 / 止盈 / 信号反转 ──
            still_holding = []
            for p in positions:
                entry = p["entry_price"]
                shares = p["shares"]
                days_held = 0
                try:
                    d1 = datetime.strptime(p["entry_date"][:10], "%Y-%m-%d")
                    d2 = datetime.strptime(date_str[:10], "%Y-%m-%d")
                    days_held = (d2 - d1).days
                except:
                    pass

                pnl_pct = (close - entry) / entry * 100 if entry > 0 else 0

                # 浮动止损: 从未低于 (entry-2*ATR), 随价格上涨上移
                if self.trailing_stop:
                    init_trail = entry - self.trailing_atr_mult * atr
                    old_trail = p.get("trailing_stop", init_trail)
                    new_trail = max(old_trail, close - self.trailing_atr_mult * atr)
                    p["trailing_stop"] = new_trail
                    stop_price = new_trail
                else:
                    stop_price = entry - self.atr_stop_multiplier * atr

                # 止盈价 (不变)
                tp_price = entry + self.atr_tp_multiplier * atr

                exit_reason = ""
                should_exit = False

                # 浮动止损: 不管盈亏都触发; 固定止损: 只有亏损才触发
                if self.trailing_stop:
                    if close <= stop_price and pnl_pct > 0:
                        should_exit = True
                        exit_reason = f"浮动止盈({self.trailing_atr_mult}×ATR)"
                    elif close <= entry - self.atr_stop_multiplier * atr and pnl_pct < 0:
                        should_exit = True
                        exit_reason = f"硬止损({self.atr_stop_multiplier}×ATR)"
                else:
                    if close <= stop_price and pnl_pct < 0:
                        should_exit = True
                        exit_reason = f"ATR止损({self.atr_stop_multiplier}×ATR)"

                if close >= tp_price and pnl_pct > 0:
                    should_exit = True
                    exit_reason = f"ATR止盈({self.atr_tp_multiplier}×ATR)"
                elif current_score is not None and current_score <= self.sell_threshold:
                    should_exit = True
                    exit_reason = f"信号反转(评分{current_score:.0f})"

                if should_exit:
                    exec_price = self._exec_price(close, False)
                    gross_exit = shares * exec_price
                    exit_comm = self.calc_roundtrip_cost(gross_exit, False)
                    net_exit = gross_exit - exit_comm

                    gross_entry = p.get("gross_entry", entry * shares)
                    pnl = net_exit - gross_entry
                    pnl_pct = (net_exit - gross_entry) / gross_entry * 100

                    trade_id += 1
                    self.trades.append(TradeRecord(
                        trade_id=trade_id, stock_code=stock_code,
                        entry_date=p["entry_date"][:10], exit_date=date_str,
                        entry_price=entry, exit_price=close,
                        shares=shares,
                        gross_entry=gross_entry, gross_exit=gross_exit,
                        pnl=round(pnl, 2), pnl_pct=round(pnl_pct, 2),
                        signal_score=p.get("signal_score", 0),
                        hold_days=days_held, exit_reason=exit_reason,
                        commission=round(p.get("entry_commission", 0) + exit_comm, 2)
                    ))

                    capital += net_exit
                else:
                    still_holding.append(p)

            positions = still_holding

            # ── 开仓 ──
            if (current_score is not None and current_score >= self.buy_threshold
                    and len(positions) < self.max_positions
                    and capital > self.initial_capital * 0.05):  # 至少5%本金才开仓

                # 风险预算: 单笔最多亏 risk_per_trade_pct% 的总资金
                max_loss_per_trade = current_equity * (self.risk_per_trade_pct / 100)

                # 止损距离 (点数)
                stop_distance = self.atr_stop_multiplier * atr
                if stop_distance <= 0 or close <= 0:
                    continue

                # 最大买入股数 = max_loss_per_trade / stop_distance
                max_shares_by_risk = max_loss_per_trade / stop_distance

                # 资金约束: 最多花 available capital * max_position_pct%
                max_shares_by_capital = capital * (self.max_position_pct / 100) / self._exec_price(close, True)

                shares = int(min(max_shares_by_risk, max_shares_by_capital) / 100) * 100
                if shares < 100:
                    continue

                buy_price = self._exec_price(close, True)
                gross_entry = shares * buy_price
                entry_comm = self.calc_roundtrip_cost(gross_entry, True)
                actual_cost = gross_entry + entry_comm

                if actual_cost > capital:
                    # 缩减仓位
                    shares = int((capital - entry_comm) / buy_price / 100) * 100
                    if shares < 100:
                        continue
                    gross_entry = shares * buy_price
                    entry_comm = self.calc_roundtrip_cost(gross_entry, True)
                    actual_cost = gross_entry + entry_comm

                if actual_cost <= capital:
                    capital -= actual_cost
                    positions.append({
                        "entry_price": buy_price,
                        "shares": shares,
                        "entry_date": date_str,
                        "entry_commission": entry_comm,
                        "gross_entry": gross_entry,
                        "signal_score": current_score,
                    })

        # ── 期末平仓 ──
        final_close = df["close"].iloc[-1] if len(df) > 0 else 0
        for p in positions:
            exec_price = self._exec_price(final_close, False)
            gross_exit = p["shares"] * exec_price
            exit_comm = self.calc_roundtrip_cost(gross_exit, False)
            net_exit = gross_exit - exit_comm

            gross_entry = p.get("gross_entry", p["entry_price"] * p["shares"])
            pnl = net_exit - gross_entry
            pnl_pct = (net_exit - gross_entry) / gross_entry * 100

            try:
                d1 = datetime.strptime(p["entry_date"][:10], "%Y-%m-%d")
                d2 = datetime.strptime(str(df["date"].iloc[-1])[:10], "%Y-%m-%d")
                days = (d2 - d1).days
            except:
                days = 0

            trade_id += 1
            self.trades.append(TradeRecord(
                trade_id=trade_id, stock_code=stock_code,
                entry_date=p["entry_date"][:10], exit_date=str(df["date"].iloc[-1])[:10],
                entry_price=p["entry_price"], exit_price=final_close,
                shares=p["shares"],
                gross_entry=gross_entry, gross_exit=gross_exit,
                pnl=round(pnl, 2), pnl_pct=round(pnl_pct, 2),
                signal_score=p.get("signal_score", 0),
                hold_days=days, exit_reason="期末平仓",
                commission=round(p.get("entry_commission", 0) + exit_comm, 2)
            ))

            capital += net_exit

        return self._calc_stats(df, daily_equity, drawdown_data, monthly_pnl,
                                stock_code, stock_name)

    def _calc_stats(self, df, equity_data, drawdown_data, monthly_pnl,
                    stock_code, stock_name):
        result = BacktestResult(
            stock_code=stock_code, stock_name=stock_name,
            start_date=str(df["date"].iloc[0])[:10],
            end_date=str(df["date"].iloc[-1])[:10],
        )

        final_equity = equity_data[-1]["equity"] if equity_data else self.initial_capital
        result.total_return_pct = round((final_equity - self.initial_capital) / self.initial_capital * 100, 2)

        days = len(equity_data)
        if days > 365:
            r = (final_equity / self.initial_capital) ** (1 / max(days/252, 0.01)) - 1
            result.annual_return_pct = round(r * 100, 2)
        elif days > 30:
            result.annual_return_pct = round(result.total_return_pct / days * 252, 2)

        first_close = df["close"].iloc[0]
        last_close = df["close"].iloc[-1]
        result.benchmark_return_pct = round((last_close - first_close) / first_close * 100, 2)
        result.excess_return_pct = round(result.total_return_pct - result.benchmark_return_pct, 2)

        if drawdown_data:
            max_dd_entry = max(drawdown_data, key=lambda x: x["drawdown"])
            result.max_drawdown_pct = round(max_dd_entry["drawdown"], 2)
            result.max_drawdown_start = max_dd_entry.get("date", "")

        result.equity_curve = equity_data
        result.drawdown_curve = drawdown_data
        result.total_trades = len(self.trades)

        if self.trades:
            wins = [t for t in self.trades if t.pnl > 0]
            losses = [t for t in self.trades if t.pnl <= 0]
            result.win_trades = len(wins)
            result.lose_trades = len(losses)
            result.win_rate = round(len(wins) / len(self.trades) * 100, 1)

            result.avg_win = round(np.mean([t.pnl for t in wins]), 2) if wins else 0
            result.avg_loss = round(abs(np.mean([t.pnl for t in losses])), 2) if losses else 0
            result.avg_win_pct = round(np.mean([t.pnl_pct for t in wins]), 2) if wins else 0
            result.avg_lose_pct = round(np.mean([t.pnl_pct for t in losses]), 2) if losses else 0

            if result.avg_lose_pct != 0:
                result.profit_loss_ratio = round(abs(result.avg_win_pct / result.avg_lose_pct), 2)

            result.largest_win = round(max(t.pnl for t in self.trades), 2)
            result.largest_loss = round(min(t.pnl for t in self.trades), 2)
            result.largest_win_pct = round(max(t.pnl_pct for t in self.trades), 2)
            result.largest_lose_pct = round(min(t.pnl_pct for t in self.trades), 2)
            result.avg_hold_days = round(np.mean([t.hold_days for t in self.trades]), 1)
            result.longest_hold_days = max(t.hold_days for t in self.trades)

        result.trades_list = [asdict(t) for t in self.trades]

        # 日收益率 → 夏普/索提诺
        if len(equity_data) > 30:
            daily_ret = []
            for j in range(1, len(equity_data)):
                prev = max(equity_data[j-1]["equity"], 1)
                r = (equity_data[j]["equity"] - prev) / prev
                daily_ret.append(r)

            if daily_ret:
                ret_arr = np.array(daily_ret)
                std_d = np.std(ret_arr)
                if std_d > 0 and not np.isnan(std_d) and not np.isinf(std_d):
                    result.annual_volatility = round(std_d * np.sqrt(252) * 100, 2)

                    rf_d = self.RF_ANNUAL / 252
                    excess = ret_arr - rf_d
                    std_excess = np.std(excess)
                    if std_excess > 0 and not np.isnan(std_excess) and not np.isinf(std_excess):
                        sharpe = np.mean(excess) / std_excess * np.sqrt(252)
                        result.sharpe_ratio = round(sharpe, 2) if not np.isinf(sharpe) else 99.0

                    downside = ret_arr[ret_arr < 0]
                    if len(downside) > 0:
                        std_dn = np.std(downside)
                        if std_dn > 0 and not np.isnan(std_dn):
                            sortino = np.mean(excess) / std_dn * np.sqrt(252)
                            result.sortino_ratio = round(sortino, 2) if not np.isinf(sortino) else 99.0

                if result.max_drawdown_pct > 0.1 and result.annual_return_pct:
                    result.calmar_ratio = round(abs(result.annual_return_pct / result.max_drawdown_pct), 2)

        result.monthly_returns = {k: round(v, 2) for k, v in monthly_pnl.items()}
        return result


def run_full_backtest(stock_codes=None, start_date="20220101", initial_capital=100000):
    from data_fetcher import DataFetcher
    from indicators import compute_all_indicators
    from strategy import TrendStrategy

    fetcher = DataFetcher()
    strategy = TrendStrategy()
    engine = BacktestEngine(initial_capital=initial_capital)

    if stock_codes is None:
        stock_codes = ["002182", "601868"]

    results = {}
    for code in stock_codes:
        name = fetcher.get_stock_name(code)
        print(f"\n{'='*60}")
        print(f"回测: {name} ({code})")
        print(f"{'='*60}")
        try:
            df = fetcher.fetch_daily_kline(code, start_date=start_date)
            if len(df) < 260:
                print(f"  数据不足({len(df)}条)，跳过")
                continue
            df = compute_all_indicators(df)
            signals = strategy.generate_historical_signals(df)
            bt = engine.run_backtest(df, signals, code, name)
            results[code] = bt

            print(f"  总收益率:   {bt.total_return_pct:+.2f}%")
            print(f"  年化收益:   {bt.annual_return_pct:+.2f}%")
            print(f"  基准收益:   {bt.benchmark_return_pct:+.2f}%")
            print(f"  超额收益:   {bt.excess_return_pct:+.2f}%")
            print(f"  最大回撤:   {bt.max_drawdown_pct:.2f}%")
            print(f"  夏普比率:   {bt.sharpe_ratio:.2f}")
            print(f"  胜率:       {bt.win_rate:.1f}% ({bt.win_trades}/{bt.total_trades}笔)")
            print(f"  盈亏比:     {bt.profit_loss_ratio:.2f}")
            print(f"  均盈/均亏:  +{bt.avg_win:.0f}/-{bt.avg_loss:.0f}")
        except Exception as e:
            print(f"  ❌ 失败: {e}")
            import traceback; traceback.print_exc()

    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    results = run_full_backtest(stock_codes=["002182"], start_date="20220101")

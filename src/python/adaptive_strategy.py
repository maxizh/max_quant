# -*- coding: utf-8 -*-
"""
策略自适应路由器 v1.0
根据市场状态（ADX趋势强度）自动选择最优策略
"""

import pandas as pd
import numpy as np
from typing import Dict, Tuple, Optional
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from strategy import TrendStrategy as MeanReversionStrategy
from trend_following_strategy import TrendFollowingStrategy


def _signal_to_int(signal_str: str) -> int:
    """将信号文字转为 int（兼容回测引擎）"""
    s = signal_str.strip()
    # 趋势策略信号
    if s in ("趋势买入", "趋势建仓"):
        return 1
    # 均值回归策略信号
    if s in ("买入", "强烈买入"):
        return 1
    # 自适应/混合信号（英文）
    if s == "buy":
        return 1
    # 卖出信号
    if s in ("卖出", "强烈卖出", "趋势卖出", "减仓观望"):
        return -1
    if s == "sell":
        return -1
    return 0


class AdaptiveStrategyRouter:
    """
    自适应策略路由器

    核心逻辑：
    - ADX > 25：强趋势 → 100% 趋势跟踪策略
    - ADX < 20：震荡市 → 100% 均值回归策略
    - 20 <= ADX <= 25：混合区 → 线性插值权重

    额外过滤条件：
    - 成交量确认（趋势策略需放量确认）
    - 波动率过滤（ATR%过高时降低仓位）
    """

    # 策略切换阈值
    ADX_STRONG_TREND = 25
    ADX_WEAK_TREND = 20

    # 成交量确认（趋势策略）
    VOL_RATIO_MIN = 1.2  # 量比需 > 1.2

    # ATR 波动率过滤
    ATR_PCT_HIGH = 5.0  # ATR% > 5% 视为高波动

    def __init__(self):
        self.mean_reversion = MeanReversionStrategy()
        self.trend_following = TrendFollowingStrategy()

    def _calc_adx(self, df: pd.DataFrame, period: int = 14) -> float:
        """计算当前 ADX 值"""
        if len(df) < period + 10:
            return 20.0  # 数据不足，默认中等趋势

        # 使用 DMI 指标（已在 indicators.py 中计算）
        if 'dmi_adx' in df.columns:
            adx = df['dmi_adx'].iloc[-1]
            return float(adx) if not np.isnan(adx) else 20.0

        # 手动计算 ADX
        return self._manual_adx(df, period)

    def _manual_adx(self, df: pd.DataFrame, period: int = 14) -> float:
        """手动计算 ADX"""
        try:
            high = df['high'].values
            low = df['low'].values
            close = df['close'].values

            # True Range
            tr = np.maximum.reduce([
                high[1:] - low[1:],
                np.abs(high[1:] - close[:-1]),
                np.abs(low[1:] - close[:-1])
            ])

            # Directional Movement
            up_move = high[1:] - high[:-1]
            down_move = low[:-1] - low[1:]

            pos_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
            neg_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)

            # 平滑（简单移动平均）
            tr_smooth = pd.Series(tr).rolling(period).mean().values
            pos_dm_smooth = pd.Series(pos_dm).rolling(period).mean().values
            neg_dm_smooth = pd.Series(neg_dm).rolling(period).mean().values

            # +DI, -DI
            pos_di = 100 * pos_dm_smooth / (tr_smooth + 1e-9)
            neg_di = 100 * neg_dm_smooth / (tr_smooth + 1e-9)

            # DX, ADX
            dx = 100 * np.abs(pos_di - neg_di) / (pos_di + neg_di + 1e-9)
            adx = pd.Series(dx).rolling(period).mean().values

            return float(adx[-1]) if not np.isnan(adx[-1]) else 20.0

        except Exception:
            return 20.0

    def _get_vol_ratio(self, df: pd.DataFrame) -> float:
        """获取量比"""
        if 'vol_ratio' in df.columns:
            vr = df['vol_ratio'].iloc[-1]
            return float(vr) if not np.isnan(vr) else 1.0

        # 手动计算量比（今日成交量 / 5日均量）
        if len(df) >= 6:
            vol_today = df['volume'].iloc[-1]
            vol_ma5 = df['volume'].iloc[-6:-1].mean()
            return float(vol_today / vol_ma5) if vol_ma5 > 0 else 1.0

        return 1.0

    def _get_atr_pct(self, df: pd.DataFrame) -> float:
        """获取 ATR%（ATR / 收盘价）"""
        if 'atr' in df.columns:
            atr = df['atr'].iloc[-1]
            close = df['close'].iloc[-1]
            return float(atr / close * 100) if close > 0 else 3.0

        return 3.0  # 默认中等波动

    def _select_strategy(self, df: pd.DataFrame) -> Tuple[str, float]:
        """
        根据市场状态选择策略

        Returns:
            (strategy_type, trend_weight)
            trend_weight: 0.0 = 全均值回归, 1.0 = 全趋势跟踪
        """
        adx = self._calc_adx(df)

        if adx > self.ADX_STRONG_TREND:
            return 'trend', 1.0
        elif adx < self.ADX_WEAK_TREND:
            return 'mean_reversion', 0.0
        else:
            # 线性插值：20 -> 0.0, 25 -> 1.0
            weight = (adx - self.ADX_WEAK_TREND) / (self.ADX_STRONG_TREND - self.ADX_WEAK_TREND)
            return 'mixed', weight

    def generate_signal(self, df: pd.DataFrame) -> dict:
        """
        生成自适应信号

        Returns:
            dict with keys:
            - signal: str ('buy'/'sell'/'hold' 或中文信号)
            - score: float (0-100)
            - strategy_used: str
            - adx: float
            - trend_weight: float
            - stop_loss: float
            - take_profit: float
            - filter_reason: list[str]
        """
        adx = self._calc_adx(df)
        strategy_type, trend_weight = self._select_strategy(df)

        # 生成两个策略的信号
        sig_mr = self.mean_reversion.generate_signal(df)
        sig_tf = self.trend_following.generate_signal(df)

        # 加权综合评分
        if strategy_type == 'trend':
            final_score = sig_tf.score
            final_signal = sig_tf.signal  # 中文："趋势买入" 等
            strategy_used = 'trend_following'
        elif strategy_type == 'mean_reversion':
            final_score = sig_mr.score
            final_signal = sig_mr.signal  # 中文："买入" 等
            strategy_used = 'mean_reversion'
        else:  # mixed
            final_score = sig_mr.score * (1 - trend_weight) + sig_tf.score * trend_weight

            # 信号决策：加权后取信号
            if final_score >= 58:
                final_signal = 'buy'
            elif final_score <= 42:
                final_signal = 'sell'
            else:
                final_signal = 'hold'

            strategy_used = f'adaptive({trend_weight:.1f})'

        # 额外过滤：趋势策略需要成交量确认
        vol_ratio = self._get_vol_ratio(df)
        atr_pct = self._get_atr_pct(df)

        filter_reason = []

        # 过滤1：趋势策略买入时需放量确认
        if final_signal == 'buy' and strategy_type == 'trend':
            if vol_ratio < self.VOL_RATIO_MIN:
                final_signal = 'hold'
                final_score = 50
                filter_reason.append(f'量比不足({vol_ratio:.1f}<{self.VOL_RATIO_MIN})')

        # 过滤2：高波动率时降低评分（防止追高）
        if atr_pct > self.ATR_PCT_HIGH:
            final_score *= 0.8
            filter_reason.append(f'高波动({atr_pct:.1f}%)')

        # 决定用哪个策略的止损/止盈
        if strategy_used.startswith('trend'):
            stop_loss = sig_tf.stop_loss
            take_profit = sig_tf.take_profit
        else:
            stop_loss = sig_mr.stop_loss
            take_profit = sig_mr.take_profit

        return {
            'signal': final_signal,
            'score': round(final_score, 1),
            'strategy_used': strategy_used,
            'adx': round(adx, 1),
            'trend_weight': round(trend_weight, 2),
            'vol_ratio': round(vol_ratio, 2),
            'atr_pct': round(atr_pct, 2),
            'stop_loss': stop_loss,
            'take_profit': take_profit,
            'filter_reason': filter_reason,
        }

    def generate_historical_signals(self, df: pd.DataFrame,
                                    warmup: int = 60) -> pd.DataFrame:
        """
        为历史数据逐行生成自适应策略信号（用于回测）

        Args:
            df: 已计算好技术指标的 DataFrame
            warmup: 热身期（前warmup根bar只计算不输出信号）

        Returns:
            DataFrame with columns:
            - date, score, signal_type, signal,
            - strategy_used, adx, trend_weight
        """
        records = []
        df = df.reset_index(drop=True)

        for i in range(warmup, len(df)):
            sub = df.iloc[:i+1].copy()
            try:
                sig = self.generate_signal(sub)
                records.append({
                    "date": sub["date"].iloc[-1],
                    "score": sig['score'],
                    "signal_type": _signal_to_int(sig['signal']),
                    "signal": sig['signal'],
                    "strategy_used": sig['strategy_used'],
                    "adx": sig['adx'],
                    "trend_weight": sig['trend_weight'],
                })
            except Exception:
                continue

        return pd.DataFrame(records)


if __name__ == '__main__':
    # 简单测试
    router = AdaptiveStrategyRouter()

    # 创建模拟数据
    dates = pd.date_range('2023-01-01', periods=300)
    df = pd.DataFrame({
        'date': dates,
        'open': np.random.normal(20, 2, 300).cumsum() + 100,
        'high': np.random.normal(20, 2, 300).cumsum() + 102,
        'low': np.random.normal(20, 2, 300).cumsum() + 98,
        'close': np.random.normal(20, 2, 300).cumsum() + 100,
        'volume': np.random.randint(1000, 10000, 300),
    })

    # 添加指标
    for period in [5, 10, 20, 60]:
        df[f'ma{period}'] = df['close'].rolling(period).mean()
    df['macd_dif'] = 1.0
    df['macd_dea'] = 0.8
    df['macd_hist'] = 0.2
    df['kdj_k'] = 50
    df['kdj_d'] = 50
    df['kdj_j'] = 50
    df['boll_upper'] = 105
    df['boll_mid'] = 100
    df['boll_lower'] = 95
    df['rsi6'] = 55
    df['rsi12'] = 50
    df['dmi_pdi'] = 30
    df['dmi_mdi'] = 20
    df['dmi_adx'] = 35  # 强趋势
    df['atr'] = 2.0
    df['obv'] = 100000
    df['vol_ratio'] = 1.5

    sig = router.generate_signal(df)
    print(f"策略选择: {sig['strategy_used']}")
    print(f"ADX: {sig['adx']:.1f}")
    print(f"信号: {sig['signal']} (评分 {sig['score']:.1f})")
    print(f"过滤原因: {sig['filter_reason']}")

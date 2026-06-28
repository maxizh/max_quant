# -*- coding: utf-8 -*-
"""
趋势跟踪策略 v1.0 — 替代原有均值回归型策略

核心思路：
1. 趋势确认优先 — ADX>25才认为有趋势，否则不操作
2. 突破买入 — 价格创N日新高 + 放量，而非超卖抄底
3. 均线多头排列确认趋势方向
4. 止损放宽 — ATR×3，让利润奔跑
5. 持仓时间更长 — 趋势不破不止盈

评分逻辑（0-100）：
- 趋势强度(ADX)      0-20分
- 均线趋势             0-25分
- 突破信号             0-20分
- MACD动能            0-15分
- 成交量确认           0-10分
- 趋势延续评分         0-10分
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field, asdict


@dataclass
class TFSignal:
    """趋势跟踪策略信号输出"""
    signal: str             # 信号文字
    signal_type: int        # 1=买入 -1=卖出 0=持有
    score: float            # 综合评分 0-100
    trend_strength: str     # 趋势强度：强/中/弱/无

    # 各维度评分
    adx_score: float = 0      # 趋势强度 0-20
    ma_score: float = 0       # 均线趋势 0-25
    breakout_score: float = 0  # 突破信号 0-20
    macd_score: float = 0     # MACD动能 0-15
    volume_score: float = 0    # 成交量 0-10
    continuation_score: float = 0  # 趋势延续 0-10

    # 关键价格
    entry_price: float = 0    # 建议入场价
    stop_loss: float = 0       # ATR动态止损价
    trailing_stop: float = 0    # 浮动止损价
    take_profit: float = 0     # 趋势目标价（ATR×5）

    # 分析文本
    analysis: str = ""

    def to_dict(self):
        return asdict(self)


class TrendFollowingStrategy:
    """
    趋势跟踪策略

    买入条件（需同时满足）：
    1. ADX > 25（有趋势）
    2. +DI > -DI（多方主导）
    3. 价格创20日新高 或 MA5>MA10>MA20（多头排列）
    4. 放量（量比>1.3）或MACD红柱放大

    卖出条件（满足任一）：
    1. 收盘价跌破 MA20（趋势破坏）
    2. ADX < 20 且 +DI < -DI（趋势结束）
    3. MACD死叉 且 价格跌破前低
    4. 止损触发（ATR×3）
    """

    def __init__(self,
                 adx_threshold: float = 25,
                 breakout_lookback: int = 20,
                 stop_atr_mult: float = 3.0,
                 take_profit_atr_mult: float = 5.0,
                 trailing_atr_mult: float = 2.5,
                 buy_score_threshold: float = 60,
                 sell_score_threshold: float = 40):
        self.adx_threshold = adx_threshold
        self.breakout_lookback = breakout_lookback
        self.stop_atr_mult = stop_atr_mult
        self.tp_atr_mult = take_profit_atr_mult
        self.trailing_atr_mult = trailing_atr_mult
        self.buy_threshold = buy_score_threshold
        self.sell_threshold = sell_score_threshold

    @staticmethod
    def _safe(df: pd.DataFrame, col: str, idx: int = -1, default=0):
        try:
            val = df[col].iloc[idx]
            return val if not pd.isna(val) else default
        except Exception:
            return default

    def analyze_adx(self, df: pd.DataFrame) -> Tuple[float, str, str]:
        """
        ADX趋势强度分析（0-20分）
        20分：ADX>40 极强趋势
        15分：ADX>30 强趋势
        10分：ADX>25 中等趋势
         5分：ADX>20 弱趋势
         0分：ADX<=20 无趋势
        """
        adx = self._safe(df, "dmi_adx", -1)
        pdi = self._safe(df, "dmi_pdi", -1)
        mdi = self._safe(df, "dmi_mdi", -1)

        if adx <= 0:
            return 0, "ADX数据不足", "无"

        # 趋势强度评分
        if adx > 40:
            score, trend = 20, "强"
        elif adx > 30:
            score, trend = 15, "强"
        elif adx > 25:
            score, trend = 10, "中"
        elif adx > 20:
            score, trend = 5, "弱"
        else:
            score, trend = 0, "无"

        # 方向确认：+DI > -DI 才做多
        direction_ok = pdi > mdi * 1.1
        analysis = f"ADX={adx:.1f} {trend}趋势 | +DI={pdi:.1f} -DI={mdi:.1f}"
        if not direction_ok:
            score = max(0, score - 5)
            analysis += " (方向未确认)"

        return score, analysis, trend

    def analyze_ma_trend(self, df: pd.DataFrame) -> Tuple[float, str]:
        """
        均线趋势分析（0-25分）
        趋势跟踪核心：只认多头排列 + 均线向上
        """
        score = 0
        parts = []

        close = df["close"].iloc[-1]
        ma5 = self._safe(df, "ma5", -1)
        ma10 = self._safe(df, "ma10", -1)
        ma20 = self._safe(df, "ma20", -1)
        ma60 = self._safe(df, "ma60", -1)

        # 1. 多头排列（15分）
        if ma5 > 0 and ma10 > 0 and ma20 > 0:
            if ma5 > ma10 > ma20:
                score += 15
                parts.append("均线完美多头排列")
            elif ma5 > ma10:
                score += 8
                parts.append("短期均线偏多")
            else:
                parts.append("短期均线未多头排列")

        # 2. 均线斜率向上（10分）
        for period in [5, 20]:
            col = f"ma{period}"
            if col in df.columns and len(df) >= period + 5:
                recent = df[col].dropna().tail(5)
                if len(recent) >= 2:
                    slope = (recent.iloc[-1] - recent.iloc[0]) / recent.iloc[0] * 100
                    if slope > 1.5:
                        score += 5
                        parts.append(f"MA{period}向上({slope:.1f}%)")
                        break
                    elif slope < -1.5:
                        score = max(0, score - 5)
                        parts.append(f"MA{period}向下({slope:.1f}%)")
                        break

        # 3. 价格在MA20上方（加分）
        if ma20 > 0 and close > ma20:
            score += 5
            parts.append(f"价格在MA20上方+{(close/ma20-1)*100:.1f}%")
        elif ma20 > 0 and close < ma20:
            score = max(0, score - 5)
            parts.append(f"价格在MA20下方")

        return min(25, max(0, score)), " | ".join(parts)

    def analyze_breakout(self, df: pd.DataFrame) -> Tuple[float, str]:
        """
        突破信号分析（0-20分）
        价格创N日新高 + 放量 = 最强突破信号
        """
        score = 0
        parts = []

        if len(df) < self.breakout_lookback + 5:
            return 0, "数据不足，无法判断突破"

        close_now = df["close"].iloc[-1]
        high_now = df["high"].iloc[-1]

        # 1. N日新高判断
        recent_high = df["high"].iloc[-self.breakout_lookback-1:-1].max()
        is_new_high = high_now >= recent_high * 1.002  # 0.2%缓冲

        if is_new_high:
            score += 12
            parts.append(f"创{self.breakout_lookback}日新高")
        else:
            # 接近前高也算
            if close_now >= recent_high * 0.98:
                score += 6
                parts.append("接近前高")

        # 2. 放量确认
        vol_ratio = self._safe(df, "vol_ratio", -1)
        if not pd.isna(vol_ratio):
            if vol_ratio > 2.0:
                score += 8
                parts.append(f"放量突破(量比{vol_ratio:.1f})")
            elif vol_ratio > 1.5:
                score += 4
                parts.append(f"温和放量(量比{vol_ratio:.1f})")
            elif vol_ratio < 0.8:
                score = max(0, score - 4)
                parts.append("缩量，突破可信度低")

        # 3. 收盘价站稳前高
        if is_new_high and close_now >= recent_high:
            score += 5
            parts.append("收盘价站稳前高")

        return min(20, score), " | ".join(parts)

    def analyze_macd_momentum(self, df: pd.DataFrame) -> Tuple[float, str]:
        """
        MACD动能分析（0-15分）
        趋势跟踪：只关注DIF在零轴上方 + 红柱放大
        """
        score = 7
        parts = []

        dif = self._safe(df, "macd_dif", -1)
        dea = self._safe(df, "macd_dea", -1)
        hist = self._safe(df, "macd_hist", -1)
        hist_prev = self._safe(df, "macd_hist", -2)

        if dif == 0:
            return 7, "MACD数据不足"

        # 1. DIF位置（零轴上方=趋势多头）
        if dif > 0:
            score += 4
            parts.append(f"DIF零轴上方({dif:.3f})")
        else:
            score -= 3
            parts.append(f"DIF零轴下方({dif:.3f})")

        # 2. DIF > DEA（多头格局）
        if dif > dea:
            score += 3
            parts.append("DIF>DEA 多头格局")
        else:
            score -= 2
            parts.append("DIF<DEA 空头格局")

        # 3. 红柱放大（动能增强）
        if hist > 0 and not pd.isna(hist_prev) and hist > hist_prev:
            score += 3
            parts.append("红柱放大 动能增强")
        elif hist < 0 and not pd.isna(hist_prev) and abs(hist) > abs(hist_prev):
            score -= 2
            parts.append("绿柱扩大 空方加强")

        # 4. 金叉（加分）
        dif_prev = self._safe(df, "macd_dif", -2)
        dea_prev = self._safe(df, "macd_dea", -2)
        if dif_prev <= dea_prev and dif > dea:
            score += 2
            parts.append("MACD金叉")

        return min(15, max(0, score)), " | ".join(parts)

    def analyze_volume_confirm(self, df: pd.DataFrame) -> Tuple[float, str]:
        """
        成交量确认（0-10分）
        趋势跟踪：上涨放量 = 健康；上涨缩量 = 警惕
        """
        score = 5
        parts = []

        vol_ratio = self._safe(df, "vol_ratio", -1)
        pct_chg = self._safe(df, "pct_change", -1)
        close = df["close"].iloc[-1]
        close_prev = df["close"].iloc[-2] if len(df) >= 2 else close

        if vol_ratio == 0:
            return 5, "成交量数据不足"

        # 上涨放量 = 加分；下跌放量 = 减分
        if pct_chg > 0:
            if vol_ratio > 1.5:
                score += 5
                parts.append(f"上涨放量(量比{vol_ratio:.1f}) 健康")
            elif vol_ratio > 1.0:
                score += 2
                parts.append("量能正常配合")
            else:
                score -= 2
                parts.append("上涨缩量 动能不足")
        else:
            if vol_ratio > 1.5:
                score -= 3
                parts.append(f"下跌放量(量比{vol_ratio:.1f}) 抛压重")
            else:
                score += 2
                parts.append("下跌缩量 惜售")

        # OBV趋势
        obv = df.get("obv")
        if obv is not None and len(obv.dropna()) >= 10:
            obv_recent = obv.dropna().tail(5).mean()
            obv_prev = obv.dropna().iloc[-10:-5].mean() if len(obv.dropna()) >= 10 else obv_recent
            if obv_recent > obv_prev * 1.02:
                score += 2
                parts.append("OBV上升 资金流入")
            elif obv_recent < obv_prev * 0.98:
                score -= 2
                parts.append("OBV下降 资金流出")

        return min(10, max(0, score)), " | ".join(parts)

    def analyze_continuation(self, df: pd.DataFrame) -> Tuple[float, str]:
        """
        趋势延续评分（0-10分）
        判断当前趋势是否还在延续，避免过早离场
        """
        score = 5
        parts = []

        close = df["close"].iloc[-1]
        ma20 = self._safe(df, "ma20", -1)
        ma60 = self._safe(df, "ma60", -1)

        # 1. 价格在MA20上方且MA20向上 = 趋势延续
        if ma20 > 0 and close > ma20:
            ma20_prev = self._safe(df, "ma20", -5)
            if ma20 > ma20_prev:
                score += 3
                parts.append("MA20向上 趋势延续")
            else:
                parts.append("MA20走平 趋势观察")

        # 2. 高低点抬高（道氏理论）
        if len(df) >= 10:
            recent_high = df["high"].tail(5).max()
            prev_high = df["high"].iloc[-10:-5].max() if len(df) >= 10 else recent_high
            recent_low = df["low"].tail(5).min()
            prev_low = df["low"].iloc[-10:-5].min() if len(df) >= 10 else recent_low

            if recent_high > prev_high and recent_low > prev_low:
                score += 3
                parts.append("高低点抬高 强趋势")
            elif recent_low < prev_low:
                score -= 2
                parts.append("低点破位 趋势存疑")

        # 3. RSI不超买（趋势股RSI可以在高位持续）
        rsi6 = self._safe(df, "rsi6", -1)
        if rsi6 > 0:
            if rsi6 > 85:
                score -= 2
                parts.append(f"RSI6={rsi6:.1f} 超买警惕")
            elif rsi6 > 70:
                parts.append(f"RSI6={rsi6:.1f} 偏强（趋势中正常）")
            elif rsi6 < 30:
                score += 2
                parts.append(f"RSI6={rsi6:.1f} 超卖（趋势股机会）")

        return min(10, max(0, score)), " | ".join(parts)

    def generate_signal(self, df: pd.DataFrame) -> TFSignal:
        """生成综合趋势跟踪信号"""
        # 逐项评分
        adx_sc, adx_analysis, trend = self.analyze_adx(df)
        ma_sc, ma_analysis = self.analyze_ma_trend(df)
        brk_sc, brk_analysis = self.analyze_breakout(df)
        macd_sc, macd_analysis = self.analyze_macd_momentum(df)
        vol_sc, vol_analysis = self.analyze_volume_confirm(df)
        cont_sc, cont_analysis = self.analyze_continuation(df)

        total = adx_sc + ma_sc + brk_sc + macd_sc + vol_sc + cont_sc
        score = round(min(100, max(0, total)), 1)

        # 信号判断
        if score >= self.buy_threshold:
            signal_type = 1
            signal_text = "趋势买入" if score >= 75 else "趋势建仓"
        elif score <= self.sell_threshold:
            signal_type = -1
            signal_text = "趋势卖出" if score <= 25 else "减仓观望"
        else:
            signal_type = 0
            signal_text = "持有观察"

        # 趋势强度描述
        if adx_sc >= 15:
            trend_str = "强"
        elif adx_sc >= 10:
            trend_str = "中"
        elif adx_sc >= 5:
            trend_str = "弱"
        else:
            trend_str = "无"

        # 关键价格计算
        close = df["close"].iloc[-1]
        atr = self._safe(df, "atr", -1, default=close * 0.03)

        # 止损：ATR × stop_atr_mult
        stop_loss = round(close - self.stop_atr_mult * atr, 3)
        # 浮动止损（更松）：ATR × trailing_atr_mult
        trailing = round(close - self.trailing_atr_mult * atr, 3)
        # 目标价：ATR × tp_atr_mult（趋势目标）
        take_profit = round(close + self.tp_atr_mult * atr, 3)

        # 入场价建议：当前收盘价为参考，突破前高则以前高+0.5%为入场价
        recent_high = df["high"].iloc[-self.breakout_lookback-1:-1].max() if len(df) >= self.breakout_lookback else close
        entry = round(max(close, recent_high * 1.005), 3)

        analysis = " | ".join([
            f"ADX:{adx_analysis}",
            ma_analysis,
            brk_analysis,
            macd_analysis
        ])

        return TFSignal(
            signal=signal_text,
            signal_type=signal_type,
            score=score,
            trend_strength=trend_str,
            adx_score=adx_sc,
            ma_score=ma_sc,
            breakout_score=brk_sc,
            macd_score=macd_sc,
            volume_score=vol_sc,
            continuation_score=cont_sc,
            entry_price=entry,
            stop_loss=stop_loss,
            trailing_stop=trailing,
            take_profit=take_profit,
            analysis=analysis
        )

    def generate_historical_signals(self, df: pd.DataFrame, warmup: int = 0) -> pd.DataFrame:
        """为历史数据逐行生成信号（用于回测）
        
        Args:
            df: 已计算好技术指标的 DataFrame
            warmup: 热身期（前warmup根bar只计算不输出信号，默认0=自动用60）
        """
        results = []
        min_bars = 60  # 至少需要60根bar才有意义
        start_idx = max(min_bars, warmup) if warmup > 0 else min_bars

        for i in range(start_idx, len(df)):
            sub_df = df.iloc[:i+1].copy()
            try:
                sig = self.generate_signal(sub_df)
                results.append({
                    "date": sub_df["date"].iloc[-1],
                    "score": sig.score,
                    "signal_type": sig.signal_type,
                    "signal": sig.signal,
                    "trend_strength": sig.trend_strength,
                    "close": sub_df["close"].iloc[-1],
                    "adx_score": sig.adx_score,
                    "ma_score": sig.ma_score,
                    "breakout_score": sig.breakout_score,
                })
            except Exception:
                continue

        return pd.DataFrame(results)


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)

    # 测试
    from data_fetcher import DataFetcher
    from indicators import compute_all_indicators

    fetcher = DataFetcher()
    codes = ["002182", "601868"]
    strategy = TrendFollowingStrategy()

    for code in codes:
        name = fetcher.get_stock_name(code)
        print(f"\n{'='*60}")
        print(f"趋势跟踪策略测试: {name} ({code})")
        print(f"{'='*60}")

        df = fetcher.fetch_daily_kline(code, start_date="20230101")
        if len(df) < 100:
            print("  数据不足")
            continue

        df = compute_all_indicators(df)
        sig = strategy.generate_signal(df)

        print(f"  综合评分:  {sig.score}/100")
        print(f"  信号:      {sig.signal}")
        print(f"  趋势强度:  {sig.trend_strength}")
        print(f"  建议入场:  {sig.entry_price}")
        print(f"  止损价:    {sig.stop_loss} (ATR×{strategy.stop_atr_mult})")
        print(f"  目标价:    {sig.take_profit} (ATR×{strategy.tp_atr_mult})")
        print(f"  分析:      {sig.analysis[:100]}...")

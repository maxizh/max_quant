# -*- coding: utf-8 -*-
"""
量化趋势预测系统 - 趋势预测策略引擎
多指标融合 + 置信度评分 + 信号生成

策略框架：
1. 均线排列评分（MA多头/空头排列强度）
2. MACD状态（金叉死叉 + 背离检测）
3. KDJ超买超卖区域判断  
4. BOLL位置（突破上轨/下轨）
5. RSI动量确认
6. DMI趋势方向
7. 成交量配合度
8. 综合置信度评分(0-100)
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum


class Signal(Enum):
    """交易信号类型"""
    STRONG_BUY = 2      # 强烈买入
    BUY = 1             # 买入
    HOLD = 0            # 持有/观望
    SELL = -1           # 卖出
    STRONG_SELL = -2    # 强烈卖出


@dataclass
class StrategySignal:
    """策略输出信号"""
    signal: str              # 信号文字描述
    signal_type: int         # Signal枚举值
    score: float             # 综合置信度 0-100
    direction: str           # 方向：看多/看空/中性
    strength: str            # 强度：强/中/弱
    
    # 各维度评分
    ma_score: float = 0      # 均线评分 0-20
    macd_score: float = 0    # MACD评分 0-15
    kdj_score: float = 0     # KDJ评分 0-10
    boll_score: float = 0    # BOLL评分 0-10
    rsi_score: float = 0     # RSI评分 0-10
    dmi_score: float = 0     # DMI评分 0-10
    volume_score: float = 0  # 成交量评分 0-10
    momentum_score: float = 0 # 动量评分 0-15
    
    # 详细分析文本
    ma_analysis: str = ""
    macd_analysis: str = ""
    kdj_analysis: str = ""
    boll_analysis: str = ""
    rsi_analysis: str = ""
    dmi_analysis: str = ""
    volume_analysis: str = ""
    summary: str = ""        # 综合摘要
    
    # 关键指标快照
    key_indicators: Dict = field(default_factory=dict)
    
    # 止损止盈建议
    stop_loss: float = 0
    take_profit: float = 0
    position_suggestion: str = ""  # 仓位建议
    
    def to_dict(self) -> dict:
        return asdict(self)


class TrendStrategy:
    """多指标融合趋势预测策略"""

    def __init__(self,
                 ma_weights: Dict[int, float] = None,
                 macd_fast: int = 12, macd_slow: int = 26, macd_signal: int = 9,
                 kdj_n: int = 9, boll_n: int = 20, rsi_period: int = 6):
        self.ma_weights = ma_weights or {5: 1.0, 10: 1.2, 20: 1.5, 60: 1.8}
        self.macd_params = (macd_fast, macd_slow, macd_signal)
        self.kdj_n = kdj_n
        self.boll_n = boll_n
        self.rsi_period = rsi_period

    @staticmethod
    def _safe_get(series: pd.Series, idx: int = -1, default=0):
        try:
            val = series.iloc[idx]
            return val if not pd.isna(val) else default
        except (IndexError, KeyError):
            return default

    def analyze_ma(self, df: pd.DataFrame) -> Tuple[float, str]:
        """均线排列分析 (满分20分)"""
        score = 10.0
        analyses = []
        
        close = df["close"]
        last_close = self._safe_get(close)
        
        mas = [5, 10, 20, 30, 60]
        bull_count, bear_count = 0, 0
        
        for i in range(len(mas)-1):
            s_val = self._safe_get(df.get(f"ma{mas[i]}"))
            l_val = self._safe_get(df.get(f"ma{mas[i+1]}"))
            if pd.isna(s_val) or pd.isna(l_val):
                continue
            if s_val > l_val * 1.002:
                bull_count += 1
            elif s_val < l_val * 0.998:
                bear_count += 1
        
        total_pairs = len(mas) - 1
        if bull_count == total_pairs:
            score, analyses = 18.0, ["均线完美多头排列"]
        elif bull_count >= total_pairs - 1:
            score, analyses = 16.0, ["均线强势多头排列"]
        elif bear_count == total_pairs:
            score, analyses = 2.0, ["均线完美空头排列"]
        elif bear_count >= total_pairs - 1:
            score, analyses = 4.0, ["均线强势空头排列"]
        elif bull_count >= 2:
            score, analyses = 13.0, ["短期均线偏多"]
        elif bear_count >= 2:
            score, analyses = 7.0, ["短期均线偏空"]
        else:
            analyses = ["均线纠缠无明确方向"]

        for period, weight in [(20, "中期"), (60, "长期")]:
            ma_val = self._safe_get(df.get(f"ma{period}"))
            if pd.isna(ma_val):
                continue
            diff_pct = (last_close - ma_val) / ma_val * 100
            if abs(diff_pct) < 1:
                analyses.append(f"{weight}均线({period})附近震荡")
            elif diff_pct > 0:
                analyses.append(f"价格在{weight}均线上方 +{diff_pct:.1f}%")
                if period <= 20 and score < 18:
                    score += min(2, diff_pct / 3)
            else:
                analyses.append(f"价格在{weight}均线下方 {diff_pct:.1f}%")
                if period <= 20 and score > 2:
                    score -= min(2, abs(diff_pct) / 3)

        for period in [5, 20]:
            col = f"ma{period}"
            if col in df.columns and len(df) >= period:
                recent = df[col].dropna().tail(min(5, len(df)))
                if len(recent) >= 2:
                    slope = (recent.iloc[-1] - recent.iloc[0]) / recent.iloc[0] * 100
                    if slope > 2:
                        score += 1; analyses.append(f"MA{period}向上倾斜+{slope:.1f}%")
                    elif slope < -2:
                        score -= 1; analyses.append(f"MA{period}向下倾斜{slope:.1f}%")

        return max(0, min(20, score)), " | ".join(analyses)

    def analyze_macd(self, df: pd.DataFrame) -> Tuple[float, str]:
        """MACD分析 (满分15分)"""
        score = 7.5
        analyses = []
        
        dif_now = self._safe_get(df.get("macd_dif"))
        dea_now = self._safe_get(df.get("macd_dea"))
        hist_now = self._safe_get(df.get("macd_hist"))
        hist_prev = self._safe_get(df.get("macd_hist"), -2)
        
        if pd.isna(dif_now) or pd.isna(dea_now):
            return score, "MACD数据不足"

        if dif_now > 0:
            analyses.append(f"DIF零轴上方(+{dif_now:.4f})"); score += 2
        else:
            analyses.append(f"DIF零轴下方({dif_now:.4f})"); score -= 2

        dif_prev = self._safe_get(df.get("macd_dif"), -2)
        dea_prev = self._safe_get(df.get("macd_dea"), -2)
        is_golden = (not pd.isna(dif_prev) and not pd.isna(dea_prev) and 
                     dif_prev <= dea_prev and dif_now > dea_now)
        is_death = (not pd.isna(dif_prev) and not pd.isna(dea_prev) and 
                    dif_prev >= dea_prev and dif_now < dea_now)
        
        if is_golden:
            score += 4; analyses.append("MACD金叉!")
        elif is_death:
            score -= 4; analyses.append("MACD死叉!")
        elif dif_now > dea_now:
            score += 1.5; analyses.append("DIF>DEA，多头格局")
        else:
            score -= 1.5; analyses.append("DIF<DEA，空头格局")

        if not pd.isna(hist_now) and not pd.isna(hist_prev):
            if hist_now > 0 and hist_now > hist_prev * 1.1:
                score += 2; analyses.append("红柱放大，动能增强")
            elif hist_now > 0 and hist_now < hist_prev * 0.9:
                score -= 1; analyses.append("红柱收缩，动能减弱")
            elif hist_now < 0 and abs(hist_now) > abs(hist_prev) * 1.1:
                score -= 2; analyses.append("绿柱扩大，空方加强")
            elif hist_now < 0 and abs(hist_now) < abs(hist_prev) * 0.9:
                score += 1; analyses.append("绿柱收缩，空方减弱")

        # 简化背离检测
        if len(df["macd_hist"].dropna()) >= 10:
            recent_5h = df["macd_hist"].dropna().tail(5).mean()
            prev_5h = df["macd_hist"].dropna().iloc[-10:-5].mean() if len(df["macd_hist"].dropna()) >= 10 else recent_5h
            close_recent = df["close"].tail(5).mean()
            close_prev = df["close"].iloc[-10:-5].mean()
            if close_recent > close_prev and recent_5h < prev_5h and dif_now > 0:
                analyses.append("顶背离迹象"); score -= 2
            elif close_recent < close_prev and recent_5h > prev_5h and dif_now < 0:
                analyses.append("底背离迹象"); score += 2

        return max(0, min(15, score)), " | ".join(analyses)

    def analyze_kdj(self, df: pd.DataFrame) -> Tuple[float, str]:
        """KDJ分析 (满分10分)"""
        score = 5.0
        analyses = []
        
        k_val = self._safe_get(df.get("kdj_k"))
        d_val = self._safe_get(df.get("kdj_d"))
        j_val = self._safe_get(df.get("kdj_j"))
        k_prev = self._safe_get(df.get("kdj_k"), -2)
        d_prev = self._safe_get(df.get("kdj_d"), -2)
        
        if pd.isna(k_val):
            return score, "KDJ数据不足"

        if j_val > 90:
            analyses.append(f"J={j_val:.1f}严重超买"); score -= 3
        elif k_val > 80 and d_val > 70:
            analyses.append(f"KDJ高位(K:{k_val:.1f} D:{d_val:.1f})"); score -= 2
        elif j_val < 10:
            analyses.append(f"J={j_val:.1f}严重超卖"); score += 3
        elif k_val < 20 and d_val < 30:
            analyses.append(f"KDJ低位(K:{k_val:.1f} D:{d_val:.1f})"); score += 2
        elif 40 <= k_val <= 60 and 40 <= d_val <= 60:
            analyses.append(f"KDJ中位盘整(K:{k_val:.1f} D:{d_val:.1f})")
        else:
            analyses.append(f"KDJ一般(K:{k_val:.1f} D:{d_val:.1f})")

        if not pd.isna(k_prev) and not pd.isna(d_prev):
            if k_prev <= d_prev and k_val > d_val:
                score += 2; analyses.append("KD金叉")
            elif k_prev >= d_prev and k_val < d_val:
                score -= 2; analyses.append("KD死叉")

        if not pd.isna(j_val):
            if 50 < j_val < 85:
                score += 1; analyses.append("J值偏多")
            elif 15 < j_val < 50:
                score -= 0.5; analyses.append("J值偏弱")

        return max(0, min(10, score)), " | ".join(analyses)

    def analyze_boll(self, df: pd.DataFrame) -> Tuple[float, str]:
        """BOLL布林带分析 (满分10分)"""
        score = 5.0
        analyses = []
        
        close = self._safe_get(df["close"])
        upper = self._safe_get(df.get("boll_upper"))
        mid = self._safe_get(df.get("boll_mid"))
        lower = self._safe_get(df.get("boll_lower"))
        width = self._safe_get(df.get("boll_width"))
        
        if pd.isna(upper) or pd.isna(lower):
            return score, "BOLL数据不足"

        band_pos = (close - lower) / (upper - lower) if upper != lower else 0.5
        
        if band_pos > 1.02:
            analyses.append("价格突破BOLL上轨"); score = min(9, score + 2)
        elif band_pos > 0.85:
            analyses.append("价格接近BOLL上轨"); score += 1.5
        elif band_pos < -0.02:
            analyses.append("价格跌破BOLL下轨"); score = max(1, score - 2)
        elif band_pos < 0.15:
            analyses.append("价格接近BOLL下轨"); score -= 1
        elif 0.35 <= band_pos <= 0.65:
            analyses.append("价格在BOLL中轨附近")
        else:
            analyses.append(f"BOLL位置{band_pos*100:.0f}%")

        if not pd.isna(width):
            if width > 0.25:
                analyses.append(f"BOLL带宽{width:.2f}，波动较大")
            elif width < 0.08:
                analyses.append(f"BOLL带宽{width:.2f}，即将选方向"); score = max(score, 6)

        if not pd.isna(mid):
            mid_prev = self._safe_get(df.get("boll_mid"), -2)
            if not pd.isna(mid_prev):
                mid_slope = (mid - mid_prev) / mid_prev * 100
                if mid_slope > 0.5:
                    score += 1; analyses.append("BOLL中轨向上")
                elif mid_slope < -0.5:
                    score -= 1; analyses.append("BOLL中轨向下")

        return max(0, min(10, score)), " | ".join(analyses)

    def analyze_rsi(self, df: pd.DataFrame) -> Tuple[float, str]:
        """RSI分析 (满分10分)"""
        score = 5.0
        analyses = []
        
        rsi6 = self._safe_get(df.get("rsi6"))
        rsi12 = self._safe_get(df.get("rsi12"))
        
        if pd.isna(rsi6):
            return score, "RSI数据不足"

        if rsi6 > 80:
            analyses.append(f"RSI6={rsi6:.1f}严重超买"); score -= 3
        elif rsi6 > 70:
            analyses.append(f"RSI6={rsi6:.1f}超买区"); score -= 1.5
        elif rsi6 < 20:
            analyses.append(f"RSI6={rsi6:.1f}严重超卖"); score += 3
        elif rsi6 < 30:
            analyses.append(f"RSI6={rsi6:.1f}超卖区"); score += 1.5
        elif 45 <= rsi6 <= 55:
            analyses.append(f"RSI6={rsi6:.1f}中性区")
        elif rsi6 > 55:
            score += 1; analyses.append(f"RSI6={rsi6:.1f}偏多")
        else:
            score -= 1; analyses.append(f"RSI6={rsi6:.1f}偏空")

        if not pd.isna(rsi12) and rsi6 > 50 and rsi12 > 50:
            score += 1; analyses.append("RSI双周期偏多共振")
        elif not pd.isna(rsi12) and rsi6 < 50 and rsi12 < 50:
            score -= 1; analyses.append("RSI双周期偏空共振")

        return max(0, min(10, score)), " | ".join(analyses)

    def analyze_dmi(self, df: pd.DataFrame) -> Tuple[float, str]:
        """DMI趋向指标分析 (满分10分)"""
        score = 5.0
        analyses = []
        
        pdi = self._safe_get(df.get("dmi_pdi"))
        mdi = self._safe_get(df.get("dmi_mdi"))
        adx = self._safe_get(df.get("dmi_adx"))
        
        if pd.isna(pdi) or pd.isna(mdi):
            return score, "DMI数据不足"

        if pdi > mdi * 1.2:
            analyses.append(f"+DI({pdi:.1f})>-DI({mdi:.1f}),多方主导"); score += 3
        elif mdi > pdi * 1.2:
            analyses.append(f"-DI({mdi:.1f})>+DI({pdi:.1f}),空方主导"); score -= 3
        elif pdi > mdi:
            score += 1; analyses.append("+DI略强于-DI")
        else:
            score -= 1; analyses.append("-DI略强于+DI")

        if not pd.isna(adx):
            if adx > 45:
                analyses.append(f"ADX={adx:.1f},极强趋势"); score = min(10, score * 1.2)
            elif adx > 30:
                analyses.append(f"ADX={adx:.1f},强趋势"); score = min(10, score * 1.1)
            elif adx > 20:
                analyses.append(f"ADX={adx:.1f},中等趋势")
            else:
                analyses.append(f"ADX={adx:.1f},趋势较弱"); score = 5.0

        return max(0, min(10, round(score, 1))), " | ".join(analyses)

    def analyze_volume(self, df: pd.DataFrame) -> Tuple[float, str]:
        """成交量分析 (满分10分)"""
        score = 5.0
        analyses = []
        
        vol_ratio = self._safe_get(df.get("vol_ratio"))
        pct_chg = self._safe_get(df.get("pct_change"))
        obv_trend = df.get("obv")
        current_vol = self._safe_get(df.get("volume"))
        
        if pd.isna(current_vol) or current_vol == 0:
            return score, "成交量数据不足"

        if not pd.isna(vol_ratio):
            if vol_ratio > 2.5:
                analyses.append(f"量比{vol_ratio:.1f}，异常放量")
                if pct_chg > 0:
                    score += 3; analyses.append("上涨放量，资金积极进场")
                else:
                    score -= 2; analyses.append("下跌放量，抛压较重")
            elif vol_ratio > 1.5:
                analyses.append(f"量比{vol_ratio:.1f}，温和放量")
                if pct_chg > 0:
                    score += 2; analyses.append("价升量增，良性")
                else:
                    score -= 1; analyses.append("放量滞涨，注意")
            elif vol_ratio < 0.6:
                analyses.append(f"量比{vol_ratio:.1f}，明显缩量")
                if pct_chg < 0:
                    score += 1; analyses.append("下跌缩量，惜售明显")
                else:
                    score -= 0.5; analyses.append("缩量上涨，动能不足")
            else:
                analyses.append(f"量比{vol_ratio:.1f}，正常水平")

        obv_now = self._safe_get(obv_trend) if obv_trend is not None and len(obv_trend.dropna()) >= 5 else np.nan
        obv_prev = self._safe_get(obv_trend, -5) if obv_trend is not None and len(obv_trend.dropna()) >= 5 else np.nan
        if not pd.isna(obv_now) and not pd.isna(obv_prev) and obv_prev != 0:
            obv_slope = (obv_now - obv_prev) / abs(obv_prev) * 100
            if obv_slope > 3:
                score += 2; analyses.append("OBV持续上升")
            elif obv_slope < -3:
                score -= 2; analyses.append("OBV持续下降")

        return max(0, min(10, score)), " | ".join(analyses)

    def analyze_momentum(self, df: pd.DataFrame) -> Tuple[float, str]:
        """动量分析 (满分15分)"""
        score = 7.5
        analyses = []
        
        close = df["close"]
        
        for days, label in [(5, "5日"), (10, "10日"), (20, "20日")]:
            if len(close) > days:
                chg = (close.iloc[-1] - close.iloc[-days-1]) / close.iloc[-days-1] * 100
                if days == 5:
                    if chg > 10:
                        score += 2; analyses.append(f"近{label}暴涨+{chg:.1f}%")
                    elif chg > 5:
                        score += 1.5; analyses.append(f"近{label}大涨+{chg:.1f}%")
                    elif chg < -10:
                        score -= 2; analyses.append(f"近{label}暴跌{chg:.1f}%")
                    elif chg < -5:
                        score -= 1.5; analyses.append(f"近{label}大跌{chg:.1f}%")
                    else:
                        analyses.append(f"近{label}{chg:+.1f}%")
                    
                    up_days = sum(close.tail(days).pct_change() > 0)
                    if up_days >= 4:
                        score += 1; analyses.append(f"近{days}日{up_days}天收阳")
                    elif days - up_days - 1 >= 4:
                        score -= 1; analyses.append(f"近{days}日{days-up_days-1}天收阴")

        amplitude = self._safe_get(df.get("amplitude"))
        if not pd.isna(amplitude) and amplitude > 5:
            analyses.append(f"日内振幅{amplitude:.1f}%")

        bias6 = self._safe_get(df.get("bias6"))
        if not pd.isna(bias6):
            if bias6 > 6:
                score -= 1.5; analyses.append(f"BIAS6={bias6:.1f}%，正乖离大")
            elif bias6 < -6:
                score += 1.5; analyses.append(f"BIAS6={bias6:.1f}%，负乖离大")

        cci = self._safe_get(df.get("cci"))
        if not pd.isna(cci):
            if cci > 200:
                score += 1; analyses.append(f"CCI={cci:.1f}，强势区间")
            elif cci < -200:
                score -= 1; analyses.append(f"CCI={cci:.1f}，弱势区间")

        atr = self._safe_get(df.get("atr"))
        last_close = self._safe_get(close)
        if not pd.isna(atr) and last_close > 0:
            atr_pct = atr / last_close * 100
            analyses.append(f"ATR={atr:.2f}({atr_pct:.2f}%)")

        return max(0, min(15, round(score, 1))), " | ".join(analyses)

    def generate_signal(self, df: pd.DataFrame) -> StrategySignal:
        """生成综合交易信号"""
        ma_score, ma_analysis = self.analyze_ma(df)
        macd_score, macd_analysis = self.analyze_macd(df)
        kdj_score, kdj_analysis = self.analyze_kdj(df)
        boll_score, boll_analysis = self.analyze_boll(df)
        rsi_score, rsi_analysis = self.analyze_rsi(df)
        dmi_score, dmi_analysis = self.analyze_dmi(df)
        vol_score, vol_analysis = self.analyze_volume(df)
        mom_score, mom_analysis = self.analyze_momentum(df)
        
        total_score = ma_score + macd_score + kdj_score + boll_score + \
                      rsi_score + dmi_score + vol_score + mom_score
        max_possible = 100
        normalized_score = round(max(0, min(100, total_score)), 1)
        
        if normalized_score >= 75:
            signal_type, signal_text, direction, strength = Signal.STRONG_BUY.value, "强烈买入", "强烈看多", "强"
        elif normalized_score >= 58:
            signal_type, signal_text, direction, strength = Signal.BUY.value, "买入", "看多", "中强"
        elif normalized_score >= 42:
            signal_type, signal_text, direction, strength = Signal.HOLD.value, "持有观望", "中性", "弱"
        elif normalized_score >= 25:
            signal_type, signal_text, direction, strength = Signal.SELL.value, "卖出", "看空", "中强"
        else:
            signal_type, signal_text, direction, strength = Signal.STRONG_SELL.value, "强烈卖出", "强烈看空", "强"
        
        last_close = self._safe_get(df["close"])
        atr = self._safe_get(df.get("atr"), default=last_close * 0.03)
        stop_loss_pct = (atr / last_close * 100) * 1.5 if last_close > 0 else 5
        stop_loss = round(last_close * (1 - stop_loss_pct / 100), 3)
        take_profit = round(last_close * (1 + stop_loss_pct * 2 / 100), 3)
        
        if normalized_score >= 75: pos_suggest = "重仓(70%-90%)"
        elif normalized_score >= 58: pos_suggest = "半仓以上(50%-70%)"
        elif normalized_score >= 42: pos_suggest = "轻仓或观望(20%-40%)"
        elif normalized_score >= 25: pos_suggest = "减仓至轻仓(<20%)"
        else: pos_suggest = "清仓或空仓"
        
        key_inds = {
            "收盘价": round(last_close, 3), "MA5": round(self._safe_get(df.get("ma5")), 3),
            "MA20": round(self._safe_get(df.get("ma20")), 3), "MA60": round(self._safe_get(df.get("ma60")), 3),
            "MACD_DIF": round(self._safe_get(df.get("macd_dif")), 4), "MACD_DEA": round(self._safe_get(df.get("macd_dea")), 4),
            "KDJ_K": round(self._safe_get(df.get("kdj_k")), 2), "KDJ_D": round(self._safe_get(df.get("kdj_d")), 2),
            "KDJ_J": round(self._safe_get(df.get("kdj_j")), 2),
            "RSI6": round(self._safe_get(df.get("rsi6")), 2), "RSI12": round(self._safe_get(df.get("rsi12")), 2),
            "BOLL上": round(self._safe_get(df.get("boll_upper")), 3), "BOLL中": round(self._safe_get(df.get("boll_mid")), 3),
            "BOLL下": round(self._safe_get(df.get("boll_lower")), 3),
            "+DI": round(self._safe_get(df.get("dmi_pdi")), 2), "-DI": round(self._safe_get(df.get("dmi_mdi")), 2),
            "ADX": round(self._safe_get(df.get("dmi_adx")), 2), "量比": round(self._safe_get(df.get("vol_ratio")), 2),
        }
        
        scores_map = {"均线": ma_score, "MACD": macd_score, "KDJ": kdj_score, "BOLL": boll_score,
                      "RSI": rsi_score, "DMI": dmi_score, "量能": vol_score, "动量": mom_score}
        max_dim = max(scores_map, key=scores_map.get)
        min_dim = min(scores_map, key=scores_map.get)
        summary_parts = [f"综合评分: {normalized_score}/100", direction, f"最强维度: {max_dim}"]
        if scores_map[min_dim] < 3:
            summary_parts.append(f"风险点: {min_dim}")
        
        return StrategySignal(
            signal=signal_text, signal_type=signal_type, score=normalized_score,
            direction=direction, strength=strength,
            ma_score=round(ma_score,1), macd_score=round(macd_score,1), kdj_score=round(kdj_score,1),
            boll_score=round(boll_score,1), rsi_score=round(rsi_score,1), dmi_score=round(dmi_score,1),
            volume_score=round(vol_score,1), momentum_score=round(mom_score,1),
            ma_analysis=ma_analysis, macd_analysis=macd_analysis, kdj_analysis=kdj_analysis,
            boll_analysis=boll_analysis, rsi_analysis=rsi_analysis, dmi_analysis=dmi_analysis,
            volume_analysis=vol_analysis, summary=" | ".join(summary_parts),
            key_indicators=key_inds, stop_loss=stop_loss, take_profit=take_profit,
            position_suggestion=pos_suggest,
        )

    def generate_historical_signals(self, df: pd.DataFrame, warmup: int = 0) -> pd.DataFrame:
        """为历史数据逐行生成信号（用于回测）
        
        Args:
            df: 已计算好技术指标的 DataFrame
            warmup: 热身期（前warmup根bar只计算不输出信号，默认0=自动用min_bars）
        """
        results = []
        min_bars = max(260, self.boll_n * 2, self.rsi_period * 5)
        start_idx = max(min_bars, warmup) if warmup > 0 else min_bars
        for i in range(start_idx, len(df)):
            sub_df = df.iloc[:i+1].copy()
            try:
                sig = self.generate_signal(sub_df)
                results.append({"date": sub_df["date"].iloc[-1], "score": sig.score,
                               "signal_type": sig.signal_type, "signal": sig.signal,
                               "direction": sig.direction, "close": sub_df["close"].iloc[-1]})
            except Exception:
                continue
        return pd.DataFrame(results)


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    from data_fetcher import DataFetcher
    from indicators import compute_all_indicators
    
    fetcher = DataFetcher()
    df = fetcher.fetch_daily_kline("002182", start_date="20230101")
    df = compute_all_indicators(df)
    strategy = TrendStrategy()
    signal = strategy.generate_signal(df)
    
    print("="*60); print(f"股票: 002182 长电科技"); print("="*60)
    print(f"\n【综合评分】: {signal.score}/100"); print(f"【信号】: {signal.signal}")
    print(f"【方向】: {signal.direction} ({signal.strength})")
    print(f"【仓位建议】: {signal.position_suggestion}")
    print(f"【止损价】: {signal.stop_loss} | 【止盈价】: {signal.take_profit}")
    print(f"\n--- 各维度评分 ---")
    for name, sc in [("均线",signal.ma_score),("MACD",signal.macd_score),("KDJ",signal.kdj_score),
                     ("BOLL",signal.boll_score),("RSI",signal.rsi_score),("DMI",signal.dmi_score),
                     ("量能",signal.volume_score),("动量",signal.momentum_score)]:
        print(f"  {name}: {sc}")

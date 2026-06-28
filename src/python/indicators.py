# -*- coding: utf-8 -*-
"""
量化趋势预测系统 - 技术指标引擎
纯numpy/pandas实现，不依赖talib
支持：MA/EMA/MACD/KDJ/BOLL/RSI/ATR/OBV/WR/CCI/DMI/SAR/BIAS/VWAP
"""

import numpy as np
import pandas as pd
from typing import Optional, Tuple


def MA(series: pd.Series, period: int) -> pd.Series:
    """简单移动平均线"""
    return series.rolling(window=period, min_periods=period).mean()


def EMA(series: pd.Series, period: int) -> pd.Series:
    """指数移动平均线"""
    return series.ewm(span=period, adjust=False).mean()


def MACD(series: pd.Series, fast: int = 12, slow: int = 26, 
         signal: int = 9) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """
    MACD指标
    Returns:
        (dif, dea, macd_hist) - macd_hist = 2 * (dif - dea)
    """
    ema_fast = EMA(series, fast)
    ema_slow = EMA(series, slow)
    dif = ema_fast - ema_slow
    dea = EMA(dif, signal)
    macd_hist = 2 * (dif - dea)
    return dif, dea, macd_hist


def KDJ(high: pd.Series, low: pd.Series, close: pd.Series,
        n: int = 9, m1: int = 3, m2: int = 3) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """
    KDJ随机指标
    Returns: (K, D, J)
    """
    lowest_low = low.rolling(window=n, min_periods=n).min()
    highest_high = high.rolling(window=n, min_periods=n).max()
    
    rsv = ((close - lowest_low) / (highest_high - lowest_low) * 100).replace([np.inf, -np.inf], 50)
    
    K = rsv.ewm(com=m1-1, adjust=False).mean()
    D = K.ewm(com=m2-1, adjust=False).mean()
    J = 3 * K - 2 * D
    
    return K, D, J


def BOLL(close: pd.Series, n: int = 20, k: float = 2.0) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """
    布林带指标
    Returns: (upper, mid, lower) - 上轨、中轨（MA）、下轨
    """
    mid = MA(close, n)
    std = close.rolling(window=n, min_periods=n).std()
    upper = mid + k * std
    lower = mid - k * std
    return upper, mid, lower


def RSI(series: pd.Series, period: int = 6) -> pd.Series:
    """相对强弱指数"""
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(window=period, min_periods=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period, min_periods=period).mean()
    
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50)


def ATR(high: pd.Series, low: pd.Series, close: pd.Series, 
        period: int = 14) -> pd.Series:
    """平均真实波幅"""
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = EMA(tr, period)
    return atr


def OBV(close: pd.Series, volume: pd.Series) -> pd.Series:
    """能量潮指标"""
    direction = np.sign(close.diff())
    obv = (volume * direction.fillna(0)).cumsum()
    return obv


def WR(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    """威廉指标"""
    highest_high = high.rolling(window=n, min_periods=n).max()
    lowest_low = low.rolling(window=n, min_periods=n).min()
    wr = (highest_high - close) / (highest_high - lowest_low) * (-100)
    return wr.replace([np.inf, -np.inf], -50)


def CCI(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 20) -> pd.Series:
    """顺势指标"""
    tp = (high + low + close) / 3
    ma_tp = MA(tp, n)
    md = tp.rolling(window=n, min_periods=n).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)
    cci = (tp - ma_tp) / (0.015 * md)
    return cci.fillna(0)


def DMI(high: pd.Series, low: pd.Series, close: pd.Series, 
        n: int = 14) -> dict:
    """
    趋向指标
    Returns: dict with pdx, ndx, adx, adxr, dx, +di, -di
    """
    tr = pd.concat([
        high - low,
        abs(high - close.shift(1)),
        abs(low - close.shift(1))
    ], axis=1).max(axis=1)
    
    atr_n = EMA(tr, n)
    
    up_move = high.diff()
    down_move = -low.diff()
    
    plus_dm = pd.concat([up_move, down_move], axis=1).min(axis=1)
    plus_dm = plus_dm.clip(lower=0)
    
    minus_dm = pd.concat([down_move, up_move], axis=1).min(axis=1)
    minus_dm = minus_dm.clip(lower=0)
    
    plus_di = 100 * EMA(plus_dm, n) / atr_n
    minus_di = 100 * EMA(minus_dm, n) / atr_n
    
    dx = 100 * abs(plus_di - minus_di) / (plus_di + minus_di).replace(0, np.nan)
    adx = EMA(dx.fillna(0), n)
    adxr = EMA(adx, n)
    
    return {
        "pdi": plus_di,
        "mdi": minus_di,
        "dx": dx,
        "adx": adx,
        "adxr": adxr,
    }


def SAR(high: pd.Series, low: pd.Series, 
        af_start: float = 0.02, af_max: float = 0.2, af_step: float = 0.02) -> pd.Series:
    """抛物线转向指标（简化实现）"""
    # 简化SAR计算，实际应用中建议使用talib的完整实现
    length = len(high)
    sar_values = [np.nan] * length
    
    if length < 4:
        return pd.Series(sar_values, index=high.index)
    
    # 初始SAR
    is_long = True
    ep = high.iloc[0]
    af = af_start
    sar = low.iloc[0]
    
    for i in range(1, length):
        if is_long:
            sar = sar + af * (ep - sar)
            if low.iloc[i] < sar:
                is_long = False
                sar = ep
                ep = low.iloc[i]
                af = af_start
            else:
                if high.iloc[i] > ep:
                    ep = high.iloc[i]
                    af = min(af + af_step, af_max)
        else:
            sar = sar + af * (ep - sar)
            if high.iloc[i] > sar:
                is_long = True
                sar = ep
                ep = high.iloc[i]
                af = af_start
            else:
                if low.iloc[i] < ep:
                    ep = low.iloc[i]
                    af = min(af + af_step, af_max)
        
        sar_values[i] = sar
    
    return pd.Series(sar_values, index=high.index)


def BIAS(close: pd.Series, periods: list = None) -> pd.DataFrame:
    """乖离率"""
    if periods is None:
        periods = [6, 12, 24]
    result = {}
    for p in periods:
        result[f"bias{p}"] = (close - MA(close, p)) / MA(close, p) * 100
    return pd.DataFrame(result)


def VWAP(close: pd.Series, volume: pd.Series) -> pd.Series:
    """成交量加权平均价（滚动）"""
    typical_price = close  # 简化为收盘价VWAP
    cum_vol = volume.rolling(window=20, min_periods=1).sum()
    cum_vp = (close * volume).rolling(window=20, min_periods=1).sum()
    vwap = cum_vp / cum_vol
    return vwap


def VOL_MA(volume: pd.Series, short: int = 5, long: int = 10) -> Tuple[pd.Series, pd.Series]:
    """成交量均线"""
    vol_short = MA(volume, short)
    vol_long = MA(volume, long)
    return vol_short, vol_long


def TRIX(close: pd.Series, n: int = 12) -> Tuple[pd.Series, pd.Series]:
    """三重指数平滑平均线"""
    ema1 = EMA(close, n)
    ema2 = EMA(ema1, n)
    ema3 = EMA(ema2, n)
    trix = ema3.pct_change() * 100
    matrix = MA(trix, 9)
    return trix, matrix


# ========== 高级组合指标 ==========

def compute_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    计算全部技术指标，附加到原始DataFrame上
    
    Args:
        df: 必须包含列 date/open/high/low/close/volume
        
    Returns:
        添加了所有指标列的DataFrame
    """
    result = df.copy()
    close = result["close"]
    high = result["high"]
    low = result["low"]
    volume = result.get("volume", pd.Series(dtype=float))
    
    # 移动平均线
    for period in [5, 10, 20, 30, 60, 120, 250]:
        result[f"ma{period}"] = MA(close, period)
    
    # MACD
    dif, dea, macd_hist = MACD(close)
    result["macd_dif"] = dif
    result["macd_dea"] = dea
    result["macd_hist"] = macd_hist
    
    # KDJ
    k, d, j = KDJ(high, low, close)
    result["kdj_k"] = k
    result["kdj_d"] = d
    result["kdj_j"] = j
    
    # BOLL
    boll_upper, boll_mid, boll_lower = BOLL(close)
    result["boll_upper"] = boll_upper
    result["boll_mid"] = boll_mid
    result["boll_lower"] = boll_lower
    result["boll_width"] = (boll_upper - boll_lower) / boll_mid
    
    # RSI 多周期
    for period in [6, 12, 24]:
        result[f"rsi{period}"] = RSI(close, period)
    
    # ATR
    result["atr"] = ATR(high, low, close)
    
    # OBV
    result["obv"] = OBV(close, volume)
    
    # WR
    result["wr"] = WR(high, low, close)
    
    # CCI
    result["cci"] = CCI(high, low, close)
    
    # DMI
    dmi = DMI(high, low, close)
    for key, val in dmi.items():
        result[f"dmi_{key}"] = val
    
    # BIAS
    bias_df = BIAS(close)
    for col in bias_df.columns:
        result[col] = bias_df[col]
    
    # VWAP
    result["vwap"] = VWAP(close, volume)
    
    # 成交量均线
    vol_s, vol_l = VOL_MA(volume)
    result["vol_ma5"] = vol_s
    result["vol_ma10"] = vol_l
    result["vol_ratio"] = volume / vol_l  # 量比
    
    # TRIX
    trix, trix_ma = TRIX(close)
    result["trix"] = trix
    result["trix_matrix"] = trix_ma
    
    # 价格变化
    result["pct_change"] = close.pct_change() * 100
    result["amplitude"] = (high - low) / close.shift(1) * 100  # 振幅
    
    # 涨跌标记
    result["is_up"] = close >= close.shift(1)
    result["is_red"] = close >= df["open"]  # A股红涨绿跌
    
    logger = __import__("logging").getLogger(__name__)
    logger.info(f"Computed {len(result.columns) - len(df.columns)} indicators for {len(result)} bars")
    
    return result


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    
    # 测试
    from data_fetcher import DataFetcher
    
    fetcher = DataFetcher()
    df = fetcher.fetch_daily_kline("002182", start_date="20230101")
    
    print("原始数据:")
    print(df[["date", "open", "high", "low", "close", "volume"]].tail(5))
    
    print("\n计算指标...")
    df_with_ind = compute_all_indicators(df)
    
    print("\n指标数据（最近3天）:")
    cols_to_show = ["date", "ma5", "ma20", "ma60", "macd_dif", "macd_dea", 
                   "kdj_k", "kdj_d", "kdj_j", "rsi6", "rsi12",
                   "boll_upper", "boll_mid", "boll_lower", "atr"]
    print(df_with_ind[cols_to_show].tail(3).to_string())

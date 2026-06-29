# -*- coding: utf-8 -*-
"""
量化趋势预测系统 - 数据获取模块
优先使用腾讯行情API（ifzq.gtimg.cn），可靠且无需安装
数据缓存到本地CSV，支持增量更新
"""

import os, json, time, logging, ssl, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

# 腾讯行情K线接口
TENCENT_KLINE_URL = "http://web.ifzq.gtimg.cn/appstock/app/fqkline/get"

# SSL上下文：腾讯接口有不规范证书，跳过验证
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


class DataFetcher:
    """A股数据获取器 — 腾讯行情API"""

    DEFAULT_STOCKS = {
        "002182": "宝武镁业",  "601868": "中国能建",
        "600519": "贵州茅台",   "601212": "白银有色",
        "300750": "宁德时代",   "002594": "比亚迪",
        "600036": "招商银行",   "000858": "五粮液",
        "688981": "中芯国际",   "002230": "科大讯飞",
    }

    # 代码前缀映射
    _PREFIX = {"0": "sz", "3": "sz", "6": "sh", "8": "sh"}

    def __init__(self, cache_dir=None):
        self.cache_dir = Path(cache_dir) if cache_dir else DATA_DIR
        self.cache_dir.mkdir(exist_ok=True)

    def _tencent_code(self, code: str) -> str:
        """002182 -> sz002182, 601868 -> sh601868"""
        c = str(code).strip().ljust(6, '0')
        return self._PREFIX.get(c[0], "sz") + c

    def get_stock_name(self, code: str) -> str:
        return self.DEFAULT_STOCKS.get(str(code).strip().ljust(6, '0'), code)

    def _is_trading_day_behind(self, last_date: pd.Timestamp) -> bool:
        """
        判断缓存是否落后（需要更新）
        规则：
        - 如果 last_date 距离今天 <= 1天，不需要更新
        - 如果 last_date 是今天或昨天（考虑周末），不需要更新
        - 否则，需要更新
        """
        today = datetime.now().date()
        last = last_date.date()
        
        # 计算最近一个交易日
        # 简单规则：如果今天是周一到周五，最近交易日是今天（如果开盘了）或昨天
        # 如果今天是周六或周日，最近交易日是上周五
        days_behind = (today - last).days
        
        # 如果缓存是今天或昨天，不需要更新
        if days_behind <= 1:
            return False
        
        # 如果今天是周日（6）或周六（5），最近交易日是上周五
        # 如果缓存日期 >= 上周五，不需要更新
        weekday = today.weekday()  # 0=周一, 6=周日
        if weekday >= 5:  # 周六或周日
            last_friday = today - timedelta(days=(weekday - 4))
            if last >= last_friday:
                return False
        
        # 如果缓存是本周五的数据，而今天是周一，允许3天偏差
        if weekday == 0:  # 周一
            if last >= (today - timedelta(days=3)):
                return False
        
        return True

    def _fetch_from_tencent(self, code: str, start_date: str, 
                             end_date: str = None, adjust: str = "qfq") -> pd.DataFrame:
        """
        从腾讯API获取K线数据（内部方法）
        返回 DataFrame，失败则抛异常
        """
        clean = str(code).strip().ljust(6, '0')
        tcode = self._tencent_code(clean)
        
        # 构造URL：指定起始日期
        # 腾讯API格式: param=sh600519,day,20220101,20260101,1200,qfq
        end = end_date or datetime.now().strftime("%Y%m%d")
        url = (f"{TENCENT_KLINE_URL}?_var=kline_day&"
               f"param={tcode},day,{start_date},{end},1200,{adjust}")
        
        logger.info(f"Fetching {clean} from Tencent: {start_date} ~ {end}")
        
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": _UA})
                resp = urllib.request.urlopen(req, timeout=15, context=_SSL_CTX)
                raw = resp.read().decode("utf-8", errors="replace")
                
                json_str = raw.split("=", 1)[1] if "=" in raw else raw
                data = json.loads(json_str)
                
                if data.get("code") != 0:
                    raise ValueError(f"API error: {data.get('msg', 'unknown')}")
                
                stock = data["data"].get(tcode, {})
                bar_key = "qfqday" if adjust == "qfq" else "day"
                bars = stock.get(bar_key, stock.get("day", []))
                
                if not bars:
                    raise ValueError(f"No bars returned for {clean}")
                
                records = []
                for row in bars:
                    try:
                        d = str(row[0])
                        if d < start_date:
                            continue
                        records.append({
                            "date": d,
                            "open": float(str(row[1])),
                            "close": float(str(row[2])),
                            "high": float(str(row[3])),
                            "low": float(str(row[4])),
                            "volume": int(float(str(row[5]))),
                            "amount": float(str(row[6])) if len(row) > 6 and str(row[6]) else 0.0,
                        })
                    except (ValueError, IndexError, TypeError):
                        continue
                
                df = pd.DataFrame(records)
                if len(df) == 0:
                    raise ValueError(f"Empty data for {clean}")
                
                df["date"] = pd.to_datetime(df["date"])
                df = df.sort_values("date").reset_index(drop=True)
                
                logger.info(f"✅ {clean} fetched {len(df)} bars from Tencent")
                return df
                
            except Exception as e:
                logger.warning(f"Attempt {attempt+1} for {clean}: {e}")
                if attempt < 2:
                    time.sleep(1.5 ** attempt)
        
        raise RuntimeError(f"Tencent API failed for {clean} after 3 attempts")

    def fetch_daily_kline(self, code: str, start_date: str = "20220101",
                          end_date: str = None, adjust: str = "qfq") -> pd.DataFrame:
        """
        获取前复权日K线 → DataFrame
        列: [date, open, high, low, close, volume, amount]
        
        缓存策略：
        - 缓存存在时，检查最新日期是否落后
        - 如果落后，增量拉取并合并
        - 避免重复拉取全量数据
        """
        clean = str(code).strip().ljust(6, '0')
        cache_file = self.cache_dir / f"daily_{clean}_{adjust}.csv"

        # ── 缓存命中：检查是否需要增量更新 ──
        if cache_file.exists():
            df_cached = pd.read_csv(cache_file, parse_dates=["date"])
            last_date = df_cached["date"].max()
            last_str = last_date.strftime("%Y%m%d")
            
            # 判断缓存是否最新（最近一个交易日）
            today = datetime.now()
            # 如果缓存最新日期 >= 60天前，认为是相对新的，直接使用
            # 但如果落后太多，需要增量更新
            need_update = self._is_trading_day_behind(last_date)
            
            if not need_update:
                logger.info(f"Cache hit {clean}, {len(df_cached)} rows → {last_str}")
                return df_cached.sort_values("date").reset_index(drop=True)
            else:
                logger.info(f"Cache behind for {clean}: {last_str}, fetching incremental...")
                # 增量更新：从 last_date+1 开始拉取
                inc_start = (last_date + timedelta(days=1)).strftime("%Y%m%d")
                try:
                    df_inc = self._fetch_from_tencent(clean, start_date=inc_start, 
                                                       end_date=end_date or today.strftime("%Y%m%d"),
                                                       adjust=adjust)
                    if len(df_inc) > 0:
                        df_merged = pd.concat([df_cached, df_inc], ignore_index=True)
                        df_merged = df_merged.drop_duplicates(subset=["date"], keep="last")
                        df_merged = df_merged.sort_values("date").reset_index(drop=True)
                        df_merged.to_csv(cache_file, index=False)
                        logger.info(f"✅ {clean} incremental update: +{len(df_inc)} bars → {len(df_merged)} total")
                        return df_merged
                except Exception as e:
                    logger.warning(f"Incremental update failed for {clean}: {e}, using cache")
                return df_cached.sort_values("date").reset_index(drop=True)

        # ── 腾讯行情API（通过辅助方法）──
        try:
            df = self._fetch_from_tencent(clean, start_date, 
                                         end_date or datetime.now().strftime("%Y%m%d"), 
                                         adjust)
            df.to_csv(cache_file, index=False)
            logger.info(f"✅ {clean} {len(df)} bars "
                        f"({df['date'].iloc[0].strftime('%Y-%m-%d')} ~ "
                        f"{df['date'].iloc[-1].strftime('%Y-%m-%d')})")
            return df
        except Exception as e:
            logger.warning(f"Tencent API failed for {clean}: {e}, trying akshare...")

        # ── 最终fallback：尝试akshare ──
        try:
            import akshare as ak
            df = ak.stock_zh_a_hist(symbol=clean, period="daily",
                                     start_date=start_date, end_date=end_date or datetime.now().strftime("%Y%m%d"),
                                     adjust=adjust)
            if len(df) > 0:
                df.columns = [c.lower() for c in df.columns]
                if "date" in df.columns:
                    df["date"] = pd.to_datetime(df["date"])
                df.to_csv(cache_file, index=False)
                return df.sort_values("date").reset_index(drop=True)
        except ImportError:
            pass

        raise RuntimeError(f"All data sources failed for {clean}")

    def fetch_realtime_batch(self, codes: list) -> dict:
        """批量获取实时报价（腾讯接口）"""
        result = {}
        t_codes = ",".join(self._tencent_code(c) for c in codes)
        url = f"http://qt.gtimg.cn/q={t_codes}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
                raw = resp.read().decode("gbk", errors="replace")

            for line in raw.strip().split("\n"):
                if not line.startswith("v_"):
                    continue
                parts = line.split("~")
                if len(parts) < 10:
                    continue
                code = parts[2]
                result[code] = {
                    "name": parts[1],
                    "price": float(parts[3]) if parts[3] else 0,
                    "change_pct": float(parts[32]) if len(parts) > 32 and parts[32] else 0,
                    "high": float(parts[33]) if len(parts) > 33 and parts[33] else 0,
                    "low": float(parts[34]) if len(parts) > 34 and parts[34] else 0,
                    "volume": int(float(parts[6])) if parts[6] else 0,
                    "amount": float(parts[37]) if len(parts) > 37 and parts[37] else 0,
                }
        except Exception as e:
            logger.error(f"Realtime fetch failed: {e}")
        return result


    def fetch_minute_kline(self, code: str) -> pd.DataFrame:
        """
        获取当日分钟K线数据（腾讯接口）
        返回 DataFrame: [time, price, volume, avg_price]
        """
        clean = str(code).strip().ljust(6, '0')
        tcode = self._tencent_code(clean)
        url = f"http://web.ifzq.gtimg.cn/appstock/app/minute/query?code={tcode}"

        logger.info(f"Fetching minute data for {clean}...")

        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            resp = urllib.request.urlopen(req, timeout=15, context=_SSL_CTX)
            raw = resp.read().decode("utf-8", errors="replace")

            json_str = raw.split("=", 1)[1] if "=" in raw else raw
            data = json.loads(json_str)

            if data.get("code") != 0 or "data" not in data:
                raise ValueError(f"Minute API error: {data.get('msg', 'unknown')}")

            stock_data = data["data"].get(tcode, {})
            # 腾讯分时格式: data.{tcode}.data.data = ["0930 12.58 446 561068.00", ...]
            minute_strings = stock_data.get("data", {}).get("data", [])

            if not minute_strings:
                raise ValueError("No minute data returned")

            records = []
            prev_vol = 0
            for s in minute_strings:
                try:
                    parts = str(s).split()
                    if len(parts) < 3:
                        continue
                    t = parts[0]  # "0930"
                    p = float(parts[1])  # price
                    v_cum = float(parts[2])  # cumulative volume
                    a_cum = float(parts[3]) if len(parts) > 3 else 0  # cumulative amount
                    v_delta = max(0, v_cum - prev_vol)  # minute volume
                    prev_vol = v_cum
                    # Format time as HH:MM
                    hh = t[:2]
                    mm = t[2:4] if len(t) >= 4 else "00"
                    time_fmt = f"{hh}:{mm}"
                    records.append({"time": time_fmt, "price": p, "volume": v_delta, "amount": a_cum})
                except (ValueError, IndexError, TypeError):
                    continue

            df = pd.DataFrame(records)
            if len(df) > 0:
                # Filter valid trading times (9:30-11:30, 13:00-15:00)
                def is_trading_time(t):
                    try:
                        hh = int(t.split(":")[0])
                        mm = int(t.split(":")[1])
                        return ((hh == 9 and mm >= 30) or (10 <= hh <= 11) or
                                (hh == 13) or (hh == 14 and mm == 0))
                    except:
                        return True
                df = df[df["time"].apply(is_trading_time)].reset_index(drop=True)
            return df
        except Exception as e:
            logger.warning(f"Minute fetch failed for {clean}: {e}")
            return pd.DataFrame(columns=["time", "price", "volume", "amount"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    f = DataFetcher()

    print("=" * 60)
    print("测试 腾讯行情API 数据获取")
    print("=" * 60)

    for code in ["002182", "601868", "600519"]:
        name = f.get_stock_name(code)
        print(f"\n--- {code} {name} ---")
        try:
            df = f.fetch_daily_kline(code, start_date="20220101")
            print(f"  共 {len(df)} 条 | {df['date'].iloc[0].strftime('%Y-%m-%d')} ~ {df['date'].iloc[-1].strftime('%Y-%m-%d')}")
            print(df.tail(3)[["date", "open", "high", "low", "close", "volume"]].to_string(index=False))
        except Exception as e:
            print(f"  ❌ 失败: {e}")

    # 测试实时行情
    print("\n--- 实时行情 ---")
    rt = f.fetch_realtime_batch(["002182", "601868", "600519"])
    for code, info in rt.items():
        print(f"  {code} {info['name']}: {info['price']}  {info['change_pct']:+.2f}%")

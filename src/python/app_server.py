"""
量化趋势预测系统 — Flask API Server v2.0
PyObjC WKWebView 原生窗口 + Flask 后端
提供 RESTful API 给前端渲染进程调用
"""

import sys, os, json, logging, argparse, urllib.request, urllib.parse
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parent))

import pandas as pd
import numpy as np
from flask import Flask, jsonify, request, send_from_directory

from data_fetcher import DataFetcher
from indicators import compute_all_indicators
from strategy import TrendStrategy as MeanReversionStrategy
from trend_following_strategy import TrendFollowingStrategy
from adaptive_strategy import AdaptiveStrategyRouter
from backtest import BacktestEngine

logging.basicConfig(level=logging.INFO, format='[Flask] %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder=str(Path(__file__).parent.parent / 'renderer'), static_url_path='')

@app.route('/')
@app.route('/dashboard.html')
def serve_dashboard():
    return send_from_directory(str(Path(__file__).parent.parent / 'renderer'), 'index.html')

@app.after_request
def add_cors(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET,POST,DELETE,OPTIONS'
    return response

@app.before_request
def log_request():
    from flask import request
    print(f'[Flask] >> {request.method} {request.path}', flush=True)

@app.after_request
def log_response(response):
    from flask import request
    print(f'[Flask] << {request.method} {request.path} → {response.status_code}', flush=True)
    return response

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

# ── Global instances ──
fetcher = DataFetcher(cache_dir=str(DATA_DIR))
strategies = {
    "mean_reversion": MeanReversionStrategy(),
    "trend_following": TrendFollowingStrategy(),
    "adaptive": AdaptiveStrategyRouter(),
}
DEFAULT_STRATEGY = "adaptive"  # N1优化：默认用自适应策略

def get_strategy(strategy_type: str = None):
    """获取策略实例（支持query参数切换）"""
    st = strategy_type or DEFAULT_STRATEGY
    return strategies.get(st, strategies[DEFAULT_STRATEGY])

backtest_engine = BacktestEngine(
    initial_capital=100000,
    buy_threshold=58, sell_threshold=42,
    risk_per_trade_pct=2.0,
    atr_stop_multiplier=2.0, atr_take_profit_multiplier=3.0,
    trailing_stop=True, trailing_atr_mult=2.0,
)

STOCK_POOL_FILE = DATA_DIR / "stock_pool.json"

_DEFAULT_POOL = [
    ("002182", "宝武镁业"),
    ("601868", "中国能建"),
    ("600519", "贵州茅台"),
    ("601212", "白银有色"),
    ("300750", "宁德时代"),
    ("002594", "比亚迪"),
]


def load_stock_pool():
    """从 JSON 文件加载股票池，文件不存在则用默认列表并写入"""
    if STOCK_POOL_FILE.exists():
        try:
            data = json.loads(STOCK_POOL_FILE.read_text("utf-8"))
            pool = [(item["code"], item["name"]) for item in data]
            if pool:
                return pool
        except Exception as e:
            logger.warning(f"stock_pool.json parse failed: {e}")
    # 写入默认
    save_stock_pool(_DEFAULT_POOL)
    return list(_DEFAULT_POOL)


def save_stock_pool(pool):
    """持久化股票池到 JSON"""
    data = [{"code": c, "name": n} for c, n in pool]
    STOCK_POOL_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


STOCK_POOL = load_stock_pool()

# ── Positions persistence ──
POSITIONS_FILE = DATA_DIR / "positions.json"

def load_positions():
    """从 positions.json 加载持仓，不存在则返回空 dict"""
    if POSITIONS_FILE.exists():
        try:
            return json.loads(POSITIONS_FILE.read_text("utf-8"))
        except Exception as e:
            logger.warning(f"positions.json parse failed: {e}")
    return {}

def save_positions(positions):
    """持久化持仓到 positions.json"""
    try:
        POSITIONS_FILE.write_text(
            json.dumps(positions, ensure_ascii=False, indent=2), "utf-8"
        )
    except Exception as e:
        logger.error(f"Failed to save positions: {e}")

POSITIONS = load_positions()


# ── Max's positions (可配置，已迁移到 positions.json) ──
# 格式: { "002182": {"shares": 2400, "cost_price": 18.636, "name": "宝武镁业"}, ... }
# 前端通过 GET/POST /api/positions 读写


def safe_value(val, default=None):
    if val is None: return default
    try:
        if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
            return default
    except: pass
    return val


def df_to_records(df, cols):
    records = []
    for _, row in df.iterrows():
        rec = {}
        for col in cols:
            if col in row:
                rec[col] = safe_value(row[col])
        records.append(rec)
    return records


# ════════════════════════════════
#  API Routes
# ════════════════════════════════

@app.route('/api/health')
def health():
    return jsonify({"status": "ok", "timestamp": datetime.now().isoformat(), "version": "2.0"})


@app.route('/api/stocks')
def list_stocks():
    stocks = []
    for code, name in STOCK_POOL:
        try:
            cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
            if not cache_path.exists():
                stocks.append({"code": code, "name": name, "status": "no_data"})
                continue
            df = pd.read_csv(cache_path, parse_dates=["date"])
            df_ind = compute_all_indicators(df)
            sig = get_strategy().generate_signal(df_ind)
            stocks.append({
                "code": code, "name": name,
                "price": safe_value(float(df["close"].iloc[-1]), 0),
                "data_count": len(df),
                "start_date": str(df["date"].iloc[0])[:10],
                "end_date": str(df["date"].iloc[-1])[:10],
                "signal": sig.to_dict() if hasattr(sig, 'to_dict') else sig,
            })
        except Exception as e:
            logger.error(f"Error {code}: {e}")
            stocks.append({"code": code, "name": name, "status": "error"})
    return jsonify({"stocks": stocks})


@app.route('/api/kline/<code>')
def get_kline(code):
    try:
        limit = int(request.args.get('limit', 500))
        cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
        if not cache_path.exists():
            return jsonify({"error": "No data"}), 404
        df = pd.read_csv(cache_path, parse_dates=["date"])
        df_ind = compute_all_indicators(df)
        subset = df_ind.tail(limit)
        cols = ["date","open","high","low","close","volume",
                "ma5","ma10","ma20","ma60","ma120",
                "macd_dif","macd_dea","macd_hist",
                "boll_upper","boll_mid","boll_lower",
                "vol_ma5","vol_ratio","atr"]
        available = [c for c in cols if c in subset.columns]
        return jsonify({
            "code": code, "name": fetcher.get_stock_name(code),
            "count": len(subset), "kline": df_to_records(subset, available),
        })
    except Exception as e:
        logger.error(f"kline {code}: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/signal/<code>')
def get_signal(code):
    try:
        strategy_type = request.args.get('strategy', DEFAULT_STRATEGY)
        st = get_strategy(strategy_type)
        cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
        if not cache_path.exists(): return jsonify({"error":"No data"}), 404
        df = pd.read_csv(cache_path, parse_dates=["date"])
        df_ind = compute_all_indicators(df)
        sig = st.generate_signal(df_ind)
        sig_history = st.generate_historical_signals(df_ind)
        recent_scores = []
        for _, row in sig_history.tail(60).iterrows():
            recent_scores.append({
                "date": str(row["date"])[:10] if "date" in row else "",
                "score": safe_value(row.get("score"), 0),
            })
        return jsonify({"code": code, "strategy": strategy_type,
                        "signal": sig.to_dict() if hasattr(sig, 'to_dict') else sig,
                        "score_history": recent_scores})
    except Exception as e:
        logger.error(f"signal {code}: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/backtest/<code>')
def get_backtest(code):
    """回测结果 + 买卖信号点（用于K线标记）"""
    try:
        strategy_type = request.args.get('strategy', DEFAULT_STRATEGY)
        st = get_strategy(strategy_type)
        cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
        if not cache_path.exists(): return jsonify({"error":"No data"}), 404
        df = pd.read_csv(cache_path, parse_dates=["date"])
        df_ind = compute_all_indicators(df)
        signals = st.generate_historical_signals(df_ind)
        bt = backtest_engine.run_backtest(df_ind, signals, code, fetcher.get_stock_name(code))

        # Signal markers for K-line chart
        signal_markers = []
        if signals is not None and len(signals) > 0:
            # Build date-indexed lookup from kline dates
            kline_dates = set(str(d)[:10] for d in df["date"])

            # Buy signals (score >= buy threshold)
            for _, row in signals.iterrows():
                d = str(row["date"])[:10]
                if d not in kline_dates: continue
                score = safe_value(row.get("score"), 50)
                if score >= backtest_engine.buy_threshold:
                    signal_markers.append({
                        "date": d, "type": "buy",
                        "price": safe_value(row.get("close"), 0),
                        "score": round(score, 1),
                    })
                elif score <= backtest_engine.sell_threshold:
                    signal_markers.append({
                        "date": d, "type": "sell",
                        "price": safe_value(row.get("close"), 0),
                        "score": round(score, 1),
                    })

        # Trade markers (actual executed trades)
        trade_markers = []
        for t in (bt.trades_list if hasattr(bt, 'trades_list') and bt.trades_list else []):
            trade_markers.append({
                "entry_date": t.get("entry_date", ""), "exit_date": t.get("exit_date", ""),
                "entry_price": t.get("entry_price", 0), "exit_price": t.get("exit_price", 0),
                "pnl_pct": t.get("pnl_pct", 0), "exit_reason": t.get("exit_reason", ""),
            })

        equity_curve = []
        for eq_pt in (bt.equity_curve if bt.equity_curve else []):
            equity_curve.append({
                "date": str(eq_pt.get("date", ""))[:10],
                "equity": safe_value(eq_pt.get("equity", 0)),
            })

        return jsonify({
            "code": code, "backtest": bt.to_dict(),
            "equity_curve": equity_curve,
            "signal_markers": signal_markers,
            "trade_markers": trade_markers,
        })
    except Exception as e:
        logger.error(f"backtest {code}: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/guidance/<code>')
def get_guidance(code):
    """
    操作指导 — 结合持仓信息、技术指标、市场状态给出建议
    返回：日内做T指导、隔日策略、仓位管理、止损止盈价
    """
    try:
        clean_code = str(code).strip().ljust(6, '0')

        # 基础数据
        cache_path = DATA_DIR / f"daily_{clean_code}_qfq.csv"
        if not cache_path.exists():
            return jsonify({"error": "No data"}), 404

        df = pd.read_csv(cache_path, parse_dates=["date"])
        df_ind = compute_all_indicators(df)
        sig = get_strategy().generate_signal(df_ind)

        last_row = df_ind.iloc[-1]
        current_price = float(last_row["close"])
        prev_close = float(df_ind.iloc[-2]["close"]) if len(df_ind) > 1 else current_price
        change_pct = (current_price - prev_close) / prev_close * 100 if prev_close > 0 else 0

        # 技术面摘要
        ma5 = safe_value(last_row.get("ma5"), current_price)
        ma10 = safe_value(last_row.get("ma10"), current_price)
        ma20 = safe_value(last_row.get("ma20"), current_price)
        ma60 = safe_value(last_row.get("ma60"), current_price)
        atr = safe_value(last_row.get("atr"), current_price * 0.03)
        rsi_val = safe_value(last_row.get("rsi", last_row.get("rsi6")), 50)
        macd_hist = safe_value(last_row.get("macd_hist"), 0)
        boll_upper = safe_value(last_row.get("boll_upper"))
        boll_lower = safe_value(last_row.get("boll_lower"))

        # 趋势判断
        above_ma20 = bool(current_price > ma20) if ma20 > 0 else False
        above_ma60 = bool(current_price > ma60) if ma60 > 0 else False
        ma_trend = "up" if ma5 > ma10 > ma20 else ("down" if ma5 < ma10 < ma20 else "sideways")
        macd_direction = "bullish" if macd_hist > 0 else ("bearish" if macd_hist < 0 else "neutral")

        # 近期波动特征（最近5日）
        recent_5 = df_ind.tail(5)
        volatility = recent_5["high"].max() - recent_5["low"].min() if len(recent_5) >= 3 else 0
        vol_pct = volatility / current_price * 100 if current_price > 0 else 0

        # 连涨连跌天数
        price_changes = df_ind["close"].diff().tail(10)
        streak_up = 0; streak_down = 0
        for pc in price_changes.dropna().values[::-1]:
            if pc > 0:
                if streak_down == 0: streak_up += 1
                else: break
            elif pc < 0:
                if streak_up == 0: streak_down += 1
                else: break
            else: break

        # 持仓分析
        pos = POSITIONS.get(clean_code, None)
        has_position = pos and pos.get("shares", 0) > 0
        pnl_pct = 0; pnl_amount = 0; shares_held = 0; cost_basis = 0
        if has_position:
            shares_held = pos["shares"]
            cost_basis = pos["cost_price"]
            pnl_pct = (current_price - cost_basis) / cost_basis * 100
            pnl_amount = (current_price - cost_basis) * shares_held

        # ── 构建操作指导 ──
        guidance = {
            "stock": {"code": clean_code, "name": fetcher.get_stock_name(code),
                      "price": round(current_price, 3), "change_pct": round(change_pct, 2)},
            "position": {
                "has_position": has_position,
                "shares": shares_held,
                "cost_price": round(cost_basis, 3) if cost_basis else 0,
                "current_value": round(current_price * shares_held, 2) if shares_held else 0,
                "pnl_pct": round(pnl_pct, 2),
                "pnl_amount": round(pnl_amount, 2),
            },
            "technicals": {
                "score": round(sig.score, 1),
                "signal": sig.signal,
                "ma_trend": ma_trend,
                "above_ma20": above_ma20,
                "above_ma60": above_ma60,
                "rsi": round(rsi_val, 1),
                "macd_direction": macd_direction,
                "volatility_pct": round(vol_pct, 2),
                "streak_up": streak_up,
                "streak_down": streak_down,
                "atr": round(atr, 3),
                "boll_upper": round(boll_upper, 3) if boll_upper else None,
                "boll_lower": round(boll_lower, 3) if boll_lower else None,
            },
            "levels": {
                "resistance1": round(max(ma20, current_price * 1.02), 3),
                "resistance2": round(boll_upper, 3) if boll_upper else round(current_price * 1.05, 3),
                "support1": round(min(ma20, current_price * 0.98), 3),
                "support2": round(boll_lower, 3) if boll_lower else round(current_price * 0.95, 3),
                "stop_loss": round(cost_basis * 0.92, 3) if has_position and cost_basis else round(current_price * 0.95, 3),
                "take_profit": round(current_price + 3 * atr, 3),
            },
            "intraday_guidance": generate_intraday_guidance(
                sig, current_price, change_pct, ma_trend, rsi_val,
                macd_hist, streak_up, streak_down, vol_pct, has_position, pnl_pct, atr
            ),
            "daily_guidance": generate_daily_guidance(
                sig, ma_trend, above_ma20, above_ma60, rsi_val,
                macd_direction, streak_up, streak_down, has_position, pnl_pct
            ),
        }
        return jsonify(guidance)
    except Exception as e:
        logger.error(f"guidance {code}: {e}")
        return jsonify({"error": str(e)}), 500


def generate_intraday_guidance(sig, price, chg_pct, ma_trend, rsi,
                               macd_hist, streak_up, streak_down, vol_pct,
                               has_position, pnl_pct, atr):
    """生成日内操作指导"""
    score = sig.score
    items = []

    # 核心判断
    if has_position and pnl_pct < -15:
        items.append({
            "level": "warning", "title": "深度套牢警示",
            "desc": f"当前浮亏{pnl_pct:.1f}%，不建议割肉。如需减仓，等反弹至MA20附近。",
            "action": "hold_or_wait",
        })

    if streak_down >= 3 and chg_pct > 2:
        items.append({
            "level": "opportunity", "title": "超跌反转型",
            "desc": f"连续下跌{streak_down}日后今日突然拉升{chg_pct:+.2f}%，可能短期底部。早盘卖出的部分应尽快回买，不要追高。",
            "action": "buy_back_soon",
        })

    if score >= 58 and ma_trend == "up":
        items.append({
            "level": "bullish", "title": "多头趋势确认",
            "desc": f"评分{score:.0f}≥买入线，均线多排。日内回调至MA5/MA10附近可加仓。",
            "action": "buy_dip",
        })

    if score <= 42 and ma_trend == "down":
        items.append({
            "level": "bearish", "title": "空头趋势延续",
            "desc": f"评分{score:.0f}≤卖出线，均线空排。反弹是减仓机会，不宜追入。",
            "action": "sell_rally",
        })

    if abs(chg_pct) > 4 and has_position:
        if chg_pct > 0 and pnl_pct < -5:
            items.append({
                "level": "caution", "title": "大阳日做T提醒",
                "desc": f"今日大涨{chg_pct:+.1f}%但整体仍亏。可在冲高回落时先卖后买（正T），或在尾盘确认不回落后持有。",
                "action": "intraday_t_positive",
            })

    # 反T纪律（针对阴跌格局）
    if ma_trend == "down" and has_position and pnl_pct < 0:
        items.append({
            "level": "discipline", "title": "反T纪律（阴跌格局）",
            "desc": f"阴跌格局下反T合理但卖飞风险极大！\n规则：①早盘冲高先卖1/3仓位 ②设14:30死线——必须回买 ③若当日未跌回卖出价以下，14:30前必须以市价回买\n⚠️ 今日教训：12.8元卖出800股后若未及时回买，等于在低位进一步加重亏损。",
            "action": "reverse_t_discipline",
        })

    # RSI极端值
    if rsi < 25 and chg_pct < -1:
        items.append({
            "level": "oversold", "title": "RSI超卖区域",
            "desc": f"RSI={rsi:.0f}进入超卖区，恐慌性抛售后可能有技术性反弹。",
            "action": "wait_bounce",
        })
    elif rsi > 75:
        items.append({
            "level": "overbought", "title": "RSI超买区域",
            "desc": f"RSI={rsi:.0f}进入超买区，注意短线获利盘回吐风险。",
            "action": "take_profit_partial",
        })

    if not items:
        items.append({
            "level": "neutral", "title": "震荡观望",
            "desc": f"评分{score:.0f}处于中性区间，方向不明。维持现有仓位，等待明确信号。",
            "action": "hold",
        })

    return items


def generate_daily_guidance(sig, ma_trend, above_ma20, above_ma60, rsi,
                            macd_dir, streak_up, streak_down, has_pos, pnl_pct):
    """生成隔日操作指导"""
    score = sig.score
    items = []

    # 隔日趋势预判
    if ma_trend == "up" and above_ma60 and score >= 55:
        items.append({
            "level": "bullish", "title": "中期多头格局",
            "desc": "价格站稳MA20和MA60上方，MACD看多。明日若低开不破MA20可逢低吸纳；若高开突破今日高点可追入。",
            "horizon": "next_2_days",
        })
    elif ma_trend == "down" and not above_ma20:
        items.append({
            "level": "bearish", "title": "中期空头格局",
            "desc": "均线空头排列，价格在MA20下方。反弹至MA20附近是减仓点，不宜抄底。",
            "horizon": "next_2_days",
        })
    else:
        items.append({
            "level": "neutral", "title": "区间震荡",
            "desc": "均线纠缠，方向待选择。上沿减仓、下沿接回的波段操作为主。",
            "horizon": "next_2_days",
        })

    # 隔日T+0策略
    if has_pos:
        if pnl_pct < -10:
            items.append({
                "level": "strategy", "title": "深套隔日T+0方案",
                "desc": "① 明日若高开>1%，开盘卖掉昨日买入的底仓部分（约1/4），尾盘回接 ② 若低开，观察30分钟，不创新低则可小仓补摊低成本 ③ 严格执行：任何卖出必须在14:30前回买",
                "horizon": "t_plus_zero",
            })
        elif abs(pnl_pct) < 3:
            items.append({
                "level": "strategy", "title": "微利隔日T+0方案",
                "desc": "成本线附近徘徊。利用日内1-2%的波动做T+0降本：早盘冲高卖、尾盘回落接。单笔不超过总仓位1/3。",
                "horizon": "t_plus_zero",
            })

    # 连续异动后的次日策略
    if streak_down >= 3:
        items.append({
            "level": "reversal_watch", "title": "连续下跌后关注反转",
            "desc": f"已连续下跌{streak_down}日，技术上有修复需求。明日关注是否出现放量阳线确认反转信号，缩量阴跌则继续观望。",
            "horizon": "next_2_days",
        })
    if streak_up >= 3:
        items.append({
            "level": "exhaustion_watch", "title": "连续上涨后警惕回调",
            "desc": f"已连续上涨{streak_up}日，短线有获利了结压力。不宜追高，已持仓位可考虑锁利1/3。",
            "horizon": "next_2_days",
        })

    return items


@app.route('/api/realtime')
def get_realtime():
    codes = [c for c, _ in STOCK_POOL]
    try:
        rt = fetcher.fetch_realtime_batch(codes)
        result = {}
        for code, info in rt.items():
            result[code] = {
                "name": info.get("name", code),
                "price": safe_value(info.get("price"), 0),
                "change_pct": safe_value(info.get("change_pct"), 0),
                "volume": safe_value(info.get("volume"), 0),
                "high": safe_value(info.get("high"), 0),
                "low": safe_value(info.get("low"), 0),
                "open": safe_value(info.get("open"), 0),
            }
        return jsonify({"realtime": result, "timestamp": datetime.now().isoformat()})
    except Exception as e:
        logger.error(f"realtime: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/refresh')
def refresh_data():
    results = {}
    for code, name in STOCK_POOL:
        try:
            df = fetcher.fetch_daily_kline(code, start_date="20220101")
            results[code] = {"name": name, "status": "ok",
                             "rows": len(df), "last_date": str(df["date"].iloc[-1])[:10]}
        except Exception as e:
            results[code] = {"name": name, "status": "error", "error": str(e)}
    return jsonify({"refreshed_at": datetime.now().isoformat(), "results": results})


# ════════════════════════════════════════════════════
#  股票池管理: 搜索 / 添加 / 删除
# ════════════════════════════════════════════════════

@app.route('/api/search_stock')
def search_stock():
    """搜索A股股票 — 使用腾讯智能提示API
    GET /api/search_stock?q=宝武
    返回: [{code, name, tcode}, ...]
    """
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify({"results": []})

    try:
        url = f"http://smartbox.gtimg.cn/s3/?t=all&q={urllib.parse.quote(q)}"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        })
        resp = urllib.request.urlopen(req, timeout=8)
        raw = resp.read().decode("utf-8", errors="replace")

        # 格式: v_hint="market~code~name~pinyin~type^market~code~name~..."
        # 注意: 腾讯API的中文可能是 \uXXXX 转义形式，需解码
        results = []
        if 'v_hint="' in raw:
            hint_str = raw.split('v_hint="', 1)[1].split('"', 1)[0]
            # 解码 Unicode 转义: \\u4e2d -> 中
            try:
                hint_str = hint_str.encode('latin1').decode('unicode_escape')
            except Exception:
                pass
            if hint_str:
                for item in hint_str.split('^'):
                    parts = item.split('~')
                    if len(parts) >= 5:
                        market = parts[0].strip()
                        code = parts[1].strip()
                        name = parts[2].strip()
                        stype = parts[4].strip()
                        # 只保留A股 (sz/sh + GP-A)
                        if market in ('sz', 'sh') and len(code) == 6 and code.isdigit():
                            results.append({"code": code, "name": name, "market": market})
        return jsonify({"results": results[:15]})
    except Exception as e:
        logger.error(f"search_stock: {e}")
        return jsonify({"error": str(e), "results": []}), 500


@app.route('/api/add_stock', methods=['POST'])
def add_stock():
    """添加股票到股票池
    POST /api/add_stock  body: {"code": "002182", "name": "宝武镁业"}
    会自动拉取日K数据，返回仪表盘数据
    """
    data = request.get_json(force=True)
    code = str(data.get('code', '')).strip().ljust(6, '0')
    name = str(data.get('name', '')).strip() or code

    if not (len(code) == 6 and code.isdigit()):
        return jsonify({"error": "股票代码格式错误，需要6位数字"}), 400

    global STOCK_POOL
    existing_codes = [c for c, _ in STOCK_POOL]
    if code in existing_codes:
        return jsonify({"error": f"{code} 已在股票池中", "code": code}), 409

    # 拉取日K数据
    try:
        df = fetcher.fetch_daily_kline(code, start_date="20220101")
        rows = len(df)
        last_date = str(df["date"].iloc[-1])[:10] if rows > 0 else ""
    except Exception as e:
        return jsonify({"error": f"拉取数据失败: {e}"}), 500

    if rows == 0:
        return jsonify({"error": f"未获取到 {code} 的数据，请检查代码是否正确"}), 404

    # 如果传了空名，用 fetcher 的名字
    if not data.get('name'):
        name = fetcher.get_stock_name(code)

    STOCK_POOL.append((code, name))
    save_stock_pool(STOCK_POOL)
    logger.info(f"Added stock {code} ({name}), {rows} rows, last={last_date}")

    return jsonify({
        "status": "ok", "code": code, "name": name,
        "rows": rows, "last_date": last_date,
        "pool_size": len(STOCK_POOL),
    })


@app.route('/api/remove_stock/<code>', methods=['DELETE'])
def remove_stock(code):
    """从股票池删除股票
    DELETE /api/remove_stock/002182
    """
    global STOCK_POOL
    code = code.strip().ljust(6, '0')
    before = len(STOCK_POOL)
    STOCK_POOL = [(c, n) for c, n in STOCK_POOL if c != code]
    if len(STOCK_POOL) == before:
        return jsonify({"error": f"{code} 不在股票池中"}), 404
    save_stock_pool(STOCK_POOL)
    logger.info(f"Removed stock {code}, pool now {len(STOCK_POOL)} stocks")
    return jsonify({"status": "ok", "code": code, "pool_size": len(STOCK_POOL)})



@app.route('/api/dashboard')
def get_dashboard():
    try:
        stocks_data = []
        for code, name in STOCK_POOL:
            try:
                cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
                if not cache_path.exists(): continue
                df = pd.read_csv(cache_path, parse_dates=["date"])
                df_ind = compute_all_indicators(df)
                sig = get_strategy().generate_signal(df_ind)
                kline = df_to_records(df_ind.tail(500), [
                    "date","open","high","low","close","volume",
                    "ma5","ma10","ma20","ma60",
                    "macd_dif","macd_dea","macd_hist",
                    "boll_upper","boll_mid","boll_lower",
                    "vol_ma5","vol_ratio",
                ])
                stocks_data.append({
                    "code": code, "name": name,
                    "kline": kline, "signal": sig.to_dict() if hasattr(sig, 'to_dict') else sig,
                    "data_count": len(df),
                    "start_date": str(df["date"].iloc[0])[:10],
                    "end_date": str(df["date"].iloc[-1])[:10],
                })
            except Exception as e:
                logger.error(f"Dashboard skip {code}: {e}")
        return jsonify({"generated_at": datetime.now().isoformat(), "stocks": stocks_data})
    except Exception as e:
        logger.error(f"Dashboard error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/data/<path:filename>')
def serve_data(filename):
    return send_from_directory(str(DATA_DIR), filename)


@app.route('/api/intraday/<code>')
def get_intraday(code):
    """
    获取当日分钟级分时数据
    参数:
      ?start=0930&end=0940  回放模式：只返回该时段数据
      ?date=20260626         指定日期（目前只支持今日）
    """
    try:
        df = fetcher.fetch_minute_kline(code)
        if len(df) == 0:
            return jsonify({"code": code, "date": "", "minutes": [], "count": 0})

        # 过滤时间范围 (API参数格式 0930 -> 数据格式 09:30)
        start_t = request.args.get('start', '').strip()
        end_t = request.args.get('end', '').strip()
        if len(start_t) == 4 and ':' not in start_t:
            start_t = start_t[:2] + ':' + start_t[2:]
        if len(end_t) == 4 and ':' not in end_t:
            end_t = end_t[:2] + ':' + end_t[2:]
        if start_t and end_t:
            df = df[(df['time'] >= start_t) & (df['time'] <= end_t)].reset_index(drop=True)

        # 计算分时均线(VWAP)
        # data_fetcher: volume=每分钟成交量(手), amount=累计成交金额(元,来自API的a_cum)
        # VWAP = 累计amount / (累计volume * 100)
        import numpy as np
        cum_vol = np.cumsum(df['volume'].values.astype(float))  # 每分钟volume增量 -> 累计
        cum_amt = df['amount'].values.astype(float)  # amount已是累计值，无需再cumsum
        avg_price = []
        for i in range(len(df)):
            if cum_vol[i] > 0:
                avg_price.append(round(cum_amt[i] / (cum_vol[i] * 100), 2))
            else:
                avg_price.append(float(df['price'].iloc[i]))

        minutes = []
        for i, row in df.iterrows():
            minutes.append({
                "time": row['time'],
                "price": safe_value(row['price'], 0),
                "volume": safe_value(row['volume'], 0),
                "avg": avg_price[i],
            })

        # 获取今日日期
        today_str = datetime.now().strftime('%Y%m%d')
        try:
            cache_path = DATA_DIR / f"daily_{code}_qfq.csv"
            if cache_path.exists():
                ddf = pd.read_csv(cache_path)
                last_date = str(ddf.iloc[-1]['date']).replace('-', '')
                if last_date:
                    today_str = last_date
        except:
            pass

        return jsonify({
            "code": code,
            "name": fetcher.get_stock_name(code),
            "date": today_str,
            "count": len(minutes),
            "minutes": minutes,
            "open": minutes[0]['price'] if minutes else 0,
            "high": max(m['price'] for m in minutes) if minutes else 0,
            "low": min(m['price'] for m in minutes) if minutes else 0,
            "last_price": minutes[-1]['price'] if minutes else 0,
        })
    except Exception as e:
        logger.error(f"intraday {code}: {e}")
        import traceback; traceback.print_exc()
        return jsonify({"error": str(e), "code": code, "minutes": [], "count": 0}), 500


@app.route('/api/positions', methods=['GET', 'POST'])
def positions_api():
    """GET: 返回所有持仓  POST: 保存持仓"""
    global POSITIONS
    if request.method == 'GET':
        return jsonify({"positions": POSITIONS})
    else:
        data = request.get_json(force=True, silent=True) or {}
        code = data.get('code', '').strip()
        if not code:
            return jsonify({"error": "missing code"}), 400
        shares = int(data.get('shares', 0))
        cost_price = float(data.get('cost_price', 0) or 0)
        if shares > 0 and cost_price != 0:
            POSITIONS[code] = {"shares": shares, "cost_price": cost_price}
        else:
            POSITIONS.pop(code, None)
        save_positions(POSITIONS)
        return jsonify({"ok": True, "positions": POSITIONS})

@app.route('/api/positions/<code>', methods=['DELETE'])
def delete_position_api(code):
    """删除指定股票持仓"""
    global POSITIONS
    POSITIONS.pop(code, None)
    save_positions(POSITIONS)
    return jsonify({"ok": True, "positions": POSITIONS})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=58126)
    parser.add_argument('--debug', action='store_true')
    args = parser.parse_args()
    logger.info(f"Starting Flask on 127.0.0.1:{args.port}")
    app.run(host='127.0.0.1', port=args.port, debug=args.debug)

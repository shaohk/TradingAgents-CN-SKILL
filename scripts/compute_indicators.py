#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
# ]
# ///
# -*- coding: utf-8 -*-
"""
技术指标计算脚本 (纯计算，无网络请求)

从 OHLCV 数据计算:
- 均线系统: MA5/MA10/MA20/MA60
- MACD: DIF/DEA/柱状图
- RSI: 相对强弱指标 (6/14)
- 布林带: 上轨/中轨/下轨
- ATR: 平均真实波幅
- KDJ: 随机指标
- 成交量分析: 量比/均量/缩量放量判断
- 支撑位/压力位识别
- 趋势判断: 短期/中期/长期
- 技术信号综合评分

输入: 接受 JSON (stdin 或 --file) 格式的 K线数据
  [
    {"date": "2026-01-01", "open": 10.0, "close": 10.5, "high": 10.8, "low": 9.8, "volume": 12345},
    ...
  ]

用法:
  uv run scripts/fetch_quote.py 600519 --kline daily --days 120 \
    | uv run scripts/compute_indicators.py
  uv run scripts/compute_indicators.py --file /tmp/klines.json

输出: JSON
"""

import sys
import os
import json
import math
import argparse
from typing import Optional
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ── EMA 计算 ──────────────────────────────────────────────

def ema(data: list, period: int) -> list:
    """计算指数移动平均。"""
    if len(data) < period:
        return [None] * len(data)
    result = [None] * (period - 1)
    multiplier = 2.0 / (period + 1)
    # 首个 EMA 用 SMA
    sma = sum(data[:period]) / period
    result.append(round(sma, 4))
    for i in range(period, len(data)):
        val = (data[i] - result[-1]) * multiplier + result[-1]
        result.append(round(val, 4))
    return result


def sma(data: list, period: int) -> list:
    """简单移动平均。"""
    if len(data) < period:
        return [None] * len(data)
    result = [None] * (period - 1)
    window = data[:period]
    window_sum = sum(window)
    result.append(round(window_sum / period, 4))
    for i in range(period, len(data)):
        window_sum += data[i] - data[i - period]
        result.append(round(window_sum / period, 4))
    return result


# ── MACD ──────────────────────────────────────────────────

def compute_macd(closes: list,
                 fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    """计算 MACD 指标。"""
    dif = []
    dea = []
    macd_hist = []

    dif = [round(a - b, 4) if a is not None and b is not None else None
           for a, b in zip(ema(closes, fast), ema(closes, slow))]

    # DIF 的 9日 EMA = DEA
    valid_dif = [d for d in dif if d is not None]
    if len(valid_dif) >= signal:
        dea_vals = ema(valid_dif, signal)
        dea = [None] * (len(dif) - len(dea_vals)) + dea_vals
    else:
        dea = [None] * len(dif)

    # 柱状图 = 2 × (DIF - DEA)
    for i in range(len(dif)):
        if dif[i] is not None and dea[i] is not None:
            macd_hist.append(round(2 * (dif[i] - dea[i]), 4))
        else:
            macd_hist.append(None)

    return {
        "dif": dif[-1],
        "dea": dea[-1],
        "macd_hist": macd_hist[-1],
        "dif_series": dif[-20:],
        "dea_series": dea[-20:],
        "hist_series": macd_hist[-20:],
        "golden_cross": dif[-1] is not None and dea[-1] is not None and dif[-1] > dea[-1] and
                        (dif[-2] is not None and dea[-2] is not None and dif[-2] <= dea[-2]),
        "death_cross": dif[-1] is not None and dea[-1] is not None and dif[-1] < dea[-1] and
                       (dif[-2] is not None and dea[-2] is not None and dif[-2] >= dea[-2]),
        "signal": _macd_signal(dif[-1], dea[-1], macd_hist[-1]),
    }


def _macd_signal(dif, dea, hist) -> str:
    if dif is None or dea is None:
        return "unknown"
    if dif > 0 and dif > dea:
        return "bullish"
    if dif > dea:
        return "weak_bullish"
    if dif < dea:
        return "bearish"
    return "neutral"


# ── RSI ───────────────────────────────────────────────────

def compute_rsi(closes: list, period: int = 14) -> dict:
    """计算 RSI。"""
    if len(closes) < period + 1:
        return {"rsi": None, "signal": "unknown"}

    gains = []
    losses = []

    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))

    # Wilder's smoothing
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    rsi_series = [None] * period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi = 100.0 - (100.0 / (1.0 + rs))
        rsi_series.append(round(rsi, 2))

    latest = rsi_series[-1] if rsi_series else None
    return {
        "rsi": latest,
        "rsi_prev": rsi_series[-2] if len(rsi_series) > 1 else None,
        "signal": "oversold" if latest and latest < 30 else
                  "overbought" if latest and latest > 70 else "neutral",
    }


# ── 布林带 ────────────────────────────────────────────────

def compute_bollinger(closes: list, period: int = 20, std_dev: int = 2) -> dict:
    """计算布林带。"""
    ma = sma(closes, period)
    upper = []
    lower = []

    for i in range(len(closes)):
        if i < period - 1 or ma[i] is None:
            upper.append(None)
            lower.append(None)
        else:
            start = i - period + 1
            window = closes[start:i + 1]
            mean = ma[i]
            variance = sum((x - mean) ** 2 for x in window) / period
            std = math.sqrt(variance)
            upper.append(round(mean + std_dev * std, 4))
            lower.append(round(mean - std_dev * std, 4))

    mid = ma[-1]
    up = upper[-1]
    lo = lower[-1]
    price = closes[-1]
    bandwidth = round((up - lo) / mid * 100, 2) if mid and up and lo else None

    pos_pct = None
    if up and lo and price:
        pos_pct = round((price - lo) / (up - lo) * 100, 2)

    return {
        "upper": up,
        "mid": mid,
        "lower": lo,
        "bandwidth_pct": bandwidth,
        "price_position_pct": pos_pct,
        "signal": "near_upper" if pos_pct and pos_pct > 80 else
                  "near_lower" if pos_pct and pos_pct < 20 else "neutral",
    }


# ── ATR ───────────────────────────────────────────────────

def compute_atr(highs: list, lows: list, closes: list, period: int = 14) -> dict:
    """计算 ATR。"""
    trs = []
    for i in range(len(highs)):
        if i == 0:
            trs.append(highs[i] - lows[i])
        else:
            tr = max(highs[i] - lows[i],
                     abs(highs[i] - closes[i - 1]),
                     abs(lows[i] - closes[i - 1]))
            trs.append(tr)

    atr_vals = sma(trs, period)
    return {
        "atr": atr_vals[-1] if atr_vals else None,
        "atr_pct": round(atr_vals[-1] / closes[-1] * 100, 2) if atr_vals[-1] and closes[-1] else None,
    }


# ── KDJ ───────────────────────────────────────────────────

def compute_kdj(highs: list, lows: list, closes: list,
                n: int = 9, m1: int = 3, m2: int = 3) -> dict:
    """计算 KDJ 随机指标。"""
    if len(closes) < n:
        return {"k": None, "d": None, "j": None}

    rsvs = []
    for i in range(len(closes)):
        if i < n - 1:
            rsvs.append(None)
        else:
            start = i - n + 1
            h = max(highs[start:i + 1])
            l = min(lows[start:i + 1])
            rsv = ((closes[i] - l) / (h - l) * 100) if h != l else 50
            rsvs.append(round(rsv, 2))

    # 用 EMA 近似 SMA
    k_vals = [50.0] * len(closes)
    d_vals = [50.0] * len(closes)
    first_rsv_idx = n - 1

    for i in range(first_rsv_idx, len(closes)):
        if rsvs[i] is not None:
            k_vals[i] = round((2 / m1) * rsvs[i] + (1 - 2 / m1) * k_vals[i - 1], 2)
    for i in range(first_rsv_idx + m1 - 1, len(closes)):
        d_vals[i] = round((2 / m2) * k_vals[i] + (1 - 2 / m2) * d_vals[i - 1], 2)

    j_val = round(3 * k_vals[-1] - 2 * d_vals[-1], 2) if k_vals[-1] and d_vals[-1] else None

    return {
        "k": k_vals[-1],
        "d": d_vals[-1],
        "j": j_val,
        "signal": "oversold" if j_val and j_val < 0 else
                  "overbought" if j_val and j_val > 100 else "neutral",
    }


# ── 成交量分析 ────────────────────────────────────────────

def compute_volume(volumes: list) -> dict:
    """成交量分析。"""
    if len(volumes) < 20:
        return {}

    vol_5 = sum(volumes[-5:]) / 5
    vol_20 = sum(volumes[-20:]) / 20
    latest = volumes[-1]

    volume_ratio = round(latest / vol_5, 2) if vol_5 > 0 else None
    relative_vol = round(latest / vol_20, 2) if vol_20 > 0 else None

    signal = "normal"
    if relative_vol and relative_vol < 0.3:
        signal = "extreme_low"
    elif relative_vol and relative_vol < 0.5:
        signal = "low"
    elif relative_vol and relative_vol > 2.0:
        signal = "extreme_high"
    elif relative_vol and relative_vol > 1.5:
        signal = "high"

    return {
        "latest_volume": latest,
        "ma5_volume": round(vol_5, 0),
        "ma20_volume": round(vol_20, 0),
        "volume_ratio_vs_5": volume_ratio,
        "relative_volume_vs_20": relative_vol,
        "signal": signal,
    }


# ── 支撑位/压力位 ─────────────────────────────────────────

def compute_sr_levels(highs: list, lows: list, closes: list) -> dict:
    """识别支撑位和压力位。"""
    if len(closes) < 20:
        return {}

    lookback = min(60, len(closes))
    recent_highs = highs[-lookback:]
    recent_lows = lows[-lookback:]
    recent_closes = closes[-20:]

    # 布林带作为动态支撑/压力
    bb = compute_bollinger(closes)

    # 近期高低点
    hh = max(recent_highs)
    ll = min(recent_lows)

    return {
        "support_1": round(ll, 2) if ll else None,
        "support_2": bb.get("lower"),
        "resistance_1": round(sum(recent_closes) / len(recent_closes), 2),
        "resistance_2": round(hh, 2) if hh else None,
        "resistance_3": bb.get("mid"),
        "pct_to_support": round((closes[-1] - ll) / closes[-1] * 100, 2) if ll and closes[-1] else None,
        "pct_to_resistance": round((hh - closes[-1]) / closes[-1] * 100, 2) if hh and closes[-1] else None,
    }


# ── 趋势判断 ──────────────────────────────────────────────

def compute_trend(closes: list, period: int = 5) -> dict:
    """判断趋势方向。"""
    if len(closes) < period:
        return {"direction": "unknown", "strength": 0}

    recent = closes[-period:]
    start_price = recent[0]
    end_price = recent[-1]
    change_pct = round((end_price - start_price) / start_price * 100, 2) if start_price else 0

    # 线性回归斜率
    n = len(recent)
    x_mean = (n - 1) / 2
    y_mean = sum(recent) / n
    numerator = sum((i - x_mean) * (recent[i] - y_mean) for i in range(n))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    slope = numerator / denominator if denominator else 0

    direction = "up" if slope > 0.001 else "down" if slope < -0.001 else "sideways"

    return {
        "direction": direction,
        "change_pct": change_pct,
        "slope": round(slope, 6),
    }


# ── 综合评分 ──────────────────────────────────────────────

def compute_signal_summary(rsi: dict, macd: dict, bb: dict, vol: dict,
                           closes: list, highs: list, lows: list) -> dict:
    """综合技术信号评分 (-10到+10，正=偏多，负=偏空)。"""
    score = 0
    signals = []

    # RSI
    if rsi.get("rsi"):
        if rsi["rsi"] < 20:
            score += 3
            signals.append("RSI极度超卖(+3)")
        elif rsi["rsi"] < 30:
            score += 2
            signals.append("RSI超卖(+2)")
        elif rsi["rsi"] > 80:
            score -= 3
            signals.append("RSI极度超买(-3)")
        elif rsi["rsi"] > 70:
            score -= 2
            signals.append("RSI超买(-2)")

    # MACD
    if macd.get("golden_cross"):
        score += 3
        signals.append("MACD金叉(+3)")
    if macd.get("death_cross"):
        score -= 3
        signals.append("MACD死叉(-3)")
    if macd.get("dif") and macd.get("dif") > 0:
        score += 1
    elif macd.get("dif") and macd.get("dif") < 0:
        score -= 1

    # 布林带
    if bb.get("price_position_pct") and bb["price_position_pct"] < 5:
        score += 2
        signals.append("触及布林下轨(+2)")
    if bb.get("price_position_pct") and bb["price_position_pct"] > 95:
        score -= 2
        signals.append("触及布林上轨(-2)")

    # 成交量
    if vol.get("signal") == "extreme_low":
        score += 1
        signals.append("地量(动能衰竭)(+1)")
    if vol.get("signal") == "extreme_high":
        signals.append("巨量(需判断方向)")

    # 趋势
    trend_short = compute_trend(closes, 5)
    trend_mid = compute_trend(closes, 20)
    if trend_short["direction"] == "up":
        score += 1
    else:
        score -= 1
    if trend_mid["direction"] == "up":
        score += 2
    else:
        score -= 2

    # 均线排列
    if len(closes) >= 60:
        mas = {
            "ma5": sma(closes, 5)[-1],
            "ma10": sma(closes, 10)[-1],
            "ma20": sma(closes, 20)[-1],
            "ma60": sma(closes, 60)[-1],
        }
        if all(mas[k] for k in mas):
            if mas["ma5"] > mas["ma10"] > mas["ma20"] > mas["ma60"]:
                score += 3
                signals.append("均线多头排列(+3)")
            elif mas["ma5"] < mas["ma10"] < mas["ma20"] < mas["ma60"]:
                score -= 3
                signals.append("均线空头排列(-3)")
    else:
        mas = {}

    return {
        "score": max(-10, min(10, score)),
        "signals": signals,
        "bias": "bullish" if score >= 4 else "bearish" if score <= -4 else "neutral",
        "mas": mas,
    }


# ── 主分析 ────────────────────────────────────────────────

def analyze(klines: list) -> dict:
    """完整技术分析。"""
    if not klines or len(klines) < 60:
        return {"error": "需要至少60条K线数据"}

    closes = [k["close"] for k in klines]
    highs = [k["high"] for k in klines]
    lows = [k["low"] for k in klines]
    opens = [k["open"] for k in klines]
    volumes = [k.get("volume", 0) for k in klines]
    dates = [k.get("date", "") for k in klines]

    latest = klines[-1]

    macd_result = compute_macd(closes)
    rsi14 = compute_rsi(closes, 14)
    rsi6 = compute_rsi(closes, 6)
    bb = compute_bollinger(closes)
    atr = compute_atr(highs, lows, closes)
    kdj = compute_kdj(highs, lows, closes)
    vol = compute_volume(volumes)
    sr = compute_sr_levels(highs, lows, closes)
    trend_short = compute_trend(closes, 5)
    trend_mid = compute_trend(closes, 20)
    trend_long = compute_trend(closes, 60)
    summary = compute_signal_summary(rsi14, macd_result, bb, vol, closes, highs, lows)

    return {
        "analysis_date": datetime.now().strftime("%Y-%m-%d"),
        "data_range": {"start": dates[0], "end": dates[-1], "count": len(klines)},
        "latest_price": closes[-1],
        "indicators": {
            "mas": summary.get("mas", {}),
            "macd": macd_result,
            "rsi_14": rsi14,
            "rsi_6": rsi6,
            "bollinger": bb,
            "atr": atr,
            "kdj": kdj,
            "volume": vol,
        },
        "trends": {
            "short_5d": trend_short,
            "mid_20d": trend_mid,
            "long_60d": trend_long,
        },
        "support_resistance": sr,
        "summary": summary,
    }


# ── 主入口 ─────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="技术指标计算")
    parser.add_argument("--file", help="从JSON文件读取K线数据")
    args = parser.parse_args()

    if args.file:
        with open(args.file) as f:
            klines = json.load(f)
    else:
        text = sys.stdin.read()
        try:
            data = json.loads(text)
            # 支持多种输入格式
            if isinstance(data, list):
                klines = data
            elif isinstance(data, dict):
                klines = data.get("klines", data.get("records", []))
            else:
                klines = []
        except json.JSONDecodeError:
            print(json.dumps({"error": "无法解析输入JSON"}))
            sys.exit(1)

    result = analyze(klines)
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()

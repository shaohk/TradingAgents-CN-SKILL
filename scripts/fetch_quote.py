#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
# ]
# ///
# -*- coding: utf-8 -*-
"""
股票行情数据获取脚本 (A股 + 港股)

支持:
- 实时行情（最新价/涨跌幅/PE/PB/市值/股息率）
- 历史K线（日线/周线/月线，前复权）
- 大盘指数（上证/深证/创业板/恒生）

数据源优先级:
  A股: 腾讯财经 → akshare → 东方财富 HTTP
  港股: 腾讯财经 → 东方财富 HTTP → akshare

用法:
  uv run scripts/fetch_quote.py 600519                    # A股实时行情
  uv run scripts/fetch_quote.py 03868.HK                   # 港股实时行情
  uv run scripts/fetch_quote.py 600519 --kline daily --days 90   # 日线
  uv run scripts/fetch_quote.py 03868.HK --kline weekly --days 180  # 周线
  uv run scripts/fetch_quote.py 000001.SH --index          # 大盘指数

输出: JSON
"""

import sys
import os
import json
import argparse
import urllib.request
import urllib.error
from typing import Optional

# 确保脚本目录在 path 中
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    parse_code, http_get, output_json, error_exit,
    today_str, days_ago, suppress_stdout, init_env
)

init_env()

# ── 腾讯财经实时行情 ──────────────────────────────────────

def fetch_quote_tencent(code_info: dict) -> Optional[dict]:
    """
    腾讯财经实时行情 (qt.gtimg.cn)
    免费、稳定、无需 API Key，支持 A 股和港股。

    港股字段位置与 A 股略有偏移（多了英文名称字段）。
    """
    tc = code_info["tencent_code"]  # e.g. "sh600519", "hk00700"
    url = f"http://qt.gtimg.cn/q={tc}"
    text = http_get(url, referer="https://finance.qq.com/", encoding="gb18030")

    if not text or "none_match" in text.lower():
        return None

    # 解析返回格式: v_sh600519="1~name~code~price~..."
    for line in text.split(";"):
        if "=" not in line or line.strip().startswith("v_pv_none"):
            continue
        try:
            _, payload = line.split("=", 1)
            payload = payload.strip().strip('"')
            parts = payload.split("~")
            if len(parts) < 40:
                continue
        except Exception:
            continue

        market = code_info["market"]
        try:
            if market == "hk":
                # 港股字段偏移
                result = {
                    "name": parts[1],
                    "code": parts[2],
                    "price": _float(parts[3]),
                    "prev_close": _float(parts[4]),
                    "open": _float(parts[5]),
                    "volume": _float(parts[6]),
                    "high": _float(parts[33]),
                    "low": _float(parts[34]),
                    "amount": _float(parts[37]),
                    "change_pct": _float(parts[32]),
                    "pe": _float(parts[39]),
                    "pb": _float(parts[47]) if len(parts) > 47 else None,
                    "market_cap": _float(parts[45], 1e8),
                    "circ_mv": _float(parts[44], 1e8),
                    "turnover_rate": _float(parts[38]),
                    "dividend_yield": _float(parts[62], 0.01) if len(parts) > 62 else None,
                    "update_time": parts[30] if len(parts) > 30 else "",
                }
            else:
                result = {
                    "name": parts[1],
                    "code": parts[2],
                    "price": _float(parts[3]),
                    "prev_close": _float(parts[4]),
                    "open": _float(parts[5]),
                    "volume": _float(parts[6]),
                    "high": _float(parts[33]),
                    "low": _float(parts[34]),
                    "amount": _float(parts[37]),
                    "change_pct": _float(parts[32]),
                    "pe": _float(parts[39]),
                    "pb": _float(parts[46]),
                    "market_cap": _float(parts[45], 1e8),
                    "circ_mv": _float(parts[44], 1e8),
                    "turnover_rate": _float(parts[38]),
                    "dividend_yield": _float(parts[62], 0.01) if len(parts) > 62 else None,
                    "update_time": parts[30] if len(parts) > 30 else "",
                }

            result["source"] = "tencent"
            result["market"] = market
            return result
        except Exception:
            continue
    return None


# ── 腾讯财经历史K线 ───────────────────────────────────────

def fetch_kline_tencent(code_info: dict, period: str = "day",
                        limit: int = 200) -> Optional[list]:
    """
    腾讯财经历史K线 (web.ifzq.gtimg.cn)

    参数:
        period: day/daily / week/weekly / month/monthly
        limit:  返回条数上限（港股最大2000，A股无严格限制）
    """
    # 标准化 period 名称: "daily"→"day", "weekly"→"week", "monthly"→"month"
    period_map = {"daily": "day", "weekly": "week", "monthly": "month"}
    period = period_map.get(period, period)

    tc = code_info["tencent_code"]
    market = code_info["market"]

    # 前复权: A股加 qfq, 港股不加
    suffix = "qfq" if market == "a" else ""
    # HK stocks: use requested limit, cap at 2000
    # A stocks: use requested limit
    effective_limit = min(limit, 2000)
    param = f"{tc},{period},,,{effective_limit},{suffix}"

    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={param}"
    text = http_get(url, referer="https://finance.qq.com/")

    if not text:
        return None

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None

    if data.get("code") != 0:
        return None

    stock_data = data.get("data", {}).get(tc, {})
    if not stock_data:
        return None

    # 找到正确的 key (day/week/month/qfqday/qfqweek/qfqmonth)
    keys_map = {
        "day": ["qfqday", "day", "daily"],
        "week": ["qfqweek", "week", "weekly"],
        "month": ["qfqmonth", "month", "monthly"],
    }
    keys = keys_map.get(period, ["qfqday", "day"])
    klines = None
    for key in keys:
        klines = stock_data.get(key)
        if klines:
            break

    if not klines:
        return None

    result = []
    for row in klines:
        if len(row) < 6:
            continue
        try:
            k = {
                "date": str(row[0]),
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                "volume": float(row[5]),
            }
            result.append(k)
        except (ValueError, TypeError):
            continue

    return result


# ── 东方财富 push2 实时行情 (备用) ─────────────────────────

def fetch_quote_eastmoney(code_info: dict) -> Optional[dict]:
    """东方财富 push2 接口。"""
    secid = code_info["eastmoney_secid"]
    fields = "f2,f3,f4,f5,f6,f7,f8,f9,f10,f15,f16,f17,f18,f20,f21,f23,f116,f117"
    url = (f"http://push2.eastmoney.com/api/qt/stock/get"
           f"?secid={secid}&fields={fields}")

    text = http_get(url, referer="https://quote.eastmoney.com/")
    if not text:
        return None

    try:
        d = json.loads(text).get("data")
        if not d:
            return None
    except json.JSONDecodeError:
        return None

    return {
        "name": d.get("f58", d.get("f57", "")),
        "code": code_info["symbol"],
        "price": d.get("f2"),
        "prev_close": d.get("f18"),
        "open": d.get("f17"),
        "high": d.get("f15"),
        "low": d.get("f16"),
        "volume": d.get("f5"),
        "amount": d.get("f6"),
        "change_pct": d.get("f3"),
        "pe": d.get("f9"),
        "pb": d.get("f23"),
        "market_cap": d.get("f20"),
        "circ_mv": d.get("f21"),
        "turnover_rate": d.get("f8"),
        "source": "eastmoney",
        "market": code_info["market"],
    }


# ── 东方财富 push2his 历史K线 (备用) ────────────────────────

def fetch_kline_eastmoney(code_info: dict, period: str = "day",
                          limit: int = 200) -> Optional[list]:
    """东方财富 push2his K线接口。"""
    secid = code_info["eastmoney_secid"]
    klt_map = {"day": 101, "week": 102, "month": 103}
    klt = klt_map.get(period, 101)
    fqt = 1 if code_info["market"] == "a" else 0

    url = (f"https://push2his.eastmoney.com/api/qt/stock/kline/get"
           f"?secid={secid}&klt={klt}&fqt={fqt}&lmt={limit}"
           f"&fields1=f1,f2,f3,f4,f5,f6"
           f"&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")

    text = http_get(url, referer="https://quote.eastmoney.com/")
    if not text:
        return None

    try:
        data = json.loads(text)
        klines = data.get("data", {}).get("klines", [])
    except (json.JSONDecodeError, AttributeError):
        return None

    result = []
    for row in klines:
        parts = str(row).split(",")
        if len(parts) < 6:
            continue
        try:
            result.append({
                "date": parts[0],
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": float(parts[5]),
                "amount": float(parts[6]) if len(parts) > 6 else None,
            })
        except (ValueError, TypeError):
            continue
    return result


# ── akshare K线 (备用) ─────────────────────────────────────

def fetch_kline_akshare(code_info: dict, period: str = "day",
                        start_date: str = "", end_date: str = "") -> Optional[list]:
    """使用 akshare 获取K线。"""
    try:
        import akshare as ak
    except ImportError:
        return None

    sym = code_info["ak_code"]
    market = code_info["market"]

    period_map = {"day": "daily", "week": "weekly", "month": "monthly"}

    try:
        with suppress_stdout():
            if market == "a":
                df = ak.stock_zh_a_hist(
                    symbol=sym, period=period_map.get(period, "daily"),
                    start_date=start_date or days_ago(365),
                    end_date=today_str(), adjust="qfq"
                )
            else:
                df = ak.stock_hk_hist(
                    symbol=sym, period=period_map.get(period, "daily"),
                    start_date=start_date or days_ago(365),
                    end_date=today_str(), adjust="qfq"
                )
    except Exception:
        return None

    if df is None or df.empty:
        return None

    result = []
    for _, row in df.iterrows():
        try:
            result.append({
                "date": str(row.get("日期", "")),
                "open": _safe_float(row.get("开盘")),
                "close": _safe_float(row.get("收盘")),
                "high": _safe_float(row.get("最高")),
                "low": _safe_float(row.get("最低")),
                "volume": _safe_float(row.get("成交量")),
                "change_pct": _safe_float(row.get("涨跌幅")),
            })
        except Exception:
            continue
    return result


# ── 大盘指数 ───────────────────────────────────────────────

def fetch_index(index_code: str, days: int = 90) -> Optional[dict]:
    """
    获取大盘指数数据。

    支持: "000001"=上证, "399001"=深证, "399006"=创业板, "HSI"=恒生
    """
    index_map = {
        "000001": {"name": "上证指数", "tencent": "sh000001", "em_secid": "1.000001"},
        "399001": {"name": "深证成指", "tencent": "sz399001", "em_secid": "0.399001"},
        "399006": {"name": "创业板指", "tencent": "sz399006", "em_secid": "0.399006"},
        "HSI": {"name": "恒生指数", "tencent": "hkHSI", "em_secid": "100.HSI"},
    }

    info = index_map.get(index_code, {"name": index_code,
                                       "tencent": f"sh{index_code}",
                                       "em_secid": f"1.{index_code}"})

    tc = info["tencent"]
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tc},day,,,{min(days, 2000)},"
    text = http_get(url, referer="https://finance.qq.com/")

    if text:
        try:
            data = json.loads(text)
            stock_data = data.get("data", {}).get(tc, {})
            klines = stock_data.get("day", [])
            if klines:
                result = []
                for row in klines:
                    if len(row) < 6:
                        continue
                    try:
                        result.append({"date": str(row[0]), "open": float(row[1]),
                                       "close": float(row[2]), "high": float(row[3]),
                                       "low": float(row[4]), "volume": float(row[5])})
                    except (ValueError, TypeError):
                        continue
                return {"name": info["name"], "code": index_code, "klines": result,
                        "latest": result[-1] if result else None, "count": len(result),
                        "source": "tencent"}
        except Exception:
            pass

    return None


# ── 辅助函数 ───────────────────────────────────────────────

def _float(val, multiplier: float = 1.0) -> Optional[float]:
    """安全转换为 float。"""
    if val is None:
        return None
    try:
        v = float(val)
        return round(v * multiplier, 4) if multiplier != 1.0 else round(v, 4)
    except (ValueError, TypeError):
        return None


def _safe_float(val) -> Optional[float]:
    """更安全的浮点转换。"""
    if val is None:
        return None
    try:
        return round(float(val), 4)
    except (ValueError, TypeError):
        return None


def _get_kline(code_info: dict, period: str, limit: int,
               start_date: str = "", end_date: str = "") -> tuple:
    """获取K线数据，依次尝试多个数据源。"""
    # 1. 腾讯财经 (首选，免费稳定)
    klines = fetch_kline_tencent(code_info, period, limit)
    if klines:
        return klines, "tencent"

    # 2. 东方财富 push2his
    klines = fetch_kline_eastmoney(code_info, period, limit)
    if klines:
        return klines, "eastmoney"

    # 3. akshare
    klines = fetch_kline_akshare(code_info, period, start_date, end_date)
    if klines:
        return klines, "akshare"

    return [], "none"


# ── 主入口 ─────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="股票行情数据获取 (A+H)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  fetch_quote.py 600519                         # 实时行情
  fetch_quote.py 03868.HK                        # 港股实时行情
  fetch_quote.py 600519 --kline daily --days 90  # 90日日线
  fetch_quote.py 03868.HK --kline weekly --days 180  # 周线
  fetch_quote.py 000001 --index --days 30        # 上证指数
        """
    )
    parser.add_argument("code", help="股票代码 (如 600519, 03868.HK)")
    parser.add_argument("--kline", choices=["daily", "weekly", "monthly"],
                        help="获取K线数据 (不传则获取实时行情)")
    parser.add_argument("--days", type=int, default=90,
                        help="K线回溯天数 (默认90)")
    parser.add_argument("--start", default="", help="开始日期 YYYYMMDD")
    parser.add_argument("--end", default="", help="结束日期 YYYYMMDD")
    parser.add_argument("--index", action="store_true", help="获取大盘指数")
    args = parser.parse_args()

    # 大盘指数模式
    if args.index:
        result = fetch_index(args.code, args.days)
        if result:
            output_json(result)
        else:
            error_exit(f"获取指数 {args.code} 数据失败")
        return

    # 解析代码
    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别股票代码: {args.code}")

    # K线模式
    if args.kline:
        period = args.kline
        limit = args.days if args.days else 90
        start_date = args.start or days_ago(args.days)
        end_date = args.end or today_str()

        klines, source = _get_kline(code_info, period, limit, start_date, end_date)

        output_json({
            "code": code_info["raw"],
            "symbol": code_info["symbol"],
            "market": code_info["market"],
            "period": period,
            "source": source,
            "count": len(klines),
            "start_date": klines[0]["date"] if klines else None,
            "end_date": klines[-1]["date"] if klines else None,
            "klines": klines,
        })
        return

    # 实时行情模式
    quote = fetch_quote_tencent(code_info)
    if not quote:
        quote = fetch_quote_eastmoney(code_info)

    if quote:
        output_json(quote)
    else:
        error_exit(f"获取 {args.code} 实时行情失败")


if __name__ == "__main__":
    main()

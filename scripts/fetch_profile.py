#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
#     "akshare",
# ]
# ///
# -*- coding: utf-8 -*-
"""
公司基本资料获取脚本 (A股 + 港股)

支持:
- 公司基本信息 (名称/行业/上市日期/注册地/董事长)
- 市值/PE/PB 估值快照
- 股东人数变化

数据源:
  A股: tushare → akshare → 东方财富 HTTP
  港股: akshare (stock_hk_company_profile_em / stock_hk_security_profile_em)

用法:
  uv run scripts/fetch_profile.py 600519
  uv run scripts/fetch_profile.py 03868.HK

输出: JSON
"""

import sys
import os
import json
import argparse
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    parse_code, output_json, error_exit, today_str,
    suppress_stdout, check_tushare, http_get, init_env
)

init_env()


# ── A股 — tushare ──────────────────────────────────────────

def fetch_a_profile_ts(code_info: dict) -> dict:
    """A股公司信息 (tushare)。"""
    if not check_tushare():
        return {}
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")
    ts_code = code_info["ts_code"]

    result = {}
    try:
        # 公司基本信息
        df = pro.stock_company(ts_code=ts_code,
                               fields="ts_code,chairman,manager,secretary,reg_capital,"
                                      "setup_date,province,city,introduction,website,email,office")
        if df is not None and not df.empty:
            r = df.iloc[0]
            result.update({
                "chairman": str(r.get("chairman", "")),
                "manager": str(r.get("manager", "")),
                "reg_capital": str(r.get("reg_capital", "")),
                "setup_date": str(r.get("setup_date", "")),
                "province": str(r.get("province", "")),
                "city": str(r.get("city", "")),
                "introduction": str(r.get("introduction", "")),
                "website": str(r.get("website", "")),
            })
    except Exception:
        pass

    # 股票列表 (获取行业/地区)
    try:
        df = pro.stock_basic(ts_code=ts_code, fields="ts_code,name,area,industry,list_date")
        if df is not None and not df.empty:
            r = df.iloc[0]
            result.update({
                "name": str(r.get("name", "")),
                "industry": str(r.get("industry", "")),
                "area": str(r.get("area", "")),
                "list_date": str(r.get("list_date", "")),
            })
    except Exception:
        pass

    # 每日估值快照
    try:
        df = pro.daily_basic(ts_code=ts_code, limit=1,
                             fields="ts_code,trade_date,close,pe_ttm,pb,total_mv,circ_mv,"
                                    "turnover_rate,total_share,float_share")
        if df is not None and not df.empty:
            r = df.iloc[0]
            result.update({
                "close": _f(r.get("close")),
                "pe_ttm": _f(r.get("pe_ttm")),
                "pb": _f(r.get("pb")),
                "total_mv": _f(r.get("total_mv")),
                "circ_mv": _f(r.get("circ_mv")),
                "total_share": _f(r.get("total_share")),
                "float_share": _f(r.get("float_share")),
                "data_date": str(r.get("trade_date", "")),
            })
    except Exception:
        pass

    result["source"] = "tushare"
    return result


# ── A股 — akshare ──────────────────────────────────────────

def fetch_a_profile_ak(code_info: dict) -> dict:
    """A股公司信息 (akshare 东方财富)。"""
    try:
        import akshare as ak
    except ImportError:
        return {}

    sym = code_info["ak_code"]
    result = {}

    # 全市场快照
    try:
        with suppress_stdout():
            df = ak.stock_zh_a_spot_em()
        row = df[df["代码"] == sym]
        if not row.empty:
            r = row.iloc[0]
            result.update({
                "name": str(r.get("名称", "")),
                "close": _f(r.get("最新价")),
                "change_pct": _f(r.get("涨跌幅")),
                "volume": _f(r.get("成交量")),
                "amount": _f(r.get("成交额")),
                "total_mv": _f(r.get("总市值")),
                "circ_mv": _f(r.get("流通市值")),
                "pe_ttm": _f(r.get("市盈率-动态")),
            })
    except Exception:
        pass

    # 全市场 PB/PE
    try:
        with suppress_stdout():
            df = ak.stock_a_all_pb()
        row = df[df["代码"] == sym]
        if not row.empty:
            r = row.iloc[0]
            result.update({
                "pb": _f(r.get("最新PB")),
            })
    except Exception:
        pass

    result["source"] = "akshare"
    return result


# ── A股 — 东方财富 HTTP ────────────────────────────────────

def fetch_a_profile_em(code_info: dict) -> dict:
    """A股公司概况 (东方财富 CompanySurveyAjax)。"""
    market_prefix = "SH" if code_info["symbol"].startswith(("6", "9")) else "SZ"
    cs_code = f"{market_prefix}{code_info['symbol']}"
    url = ("https://emweb.securities.eastmoney.com/PC_HSF10/"
           f"CompanySurvey/CompanySurveyAjax?code={cs_code}")

    text = http_get(url, referer="https://emweb.securities.eastmoney.com/")
    if not text:
        return {}

    try:
        data = json.loads(text)
        jbzl = data.get("jbzl", {})
        fxxg = data.get("fxxg", {})
        return {
            "name": jbzl.get("gsmc", ""),
            "industry": jbzl.get("sshy", ""),
            "chairman": jbzl.get("dsz", jbzl.get("zjl", "")),
            "introduction": jbzl.get("gsjj", ""),
            "list_date": fxxg.get("ssrq", ""),
            "source": "eastmoney_http",
        }
    except Exception:
        return {}


# ── 港股 — akshare ─────────────────────────────────────────

def fetch_hk_profile(code_info: dict) -> dict:
    """港股公司信息 (akshare)。"""
    try:
        import akshare as ak
    except ImportError:
        return {"error": "akshare not installed"}

    sym = code_info["ak_code"]
    result = {"symbol": sym}

    # 证券概况 (上市日期/交易所/板块)
    try:
        with suppress_stdout():
            df = ak.stock_hk_security_profile_em(symbol=sym)
        if df is not None and not df.empty:
            r = df.iloc[0]
            result.update({
                "listing_date": str(r.get("上市日期", "")).split()[0].replace("-", ""),
                "exchange": str(r.get("交易所", "")),
                "board": str(r.get("板块", "")),
            })
    except Exception:
        pass

    # 公司概况 (行业/董事长/成立日期)
    try:
        with suppress_stdout():
            df = ak.stock_hk_company_profile_em(symbol=sym)
        if df is not None and not df.empty:
            r = df.iloc[0]
            result.update({
                "name": str(r.get("公司名称", "")),
                "industry": str(r.get("所属行业", "")),
                "chairman": str(r.get("董事长", "")),
            })
            if not result.get("listing_date"):
                founded = str(r.get("公司成立日期", ""))
                if founded and founded != "nan":
                    result["listing_date"] = founded.replace("-", "")
    except Exception:
        pass

    # 实时行情 (估值快照)
    try:
        from fetch_quote import fetch_quote_tencent
        quote = fetch_quote_tencent(code_info)
        if quote:
            result.update({
                "name": quote.get("name") or result.get("name"),
                "close": quote.get("price"),
                "pe_ttm": quote.get("pe"),
                "pb": quote.get("pb"),
                "total_mv": quote.get("market_cap"),
                "circ_mv": quote.get("circ_mv"),
                "change_pct": quote.get("change_pct"),
                "dividend_yield": quote.get("dividend_yield"),
                "quote_source": quote.get("source"),
            })
    except Exception:
        pass

    result["source"] = "akshare"
    return result


# ── 辅助 ──────────────────────────────────────────────────

def _f(val) -> Optional[float]:
    try:
        return round(float(val), 4)
    except (ValueError, TypeError):
        return None


# ── 主入口 ─────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="公司基本资料获取 (A+H)")
    parser.add_argument("code", help="股票代码 (如 600519, 03868.HK)")
    args = parser.parse_args()

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if code_info["market"] == "hk":
        result = fetch_hk_profile(code_info)
    else:
        # 依次尝试
        result = fetch_a_profile_ts(code_info)
        if not result.get("name"):
            result = {**result, **fetch_a_profile_ak(code_info)}
        if not result.get("name"):
            result = {**result, **fetch_a_profile_em(code_info)}

    if not result or not result.get("name"):
        error_exit(f"无法获取 {args.code} 的公司信息")

    result["code"] = code_info["raw"]
    result["market"] = code_info["market"]
    output_json(result)


if __name__ == "__main__":
    main()

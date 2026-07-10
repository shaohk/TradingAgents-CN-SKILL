#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
# ]
# ///
# -*- coding: utf-8 -*-
"""
资金流向数据获取脚本 (A股 + 港股)

支持:
- 个股资金流向 (主力/大单/中单/小单)
- 北向/南向资金 (沪深港通)
- 融资融券数据
- 板块资金流

数据源:
  A股: tushare → akshare
  港股: 腾讯/东方财富 (南向持仓) → akshare

用法:
  uv run scripts/fetch_fund_flow.py 600519 --type moneyflow
  uv run scripts/fetch_fund_flow.py 600519 --type margin
  uv run scripts/fetch_fund_flow.py --type hsgt                    # 北向/南向汇总

输出: JSON
"""

import sys
import os
import json
import argparse
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    parse_code, output_json, error_exit, today_str, days_ago,
    suppress_stdout, check_tushare, init_env
)

init_env()


# ── 个股资金流向 (tushare) ─────────────────────────────────

def fetch_moneyflow_ts(code_info: dict, days: int = 30) -> list:
    """A股个股资金流向 (tushare)。"""
    if not check_tushare():
        return []
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")

    try:
        df = pro.moneyflow(ts_code=code_info["ts_code"],
                           start_date=days_ago(days),
                           end_date=today_str(),
                           fields="ts_code,trade_date,buy_lg_amount,buy_lg_vol,"
                                  "sell_lg_amount,sell_lg_vol,buy_elg_amount,"
                                  "sell_elg_amount,net_mf_amount")
        if df is not None and not df.empty:
            return json.loads(df.fillna(0).to_json(orient="records", force_ascii=False))
    except Exception:
        pass
    return []


def fetch_moneyflow_ak(code_info: dict) -> list:
    """A股个股资金流向 (akshare)。"""
    try:
        import akshare as ak
    except ImportError:
        return []

    sym = code_info["ak_code"]
    market = "sh" if sym.startswith("6") else "sz"

    try:
        with suppress_stdout():
            df = ak.stock_individual_fund_flow(stock=sym, market=market)
        if df is not None and not df.empty:
            records = []
            for _, row in df.tail(30).iterrows():
                records.append({
                    "date": str(row.get("日期", "")),
                    "close": _f(row.get("收盘价")),
                    "change_pct": _f(row.get("涨跌幅")),
                    "main_net": _f(row.get("主力净流入-净额")),
                    "main_net_pct": _f(row.get("主力净流入-净占比")),
                    "super_large_net": _f(row.get("超大单净流入-净额")),
                    "large_net": _f(row.get("大单净流入-净额")),
                    "mid_net": _f(row.get("中单净流入-净额")),
                    "small_net": _f(row.get("小单净流入-净额")),
                })
            return records
    except Exception:
        return []


# ── 沪深港通资金流向 ───────────────────────────────────────

def fetch_hsgt_ts(start_date: str = "", end_date: str = "") -> dict:
    """沪深港通资金流向 (tushare)。"""
    if not check_tushare():
        return {}
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")

    sd = start_date or days_ago(30)
    ed = end_date or today_str()

    try:
        df = pro.moneyflow_hsgt(start_date=sd, end_date=ed,
                                fields="trade_date,ggt_ss,ggt_sz,hgt,sgt,north_money,south_money")
        if df is not None and not df.empty:
            records = json.loads(df.fillna(0).to_json(orient="records", force_ascii=False))
            return {"records": records, "source": "tushare"}
    except Exception:
        pass
    return {}


def fetch_hsgt_ak() -> dict:
    """沪深港通资金流向 (akshare)。"""
    try:
        import akshare as ak
        with suppress_stdout():
            df = ak.stock_hsgt_fund_flow_summary_em()
        if df is not None and not df.empty:
            return {"summary": json.loads(df.to_json(orient="records", force_ascii=False)),
                    "source": "akshare"}
    except ImportError:
        pass
    return {}


def fetch_hk_south_bound(code_info: dict) -> dict:
    """
    港股南向资金持仓 (腾讯财经接口)。

    返回: 港股通持股数量、占比、近期变动
    """
    tc = code_info["tencent_code"]  # e.g. hk00700
    url = f"http://qt.gtimg.cn/q={tc}"
    from _common import http_get

    text = http_get(url, referer="https://finance.qq.com/", encoding="gb18030")
    if not text:
        return {}

    for line in text.split(";"):
        if "=" not in line:
            continue
        try:
            _, payload = line.split("=", 1)
            payload = payload.strip().strip('"')
            parts = payload.split("~")
            if len(parts) < 80:
                continue

            # 港股通相关字段 (索引较高)
            return {
                "south_hold_shares": parts[72] if len(parts) > 72 else "",
                "south_hold_pct": parts[73] if len(parts) > 73 else "",
                "south_hold_mv": parts[74] if len(parts) > 74 else "",
                "source": "tencent",
            }
        except Exception:
            continue
    return {}


# ── 板块资金流 ────────────────────────────────────────────

def fetch_sector_flow() -> dict:
    """板块资金流向 (akshare)。"""
    try:
        import akshare as ak
        with suppress_stdout():
            df = ak.stock_sector_fund_flow_summary()
        if df is not None and not df.empty:
            records = json.loads(df.head(30).to_json(orient="records", force_ascii=False))
            return {"records": records, "source": "akshare"}
    except ImportError:
        pass
    return {}


# ── 融资融券 ──────────────────────────────────────────────

def fetch_margin_ts(ts_code: str, days: int = 30) -> list:
    """融资融券明细 (tushare)。"""
    if not check_tushare():
        return []
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")

    try:
        df = pro.margin_detail(ts_code=ts_code,
                               start_date=days_ago(days),
                               end_date=today_str(),
                               fields="TS_CODE,TRADE_DATE,RZYE,RZRQYE,RZMRE,RZCHE")
        if df is not None and not df.empty:
            return json.loads(df.fillna(0).to_json(orient="records", force_ascii=False))
    except Exception:
        pass
    return []


def fetch_margin_ak() -> dict:
    """融资融券汇总 (akshare)。"""
    try:
        import akshare as ak
        result = {}
        with suppress_stdout():
            df_sh = ak.macro_china_market_margin_sh()
        if df_sh is not None and not df_sh.empty:
            result["sh"] = json.loads(df_sh.tail(5).to_json(orient="records", force_ascii=False))
        with suppress_stdout():
            df_sz = ak.macro_china_market_margin_sz()
        if df_sz is not None and not df_sz.empty:
            result["sz"] = json.loads(df_sz.tail(5).to_json(orient="records", force_ascii=False))
        result["source"] = "akshare"
        return result
    except ImportError:
        return {}


# ── 辅助 ──────────────────────────────────────────────────

def _f(val) -> Optional[float]:
    try:
        return round(float(val), 4)
    except (ValueError, TypeError):
        return None


# ── 主入口 ─────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="资金流向数据获取")
    parser.add_argument("code", nargs="?", help="股票代码")
    parser.add_argument("--type", choices=["moneyflow", "margin", "hsgt", "sector", "south"],
                        default="moneyflow", help="数据类型")
    parser.add_argument("--days", type=int, default=30, help="回溯天数")
    args = parser.parse_args()

    # 不需要个股代码的数据类型
    if args.type == "hsgt":
        result = fetch_hsgt_ts() or fetch_hsgt_ak()
        output_json(result)
        return

    if args.type == "sector":
        output_json(fetch_sector_flow())
        return

    if not args.code:
        error_exit("请提供股票代码")

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if args.type == "moneyflow":
        if code_info["market"] == "hk":
            # 港股: 南向持仓
            result = fetch_hk_south_bound(code_info)
            if not result:
                result = {"message": "港股个股资金流向数据有限，请使用 --type south 查看南向持仓"}
        else:
            records = fetch_moneyflow_ts(code_info, args.days)
            if not records:
                records = fetch_moneyflow_ak(code_info)
            result = {"records": records, "source": "tushare" if records else "none"}

        result["code"] = code_info["raw"]
        result["market"] = code_info["market"]
        output_json(result)

    elif args.type == "margin":
        if code_info["market"] == "hk":
            error_exit("港股融资融券明细暂不支持，请使用 --type south")
        records = fetch_margin_ts(code_info["ts_code"], args.days)
        if not records:
            result = fetch_margin_ak()
        else:
            result = {"records": records, "source": "tushare"}
        result["code"] = code_info["raw"]
        output_json(result)

    elif args.type == "south":
        result = fetch_hk_south_bound(code_info)
        result["code"] = code_info["raw"]
        output_json(result)


if __name__ == "__main__":
    main()

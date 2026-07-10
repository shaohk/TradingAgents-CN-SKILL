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
Stock Analysis 统一命令行入口

集成所有数据获取脚本，提供统一的子命令接口:

  quote       实时行情 + 历史K线 (A+H)
  financials  三大报表 + 财务指标 (A+H)
  profile     公司基本资料 (A+H)
  fundflow    资金流向 / 融资融券 / 北向南向
  macro       宏观经济数据
  indicators  技术指标计算 (从K线数据)
  full        一键获取全量数据 (quote+kline+financials+profile)

用法:
  uv run scripts/main.py quote 600519
  uv run scripts/main.py quote 03868.HK --kline daily --days 90
  uv run scripts/main.py financials 03868.HK --years 5
  uv run scripts/main.py profile 03868.HK
  uv run scripts/main.py fundflow 600519 --type moneyflow
  uv run scripts/main.py macro --type all
  uv run scripts/main.py full 600519 --years 3 --kline-days 90

输出: JSON
"""

import sys
import os
import json
import argparse

# 确保脚本目录在 path 中
script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, script_dir)

from _common import parse_code, output_json, error_exit, today_str, init_env

init_env()


def cmd_quote(args):
    """获取行情数据。"""
    from fetch_quote import (
        fetch_quote_tencent, fetch_quote_eastmoney,
        fetch_kline_tencent, fetch_kline_eastmoney, fetch_kline_akshare,
        fetch_index, _get_kline
    )

    if args.index:
        result = fetch_index(args.code, args.days)
        output_json(result)
        return

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if args.kline:
        period = args.kline
        limit = args.days
        start_date = args.start or ""
        end_date = args.end or ""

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
    else:
        quote = fetch_quote_tencent(code_info)
        if not quote:
            quote = fetch_quote_eastmoney(code_info)
        if quote:
            output_json(quote)
        else:
            error_exit(f"获取 {args.code} 实时行情失败")


def cmd_financials(args):
    """获取财务数据。"""
    from fetch_financials import (
        fetch_a_ts, fetch_a_akshare, fetch_hk_akshare
    )
    import datetime

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if code_info["market"] == "hk":
        result = fetch_hk_akshare(code_info, args.years)
    else:
        result = fetch_a_ts(code_info, args.years)
        if not result or not result.get("income"):
            ak_result = fetch_a_akshare(code_info, args.years)
            result = {**result, **ak_result}

    if not result:
        error_exit("所有数据源均无法获取财务数据")

    result["code"] = code_info["raw"]
    result["market"] = code_info["market"]
    result["fetch_date"] = today_str("%Y-%m-%d")
    output_json(result)


def cmd_profile(args):
    """获取公司基本资料。"""
    from fetch_profile import (
        fetch_a_profile_ts, fetch_a_profile_ak, fetch_a_profile_em,
        fetch_hk_profile
    )

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if code_info["market"] == "hk":
        result = fetch_hk_profile(code_info)
    else:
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


def cmd_fundflow(args):
    """获取资金流向数据。"""
    from fetch_fund_flow import (
        fetch_moneyflow_ts, fetch_moneyflow_ak,
        fetch_hsgt_ts, fetch_hsgt_ak,
        fetch_hk_south_bound, fetch_sector_flow,
        fetch_margin_ts, fetch_margin_ak
    )

    if args.ftype == "hsgt":
        result = fetch_hsgt_ts() or fetch_hsgt_ak()
        output_json(result)
        return

    if args.ftype == "sector":
        output_json(fetch_sector_flow())
        return

    if not args.code:
        error_exit("请提供股票代码")

    code_info = parse_code(args.code)

    if args.ftype == "moneyflow":
        if code_info["market"] == "hk":
            result = fetch_hk_south_bound(code_info)
        else:
            records = fetch_moneyflow_ts(code_info, args.days)
            if not records:
                records = fetch_moneyflow_ak(code_info)
            result = {"records": records}
        result["code"] = code_info["raw"]
        output_json(result)

    elif args.ftype == "margin":
        if code_info["market"] == "hk":
            error_exit("港股融资融券暂不支持，请使用 --type south")
        records = fetch_margin_ts(code_info["ts_code"], args.days)
        result = {"records": records} if records else fetch_margin_ak()
        result["code"] = code_info["raw"]
        output_json(result)

    elif args.ftype == "south":
        result = fetch_hk_south_bound(code_info)
        result["code"] = code_info["raw"]
        output_json(result)


def cmd_macro(args):
    """获取宏观经济数据。"""
    from fetch_macro import FETCHERS

    if args.mtype == "all":
        result = {"fetch_date": today_str("%Y-%m-%d")}
        for key, (desc, fn) in FETCHERS.items():
            try:
                data = fn()
                result[key] = {"description": desc, **data}
            except Exception as e:
                result[key] = {"description": desc, "error": str(e)}
        output_json(result)
    else:
        desc, fn = FETCHERS[args.mtype]
        data = fn()
        data["description"] = desc
        data["fetch_date"] = today_str("%Y-%m-%d")
        output_json(data)


def cmd_indicators(args):
    """计算技术指标。"""
    from compute_indicators import analyze

    if args.file:
        with open(args.file) as f:
            klines = json.load(f)
    else:
        text = sys.stdin.read()
        try:
            data = json.loads(text)
            if isinstance(data, list):
                klines = data
            elif isinstance(data, dict):
                klines = data.get("klines", data.get("records", []))
            else:
                klines = []
        except json.JSONDecodeError:
            error_exit("无法解析输入JSON")

    result = analyze(klines)
    output_json(result)


def cmd_full(args):
    """一键获取全量数据。"""
    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = {"code": args.code, "market": code_info["market"],
               "fetch_date": today_str("%Y-%m-%d")}

    def _fetch_quote():
        from fetch_quote import fetch_quote_tencent, fetch_quote_eastmoney, _get_kline
        q = fetch_quote_tencent(code_info) or fetch_quote_eastmoney(code_info)
        klines, src = _get_kline(code_info, "daily", args.kline_days)
        weekly, _ = _get_kline(code_info, "weekly", min(args.kline_days // 5, 100))
        return {"quote": q, "klines_daily": klines, "klines_weekly": weekly,
                "kline_source": src}

    def _fetch_fin():
        from fetch_financials import fetch_a_ts, fetch_a_akshare, fetch_hk_akshare
        if code_info["market"] == "hk":
            return fetch_hk_akshare(code_info, args.years)
        r = fetch_a_ts(code_info, args.years)
        if not r or not r.get("income"):
            r = {**r, **fetch_a_akshare(code_info, args.years)}
        return r

    def _fetch_prof():
        from fetch_profile import (fetch_a_profile_ts, fetch_a_profile_ak,
                                    fetch_a_profile_em, fetch_hk_profile)
        if code_info["market"] == "hk":
            return fetch_hk_profile(code_info)
        r = fetch_a_profile_ts(code_info)
        if not r.get("name"):
            r = {**r, **fetch_a_profile_ak(code_info)}
        if not r.get("name"):
            r = {**r, **fetch_a_profile_em(code_info)}
        return r

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_fetch_quote): "market_data",
            executor.submit(_fetch_fin): "financials",
            executor.submit(_fetch_prof): "profile",
        }
        for future in as_completed(futures):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception as e:
                results[key] = {"error": str(e)}

    output_json(results)


# ── CLI ────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Stock Analysis 统一数据工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
子命令:
  quote        实时行情 + 历史K线
  financials   三大报表 + 财务指标
  profile      公司基本资料
  fundflow     资金流向 / 融资融券 / 北向南向
  macro        宏观经济数据
  indicators   技术指标计算 (从stdin或文件读取K线)
  full         一键获取全量数据

示例:
  main.py quote 600519                        # A股实时行情
  main.py quote 03868.HK --kline daily --days 90  # 港股日线
  main.py financials 03868.HK --years 5          # 港股5年财务
  main.py profile 600519                         # 公司概况
  main.py full 600519                            # 一键全量
  main.py quote 600519 --kline daily --days 120 | main.py indicators  # 行情+指标
        """
    )
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # quote
    p_quote = subparsers.add_parser("quote", help="实时行情 + 历史K线")
    p_quote.add_argument("code", help="股票代码")
    p_quote.add_argument("--kline", choices=["daily", "weekly", "monthly"])
    p_quote.add_argument("--days", type=int, default=90)
    p_quote.add_argument("--start", default="")
    p_quote.add_argument("--end", default="")
    p_quote.add_argument("--index", action="store_true")

    # financials
    p_fin = subparsers.add_parser("financials", help="财务数据")
    p_fin.add_argument("code", help="股票代码")
    p_fin.add_argument("--years", type=int, default=5)

    # profile
    p_prof = subparsers.add_parser("profile", help="公司基本资料")
    p_prof.add_argument("code", help="股票代码")

    # fundflow
    p_ff = subparsers.add_parser("fundflow", help="资金流向")
    p_ff.add_argument("code", nargs="?")
    p_ff.add_argument("--type", dest="ftype",
                      choices=["moneyflow", "margin", "hsgt", "sector", "south"],
                      default="moneyflow")
    p_ff.add_argument("--days", type=int, default=30)

    # macro
    p_macro = subparsers.add_parser("macro", help="宏观经济数据")
    p_macro.add_argument("--type", dest="mtype", default="all")

    # indicators
    p_ind = subparsers.add_parser("indicators", help="技术指标计算")
    p_ind.add_argument("--file", help="从JSON文件读取K线")

    # full
    p_full = subparsers.add_parser("full", help="一键获取全量数据")
    p_full.add_argument("code", help="股票代码")
    p_full.add_argument("--years", type=int, default=3)
    p_full.add_argument("--kline-days", type=int, default=90)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    {
        "quote": cmd_quote,
        "financials": cmd_financials,
        "profile": cmd_profile,
        "fundflow": cmd_fundflow,
        "macro": cmd_macro,
        "indicators": cmd_indicators,
        "full": cmd_full,
    }[args.command](args)


if __name__ == "__main__":
    main()

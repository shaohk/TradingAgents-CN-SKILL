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
财务数据获取脚本 (A股 + 港股)

支持:
- 三大报表: 资产负债表 / 利润表 / 现金流量表
- 财务指标: ROE / 毛利率 / 净利率 / 资产负债率 / EPS / BPS 等
- 主营业务构成 / 分红记录 / 业绩预告

数据源优先级:
  A股: tushare → akshare → 东方财富 HTTP
  港股: akshare (stock_financial_hk_report_em / stock_financial_hk_analysis_indicator_em)

用法:
  uv run scripts/fetch_financials.py 600519                      # A股全量
  uv run scripts/fetch_financials.py 03868.HK                     # 港股全量
  uv run scripts/fetch_financials.py 600519 --years 3             # 近3年
  uv run scripts/fetch_financials.py 03868.HK --type indicators   # 仅财务指标

输出: JSON
"""

import sys
import os
import json
import argparse
from datetime import datetime
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    parse_code, output_json, error_exit, today_str,
    suppress_stdout, check_tushare, format_date, init_env
)

init_env()


# ═══════════════════════════════════════════════════════════
# 港股科目名 → A股标准名 映射表
# (来自 stockfinlens fetch_hk_financials.py 的 ITEM_NAME_MAP)
# ═══════════════════════════════════════════════════════════

HK_BS_MAP = {
    "总资产": "资产总计", "资产总计": "资产总计",
    "总负债": "负债合计", "负债合计": "负债合计",
    "股东权益": "归属于母公司所有者权益合计",
    "股东应占权益": "归属于母公司所有者权益合计",
    "物业、厂房及设备": "固定资产",
    "投资物业": "投资性房地产",
    "无形资产": "无形资产",
    "商誉": "商誉",
    "存货": "存货",
    "应收账款及票据": "应收票据及应收账款",
    "应收账款": "应收账款",
    "应收票据": "应收票据",
    "现金及现金等价物": "货币资金",
    "现金及银行结存": "货币资金",
    "流动资产": "流动资产合计",
    "流动负债": "流动负债合计",
    "非流动资产": "非流动资产合计",
    "非流动负债": "非流动负债合计",
    "短期借款": "短期借款",
    "长期借款": "长期借款",
    "应付账款及票据": "应付票据及应付账款",
    "应付账款": "应付账款",
    "应付票据": "应付票据",
}

HK_IS_MAP = {
    "营业额": "营业收入", "收入": "营业收入", "收益": "营业收入",
    "销售成本": "营业成本",
    "毛利": "毛利",
    "销售及分销开支": "销售费用", "销售费用": "销售费用",
    "行政开支": "管理费用", "管理费用": "管理费用",
    "研发支出": "研发费用",
    "财务费用": "财务费用",
    "除税前溢利": "利润总额", "税前利润": "利润总额",
    "所得税开支": "所得税费用", "所得税": "所得税费用",
    "年度溢利": "净利润", "净利润": "净利润",
    "本公司拥有人应占溢利": "归属于母公司所有者的净利润",
    "股东应占溢利": "归属于母公司所有者的净利润",
    "每股基本盈利": "基本每股收益",
    "每股摊薄盈利": "稀释每股收益",
}

HK_CF_MAP = {
    "经营活动产生的现金净额": "经营活动产生的现金流量净额",
    "经营业务现金净额": "经营活动产生的现金流量净额",
    "投资活动产生的现金净额": "投资活动产生的现金流量净额",
    "融资活动产生的现金净额": "筹资活动产生的现金流量净额",
    "融资活动之现金净额": "筹资活动产生的现金流量净额",
}


# ═══════════════════════════════════════════════════════════
# A股 — tushare
# ═══════════════════════════════════════════════════════════

def _get_ts_pro():
    """获取 tushare pro 接口。"""
    if not check_tushare():
        return None
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")
    return pro


def fetch_a_ts(code_info: dict, years: int = 5) -> dict:
    """A股财务数据 (tushare)。"""
    pro = _get_ts_pro()
    if not pro:
        return {}

    ts_code = code_info["ts_code"]
    start_y = str(datetime.now().year - years)
    result = {}

    def _fetch(func_name, **kwargs):
        try:
            return getattr(pro, func_name)(ts_code=ts_code, **kwargs)
        except Exception:
            return None

    # 利润表
    try:
        df = pro.income(ts_code=ts_code, start_year=start_y,
                        fields="ts_code,ann_date,end_date,report_type,"
                               "total_revenue,revenue,total_profit,"
                               "n_income,n_income_attr_p,basic_eps,diluted_eps")
        if df is not None and not df.empty:
            result["income"] = _df_to_records(df)
    except Exception:
        pass

    # 资产负债表
    try:
        df = pro.balancesheet(ts_code=ts_code, start_year=start_y,
                              fields="ts_code,ann_date,end_date,"
                                     "total_assets,total_liab,total_hldr_eqy_exc_min_int")
        if df is not None and not df.empty:
            result["balance"] = _df_to_records(df)
    except Exception:
        pass

    # 现金流量表
    try:
        df = pro.cashflow(ts_code=ts_code, start_year=start_y,
                          fields="ts_code,ann_date,end_date,net_profit,"
                                 "n_cashflow_act,n_cashflow_inv_act,n_cash_flows_fnc_act")
        if df is not None and not df.empty:
            result["cashflow"] = _df_to_records(df)
    except Exception:
        pass

    # 财务指标
    try:
        df = pro.fina_indicator(ts_code=ts_code, limit=years * 4,
                                fields="ts_code,ann_date,end_date,roe,grossprofit_margin,"
                                       "netprofit_margin,debt_to_assets,eps,bps")
        if df is not None and not df.empty:
            result["indicators"] = _df_to_records(df)
    except Exception:
        pass

    # 分红
    try:
        df = pro.dividend(ts_code=ts_code,
                          fields="ts_code,ann_date,div_listed_date,"
                                 "stk_div_amt,stk_bo_rate,stk_co_rate")
        if df is not None and not df.empty:
            result["dividend"] = _df_to_records(df.head(10))
    except Exception:
        pass

    result["source"] = "tushare"
    return result


# ═══════════════════════════════════════════════════════════
# A股 — akshare
# ═══════════════════════════════════════════════════════════

def fetch_a_akshare(code_info: dict, years: int = 5) -> dict:
    """A股财务数据 (akshare)。"""
    try:
        import akshare as ak
        import pandas as pd
    except ImportError:
        return {}

    sym = code_info["ak_code"]
    result = {}

    # 构建东方财富格式的代码 (如 "SH600519")
    if sym.startswith("6"):
        em_code = f"SH{sym}"
    else:
        em_code = f"SZ{sym}"

    try:
        with suppress_stdout():
            df = ak.stock_financial_analysis_indicator(symbol=sym,
                                                        start_year=str(datetime.now().year - years))
        if df is not None and not df.empty:
            result["indicators"] = _df_to_records(df)
    except Exception:
        pass

    result["source"] = "akshare"
    return result


# ═══════════════════════════════════════════════════════════
# 港股 — akshare (核心)
# ═══════════════════════════════════════════════════════════

def fetch_hk_akshare(code_info: dict, years: int = 5) -> dict:
    """
    港股财务数据 (akshare)。

    数据来源: 东方财富港股财报接口
    - stock_financial_hk_report_em() → 三大报表
    - stock_financial_hk_analysis_indicator_em() → 分析指标
    """
    try:
        import akshare as ak
        import pandas as pd
    except ImportError:
        return {"error": "akshare not installed"}

    sym = code_info["ak_code"]
    result = {"symbol": sym, "market": "hk"}

    # ── 三大报表 ──
    statements_map = {
        "balance": "资产负债表",
        "income": "利润表",
        "cashflow": "现金流量表",
    }

    statements = {}
    for key, sheet_name in statements_map.items():
        try:
            with suppress_stdout():
                df = ak.stock_financial_hk_report_em(symbol=sym, indicator="年报")
            if df is not None and not df.empty:
                # 解析为 {科目: {年份: 金额}} 结构
                parsed = _parse_hk_sheet(df, sheet_name, key)
                statements[key] = parsed
        except Exception as e:
            result.setdefault("errors", []).append(f"{key}: {e}")

    # 补充合并科目
    _add_combined_items(statements)

    # 收集年份
    all_years = set()
    for sheet in statements.values():
        for item_name, year_data in sheet.items():
            all_years.update(year_data.keys())
    years_list = sorted(all_years, reverse=True)[:years]

    # ── 财务分析指标 ──
    try:
        with suppress_stdout():
            indicators = _fetch_hk_indicators(sym)
        statements["indicators"] = indicators
    except Exception as e:
        result.setdefault("errors", []).append(f"indicators: {e}")

    result["years"] = years_list
    result["statements"] = statements
    result["source"] = "akshare"
    return result


def _parse_hk_sheet(df, sheet_name: str, sheet_key: str) -> dict:
    """解析港股报表 DataFrame 为 {标准科目名: {年份: 金额}}。"""
    import pandas as pd
    result = {}

    # 找到映射表
    if sheet_key == "balance":
        name_map = HK_BS_MAP
    elif sheet_key == "income":
        name_map = HK_IS_MAP
    else:
        name_map = HK_CF_MAP

    for _, row in df.iterrows():
        raw_name = str(row.iloc[0]) if len(row) > 0 else ""
        std_name = name_map.get(raw_name, raw_name)

        year_data = {}
        for col in df.columns[1:]:
            try:
                val = row[col]
                if pd.isna(val):
                    continue
                year_str = str(col)[:4]  # "20251231" → "2025"
                year_data[year_str] = round(float(val) / 1e4, 2)  # 元→万元
            except (ValueError, TypeError, KeyError):
                continue

        if year_data:
            result[std_name] = year_data

    return result


def _add_combined_items(statements: dict):
    """补充合并科目 (如 应收票据及应收账款)。"""
    bs = statements.get("balance", {})

    # 应收票据及应收账款
    yc = bs.get("应收账款", {})
    yp = bs.get("应收票据", {})
    all_years = set(list(yc.keys()) + list(yp.keys()))
    if all_years:
        combined = {}
        for y in all_years:
            v1 = yc.get(y, 0) or 0
            v2 = yp.get(y, 0) or 0
            combined[y] = round(v1 + v2, 2)
        bs["应收票据及应收账款"] = combined

    # 应付票据及应付账款
    yf = bs.get("应付账款", {})
    yfp = bs.get("应付票据", {})
    all_years2 = set(list(yf.keys()) + list(yfp.keys()))
    if all_years2:
        combined = {}
        for y in all_years2:
            v1 = yf.get(y, 0) or 0
            v2 = yfp.get(y, 0) or 0
            combined[y] = round(v1 + v2, 2)
        bs["应付票据及应付账款"] = combined


def _fetch_hk_indicators(sym: str) -> dict:
    """获取港股财务分析指标。"""
    import akshare as ak
    try:
        with suppress_stdout():
            df = ak.stock_financial_hk_analysis_indicator_em(symbol=sym, indicator="年报")
    except Exception:
        return {}

    if df is None or df.empty:
        return {}

    result = {}
    for _, row in df.iterrows():
        try:
            date_val = str(row.get("日期", "")).strip()
            if not date_val:
                continue
            year = date_val[:4]
            result[year] = {
                "roe": _safe_num(row.get("净资产收益率")),
                "gross_margin": _safe_num(row.get("毛利率")),
                "net_margin": _safe_num(row.get("净利率")),
                "debt_ratio": _safe_num(row.get("资产负债率")),
                "eps": _safe_num(row.get("每股收益")),
                "bps": _safe_num(row.get("每股净资产")),
                "revenue_growth": _safe_num(row.get("营业收入同比增长率")),
                "profit_growth": _safe_num(row.get("归母净利润同比增长率")),
            }
        except Exception:
            continue
    return result


# ═══════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════

def _df_to_records(df) -> list:
    """DataFrame → list of dict。"""
    if df is None or df.empty:
        return []
    return json.loads(df.fillna("").to_json(orient="records", force_ascii=False))


def _safe_num(val) -> Optional[float]:
    """安全转换为数值。"""
    if val is None:
        return None
    try:
        v = float(val)
        return round(v, 4)
    except (ValueError, TypeError):
        return None


# ═══════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="财务数据获取 (A+H 股三大报表+指标)",
        epilog="示例: fetch_financials.py 600519 --years 5"
    )
    parser.add_argument("code", help="股票代码")
    parser.add_argument("--years", type=int, default=5, help="回溯年数 (默认5)")
    parser.add_argument("--type", choices=["full", "indicators"],
                        default="full", help="full=全部 / indicators=仅指标")
    args = parser.parse_args()

    code_info = parse_code(args.code)
    if code_info["market"] == "unknown":
        error_exit(f"无法识别代码: {args.code}")

    if code_info["market"] == "hk":
        result = fetch_hk_akshare(code_info, args.years)
    else:
        # A股: 优先 tushare, 回退 akshare
        result = fetch_a_ts(code_info, args.years)
        if not result or not result.get("income"):
            ak_result = fetch_a_akshare(code_info, args.years)
            if ak_result:
                result = {**result, **ak_result}

    if not result:
        error_exit("所有数据源均无法获取财务数据")

    result["code"] = code_info["raw"]
    result["market"] = code_info["market"]
    result["fetch_date"] = today_str("%Y-%m-%d")
    output_json(result)


if __name__ == "__main__":
    main()

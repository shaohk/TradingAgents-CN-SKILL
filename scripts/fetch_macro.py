#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pandas",
# ]
# ///
# -*- coding: utf-8 -*-
"""
宏观经济数据获取脚本

支持:
- GDP / CPI / PPI / PMI
- 货币供应量 M0/M1/M2
- 社会融资规模
- Shibor 拆借利率 / LPR 贷款基础利率
- 北向资金汇总

数据源: tushare → akshare

用法:
  uv run scripts/fetch_macro.py --type gdp
  uv run scripts/fetch_macro.py --type cpi
  uv run scripts/fetch_macro.py --type m2
  uv run scripts/fetch_macro.py --type all

输出: JSON
"""

import sys
import os
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    output_json, error_exit, today_str, days_ago,
    suppress_stdout, check_tushare, init_env
)

init_env()


def _get_ts_pro():
    if not check_tushare():
        return None
    import tushare as ts
    token = os.getenv("TUSHARE_TOKEN")
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_URL")
    return pro


def _to_records(df) -> list:
    if df is None or df.empty:
        return []
    return json.loads(df.fillna("").to_json(orient="records", force_ascii=False))


# ── GDP ───────────────────────────────────────────────────

def fetch_gdp() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.cn_gdp(fields="quarter,gdp_yoy,gdp_total,gdp_origin")
            return {"records": _to_records(df), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── CPI ───────────────────────────────────────────────────

def fetch_cpi() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.cn_cpi(fields="month,ym_last_year,ym_last_month,ym_same_period_last_year")
            return {"records": _to_records(df.tail(24)), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── PPI ───────────────────────────────────────────────────

def fetch_ppi() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.cn_ppi(fields="month,ppi_yoy,ppi_month,ppi_last_month")
            return {"records": _to_records(df.tail(24)), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── PMI ───────────────────────────────────────────────────

def fetch_pmi() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.cn_pmi()
            return {"records": _to_records(df.tail(12)), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── M0/M1/M2 货币供应量 ────────────────────────────────────

def fetch_money_supply() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.cn_m(limit=24,
                          fields="month,m0,m0_yoy,m1,m1_yoy,m2,m2_yoy")
            return {"records": _to_records(df), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── 社会融资 ──────────────────────────────────────────────

def fetch_sf() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.sf_month(limit=24,
                              fields="month,inc_month,inc_cumval,stk_endval")
            return {"records": _to_records(df), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── Shibor ────────────────────────────────────────────────

def fetch_shibor() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.shibor(limit=30,
                            fields="date,on,1w,2w,1m,3m,6m,9m,1y")
            return {"records": _to_records(df), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── LPR ───────────────────────────────────────────────────

def fetch_lpr() -> dict:
    pro = _get_ts_pro()
    if pro:
        try:
            df = pro.shibor_lpr()
            return {"records": _to_records(df.tail(12)), "source": "tushare"}
        except Exception:
            pass
    return {"records": [], "source": "none"}


# ── 主入口 ─────────────────────────────────────────────────

FETCHERS = {
    "gdp": ("GDP 数据", fetch_gdp),
    "cpi": ("CPI 数据", fetch_cpi),
    "ppi": ("PPI 数据", fetch_ppi),
    "pmi": ("PMI 数据", fetch_pmi),
    "m2": ("M0/M1/M2 货币供应量", fetch_money_supply),
    "sf": ("社会融资规模", fetch_sf),
    "shibor": ("Shibor 利率", fetch_shibor),
    "lpr": ("LPR 贷款基础利率", fetch_lpr),
}


def main():
    parser = argparse.ArgumentParser(description="宏观经济数据获取")
    parser.add_argument("--type", choices=list(FETCHERS.keys()) + ["all"],
                        default="all", help="数据类型 (默认all)")
    args = parser.parse_args()

    if args.type == "all":
        result = {"fetch_date": today_str("%Y-%m-%d")}
        for key, (desc, fn) in FETCHERS.items():
            try:
                data = fn()
                result[key] = {"description": desc, **data}
            except Exception as e:
                result[key] = {"description": desc, "error": str(e)}
        output_json(result)
    else:
        desc, fn = FETCHERS[args.type]
        data = fn()
        data["description"] = desc
        data["fetch_date"] = today_str("%Y-%m-%d")
        output_json(data)


if __name__ == "__main__":
    main()

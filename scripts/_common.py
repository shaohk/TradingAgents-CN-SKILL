#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stock Analysis 共享工具模块

提供各数据获取脚本共用的：
- 股票代码解析（A股/港股自动识别）
- HTTP 请求（含重试和编码处理）
- JSON 输出格式化
- 日期工具函数
- 数据源可用性检查
"""

import json
import sys
import os
import time
import random
import re
import io
import contextlib
from datetime import datetime, timedelta
from typing import Optional, Tuple, Dict, Any

# ── 代码解析 ──────────────────────────────────────────────

def parse_code(raw: str) -> Dict[str, str]:
    """
    解析用户输入的股票代码，返回标准化字典。

    输入示例:
        "600519" / "000564.SZ" / "03868.HK" / "00700" / "000564"

    返回:
        {
            "raw": 原始输入,
            "symbol": 纯数字代码 (如 "600519", "03868"),
            "market": "a" | "hk",
            "ts_code": tushare 格式 (如 "600519.SH"),
            "ak_code": akshare 格式 (纯数字),
            "tencent_code": 腾讯行情代码 (如 "sh600519", "hk00700"),
            "eastmoney_secid": 东方财富 secid (如 "1.600519", "116.03868"),
            "name_hint": 可能的简称
        }
    """
    raw = raw.strip().upper()
    result = {"raw": raw}

    # 港股: 带 .HK 后缀 或 5位数字（港股通常5位，但也有4位）
    if ".HK" in raw:
        symbol = raw.replace(".HK", "").zfill(5)
        result.update({"symbol": symbol, "market": "hk"})
    elif raw.startswith("HK"):
        symbol = raw[2:].zfill(5)
        result.update({"symbol": symbol, "market": "hk"})
    # A股: 带 .SH / .SZ / .BJ 后缀
    elif ".SH" in raw:
        result.update({"symbol": raw.replace(".SH", ""), "market": "a"})
    elif ".SZ" in raw:
        result.update({"symbol": raw.replace(".SZ", ""), "market": "a"})
    elif ".BJ" in raw:
        result.update({"symbol": raw.replace(".BJ", ""), "market": "a"})
    # 纯数字: 6位=A股, 5位=港股
    elif raw.isdigit():
        if len(raw) == 6:
            result.update({"symbol": raw, "market": "a"})
        elif len(raw) == 5:
            result.update({"symbol": raw, "market": "hk"})
        elif len(raw) == 4:
            result.update({"symbol": raw.zfill(5), "market": "hk"})
        else:
            result.update({"symbol": raw, "market": "unknown"})
    else:
        result.update({"symbol": raw, "market": "unknown"})

    # 衍生代码格式
    sym = result["symbol"]
    market = result["market"]

    if market == "a":
        if sym.startswith(("6", "9")):
            result["ts_code"] = f"{sym}.SH"
            result["tencent_code"] = f"sh{sym}"
            result["eastmoney_secid"] = f"1.{sym}"
        elif sym.startswith(("0", "3")):
            result["ts_code"] = f"{sym}.SZ"
            result["tencent_code"] = f"sz{sym}"
            result["eastmoney_secid"] = f"0.{sym}"
        elif sym.startswith("8"):
            result["ts_code"] = f"{sym}.BJ"
            result["tencent_code"] = f"bj{sym}"
            result["eastmoney_secid"] = f"0.{sym}"
        else:
            result["ts_code"] = f"{sym}.SZ"
            result["tencent_code"] = f"sz{sym}"
            result["eastmoney_secid"] = f"0.{sym}"
        result["ak_code"] = sym
    elif market == "hk":
        result["ts_code"] = f"{sym}.HK"
        result["tencent_code"] = f"hk{sym}"
        result["eastmoney_secid"] = f"116.{sym}"
        result["ak_code"] = sym
    else:
        result["ts_code"] = sym
        result["tencent_code"] = sym
        result["eastmoney_secid"] = sym
        result["ak_code"] = sym

    return result


# ── HTTP 请求 ──────────────────────────────────────────────

def http_get(url: str, referer: str = "", timeout: int = 15,
             encoding: str = "", retries: int = 2) -> Optional[str]:
    """
    HTTP GET 请求，含重试、编码处理。

    参数:
        url: 请求 URL
        referer: Referer 头
        timeout: 超时秒数
        encoding: 强制编码（如 'gbk', 'gb18030'），留空则自动检测
        retries: 重试次数
    """
    import urllib.request
    import urllib.error

    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if referer:
        headers["Referer"] = referer

    last_error = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if encoding:
                    return raw.decode(encoding, errors="replace")
                # 自动检测编码
                content_type = resp.headers.get("Content-Type", "")
                if "gb2312" in content_type or "gbk" in content_type or "gb18030" in content_type:
                    return raw.decode("gb18030", errors="replace")
                if "charset=" in content_type:
                    charset = content_type.split("charset=")[-1].split(";")[0].strip().lower()
                    if charset in ("gb2312", "gbk", "gb18030"):
                        return raw.decode("gb18030", errors="replace")
                return raw.decode("utf-8", errors="replace")
        except Exception as e:
            last_error = e
            if attempt < retries:
                time.sleep(1 + random.uniform(0.1, 0.6))
    return None


# ── JSON 输出 ──────────────────────────────────────────────

@contextlib.contextmanager
def suppress_stdout():
    """临时将 stdout 重定向到 stderr，抑制第三方库的输出噪音。"""
    old_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        yield
    finally:
        sys.stdout = old_stdout


def output_json(data: Any, **extra):
    """输出标准 JSON 结果。"""
    if extra:
        data = {**data, **extra} if isinstance(data, dict) else data
    print(json.dumps(data, ensure_ascii=False, default=str))


def error_exit(msg: str, code: int = 1):
    """输出错误 JSON 并退出。"""
    output_json({"error": True, "message": msg})
    sys.exit(code)


# ── 数据源检查 ──────────────────────────────────────────────

def check_tushare() -> bool:
    """检查 tushare 是否可用。"""
    try:
        token = os.getenv("TUSHARE_TOKEN")
        api_url = os.getenv("TUSHARE_URL")
        if not token or not api_url:
            return False
        import tushare as ts
        pro = ts.pro_api(token)
        pro._DataApi__http_url = api_url
        pro.stock_basic(exchange='', list_status='L', fields='ts_code', limit=1)
        return True
    except Exception:
        return False


def check_akshare() -> bool:
    """检查 akshare 是否可用。"""
    try:
        import akshare
        return True
    except ImportError:
        return False


# ── 日期工具 ───────────────────────────────────────────────

def today_str(fmt: str = "%Y%m%d") -> str:
    return datetime.now().strftime(fmt)


def days_ago(n: int, fmt: str = "%Y%m%d") -> str:
    return (datetime.now() - timedelta(days=n)).strftime(fmt)


def format_date(d: Any) -> str:
    """将各种日期格式统一为 YYYYMMDD。"""
    s = str(d).strip().replace("-", "").replace("/", "").split()[0]
    if s.lower() == "nan" or not s:
        return ""
    return s[:8]


# ── 环境初始化 ─────────────────────────────────────────────

def init_env():
    """初始化脚本环境。"""
    if sys.platform == "win32":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUNBUFFERED", "1")

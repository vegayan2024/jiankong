# -*- coding: utf-8 -*-
"""
个股历史量价与估值指标提供引擎 (Stock History & Valuation Provider)
================================================================
获取标的自上市首日至最新交易日的：
1. 股票历史走势 (自上市首日至今的月线/日线时序，支持前复权)
2. 市净率 PB (MRQ) 历史走势
3. 市盈率 PE (TTM) 历史走势
4. 净资产收益率 ROE 历年/历季走势

数据源降级链 (2026-10-29 借鉴 sngyai/Sequoia-X 与 simonlin1212/a-stock-data 重构)：
- 价格时序 (A股)：tushare → akshare → baostock → 腾讯行情(全资产兜底)
- 价格时序 (港股/指数/ETF)：直接腾讯行情 (三级链主要覆盖 A股，腾讯为唯一稳定覆盖港股的源)
- 估值时序 (PB/PE)：东方财富数据中心 RPT_VALUEANALYSIS_DET + 财报倒推全覆盖
- 财务指标 (ROE)：同花顺 iFinD/THS F10 (第一优先级) + 东方财富财务摘要备用

本地缓存 (借鉴 Sequoia-X)：
- 顶层 JSON 磁盘缓存 (每标的每日一次) + SQLite K线增量积累库 (UNIQUE 去重、跨天保留、故障兜底)
"""

import os
import re
import sys
import json
import time
import random
import sqlite3
import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, date, timedelta

# 防止代理干扰国内金融接口
os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"

# 加载 .env 中的 TUSHARE_TOKEN (该文件已被 .gitignore 忽略，不会提交)
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:
    pass

try:
    from scripts.market_session import get_prev_trading_date
except ImportError:
    try:
        from market_session import get_prev_trading_date
    except ImportError:
        def get_prev_trading_date(as_of: Optional[date] = None, market: str = "SH") -> str:
            d = as_of or date.today()
            return (d - timedelta(days=1)).strftime("%Y-%m-%d")

import requests
from concurrent.futures import ThreadPoolExecutor

http_session = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=10, pool_maxsize=20, max_retries=1)
http_session.mount("http://", adapter)
http_session.mount("https://", adapter)

logger = logging.getLogger("StockHistoryProvider")

# ======================== 东方财富统一防封闸门 (借鉴 a-stock-data em_get) ========================
# 东财不同子域共用同一套 WAF，风控实测：>5次/秒、并发≥10 即封。所有 eastmoney.com 请求
# 统一走本闸门：串行 + 最小间隔 + 随机抖动 + 带 Referer/UA。403/连接重置视为风控信号不重试。
EM_SESSION = requests.Session()
EM_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://data.eastmoney.com/",
    "Accept": "*/*",
})
EM_MIN_INTERVAL = 0.5  # 东财请求最小物理间隔秒
_next_allowed_time = [0.0]
_em_lock = threading.Lock()


def reserve_eastmoney_slot(label: str = "eastmoney") -> None:
    """东财全局令牌桶预订占位（锁内微秒级领号，锁外休眠），供 em_get 与 AkShare 东财接口共用。"""
    with _em_lock:
        now = time.monotonic()
        target_time = max(now, _next_allowed_time[0])
        wait_time = target_time - now
        if wait_time > 15.0:
            logger.warning(f"东财接口限流排队过长 ({wait_time:.1f}s > 15.0s)，锁内拒绝领号以保护线程池: {label}")
            raise TimeoutError(f"东财接口排队等待超限 ({wait_time:.1f}s > 15.0s)")
        interval = EM_MIN_INTERVAL + random.uniform(0.02, 0.15)
        _next_allowed_time[0] = target_time + interval

    if wait_time > 0:
        time.sleep(wait_time)  # 在锁外休眠！绝不阻塞其他线程计算时间戳


def em_get(url: str, params=None, headers=None, timeout: float = 6.0) -> requests.Response:
    """东财专用限流 GET：令牌桶预订模式（锁内领号计算时间戳，锁外休眠与网络IO）。
    锁持有时间为微秒级（<0.01ms），杜绝多线程并发时的互斥锁排队超时；
    同时严格保证发往东财的请求物理间隔 >= EM_MIN_INTERVAL。
    排队超过 15 秒在锁内直接快速失败且不推进时间戳，防止 Worker 线程堆积与废弃号累积。
    """
    reserve_eastmoney_slot(url)
    return EM_SESSION.get(url, params=params, headers=headers, timeout=timeout)


CACHE_DIR = Path(__file__).resolve().parent.parent / "scratch" / "history_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# 内存快速缓存 (TTL 10分钟)
_mem_cache: Dict[str, Dict[str, Any]] = {}
_cache_ttl = 600

# ======================== 数据源配置 ========================
TUSHARE_TOKEN = os.environ.get("TUSHARE_TOKEN", "").strip()
# 全历史起点 (A股最早交易年度)
KLINE_START_DATE = "1990-01-01"
# SQLite K线缓存新鲜度阈值 (日历天)：缓存最新日期距今 <= 该值则直接使用本地缓存
KLINE_CACHE_FRESH_DAYS = 7


# ======================== 代码规范化 ========================
def clean_symbol(code: str) -> Dict[str, str]:
    """清洗提取股票代码、腾讯格式与市场标识"""
    code_raw = str(code).strip().upper()
    parts = code_raw.split(".")
    base = parts[0]

    # 知名指数特殊映射
    index_map = {
        "000001.SH": ("sh000001", "000001", "SH", "index"),
        "000300.SH": ("sh000300", "000300", "SH", "index"),
        "000905.SH": ("sh000905", "000905", "SH", "index"),
        "000852.SH": ("sh000852", "000852", "SH", "index"),
        "399303.SZ": ("sz399303", "399303", "SZ", "index"),
        "000985.SH": ("sh000985", "000985", "SH", "index"),
        "000979.SH": ("sh000979", "000979", "SH", "index"),
        "000813.SH": ("sh000813", "000813", "SH", "index"),
        "000819.SH": ("sh000819", "000819", "SH", "index"),
        "000932.SH": ("sh000932", "000932", "SH", "index"),
        "000922.SH": ("sh000922", "000922", "SH", "index"),
        "000688.SH": ("sh000688", "000688", "SH", "index"),
        "399006.SZ": ("sz399006", "399006", "SZ", "index"),
        "HSI.HK": ("hkHSI", "HSI", "HK", "index"),
        "HSTECH.HK": ("hkHSTECH", "HSTECH", "HK", "index"),
        "HSAHP.HK": ("hkHSAHP", "HSAHP", "HK", "index")
    }
    if code_raw in index_map:
        tc, sym, mkt, atype = index_map[code_raw]
        return {
            "symbol": sym,
            "market": mkt,
            "tencent_sym": tc,
            "full_code": code_raw,
            "asset_type": atype
        }

    # 港股判断
    if code_raw.endswith(".HK") or code_raw.startswith("HK") or len(base) == 5:
        sym5 = re.sub(r"\D", "", base).zfill(5)
        return {
            "symbol": sym5,
            "market": "HK",
            "tencent_sym": f"hk{sym5}",
            "full_code": f"{sym5}.HK",
            "asset_type": "stock"
        }

    # A股
    digits = re.sub(r"\D", "", base)
    sym6 = digits.zfill(6)
    if len(parts) > 1:
        mkt = parts[1]
    elif sym6.startswith(("6", "9")):
        mkt = "SH"
    elif sym6.startswith(("0", "3")):
        mkt = "SZ"
    elif sym6.startswith(("4", "8")):
        mkt = "BJ"
    else:
        mkt = "SH"

    prefix = mkt.lower()
    atype = "etf" if sym6.startswith(("51", "15", "56", "58", "16")) else "stock"
    return {
        "symbol": sym6,
        "market": mkt,
        "tencent_sym": f"{prefix}{sym6}",
        "full_code": f"{sym6}.{mkt}",
        "asset_type": atype
    }


def _to_baostock_code(symbol: str, market: str) -> str:
    """纯数字代码转 baostock 格式 (sh./sz.)。北交所 baostock 不支持，返回空由腾讯兜底。"""
    if symbol.startswith(("6", "9")):
        return f"sh.{symbol}"
    if symbol.startswith(("0", "3")):
        return f"sz.{symbol}"
    return ""  # 北交所 4/8 开头等，baostock 不覆盖


def _norm_date(d: str) -> str:
    """统一日期格式为 YYYY-MM-DD"""
    d = str(d).strip()
    if len(d) == 8 and d.isdigit():
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return d.split(" ")[0]


# ======================== SQLite K线本地缓存 (借鉴 Sequoia-X) ========================
class KlineCache:
    """K线本地增量积累库：UNIQUE(symbol,freq,date) 幂等去重、跨天保留、源故障时兜底。"""

    def __init__(self, db_path: Path):
        self.db_path = str(db_path)
        self._init_db()

    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
        except Exception:
            pass
        return conn

    @contextmanager
    def _managed_conn(self):
        """托管连接上下文：自动提交/回滚并显式 close()，彻底消除 Windows SQLite 句柄滞留。"""
        conn = self._conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self):
        try:
            with self._managed_conn() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS kline (
                        symbol TEXT NOT NULL,
                        freq   TEXT NOT NULL,
                        date   TEXT NOT NULL,
                        open REAL, high REAL, low REAL, close REAL, volume REAL,
                        source TEXT,
                        PRIMARY KEY (symbol, freq, date)
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_kline_sym ON kline(symbol, freq, date)")
        except Exception as e:
            logger.warning(f"初始化 K线缓存库失败: {e}")

    def invalidate(self, symbol: str, freq: Optional[str] = None):
        """清空标的缓存。当标的发生分红除权导致最新prev_close与历史收盘价断层时调用。"""
        try:
            with self._managed_conn() as conn:
                if freq:
                    conn.execute("DELETE FROM kline WHERE symbol=? AND freq=?", (symbol, freq))
                else:
                    conn.execute("DELETE FROM kline WHERE symbol=?", (symbol,))
            logger.info(f"已清空 {symbol} 本地K线缓存 (除权重置或手动失效)")
        except Exception as e:
            logger.warning(f"清空 {symbol} K线缓存失败: {e}")

    def max_date(self, symbol: str, freq: str) -> Optional[str]:
        try:
            with self._managed_conn() as conn:
                row = conn.execute(
                    "SELECT MAX(date) FROM kline WHERE symbol=? AND freq=?",
                    (symbol, freq)
                ).fetchone()
            return row[0] if row and row[0] else None
        except Exception:
            return None

    def source(self, symbol: str, freq: str) -> Optional[str]:
        """查询该标的该频率最新一条K线的实际命中数据源 (用于溯源)。"""
        try:
            with self._managed_conn() as conn:
                row = conn.execute(
                    "SELECT source FROM kline WHERE symbol=? AND freq=? ORDER BY date DESC LIMIT 1",
                    (symbol, freq)
                ).fetchone()
            return row[0] if row and row[0] else None
        except Exception:
            return None

    def read(self, symbol: str, freq: str) -> List[Dict[str, Any]]:
        try:
            with self._managed_conn() as conn:
                rows = conn.execute(
                    "SELECT date, open, high, low, close, volume FROM kline "
                    "WHERE symbol=? AND freq=? AND close IS NOT NULL AND close > 0 ORDER BY date",
                    (symbol, freq)
                ).fetchall()
            return [
                {"date": r[0], "open": r[1] if r[1] is not None else r[4], "high": r[2] if r[2] is not None else r[4], "low": r[3] if r[3] is not None else r[4], "close": float(r[4]), "volume": float(r[5] or 0.0)}
                for r in rows
            ]
        except Exception:
            return []

    def upsert(self, symbol: str, freq: str, rows: List[Dict[str, Any]], source: str, replace: bool = False):
        if not rows:
            return
        valid_rows = [r for r in rows if r.get("close") is not None and float(r["close"]) > 0]
        if not valid_rows:
            return
        data = [
            (symbol, freq, r["date"], r.get("open"), r.get("high"), r.get("low"),
             float(r["close"]), r.get("volume"), source)
            for r in valid_rows
        ]
        try:
            with self._managed_conn() as conn:
                if replace:
                    conn.execute("DELETE FROM kline WHERE symbol=? AND freq=?", (symbol, freq))
                    conn.executemany(
                        "INSERT OR REPLACE INTO kline(symbol,freq,date,open,high,low,close,volume,source) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", data
                    )
                else:
                    conn.executemany(
                        "INSERT OR IGNORE INTO kline(symbol,freq,date,open,high,low,close,volume,source) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", data
                    )
        except Exception as e:
            logger.warning(f"写入 K线缓存失败: {e}")


kline_cache = KlineCache(CACHE_DIR / "kline_cache.db")


# ======================== 腾讯行情 (全资产兜底) ========================
def fetch_month_kline(tencent_sym: str) -> List[Dict[str, Any]]:
    """腾讯：获取自上市首日至今的月K线(全历史无截断)。前复权 qfq。"""
    url_month = f"http://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tencent_sym},month,,,1200,qfq"
    monthly_result: List[Dict[str, Any]] = []
    try:
        resp = http_session.get(url_month, timeout=4.0)
        if resp.status_code == 200:
            d = resp.json()
            stock_data = d.get("data", {}).get(tencent_sym, {})
            raw_months = stock_data.get("qfqmonth", []) or stock_data.get("month", [])
            for item in raw_months:
                if len(item) >= 5:
                    monthly_result.append({
                        "date": item[0],
                        "open": float(item[1]),
                        "close": float(item[2]),
                        "high": float(item[3]),
                        "low": float(item[4]),
                        "volume": float(item[5]) if len(item) > 5 else 0.0
                    })
    except Exception as e:
        logger.warning(f"获取 {tencent_sym} 月K异常: {e}")
    return monthly_result


def fetch_day_kline(tencent_sym: str, count: int = 640) -> List[Dict[str, Any]]:
    """腾讯：获取近期高密度日K时序 (默认最近640个交易日, count 可指定条数)。前复权 qfq。"""
    url_day = f"http://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tencent_sym},day,,,{int(count)},qfq"
    daily_result: List[Dict[str, Any]] = []
    try:
        resp = http_session.get(url_day, timeout=4.0)
        if resp.status_code == 200:
            d = resp.json()
            stock_data = d.get("data", {}).get(tencent_sym, {})
            raw_days = stock_data.get("qfqday", []) or stock_data.get("day", [])
            for item in raw_days:
                if len(item) >= 5:
                    daily_result.append({
                        "date": item[0],
                        "open": float(item[1]),
                        "close": float(item[2]),
                        "high": float(item[3]),
                        "low": float(item[4]),
                        "volume": float(item[5]) if len(item) > 5 else 0.0
                    })
    except Exception as e:
        logger.warning(f"获取 {tencent_sym} 日K异常: {e}")
    return daily_result


def _fetch_kline_tencent(tencent_sym: str, freq: str) -> List[Dict[str, Any]]:
    return fetch_month_kline(tencent_sym) if freq == "month" else fetch_day_kline(tencent_sym)


# ======================== tushare (A股第一顺位) ========================
def _fetch_kline_tushare(ts_code: str, freq: str) -> List[Dict[str, Any]]:
    """tushare pro_bar 前复权 K线。需 TUSHARE_TOKEN，未配置则抛错降级。"""
    if not TUSHARE_TOKEN:
        raise RuntimeError("TUSHARE_TOKEN 未配置")
    import tushare as ts
    ts.set_token(TUSHARE_TOKEN)
    # tushare 1.4.29 pro_bar 复权参数为 adj ('qfq'前复权/'hfq'后复权/None不复权)
    if freq == "month":
        df = ts.pro_bar(ts_code=ts_code, freq="M", adj="qfq")
    else:
        df = ts.pro_bar(ts_code=ts_code, adj="qfq")
    if df is None or df.empty:
        raise RuntimeError("tushare 返回空数据")
    import pandas as pd
    out: List[Dict[str, Any]] = []
    # tushare 默认按日期降序，统一转升序
    for _, row in df.iterrows():
        try:
            d = _norm_date(row.get("trade_date", ""))
            close = row.get("close")
            if not d or close is None or pd.isna(close):
                continue
            close_val = float(close)
            if close_val <= 0 or pd.isna(close_val):
                continue
            open_raw = row.get("open")
            high_raw = row.get("high")
            low_raw = row.get("low")
            vol_raw = row.get("vol") if row.get("vol") is not None else row.get("volume")
            out.append({
                "date": d,
                "open": float(open_raw) if open_raw is not None and not pd.isna(open_raw) else close_val,
                "high": float(high_raw) if high_raw is not None and not pd.isna(high_raw) else close_val,
                "low": float(low_raw) if low_raw is not None and not pd.isna(low_raw) else close_val,
                "close": close_val,
                "volume": float(vol_raw) if vol_raw is not None and not pd.isna(vol_raw) else 0.0
            })
        except Exception:
            continue
    out.sort(key=lambda x: x["date"])
    if not out:
        raise RuntimeError("tushare 解析后无有效数据")
    return out


# ======================== akshare (A股第二顺位) ========================
def _fetch_kline_akshare(symbol: str, freq: str) -> List[Dict[str, Any]]:
    """akshare 东财 stock_zh_a_hist 前复权 K线。"""
    import akshare as ak
    period = "monthly" if freq == "month" else "daily"
    today_str = date.today().strftime("%Y%m%d")
    df = ak.stock_zh_a_hist(
        symbol=symbol, period=period,
        start_date=KLINE_START_DATE.replace("-", ""), end_date=today_str, adjust="qfq"
    )
    if df is None or df.empty:
        raise RuntimeError("akshare 返回空数据")
    out: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        try:
            d = _norm_date(row.get("日期", ""))
            close = row.get("收盘")
            if not d or close is None:
                continue
            out.append({
                "date": d,
                "open": float(row.get("开盘")) if row.get("开盘") is not None else None,
                "high": float(row.get("最高")) if row.get("最高") is not None else None,
                "low": float(row.get("最低")) if row.get("最低") is not None else None,
                "close": float(close),
                "volume": float(row.get("成交量")) if row.get("成交量") is not None else 0.0
            })
        except Exception:
            continue
    out.sort(key=lambda x: x["date"])
    if not out:
        raise RuntimeError("akshare 解析后无有效数据")
    return out


# ======================== baostock (A股第三顺位，借鉴 Sequoia-X) ========================
def _fetch_kline_baostock(bs_code: str, freq: str) -> List[Dict[str, Any]]:
    """baostock 前复权 (adjustflag=2) K线。跨模块全局互斥锁保护 login/logout，杜绝并发踢会话。"""
    if not bs_code:
        raise RuntimeError("baostock 不覆盖该市场")
    import baostock as bs
    try:
        from scripts.market_session import BAOSTOCK_LOCK
    except ImportError:
        from market_session import BAOSTOCK_LOCK

    with BAOSTOCK_LOCK:
        lg = bs.login()
        if lg.error_code != "0":
            raise RuntimeError(f"baostock 登录失败: {lg.error_msg}")
        try:
            frequency = "m" if freq == "month" else "d"
            rs = bs.query_history_k_data_plus(
                bs_code, "date,open,high,low,close,volume",
                start_date=KLINE_START_DATE, end_date=date.today().strftime("%Y-%m-%d"),
                frequency=frequency, adjustflag="2"  # 前复权，与腾讯 qfq 口径统一
            )
            if rs.error_code != "0":
                raise RuntimeError(f"baostock 查询失败: {rs.error_msg}")
            out: List[Dict[str, Any]] = []
            while rs.next():
                r = rs.get_row_data()
                try:
                    close = float(r[4])
                    out.append({
                        "date": r[0],
                        "open": float(r[1]) if r[1] else None,
                        "high": float(r[2]) if r[2] else None,
                        "low": float(r[3]) if r[3] else None,
                        "close": close,
                        "volume": float(r[5]) if r[5] else 0.0
                    })
                except Exception:
                    continue
            out = [x for x in out if x["close"] and x["close"] > 0]
            if not out:
                raise RuntimeError("baostock 解析后无有效数据")
            return out
        finally:
            bs.logout()


# ======================== 降级链调度 ========================
def fetch_kline_chain(info: Dict[str, str], freq: str) -> Tuple[List[Dict[str, Any]], str]:
    """
    价格时序降级链：
    - A股股票：tushare → akshare → baostock → 腾讯行情
    - 港股/指数/ETF/北交所：直接腾讯行情 (三级链主要覆盖 A股，腾讯为唯一稳定覆盖港股的源)
    返回 (K线列表, 实际命中的数据源名)。全部失败返回 ([], "none")。
    """
    sym = info["symbol"]
    market = info["market"]
    atype = info["asset_type"]

    # 非 A股股票 (港股/指数/ETF) 直接走腾讯
    if market == "HK" or atype != "stock":
        rows = _fetch_kline_tencent(info["tencent_sym"], freq)
        return rows, ("tencent" if rows else "none")

    # A股股票：三级降级链 + 腾讯兜底
    providers = [
        ("tushare", lambda: _fetch_kline_tushare(f"{sym}.{market}", freq)),
        ("akshare", lambda: _fetch_kline_akshare(sym, freq)),
        ("baostock", lambda: _fetch_kline_baostock(_to_baostock_code(sym, market), freq)),
        ("tencent", lambda: _fetch_kline_tencent(info["tencent_sym"], freq)),
    ]
    for name, fn in providers:
        try:
            rows = fn()
            if rows:
                logger.info(f"{info['full_code']} {freq}K 命中数据源: {name} ({len(rows)} 条)")
                return rows, name
        except Exception as e:
            logger.warning(f"{info['full_code']} {freq}K 数据源 {name} 失败，降级下一顺位: {e}")
    return [], "none"


def get_kline_cached(info: Dict[str, str], freq: str, latest_prev_close: Optional[float] = None, prev_trade_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    带 SQLite 本地缓存的 K线获取：
    1. 校验最新除权除息漂移：严格按同一交易日对齐比对缓存收盘价与实时 prev_close。
       若偏离 > 0.1% (0.001)，自动联动清空该标的全部周期(日/周/月)旧缓存并全量重拉；
    2. 分离新鲜度与除权检测：
       若缓存最新日期落后于上一交易日 (maxd < target_date)，严禁直接返回旧缓存，必须拉取最新数据；
       拉取后比对新旧序列重叠交易日的收盘价，若重叠点收盘价发生 >0.1% 漂移，确认除权，全量替换并联动清空其他周期；
    3. 仅当缓存最新日期已经对齐目标交易日 (maxd >= target_date) 且在 7 天新鲜期内，才允许直接返回本地缓存；
    4. 拉取全失败 → 读旧缓存兜底 (可能为空，绝不伪造)。
    """
    cache_key = info["full_code"]
    cached = kline_cache.read(cache_key, freq)
    target_date = prev_trade_date or get_prev_trading_date(market=info.get("market", "SH"))

    # 1. 缓存同日收盘价对齐比对 (优先用于日 K 线精确捕捉盘口除权)
    if cached and latest_prev_close and latest_prev_close > 0 and target_date:
        matched_row = None
        for r in reversed(cached):
            if r.get("date") == target_date:
                matched_row = r
                break
        if matched_row and matched_row.get("close"):
            cached_close = float(matched_row["close"])
            drift = abs(cached_close - latest_prev_close) / latest_prev_close
            if drift > 0.001:
                logger.warning(
                    f"{cache_key} ({freq}) 对齐交易日 {target_date} 检测到除权除息价格漂移 "
                    f"(缓存Close: {cached_close}, 实时PrevClose: {latest_prev_close}, 偏离率: {drift*100:.2f}%)，"
                    f"联动清空该标的全部周期旧缓存并触发全量重拉"
                )
                # 联动失效：清空该 symbol 下所有周期 (包含日 K、月 K 与周 K)
                kline_cache.invalidate(cache_key, freq=None)
                cached = []

    # 2. 7 天新鲜度门禁：严格要求 maxd >= target_date，若落后于上一交易日绝不误放行
    maxd = kline_cache.max_date(cache_key, freq)
    if maxd and cached:
        # 仅当缓存已包含最近交易日数据时才允许直接走新鲜度缓存返回
        if target_date and maxd >= target_date:
            try:
                last = datetime.strptime(maxd, "%Y-%m-%d").date()
                if (date.today() - last).days <= KLINE_CACHE_FRESH_DAYS:
                    return cached
            except Exception:
                pass

    # 3. 缓存落后或失效，进入真实通道拉取
    rows, source = fetch_kline_chain(info, freq)
    if rows:
        # 除权首日 (T日) 重叠点校验：比对新拉取数据与旧缓存中同一重叠历史交易日的收盘价
        if cached and freq == "day":
            old_last = cached[-1]
            old_last_date = old_last.get("date")
            old_last_close = float(old_last.get("close", 0.0))
            new_overlap = next((r for r in rows if r.get("date") == old_last_date), None)
            if new_overlap and new_overlap.get("close") and old_last_close > 0:
                new_close = float(new_overlap["close"])
                overlap_drift = abs(new_close - old_last_close) / old_last_close
                if overlap_drift > 0.001:
                    logger.warning(
                        f"{cache_key} 在重叠交易日 {old_last_date} 发现前复权价格重算偏离 "
                        f"(旧Close: {old_last_close}, 新Close: {new_close}, 偏离率: {overlap_drift*100:.2f}%)，"
                        f"确认发生除权除息，联动清空全部周期缓存"
                    )
                    kline_cache.invalidate(cache_key, freq=None)

        kline_cache.upsert(cache_key, freq, rows, source, replace=True)
        new_cached = kline_cache.read(cache_key, freq)
        if new_cached:
            return new_cached
        return rows
    # 拉取全失败：尝试旧缓存兜底
    return cached or kline_cache.read(cache_key, freq)


# ======================== 估值与财务指标 (TuShare优先 + 东财/同花顺备用) ========================
def _fetch_valuation_tushare(ts_code: str) -> List[Dict[str, Any]]:
    """优先使用 TuShare daily_basic 获取 PB(MRQ) 和 PE(TTM) 历史时序 (毫秒级直取)。"""
    if not TUSHARE_TOKEN:
        return []
    try:
        import tushare as ts
        import pandas as pd
        pro = ts.pro_api(TUSHARE_TOKEN)
        df = pro.daily_basic(ts_code=ts_code, fields="trade_date,close,pe_ttm,pb,total_mv")
        if df is None or df.empty:
            return []
        result = []
        for _, row in df.iterrows():
            d = _norm_date(str(row.get("trade_date", "")))
            if not d:
                continue
            pe = row.get("pe_ttm")
            pb = row.get("pb")
            mv = row.get("total_mv")
            pe_val = float(pe) if pe is not None and not pd.isna(pe) and float(pe) > 0 and float(pe) < 500 else None
            pb_val = float(pb) if pb is not None and not pd.isna(pb) and float(pb) > 0 and float(pb) < 100 else None
            mv_val = round(float(mv) / 10000.0, 2) if mv is not None and not pd.isna(mv) else None  # 万元转亿元
            if pe_val is not None or pb_val is not None:
                result.append({
                    "date": d,
                    "pe": pe_val,
                    "pb": pb_val,
                    "market_cap": mv_val
                })
        result.sort(key=lambda x: x["date"])
        return result
    except Exception as e:
        logger.warning(f"TuShare daily_basic 拉取 {ts_code} 估值时序异常: {e}")
        return []


def fetch_valuation_history(symbol: str, full_code: str = "") -> List[Dict[str, Any]]:
    """获取标的市盈率 PE(TTM) 与市净率 PB(MRQ) 历史时序 (TuShare 优先，东财数据中心兜底)"""
    # 1. 优先走 TuShare 毫秒级直取
    if full_code and TUSHARE_TOKEN:
        val_ts = _fetch_valuation_tushare(full_code)
        if val_ts:
            return val_ts

    # 2. 东财数据中心备用 (带严格限流与超时防护)
    url = (
        f"https://datacenter-web.eastmoney.com/api/data/v1/get?"
        f"reportName=RPT_VALUEANALYSIS_DET&"
        f"columns=SECURITY_CODE,TRADE_DATE,PE_TTM,PB_MRQ,TOTAL_MARKET_CAP&"
        f"filter=(SECURITY_CODE=%22{symbol}%22)&"
        f"pageNumber=1&pageSize=5000&sortTypes=1&sortColumns=TRADE_DATE"
    )
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    result = []
    try:
        resp = em_get(url, headers=headers, timeout=6.0)
        if resp.status_code == 200:
            res_obj = resp.json().get("result")
            if res_obj and res_obj.get("data"):
                for row in res_obj["data"]:
                    t_date = str(row.get("TRADE_DATE", "")).split(" ")[0]
                    pe = row.get("PE_TTM")
                    pb = row.get("PB_MRQ")
                    mkt_cap = row.get("TOTAL_MARKET_CAP")
                    if t_date and (pe is not None or pb is not None):
                        result.append({
                            "date": t_date,
                            "pe": round(float(pe), 2) if pe is not None and str(pe) != "-" else None,
                            "pb": round(float(pb), 2) if pb is not None and str(pb) != "-" else None,
                            "market_cap": round(float(mkt_cap) / 1e8, 2) if mkt_cap else None
                        })
    except Exception as e:
        logger.warning(f"获取 {symbol} 东财估值时序异常: {e}")
    return result


def _fetch_roe_tushare(ts_code: str) -> List[Dict[str, Any]]:
    """优先使用 TuShare fina_indicator 获取 ROE、BPS、EPS 报告期时序。"""
    if not TUSHARE_TOKEN:
        return []
    try:
        import tushare as ts
        import pandas as pd
        pro = ts.pro_api(TUSHARE_TOKEN)
        df = pro.fina_indicator(ts_code=ts_code, fields="end_date,roe,bps,eps")
        if df is None or df.empty:
            return []
        result = []
        for _, row in df.iterrows():
            d_raw = str(row.get("end_date", "")).strip()
            if not d_raw:
                continue
            d = _norm_date(d_raw)
            roe = row.get("roe")
            bps = row.get("bps")
            eps = row.get("eps")
            roe_val = round(float(roe), 2) if roe is not None and not pd.isna(roe) else None
            bps_val = round(float(bps), 2) if bps is not None and not pd.isna(bps) else None
            eps_val = round(float(eps), 4) if eps is not None and not pd.isna(eps) else None
            if roe_val is not None or bps_val is not None:
                result.append({
                    "date": d,
                    "roe": roe_val,
                    "eps": eps_val,
                    "bps": bps_val,
                    "source": "TUSHARE"
                })
        # 按报告期升序
        result.sort(key=lambda x: x["date"])
        # 去除重复报告期
        dedup = {}
        for r in result:
            dedup[r["date"]] = r
        return sorted(list(dedup.values()), key=lambda x: x["date"])
    except Exception as e:
        logger.warning(f"TuShare fina_indicator 拉取 {ts_code} ROE 异常: {e}")
        return []


def fetch_roe_history(symbol: str, full_code: str = "") -> List[Dict[str, Any]]:
    """获取标的历年历季净资产收益率 (ROE) 报告期时序 (优先 TuShare 权威财务指标，次选同花顺 F10/东财)"""
    # 1. 优先调用 TuShare fina_indicator 官方财务指标
    if full_code and TUSHARE_TOKEN:
        roe_ts = _fetch_roe_tushare(full_code)
        if roe_ts:
            return roe_ts

    result = []
    # 2. 次选同花顺 F10 财务摘要 (THS)
    try:
        import akshare as ak
        df_ths = ak.stock_financial_abstract_ths(symbol=symbol)
        if df_ths is not None and not df_ths.empty:
            for _, row in df_ths.iterrows():
                report_date = str(row.get("报告期", "")).strip()
                roe_str = str(row.get("净资产收益率", "")).strip()
                roe_tb_str = str(row.get("净资产收益率-摊薄", "")).strip()
                eps_str = str(row.get("基本每股收益", "")).strip()
                bps_str = str(row.get("每股净资产", "")).strip()

                roe_val = None
                for candidate in [roe_str, roe_tb_str]:
                    if candidate and candidate != "False" and candidate != "-":
                        clean_num = candidate.replace("%", "").strip()
                        try:
                            roe_val = float(clean_num)
                            break
                        except Exception:
                            pass

                eps_val = None
                if eps_str and eps_str != "False" and eps_str != "-":
                    try:
                        eps_val = float(eps_str)
                    except Exception:
                        pass

                bps_val = None
                if bps_str and bps_str != "False" and bps_str != "-":
                    try:
                        bps_val = float(bps_str)
                    except Exception:
                        pass

                if report_date and (roe_val is not None or bps_val is not None):
                    result.append({
                        "date": report_date,
                        "roe": roe_val,
                        "eps": eps_val,
                        "bps": bps_val,
                        "source": "THS"
                    })
    except Exception as e:
        logger.debug(f"同花顺 F10 拉取 {symbol} ROE 偶发重试: {e}")

    # 3. 三选备用源 (东财财务摘要)
    if not result:
        try:
            import akshare as ak
            df_abs = ak.stock_financial_abstract(symbol=symbol)
            if df_abs is not None and not df_abs.empty:
                roe_rows = df_abs[df_abs["指标"].str.contains("净资产收益率|ROE", na=False)]
                bps_rows = df_abs[df_abs["指标"].str.contains("每股净资产", na=False)]
                eps_rows = df_abs[df_abs["指标"].str.contains("基本每股收益", na=False)]

                date_cols = [c for c in df_abs.columns if c not in ["选项", "指标"]]
                date_cols.sort()

                for d_col in date_cols:
                    date_formatted = f"{d_col[:4]}-{d_col[4:6]}-{d_col[6:8]}" if len(d_col) == 8 else d_col
                    roe_val = None
                    bps_val = None
                    eps_val = None

                    if not roe_rows.empty:
                        v = roe_rows.iloc[0].get(d_col)
                        if v is not None and str(v) != "-" and str(v) != "nan":
                            try: roe_val = round(float(v), 2)
                            except Exception: pass

                    if not bps_rows.empty:
                        v = bps_rows.iloc[0].get(d_col)
                        if v is not None and str(v) != "-" and str(v) != "nan":
                            try: bps_val = round(float(v), 2)
                            except Exception: pass

                    if not eps_rows.empty:
                        v = eps_rows.iloc[0].get(d_col)
                        if v is not None and str(v) != "-" and str(v) != "nan":
                            try: eps_val = round(float(v), 4)
                            except Exception: pass

                    if roe_val is not None or bps_val is not None:
                        result.append({
                            "date": date_formatted,
                            "roe": roe_val,
                            "eps": eps_val,
                            "bps": bps_val,
                            "source": "EM"
                        })
        except Exception as e:
            logger.debug(f"备用财务摘要拉取 {symbol} ROE 异常: {e}")

    result.sort(key=lambda x: x["date"])
    return result


def calculate_percentile(values: List[float], current: float) -> Optional[float]:
    """计算当前数值在历史序列中的分位数百分比 (0~100%)，自动剔除非正数与 None，保证公允排序"""
    valid = [v for v in values if v is not None and float(v) > 0]
    if not valid or current is None or float(current) <= 0:
        return None
    less_count = sum(1 for v in valid if float(v) < float(current))
    return round((less_count / len(valid)) * 100, 1)


def get_stock_history_and_valuation(code: str, latest_prev_close: Optional[float] = None, prev_trade_date: Optional[str] = None) -> Dict[str, Any]:
    """
    统一入口：获取标的上市首日至最新交易日的全景量价、PB、PE 与 ROE 走势及综合统计
    返回结构保持不变 (summary/monthly_history/daily_history/valuation_history/roe_history)
    """
    info = clean_symbol(code)
    sym = info["symbol"]
    market = info["market"]
    atype = info["asset_type"]
    cache_key = f"{sym}_{market}"

    now_ts = time.time()
    # 1. 检查内存缓存
    if cache_key in _mem_cache:
        cached = _mem_cache[cache_key]
        if now_ts - cached["timestamp"] < _cache_ttl:
            return cached["data"]

    # 2. 检查本地磁盘持久化缓存 (每天更新一次)
    cache_file = CACHE_DIR / f"{cache_key}.json"
    today_str = datetime.now().strftime("%Y-%m-%d")
    if cache_file.exists():
        try:
            disk_data = json.loads(cache_file.read_text(encoding="utf-8"))
            if disk_data.get("updated_date") == today_str and disk_data.get("status") == "success":
                _mem_cache[cache_key] = {"timestamp": now_ts, "data": disk_data}
                return disk_data
        except Exception:
            pass

    # 3. 先通过日 K 线执行严密的同日对齐与除权漂移校验 (主裁判)
    # 若发生除权除息，日 K 流程会联动清空该 symbol 下所有周期 (包括月 K) 的旧缓存
    daily_klines = get_kline_cached(info, "day", latest_prev_close, prev_trade_date) or []

    # 4. 在线并发拉取月K线与财务指标 (月K若已被日K清空则自动重拉最新全复权)
    is_equity = (atype == "stock")
    full_code = info["full_code"]
    with ThreadPoolExecutor(max_workers=3) as executor:
        f_month = executor.submit(get_kline_cached, info, "month", latest_prev_close, prev_trade_date)
        f_val = executor.submit(fetch_valuation_history, sym, full_code) if is_equity and market != "HK" else None
        f_roe = executor.submit(fetch_roe_history, sym, full_code) if is_equity and market != "HK" else None

        monthly_klines = f_month.result() or []
        val_list = f_val.result() if f_val else []
        roe_list = f_roe.result() if f_roe else []

    # 4. 构建全景统计摘要
    all_k = monthly_klines if monthly_klines else daily_klines
    ipo_date = all_k[0]["date"] if all_k else ""
    latest_trade = (daily_klines[-1]["date"] if daily_klines else (all_k[-1]["date"] if all_k else ""))
    latest_price = (daily_klines[-1]["close"] if daily_klines else (all_k[-1]["close"] if all_k else 0.0))

    all_pb = [float(v["pb"]) for v in val_list if v.get("pb") is not None and float(v["pb"]) > 0]
    all_pe = [float(v["pe"]) for v in val_list if v.get("pe") is not None and float(v["pe"]) > 0 and float(v["pe"]) < 300]
    all_roe = [float(r["roe"]) for r in roe_list if r.get("roe") is not None]

    latest_pb = float(val_list[-1]["pb"]) if (val_list and val_list[-1].get("pb")) else None
    latest_pe = float(val_list[-1]["pe"]) if (val_list and val_list[-1].get("pe")) else None
    latest_roe = float(roe_list[-1]["roe"]) if (roe_list and roe_list[-1].get("roe")) else None

    pb_percentile = calculate_percentile(all_pb, latest_pb) if latest_pb else None

    # 针对指数与 ETF，明确剥离 ROE 指标；针对负 PE（亏损股），禁止线性历史百分位排序
    if atype in ["index", "etf"]:
        latest_roe = None
        avg_roe = None
        roe_status = "N/A(指数/ETF)"
    else:
        avg_roe = round(sum(all_roe) / len(all_roe), 2) if all_roe else None
        roe_status = f"{latest_roe}%" if latest_roe is not None else "无数据"

    if latest_pe is not None:
        if latest_pe <= 0:
            pe_percentile = None
            pe_status = "亏损(PE<0)"
        else:
            # 严格过滤历史亏损期负 PE 样本，确保当前恢复盈利后分位数计算基准公允
            hist_pe_positive = [p for p in all_pe if p is not None and float(p) > 0]
            pe_percentile = calculate_percentile(hist_pe_positive, latest_pe)
            pe_status = f"{pe_percentile}%" if pe_percentile is not None else "正常"
    else:
        pe_percentile = None
        pe_status = "无数据"

    all_prices = [k["close"] for k in all_k]
    highest_price = max(all_prices) if all_prices else 0.0
    lowest_price = min(all_prices) if all_prices else 0.0

    summary = {
        "code": info["full_code"],
        "symbol": sym,
        "market": market,
        "asset_type": atype,
        "ipo_date": ipo_date,
        "latest_date": latest_trade,
        "total_months": len(monthly_klines),
        "total_days": len(daily_klines),
        "latest_price": latest_price,
        "highest_price": highest_price,
        "lowest_price": lowest_price,
        "latest_pb": latest_pb,
        "pb_percentile": pb_percentile,
        "min_pb": min(all_pb) if all_pb else None,
        "max_pb": max(all_pb) if all_pb else None,
        "latest_pe": latest_pe,
        "pe_percentile": pe_percentile,
        "pe_status": pe_status,
        "min_pe": min(all_pe) if all_pe else None,
        "max_pe": max(all_pe) if all_pe else None,
        "latest_roe": latest_roe,
        "avg_roe": avg_roe,
        "roe_status": roe_status,
    }

    # 5. 微观筹码分布 (CYQ 筹码峰) 计算
    cyq_data = None
    try:
        from scripts.cyq_engine import compute_cyq
        cyq_data = compute_cyq(daily_klines, latest_price)
    except Exception as e:
        logger.warning(f"标的 {info['full_code']} 筹码分布计算异常: {e}")

    final_payload = {
        "status": "success",
        "updated_date": today_str,
        "summary": summary,
        "cyq": cyq_data,
        "monthly_history": monthly_klines,
        "daily_history": daily_klines,
        "valuation_history": val_list,
        "roe_history": roe_list,
        # 溯源元信息 (借鉴 a-stock-data 统一契约，前端可忽略，符合可溯源铁律)
        "kline_meta": {
            "monthly_source": kline_cache.source(info["full_code"], "month"),
            "daily_source": kline_cache.source(info["full_code"], "day"),
            "adjust": "前复权(qfq)",
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    }

    _mem_cache[cache_key] = {"timestamp": now_ts, "data": final_payload}
    try:
        cache_file.write_text(json.dumps(final_payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    return final_payload


stock_history_provider = get_stock_history_and_valuation


if __name__ == "__main__":
    for test_code in ["600409", "00700.HK", "000300.SH"]:
        print("=" * 50)
        res = get_stock_history_and_valuation(test_code)
        s = res["summary"]
        print("Code:", s["code"], "| market:", s["market"], "| type:", s["asset_type"])
        print("IPO Date:", s["ipo_date"], "| Latest:", s["latest_date"])
        print("Months:", s["total_months"], "| Days:", s["total_days"], "| Latest Price:", s["latest_price"])
        print("PB:", s["latest_pb"], f"({s['pb_percentile']}%)", "| PE:", s["latest_pe"], f"({s['pe_percentile']}%)", "| ROE:", s["latest_roe"])

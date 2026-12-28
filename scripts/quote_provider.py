# -*- coding: utf-8 -*-
"""
多源实时行情采集与熔断备援引擎 (Quote Provider with Circuit Breaker)
=================================================================
主源：腾讯实时行情 (qt.gtimg.cn) — 支持量比/换手率/振幅与真实报文时间
备源：新浪实时行情 (hq.sinajs.cn) — 主源连续失败时自动熔断切换，冷却后半开恢复
"""

import time
import threading
import logging
from typing import Dict, Any, List, Tuple, Optional

logger = logging.getLogger("QuoteProvider")


class SourceCircuitBreaker:
    """轻量级数据源熔断器：连续失败达到阈值后打开熔断，冷却期满自动半开探测。"""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._failures = 0
        self._open_until = 0.0
        self._lock = threading.Lock()

    def allow_primary(self, now: Optional[float] = None) -> bool:
        now = now if now is not None else time.monotonic()
        with self._lock:
            return now >= self._open_until

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._open_until = 0.0

    def record_failure(self, now: Optional[float] = None) -> bool:
        """记录一次失败；若触发熔断返回 True。"""
        now = now if now is not None else time.monotonic()
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._open_until = now + self.recovery_timeout
                return True
            return False

    def status(self, now: Optional[float] = None) -> Dict[str, Any]:
        now = now if now is not None else time.monotonic()
        with self._lock:
            is_open = now < self._open_until
            return {
                "state": "open" if is_open else "closed",
                "consecutive_failures": self._failures,
                "cooldown_remaining_s": round(max(0.0, self._open_until - now), 1),
            }


tencent_breaker = SourceCircuitBreaker(failure_threshold=3, recovery_timeout=30.0)


def _parse_tencent_timestamp(raw_q_ts: str, today_str: str, now_str: str, full_datetime_str: str) -> Tuple[str, str, str]:
    q_date, q_time, q_datetime = today_str, now_str, full_datetime_str
    if raw_q_ts:
        if len(raw_q_ts) == 14 and raw_q_ts.isdigit():
            q_date = f"{raw_q_ts[0:4]}-{raw_q_ts[4:6]}-{raw_q_ts[6:8]}"
            q_time = f"{raw_q_ts[8:10]}:{raw_q_ts[10:12]}:{raw_q_ts[12:14]}"
            q_datetime = f"{q_date} {q_time}"
        elif "/" in raw_q_ts and " " in raw_q_ts:
            d_part, t_part = raw_q_ts.split(" ", 1)
            q_date = d_part.replace("/", "-")
            q_time = t_part.strip()[:8]
            q_datetime = f"{q_date} {q_time}"
    return q_date, q_time, q_datetime


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def parse_tencent_lines(
    lines: List[str],
    symbols_map: Dict[str, Dict[str, Any]],
    today_str: str,
    now_str: str,
    full_datetime_str: str,
) -> Dict[str, Dict[str, Any]]:
    """解析腾讯行情响应行，返回 {code: normalized_quote_dict}。"""
    parsed: Dict[str, Dict[str, Any]] = {}
    for line in lines:
        line = line.strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        t_sym = k.replace("v_", "").strip()
        if t_sym not in symbols_map:
            continue
        cfg = symbols_map[t_sym]
        parts = v.strip('";').split("~")
        if len(parts) < 33:
            continue

        price = _safe_float(parts[3], 0.0) or 0.0
        if price <= 0:
            continue

        prev_close = _safe_float(parts[4], 0.0) or 0.0
        pct_change = _safe_float(parts[32], 0.0) or 0.0
        high_p = _safe_float(parts[33], price) or price
        low_p = _safe_float(parts[34], price) or price
        volume = _safe_float(parts[6], 0.0) or 0.0
        amount = _safe_float(parts[37], 0.0) or 0.0
        turnover_rate = _safe_float(parts[38] if len(parts) > 38 else None, None)
        amplitude = _safe_float(parts[43] if len(parts) > 43 else None, None)
        volume_ratio = _safe_float(parts[49] if len(parts) > 49 else None, None)

        raw_q_ts = parts[30].strip() if len(parts) > 30 and parts[30] else ""
        q_date, q_time, q_datetime = _parse_tencent_timestamp(raw_q_ts, today_str, now_str, full_datetime_str)

        # 解析买卖五档盘口 (parts[9..28]: 买1~买5 价/量, 卖1~卖5 价/量)
        bids, asks = [], []
        if len(parts) >= 29:
            for idx in range(5):
                bp = _safe_float(parts[9 + idx * 2], 0.0) or 0.0
                bv = _safe_float(parts[10 + idx * 2], 0.0) or 0.0
                if bp > 0:
                    bids.append([bp, int(bv)])
                ap = _safe_float(parts[19 + idx * 2], 0.0) or 0.0
                av = _safe_float(parts[20 + idx * 2], 0.0) or 0.0
                if ap > 0:
                    asks.append([ap, int(av)])
        orderbook = {"bids": bids, "asks": asks} if (bids or asks) else None

        parsed[cfg["code"]] = {
            "cfg": cfg,
            "name": parts[1].strip() or cfg.get("name", ""),
            "price": price,
            "prev_close": prev_close,
            "pct_change": pct_change,
            "high": high_p,
            "low": low_p,
            "volume": volume,
            "amount": amount,
            "turnover_rate": turnover_rate,
            "amplitude": amplitude,
            "volume_ratio": volume_ratio,
            "orderbook": orderbook,
            "update_time": q_time,
            "update_datetime": q_datetime,
            "update_date": q_date,
            "quote_source": "tencent",
        }
    return parsed


def parse_sina_lines(
    lines: List[str],
    symbols_map: Dict[str, Dict[str, Any]],
    today_str: str,
    now_str: str,
    full_datetime_str: str,
) -> Dict[str, Dict[str, Any]]:
    """解析新浪行情备源响应行 (兼容 A股/指数 与 港股 格式)。"""
    parsed: Dict[str, Dict[str, Any]] = {}
    for line in lines:
        line = line.strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        t_sym = k.replace("var hq_str_", "").strip()
        if t_sym not in symbols_map:
            continue
        cfg = symbols_map[t_sym]
        body = v.strip().strip('";')
        if not body:
            continue
        parts = body.split(",")

        is_hk = t_sym.startswith("hk")
        if is_hk:
            if len(parts) < 13:
                continue
            name = parts[1].strip() or cfg.get("name", "")
            prev_close = _safe_float(parts[3], 0.0) or 0.0
            high_p = _safe_float(parts[4], 0.0) or 0.0
            low_p = _safe_float(parts[5], 0.0) or 0.0
            price = _safe_float(parts[6], 0.0) or 0.0
            if price <= 0:
                continue
            pct_change = _safe_float(parts[8], None)
            if pct_change is None and prev_close > 0:
                pct_change = round((price - prev_close) / prev_close * 100.0, 2)
            amount_raw = _safe_float(parts[11], 0.0) or 0.0
            volume = _safe_float(parts[12], 0.0) or 0.0
            raw_d = parts[17].strip().replace("/", "-") if len(parts) > 17 and parts[17] else today_str
            raw_t = parts[18].strip()[:8] if len(parts) > 18 and parts[18] else now_str
        else:
            if len(parts) < 32:
                continue
            name = parts[0].strip() or cfg.get("name", "")
            prev_close = _safe_float(parts[2], 0.0) or 0.0
            price = _safe_float(parts[3], 0.0) or 0.0
            if price <= 0:
                continue
            high_p = _safe_float(parts[4], price) or price
            low_p = _safe_float(parts[5], price) or price
            volume = _safe_float(parts[8], 0.0) or 0.0
            amount_raw = _safe_float(parts[9], 0.0) or 0.0
            pct_change = round((price - prev_close) / prev_close * 100.0, 2) if prev_close > 0 else 0.0
            raw_d = parts[30].strip() if len(parts) > 30 and parts[30] else today_str
            raw_t = parts[31].strip()[:8] if len(parts) > 31 and parts[31] else now_str

        amplitude = round((high_p - low_p) / prev_close * 100.0, 2) if prev_close > 0 and high_p >= low_p else None
        parsed[cfg["code"]] = {
            "cfg": cfg,
            "name": name,
            "price": price,
            "prev_close": prev_close,
            "pct_change": pct_change or 0.0,
            "high": high_p or price,
            "low": low_p or price,
            "volume": volume,
            "amount": round(amount_raw / 10000.0, 2),  # 统一折算为万元
            "turnover_rate": None,
            "amplitude": amplitude,
            "volume_ratio": None,
            "update_time": raw_t,
            "update_datetime": f"{raw_d} {raw_t}",
            "update_date": raw_d,
            "quote_source": "sina_fallback",
        }
    return parsed


def fetch_chunk_with_failover(
    http_session,
    symbols_map: Dict[str, Dict[str, Any]],
    today_str: str,
    now_str: str,
    full_datetime_str: str,
) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """
    带熔断与备援切换的行情切片抓取：
    1. 若腾讯主源未熔断，优先请求 qt.gtimg.cn；
    2. 主源异常或已熔断时，自动切换至新浪 hq.sinajs.cn。
    """
    keys = ",".join(symbols_map.keys())

    if tencent_breaker.allow_primary():
        try:
            url = f"http://qt.gtimg.cn/q={keys}"
            resp = http_session.get(url, timeout=3.5)
            if resp.status_code == 200:
                lines = resp.content.decode("gbk", errors="ignore").splitlines()
                parsed = parse_tencent_lines(lines, symbols_map, today_str, now_str, full_datetime_str)
                if parsed:
                    tencent_breaker.record_success()
                    return parsed, "tencent"
            opened = tencent_breaker.record_failure()
            if opened:
                logger.warning("腾讯行情主源连续失败触发熔断，自动切换至新浪备源")
        except Exception as e:
            opened = tencent_breaker.record_failure()
            logger.warning(f"腾讯行情主源请求异常 ({e})，熔断状态: {opened}")

    # 备源：新浪行情
    try:
        sina_url = f"https://hq.sinajs.cn/list={keys}"
        resp = http_session.get(
            sina_url,
            headers={"Referer": "https://finance.sina.com.cn/"},
            timeout=3.5,
        )
        if resp.status_code == 200:
            lines = resp.content.decode("gbk", errors="ignore").splitlines()
            parsed = parse_sina_lines(lines, symbols_map, today_str, now_str, full_datetime_str)
            return parsed, "sina_fallback"
    except Exception as e:
        logger.warning(f"新浪行情备源请求异常: {e}")

    return {}, "none"


def fetch_minute_data(http_session, tencent_sym: str, prev_close: Optional[float] = None) -> Dict[str, Any]:
    """
    获取腾讯当日分时走势 (A股/港股/指数通用)，并计算每分钟独立成交量与均价线。
    """
    url = f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={tencent_sym}"
    resp = http_session.get(url, timeout=5.0)
    if resp.status_code != 200:
        raise RuntimeError(f"分时接口返回 HTTP {resp.status_code}")
    payload = resp.json()
    sym_data = (payload.get("data") or {}).get(tencent_sym) or {}
    m_obj = sym_data.get("data") or {}
    raw_lines = m_obj.get("data") or []
    raw_date = str(m_obj.get("date") or "")
    fmt_date = f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 else raw_date

    # 尝试从 qt 字段提取昨收
    qt_info = (sym_data.get("qt") or {}).get(tencent_sym) or []
    if prev_close is None and len(qt_info) > 4:
        prev_close = _safe_float(qt_info[4], None)

    points = []
    prev_cum_vol = 0.0
    is_hk = tencent_sym.startswith("hk")
    for line in raw_lines:
        parts = str(line).strip().split()
        if len(parts) < 4:
            continue
        hhmm = parts[0]
        t_str = f"{hhmm[:2]}:{hhmm[2:4]}" if len(hhmm) == 4 else hhmm
        price = _safe_float(parts[1], None)
        cum_vol = _safe_float(parts[2], 0.0) or 0.0
        cum_amt = _safe_float(parts[3], 0.0) or 0.0
        if price is None or price <= 0:
            continue
        minute_vol = max(0.0, cum_vol - prev_cum_vol)
        prev_cum_vol = cum_vol

        # 计算分时均价：A股成交量单位为手(100股)，港股为股；若比例偏离现价过大则自适应
        avg_price = price
        if cum_vol > 0 and cum_amt > 0:
            raw_avg = cum_amt / cum_vol
            if not is_hk and raw_avg > price * 10:
                raw_avg = raw_avg / 100.0
            if 0.2 * price <= raw_avg <= 5.0 * price:
                avg_price = round(raw_avg, 4)

        points.append({
            "time": t_str,
            "price": price,
            "avg_price": avg_price,
            "volume": round(minute_vol, 2),
        })

    return {
        "date": fmt_date,
        "prev_close": prev_close,
        "points": points,
    }



def parse_macro_anchor_lines(lines: List[str]) -> List[Dict[str, Any]]:
    """解析新浪离岸人民币汇率与纽约黄金/原油实时报文。"""
    anchors: List[Dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        sym = k.replace("var hq_str_", "").strip()
        body = v.strip().strip('";')
        if not body:
            continue
        parts = body.split(",")
        if sym == "fx_susdcnh" and len(parts) >= 18:
            price = _safe_float(parts[1], None)
            pct = _safe_float(parts[10], None)
            if price and price > 0:
                anchors.append({
                    "code": "USDCNH",
                    "name": "离岸人民币",
                    "price": round(price, 4),
                    "pct_change": round(pct, 2) if pct is not None else None,
                    "unit": "",
                    "time": f"{parts[17].strip()} {parts[0].strip()[:8]}",
                    "source": "新浪外汇",
                })
        elif sym in ("hf_GC", "hf_CL") and len(parts) >= 14:
            price = _safe_float(parts[0], None)
            prev = _safe_float(parts[7], None)
            if price and price > 0:
                pct = round((price - prev) / prev * 100.0, 2) if (prev and prev > 0) else None
                anchors.append({
                    "code": "COMEX_GOLD" if sym == "hf_GC" else "WTI_OIL",
                    "name": "COMEX黄金" if sym == "hf_GC" else "WTI原油",
                    "price": round(price, 2),
                    "pct_change": pct,
                    "unit": "$",
                    "time": f"{parts[12].strip()} {parts[6].strip()[:8]}",
                    "source": "新浪外盘期货",
                })
    return anchors


def fetch_macro_anchors(http_session) -> List[Dict[str, Any]]:
    """获取真实宏观定价锚：离岸人民币 (USD/CNH)、COMEX黄金、WTI原油。"""
    try:
        url = "https://hq.sinajs.cn/list=fx_susdcnh,hf_GC,hf_CL"
        resp = http_session.get(url, headers={"Referer": "https://finance.sina.com.cn/"}, timeout=3.5)
        if resp.status_code == 200:
            lines = resp.content.decode("gbk", errors="ignore").splitlines()
            return parse_macro_anchor_lines(lines)
    except Exception as e:
        logger.debug(f"宏观定价锚获取异常: {e}")
    return []

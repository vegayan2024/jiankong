# -*- coding: utf-8 -*-
"""
自选股、指数与ETF即时监控系统 - Web 服务端 (FastAPI + WebSocket)
=============================================================
位于: c:\\ai\\antigravity\\jiankong\\scripts\\web_server.py
"""

import os
import re
import sys
import time
import json
import asyncio
import logging
import threading
import urllib.request
from collections import OrderedDict
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Any, Set, Tuple
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"

import uvicorn
import mimetypes
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response, FileResponse, HTMLResponse
from pydantic import BaseModel

# Fix Windows Registry MIME type issue where .css is registered as application/x-css
mimetypes.init()
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/html", ".html")

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("JiankongServer")

JIANKONG_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(JIANKONG_DIR))
sys.path.insert(0, str(JIANKONG_DIR / "scripts"))

from scripts.watchlist_manager import WatchlistManager, normalize_stock_code, fetch_online_stock_name_and_price, SPECIAL_INDICES
from scripts.cninfo_client import cninfo_client
from scripts.aihot_engine import aihot_engine
from scripts.macro_compass import macro_compass
from scripts.alert_engine import alert_engine
from scripts.market_session import get_market_session, is_trading_day
from scripts.push_notifier import push_notifier
from scripts.health_monitor import health_monitor
from scripts.quote_provider import fetch_chunk_with_failover, fetch_minute_data, fetch_macro_anchors, tencent_breaker
from scripts.tech_signals import tech_signals
from scripts.models import (
    StockQuoteResponse,
    WatchlistItemCreate,
    WatchlistItemUpdate,
    AlertItemResponse,
    AnnouncementItemResponse,
    NewsItemResponse,
    TickBroadcastMessage,
    StandardApiResponse,
)

# ==============================================================================
# 高性能全局 HTTP 连接池与并发执行器 (大幅降低 TCP 握手开销与 I/O 阻塞)
# ==============================================================================
http_session = requests.Session()
adapter = HTTPAdapter(
    pool_connections=16,
    pool_maxsize=32,
    max_retries=Retry(total=2, backoff_factor=0.1, status_forcelist=[500, 502, 503, 504])
)
http_session.mount("http://", adapter)
http_session.mount("https://", adapter)
http_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Connection": "keep-alive"
})

# 行情抓取多线程并发池 (实测提速 4x)
quote_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="quote_worker")
# 消息推送专用线程池 (防止外部 Webhook/HTTP 推送阻塞行情循环)
push_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push_worker")

watchlist_manager = WatchlistManager(filepath=JIANKONG_DIR / "watchlist.json")
WEB_DIR = JIANKONG_DIR / "web"


def _build_alert_attribution(code: str, name: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    """构建异动预警的量价特征与关联事件归因 (公告/快讯)。"""
    vp_parts = []
    if metrics.get("volume_ratio") is not None:
        vp_parts.append(f"量比 {metrics['volume_ratio']:.2f}")
    if metrics.get("turnover_rate") is not None:
        vp_parts.append(f"换手 {metrics['turnover_rate']:.2f}%")
    if metrics.get("amplitude") is not None:
        vp_parts.append(f"振幅 {metrics['amplitude']:.2f}%")

    event_hit = None
    bare = code.split(".")[0]
    for ann in recent_announcements[:40]:
        if ann.get("code") == code or (name and name in str(ann.get("name", ""))):
            event_hit = f"[公告] {ann.get('title', '')[:48]}"
            break
    if not event_hit:
        for nw in recent_news[:60]:
            text_blob = f"{nw.get('title', '')} {nw.get('content', '')}"
            if (name and name in text_blob) or (bare and bare in text_blob):
                event_hit = f"[快讯] {nw.get('title', '')[:48]}"
                break

    summary_parts = []
    if vp_parts:
        summary_parts.append(" | ".join(vp_parts))
    if event_hit:
        summary_parts.append(event_hit)
    return {
        "volume_price": " | ".join(vp_parts) if vp_parts else None,
        "event": event_hit,
        "summary": " · ".join(summary_parts) if summary_parts else None,
    }


def dispatch_alert_push(al: dict):
    """异步向微信 PushPlus 等通道推送异动警报"""
    try:
        title = f"【异动预警】{al['name']} ({al['code']})"
        attr_line = f"\n• 量价与归因: {al['attribution']['summary']}" if (al.get("attribution") and al["attribution"].get("summary")) else ""
        content = (
            f"• 最新现价: {al['price']} 元 (今日涨跌: {al['pct_change']:+.2f}%)\n"
            f"• 触发条件: {al['message']}\n"
            f"• 监控分组: {al.get('group', '自选')}{attr_line}"
        )
        push_notifier.send(
            title=title,
            content=content,
            level=al.get("level", "ALERT"),
            stock_code=al.get("code"),
            event_type=al.get("type", "PRICE_ALERT")
        )
        health_monitor.record_success("push_dispatch", meta={"last_event": "alert", "code": al.get("code")})
    except Exception as e:
        health_monitor.record_error("push_dispatch", f"alert({al.get('code')}): {e}")
        logger.warning(f"推送异动预警异常 ({al.get('code')}): {e}")


def dispatch_announcement_push(ann: dict):
    """异步向微信 PushPlus 等通道推送巨潮法定信披"""
    try:
        title = f"【巨潮信披】{ann['name']} ({ann['code']})"
        content = (
            f"• 公司标的: {ann['name']} ({ann['code']})\n"
            f"• 公告标题: {ann['title']}\n"
            f"• 披露时间: {ann.get('time', '')}\n"
            f"• 官方来源: 巨潮资讯网 (CNINFO)"
        )
        level = "URGENT" if any(w in ann.get("title", "") for w in ["预告", "快报", "分红", "重组", "立案", "减持", "回购", "重大合同"]) else "INFO"
        push_notifier.send(
            title=title,
            content=content,
            level=level,
            stock_code=ann.get("code"),
            event_type="ANNOUNCEMENT",
            url=ann.get("url") or None
        )
        health_monitor.record_success("push_dispatch", meta={"last_event": "announcement", "code": ann.get("code")})
    except Exception as e:
        health_monitor.record_error("push_dispatch", f"announcement({ann.get('code')}): {e}")
        logger.warning(f"推送巨潮公告异常 ({ann.get('code')}): {e}")


class BoundedIdSet:
    """基于 OrderedDict 实现的严格 FIFO 有序去重集合，容量超限时自动淘汰最老 ID，保证 O(1) 查找且避免截断闪烁。"""
    def __init__(self, maxlen: int = 4000):
        self.maxlen = maxlen
        self._data: OrderedDict[str, None] = OrderedDict()

    def add(self, item: str):
        if not item:
            return
        if item in self._data:
            return  # 严格 FIFO：已存在则保持原入队时序不变，绝不 move_to_end (避免退化为 LRU)
        self._data[item] = None
        if len(self._data) > self.maxlen:
            self._data.popitem(last=False)  # 严格按 FIFO 淘汰最早进入的 ID，杜绝批量清空导致旧闻复发

    def __contains__(self, item: str) -> bool:
        return item in self._data

    def __len__(self) -> int:
        return len(self._data)


cached_quotes: Dict[str, Dict[str, Any]] = {}
recent_alerts: List[Dict[str, Any]] = []
recent_announcements: List[Dict[str, Any]] = []
recent_news: List[Dict[str, Any]] = []
seen_announcement_ids: BoundedIdSet = BoundedIdSet(4000)
seen_news_ids: BoundedIdSet = BoundedIdSet(5000)


class ConnectionManager:
    """遵循 fastapi-templates 规范的高可用 WebSocket 连接管理器"""
    def __init__(self):
        self.connections: Dict[WebSocket, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        now = time.time()
        async with self._lock:
            self.connections[websocket] = {
                "connected_at": now,
                "last_active": now,
                "client": getattr(websocket, "client", None),
            }
        logger.info(f"WebSocket 客户端上线，当前存活连接数: {len(self.connections)}")

    async def disconnect(self, websocket: WebSocket):
        async with self._lock:
            if websocket in self.connections:
                del self.connections[websocket]
        try:
            await websocket.close()
        except Exception:
            pass
        logger.info(f"WebSocket 客户端下线，当前存活连接数: {len(self.connections)}")

    async def record_heartbeat(self, websocket: WebSocket):
        async with self._lock:
            if websocket in self.connections:
                self.connections[websocket]["last_active"] = time.time()

    async def broadcast(self, message: Dict[str, Any]):
        """异步并发安全广播，自动剔除断开或超时的死连接"""
        async with self._lock:
            targets = list(self.connections.keys())

        if not targets:
            return

        dead_connections = []
        for connection in targets:
            try:
                await connection.send_json(message)
            except Exception:
                dead_connections.append(connection)

        if dead_connections:
            async with self._lock:
                for dead in dead_connections:
                    if dead in self.connections:
                        del self.connections[dead]
                    try:
                        await dead.close()
                    except Exception:
                        pass
            logger.info(f"清理失效 WebSocket 连接 {len(dead_connections)} 个，剩余: {len(self.connections)}")

    async def clean_stale_connections(self, max_idle_seconds: float = 60.0):
        """定期清理超时的无响应僵尸连接"""
        now = time.time()
        stale = []
        async with self._lock:
            for ws, meta in self.connections.items():
                if now - meta.get("last_active", now) > max_idle_seconds:
                    stale.append(ws)

        if stale:
            for ws in stale:
                await self.disconnect(ws)
            logger.info(f"清理超时僵尸连接 {len(stale)} 个")

ws_manager = ConnectionManager()


def _fetch_single_chunk(chunk_items: List[Dict[str, Any]], now_ts: float, now_str: str, today_str: str, full_datetime_str: str):
    """单个切片工作协程：并发拉取 60~70 只标的，耗时约 150~200ms"""
    symbols_map = {}
    for s in chunk_items:
        code = s["code"]
        if code in SPECIAL_INDICES:
            t_sym = SPECIAL_INDICES[code]["tencent"]
        elif s.get("asset_type") == "index" and code.startswith("HSI"):
            t_sym = "hkHSI"
        elif s.get("asset_type") == "index" and code.startswith("HSTECH"):
            t_sym = "hkHSTECH"
        else:
            t_sym = f"{s['market'].lower()}{s['symbol']}"
        symbols_map[t_sym] = s

    chunk_quotes = {}
    chunk_alerts = []

    try:
        parsed_map, used_source = fetch_chunk_with_failover(
            http_session, symbols_map, today_str, now_str, full_datetime_str
        )
        for code, qdata in parsed_map.items():
            cfg = qdata["cfg"]
            asset_type = cfg.get("asset_type", "stock")
            name = qdata["name"]
            price = qdata["price"]
            prev_close = qdata["prev_close"]
            pct_change = qdata["pct_change"]
            high_p = qdata["high"]
            low_p = qdata["low"]
            volume = qdata["volume"]
            amount = qdata["amount"]
            turnover_rate = qdata.get("turnover_rate")
            amplitude = qdata.get("amplitude")
            volume_ratio = qdata.get("volume_ratio")

            threshold = cfg.get("alert_threshold_pct", 3.0)
            is_enabled = cfg.get("enabled", True)

            if is_enabled:
                metrics = {
                    "price": price, "pct_change": pct_change, "volume": volume,
                    "amount": amount, "high": high_p, "low": low_p, "prev_close": prev_close,
                }
                if turnover_rate is not None:
                    metrics["turnover_rate"] = turnover_rate
                if volume_ratio is not None:
                    metrics["volume_ratio"] = volume_ratio
                if amplitude is not None:
                    metrics["amplitude"] = amplitude

                code_upper = str(code).upper()
                market_val = str(cfg.get("market", "")).upper()
                if not market_val:
                    if code_upper.endswith(".HK") or (len(code_upper) == 5 and code_upper.isdigit()):
                        market_val = "HK"
                    elif code_upper.endswith(".SH"):
                        market_val = "SH"
                    elif code_upper.endswith(".SZ"):
                        market_val = "SZ"
                    elif code_upper.endswith(".BJ"):
                        market_val = "BJ"
                    else:
                        market_val = "SH"

                cur_sess = get_market_session()
                is_stock_trading = cur_sess.get("hk", {}).get("is_trading", False) if market_val == "HK" else cur_sess.get("cn", {}).get("is_trading", False)
                alert_core = alert_engine.evaluate_and_gate(cfg, metrics, now_ts=now_ts, is_trading=is_stock_trading)
                if alert_core:
                    matched_txt = "；".join(alert_core.get("matched_conditions", []))
                    attribution = _build_alert_attribution(code, name, metrics)
                    chunk_alerts.append({
                        "id": alert_core["id"],
                        "time": full_datetime_str,
                        "date": today_str,
                        "time_short": now_str,
                        "code": code,
                        "name": name,
                        "asset_type": asset_type,
                        "type": alert_core["type"],
                        "level": alert_core["level"],
                        "message": f"{name} 触发{alert_core['rule']}预警：{matched_txt}",
                        "price": price,
                        "pct_change": pct_change,
                        "group": cfg.get("group", "自选"),
                        "matched_conditions": alert_core.get("matched_conditions", []),
                        "attribution": attribution,
                    })

            cost_price = cfg.get("cost_price")
            shares = cfg.get("shares")
            pnl_pct = round((price - cost_price) / cost_price * 100.0, 2) if (cost_price and cost_price > 0) else None
            pnl_amount = round((price - cost_price) * shares, 2) if (cost_price and cost_price > 0 and shares and shares > 0) else None
            tech_m = tech_signals.compute_tech_metrics(code, price)

            chunk_quotes[code] = {
                "code": code,
                "symbol": cfg["symbol"],
                "market": cfg["market"],
                "name": name,
                "group": cfg.get("group", "自选"),
                "asset_type": asset_type,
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
                "orderbook": qdata.get("orderbook"),
                "threshold": threshold,
                "enabled": is_enabled,
                "cost_price": cost_price,
                "shares": shares,
                "note": cfg.get("note", ""),
                "prev_group": cfg.get("prev_group"),
                "pnl_pct": pnl_pct,
                "pnl_amount": pnl_amount,
                "ma20_bias_pct": tech_m.get("ma20_bias_pct"),
                "drawdown_1y_pct": tech_m.get("drawdown_1y_pct"),
                "volatility_20d_pct": tech_m.get("volatility_20d_pct"),
                "quote_source": used_source,
                "update_time": qdata["update_time"],
                "update_datetime": qdata["update_datetime"],
                "update_date": qdata["update_date"],
                "fetched_at": full_datetime_str,
            }
    except Exception as e:
        logger.warning(f"并发块行情拉取异常: {e}")

    return chunk_quotes, chunk_alerts


def fetch_batch_quotes():
    """并发批量获取股票、指数、ETF 最新行情 (多线程 Keep-Alive 会话池)"""
    global cached_quotes
    items = watchlist_manager.snapshot_items()
    if not items:
        return

    t0 = time.monotonic()
    chunk_size = 65
    chunks = [items[i:i + chunk_size] for i in range(0, len(items), chunk_size)]
    now_ts = time.time()
    now_str = datetime.now().strftime("%H:%M:%S")
    today_str = datetime.now().strftime("%Y-%m-%d")
    full_datetime_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    futures = [
        quote_executor.submit(_fetch_single_chunk, chk, now_ts, now_str, today_str, full_datetime_str)
        for chk in chunks
    ]

    fetched_count = 0
    chunk_errors = []
    for f in futures:
        try:
            chunk_q, chunk_a = f.result(timeout=4.0)
            cached_quotes.update(chunk_q)
            fetched_count += len(chunk_q)
            for al in chunk_a:
                if not any(a["id"] == al["id"] for a in recent_alerts[:25]):
                    recent_alerts.insert(0, al)
                    push_executor.submit(dispatch_alert_push, al)
        except Exception as e:
            chunk_errors.append(f"{type(e).__name__}: {e}")
            logger.warning(f"获取并发结果异常: {type(e).__name__}: {e}")

    elapsed_ms = (time.monotonic() - t0) * 1000.0
    if fetched_count > 0:
        health_monitor.record_success(
            "tencent_quotes",
            latency_ms=elapsed_ms,
            meta={"fetched": fetched_count, "total": len(items), "chunk_errors": len(chunk_errors)},
        )
    elif chunk_errors:
        health_monitor.record_error("tencent_quotes", "; ".join(chunk_errors[:2]), latency_ms=elapsed_ms)

    if len(recent_alerts) > 100:
        del recent_alerts[100:]


def fetch_cninfo_announcements_sync():
    """抓取巨潮资讯今日法定披露 (HTTPS + 多页增量扫描 + BoundedIdSet FIFO 防重复)"""
    global recent_announcements, seen_announcement_ids
    t0 = time.monotonic()
    today_str = datetime.today().strftime("%Y-%m-%d")
    now_str = datetime.now().strftime("%H:%M:%S")
    active_stocks = {s["symbol"]: s for s in watchlist_manager.snapshot_items() if s.get("asset_type") == "stock"}

    total_scanned = 0
    matched_new = 0
    errors = []

    for col, plate in [("szse", "sz"), ("sse", "sh"), ("bj", "bj")]:
        # 财报季/盘后公告高峰期，每所拉取最多 3 页 × 50 条 (150 条)，遇已知旧公告即提前终止
        for page_num in range(1, 4):
            try:
                query_data = {
                    "pageNum": page_num, "pageSize": 50, "tabName": "fulltext",
                    "column": col, "plate": plate, "seDate": f"{today_str}~{today_str}"
                }
                resp = cninfo_client.session.post(
                    "https://www.cninfo.com.cn/new/hisAnnouncement/query",
                    data=query_data, timeout=6
                )
                if resp.status_code != 200:
                    errors.append(f"{col}:HTTP {resp.status_code}")
                    break
                payload = resp.json()
                ann_list = payload.get("announcements", []) or []
                if not ann_list:
                    break
                total_scanned += len(ann_list)
                page_new_ids = 0

                for ann in ann_list:
                    ann_id = str(ann.get("announcementId", ""))
                    if not ann_id or ann_id in seen_announcement_ids:
                        continue
                    seen_announcement_ids.add(ann_id)
                    page_new_ids += 1

                    sec_code = str(ann.get("secCode", ""))
                    if sec_code in active_stocks:
                        stock = active_stocks[sec_code]
                        title = ann.get("announcementTitle", "")
                        adjunct = ann.get("adjunctUrl", "")
                        full_url = f"https://static.cninfo.com.cn/{adjunct}" if adjunct else ""
                        raw_pub = ann.get("announcementTime", "")
                        if isinstance(raw_pub, (int, float)) or (isinstance(raw_pub, str) and str(raw_pub).isdigit()):
                            formatted_pub_time = datetime.fromtimestamp(int(raw_pub) / 1000).strftime("%Y-%m-%d %H:%M:%S")
                        elif isinstance(raw_pub, str) and len(raw_pub) <= 8 and ":" in raw_pub:
                            formatted_pub_time = f"{today_str} {raw_pub}"
                        elif isinstance(raw_pub, str) and raw_pub:
                            formatted_pub_time = raw_pub
                        else:
                            formatted_pub_time = f"{today_str} {now_str}"

                        risk_kws = ("减持", "问询函", "关注函", "警示函", "处罚", "亏损", "退市", "诉讼", "冻结", "违约", "质押")
                        cat_kws = ("回购", "增持", "预增", "扭亏", "中标", "签署", "重大合同", "分红", "获批", "专利")
                        sig_tag = "risk" if any(k in title for k in risk_kws) else ("catalyst" if any(k in title for k in cat_kws) else None)

                        ann_entry = {
                            "id": ann_id,
                            "time": formatted_pub_time,
                            "date": formatted_pub_time.split(" ")[0] if " " in formatted_pub_time else today_str,
                            "code": stock["code"],
                            "name": stock["name"],
                            "title": title,
                            "url": full_url,
                            "signal_tag": sig_tag,
                            "source": "巨潮资讯 (CNINFO)"
                        }
                        recent_announcements.insert(0, ann_entry)
                        matched_new += 1
                        push_executor.submit(dispatch_announcement_push, ann_entry)
                        if len(recent_announcements) > 80:
                            recent_announcements.pop()

                # 本页未满或已全部命中历史已见 ID，无需继续翻页
                if len(ann_list) < 50 or page_new_ids == 0 or not payload.get("hasMore", False):
                    break
            except Exception as e:
                errors.append(f"{col}:p{page_num}:{e}")
                logger.debug(f"巨潮信披抓取偶发跳过 ({col} p{page_num}): {e}")
                break

    elapsed_ms = (time.monotonic() - t0) * 1000.0
    if errors and total_scanned == 0:
        health_monitor.record_error("cninfo_announcements", "; ".join(errors[:2]), latency_ms=elapsed_ms)
    else:
        health_monitor.record_success(
            "cninfo_announcements",
            latency_ms=elapsed_ms,
            meta={"scanned": total_scanned, "matched_new": matched_new},
        )


def get_watchlist_kw_map():
    """构建用于 7x24 电报匹配的关键词词典"""
    kw_map = {}
    for s in watchlist_manager.snapshot_items():
        name = s.get("name", "")
        sym = s.get("symbol", "")
        if name and len(name) >= 2:
            kw_map[name] = s
        if sym and len(sym) >= 4:
            kw_map[sym] = s
        if name == "贵州茅台": kw_map["茅台"] = s
        elif name == "腾讯控股": kw_map["腾讯"] = s
        elif name == "宁德时代": kw_map["宁德"] = s
        elif name == "中国神华": kw_map["神华"] = s
        elif name == "海螺水泥": kw_map["海螺"] = s
        elif name == "紫金矿业": kw_map["紫金"] = s
        elif name == "万华化学": kw_map["万华"] = s
        elif name == "恒生指数": kw_map["恒指"] = s
        elif name == "恒生科技指数": kw_map["恒生科技"] = s
        elif name == "创业板指": kw_map["创业板"] = s
        elif name == "上证指数": kw_map["沪指"] = s; kw_map["上证综指"] = s
        elif name == "科创50": kw_map["科创板50"] = s
    return kw_map


def deduce_news_intelligence(text: str, matched_stocks: list) -> tuple:
    """轻量规则推理电报新闻影响度评级 (1~5星) 与产业链传导路径 (Chain Path)"""
    stars = 2
    chain = ""
    # 5星：顶层政策、央行、国常会、特大系统性事件
    if any(k in text for k in ["央行", "降准", "降息", "政治局", "国务院", "印花税", "特别国债", "中央汇金", "证监会发布"]):
        stars = 5
    elif len(matched_stocks) > 0 or any(k in text for k in ["突破", "暴涨", "涨停", "大涨", "历史新高", "业绩超预期", "重组", "芯片", "算力", "光模块", "机器人", "低空经济"]):
        stars = 4
    elif any(k in text for k in ["发改委", "工信部", "财政部", "商务部", "美联储", "CPI", "PPI"]):
        stars = 3

    # 产业链传导路径推理
    if any(k in text for k in ["光模块", "CPO", "800G", "1.6T", "光芯片"]):
        chain = "光芯片/激光器 ➔ CPO封装 ➔ 算力服务器 ➔ 云厂商"
    elif any(k in text for k in ["机器人", "灵巧手", "减速器", "丝杠", "人形机器人"]):
        chain = "滚珠丝杠/减速器 ➔ 力控传感器/灵巧手 ➔ 人形整机"
    elif any(k in text for k in ["低空经济", "eVTOL", "飞行汽车", "通航"]):
        chain = "航空碳纤维 ➔ 飞控航电/动力电池 ➔ eVTOL整机"
    elif any(k in text for k in ["固态电池", "硫化物", "氧化物", "锂金属", "半固态"]):
        chain = "固态电解质 ➔ 硅碳负极 ➔ 高镍正极 ➔ 固态电池装车"
    elif any(k in text for k in ["半导体", "先进封装", "CoWoS", "光刻机", "EDA"]):
        chain = "EDA/光刻胶 ➔ 晶圆代工 ➔ 先进封装(CoWoS) ➔ 算力芯片"
    elif any(k in text for k in ["储能", "逆变器", "虚拟电厂", "电网"]):
        chain = "储能电芯 ➔ PCS逆变器 ➔ 工商业储能 ➔ 智能微电网"
    elif any(k in text for k in ["煤炭", "火电", "绿电", "特高压"]):
        chain = "煤炭长协 ➔ 坑口火电 ➔ 特高压消纳 ➔ 绿电交易"

    return stars, chain


def fetch_flash_news_sync():
    """抓取全网 7x24 财经电报流 (复用 HTTP Keep-Alive 连接池，使用 BoundedIdSet FIFO 防重复)"""
    global recent_news, seen_news_ids
    try:
        kw_map = get_watchlist_kw_map()
        url = "https://zhibo.sina.com.cn/api/zhibo/feed?zhibo_id=152&page=1&page_size=80"

        resp = http_session.get(url, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            feed_list = data.get("result", {}).get("data", {}).get("feed", {}).get("list", [])
            
            new_items = []
            for item in feed_list:
                news_id = str(item.get("id", ""))
                if not news_id or news_id in seen_news_ids:
                    continue
                seen_news_ids.add(news_id)

                raw_text = item.get("rich_text", "") or item.get("text", "")
                clean_text = re.sub(r"<[^>]+>", "", raw_text).strip()
                if not clean_text:
                    continue
                
                create_time = item.get("create_time", "")
                time_part = create_time.split(" ")[-1] if " " in create_time else create_time

                # 提取标题与正文 (如 【高盛：...】)
                title = ""
                m = re.match(r"【(.*?)】", clean_text)
                if m:
                    title = m.group(1)
                    body = clean_text[m.end():].strip()
                else:
                    body = clean_text

                # 匹配监控池中的标的
                matched_list = []
                seen_codes = set()
                for kw, s in kw_map.items():
                    if kw in clean_text:
                        code = s["code"]
                        if code not in seen_codes:
                            seen_codes.add(code)
                            matched_list.append({
                                "code": code,
                                "name": s["name"],
                                "group": s.get("group", "自选"),
                                "asset_type": s.get("asset_type", "stock")
                            })

                stars, chain = deduce_news_intelligence(clean_text, matched_list)

                new_items.append({
                    "id": news_id,
                    "time": create_time,
                    "time_short": time_part,
                    "datetime": create_time,
                    "date": create_time.split(" ")[0] if " " in create_time else "",
                    "title": title,
                    "content": clean_text,
                    "body": body or clean_text,
                    "is_hit": len(matched_list) > 0,
                    "matched_stocks": matched_list,
                    "impact_stars": stars,
                    "chain_path": chain,
                    "docurl": item.get("docurl", "")
                })

            if new_items:
                for nit in reversed(new_items):
                    recent_news.insert(0, nit)
                while len(recent_news) > 150:
                    recent_news.pop()
                hit_c = sum(1 for n in recent_news if n.get("is_hit"))
                logger.info(f"⚡ 7x24快讯已更新: 现存 {len(recent_news)} 条，自选命中 {hit_c} 条 (新增 {len(new_items)} 条)")
    except Exception as e:
        logger.warning(f"7x24快讯拉取异常: {e}")


async def background_polling_loop():
    logger.info("📡 启动 jiankong 后台高频行情与信披监听协程...")
    loop_count = 0
    while True:
        try:
            await asyncio.to_thread(fetch_batch_quotes)
            
            # 7x24 快讯每 15 秒更新一次
            if loop_count % 5 == 0:
                await asyncio.to_thread(fetch_flash_news_sync)

            # 巨潮信披每 30 秒更新一次
            if loop_count % 10 == 0:
                await asyncio.to_thread(fetch_cninfo_announcements_sync)

            # AIHOT 行业情报与日报每 3 分钟 (60 次循环) 全域增量扫描一次
            if loop_count > 0 and loop_count % 60 == 0:
                asyncio.create_task(asyncio.to_thread(aihot_engine.refresh))

            # 每 60 秒 (20 次循环) 定期清理超时僵尸 WebSocket 连接
            if loop_count > 0 and loop_count % 20 == 0:
                await ws_manager.clean_stale_connections(max_idle_seconds=60.0)

            now_dt = datetime.now()
            # 交易日 10:00 风格题材时效指标自动刷新 (幂等，每日至多一次)
            if _should_run_theme_auto_refresh(now_dt):
                asyncio.create_task(asyncio.to_thread(_run_theme_auto_refresh_job))
            # 联动宏观与风格罗盘动量微调 (每15秒同步一次真实宏观定价锚)
            if loop_count % 5 == 0:
                anchors = await asyncio.to_thread(fetch_macro_anchors, http_session)
                macro_compass.update_macro_anchors(anchors)
            macro_compass.update_from_quotes(cached_quotes)
            all_quotes_list = list(cached_quotes.values())
            up_c = sum(1 for q in all_quotes_list if q.get("pct_change", 0) > 0)
            down_c = sum(1 for q in all_quotes_list if q.get("pct_change", 0) < 0)
            flat_c = sum(1 for q in all_quotes_list if q.get("pct_change", 0) == 0)
            stats_payload = {
                "total": len(all_quotes_list),
                "up": up_c,
                "down": down_c,
                "flat": flat_c,
                "alerts": len(recent_alerts)
            }

            await ws_manager.broadcast({
                "type": "TICK",
                "timestamp": now_dt.strftime("%H:%M:%S"),
                "datetime": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "date": now_dt.strftime("%Y-%m-%d"),
                "quotes_count": len(cached_quotes),
                "alerts_count": len(recent_alerts),
                "news_count": len(recent_news),
                "news_hit_count": sum(1 for n in recent_news if n.get("is_hit")),
                "macro_compass": macro_compass.get_full_status(),
                "market_session": get_market_session(now_dt),
                "quotes": all_quotes_list,
                "stats": stats_payload,
                "alerts": recent_alerts[:20]
            })

            loop_count += 1
            await asyncio.sleep(3)
        except Exception as e:
            logger.error(f"轮询异常: {e}")
            await asyncio.sleep(3)


# ==============================================================================
# FastAPI 现代异步生命周期管理器 (彻底消除 @app.on_event 弃用告警与资源残留)
# ==============================================================================
@asynccontextmanager
async def lifespan(app_inst: FastAPI):
    logger.info("🚀 正在预热行情、7x24快讯与巨潮信披数据...")
    asyncio.create_task(asyncio.to_thread(tech_signals.warm_up))
    await asyncio.to_thread(fetch_batch_quotes)
    anchors = await asyncio.to_thread(fetch_macro_anchors, http_session)
    macro_compass.update_macro_anchors(anchors)
    await asyncio.to_thread(fetch_flash_news_sync)
    await asyncio.to_thread(fetch_cninfo_announcements_sync)
    # 异步预热 AIHOT 行业情报引擎 (不阻塞主服务启动)
    asyncio.create_task(asyncio.to_thread(aihot_engine.refresh))
    polling_task = asyncio.create_task(background_polling_loop())
    yield
    polling_task.cancel()
    push_executor.shutdown(wait=False)
    quote_executor.shutdown(wait=False)
    http_session.close()


app = FastAPI(title="A股/港股全资产实时监控终端 (含指数与ETF)", version="2.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# REST API 接口
# ==============================================================================
FEATURE_FLAGS_FILE = JIANKONG_DIR / "feature_flags.json"

def get_feature_flags() -> Dict[str, Any]:
    default_flags = {
        "USE_KLINECHARTS": True,
        "ENABLE_GRIDSTACK": False,
        "ENABLE_SHADOW_CYQ": False,
        "ENABLE_EVENT_BUS": False,
        "ENABLE_LLM_INFERENCE": False,
        "USE_PERSPECTIVE_WASM": False
    }
    if FEATURE_FLAGS_FILE.exists():
        try:
            with open(FEATURE_FLAGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default_flags.update(data)
        except Exception as e:
            logger.warning(f"读取 feature_flags.json 异常: {e}")
    return default_flags


@app.get("/api/health")
async def get_system_health():
    """系统运行健康与数据源可观测性中心 (V2.3 阶段三)"""
    from scripts.stock_history_provider import CACHE_DIR as HIST_CACHE_DIR
    snap = health_monitor.get_snapshot(
        watchlist_total=len(watchlist_manager.snapshot_items()),
        quotes_cached=len(cached_quotes),
        ws_connections=len(ws_manager.connections),
        alerts_count=len(recent_alerts),
        announcements_count=len(recent_announcements),
        news_count=len(recent_news),
        kline_db_path=HIST_CACHE_DIR / "kline_cache.db",
        market_session=get_market_session(),
    )
    snap["quote_breaker"] = tencent_breaker.status()
    return snap


@app.get("/api/features")
async def get_features_endpoint():
    """获取系统当前生效的特性标志位 (Feature Flags)"""
    return {"status": "success", "data": get_feature_flags()}


def _enrich_sentiment_turnover(sentiment_data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """若东财两市成交额偶发缺失，用腾讯实时上证+深证成交额(万元->亿元)客观补齐。"""
    if not isinstance(sentiment_data, dict):
        return sentiment_data
    mb = sentiment_data.get("market_breadth")
    if isinstance(mb, dict) and mb.get("total_amount_yi") is None:
        sh_amt = (cached_quotes.get("000001.SH") or {}).get("amount")
        sz_amt = (cached_quotes.get("399001.SZ") or {}).get("amount")
        if sh_amt and sz_amt and sh_amt > 0 and sz_amt > 0:
            mb["total_amount_yi"] = round((float(sh_amt) + float(sz_amt)) / 10000.0, 2)
    return sentiment_data


@app.get("/api/sentiment/summary")
async def get_sentiment_summary_endpoint():
    """获取全市场短线情绪温度计、连板天梯与打板情绪"""
    try:
        from scripts.sentiment_engine import sentiment_engine
        res = await asyncio.to_thread(sentiment_engine.get_sentiment_summary)
        return _enrich_sentiment_turnover(res)
    except Exception as e:
        logger.error(f"获取短线情绪数据异常: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/overview")
async def get_overview(group: Optional[str] = None, market: Optional[str] = None,
                       asset_type: Optional[str] = None, search: Optional[str] = None,
                       only_hit_news: bool = False):
    """
    【高性能聚合接口】一次性返回 行情矩阵、预警、信披、7x24快讯、宏观指标 及 A股短线情绪周期
    替代客户端每 3 秒发起 4 个独立 HTTP 请求，降低 75% 网络请求数，极大提升响应速度与稳定性
    """
    result = list(cached_quotes.values())
    if asset_type and asset_type != "ALL":
        result = [q for q in result if q.get("asset_type") == asset_type.lower()]
    if group:
        result = [q for q in result if q.get("group") == group]
    if market and market != "ALL":
        result = [q for q in result if q.get("market") == market.upper()]
    if search:
        kw = search.strip().lower()
        result = [q for q in result if kw in q["code"].lower() or kw in q["name"].lower() or kw in q.get("group", "").lower()]

    up_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) > 0)
    down_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) < 0)
    flat_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) == 0)

    idx_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "index")
    etf_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "etf")
    stock_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "stock")

    now_dt = datetime.now()
    filtered_news = [n for n in recent_news if n.get("is_hit")] if only_hit_news else list(recent_news[:60])

    # 获取全市场短线情绪温度计与连板天梯
    sentiment_data = None
    try:
        from scripts.sentiment_engine import sentiment_engine
        sentiment_data = _enrich_sentiment_turnover(sentiment_engine.get_sentiment_summary())
    except Exception as e:
        logger.debug(f"聚合概览读取情绪数据跳过: {e}")

    return {
        "status": "success",
        "date": now_dt.strftime("%Y-%m-%d"),
        "time": now_dt.strftime("%H:%M:%S"),
        "updated_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "stats": {
            "total": len(cached_quotes),
            "up_count": up_count,
            "down_count": down_count,
            "flat_count": flat_count,
            "index_count": idx_count,
            "etf_count": etf_count,
            "stock_count": stock_count,
            "alerts_count": len(recent_alerts),
            "announcements_count": len(recent_announcements),
            "news_count": len(recent_news),
            "news_hit_count": sum(1 for n in recent_news if n.get("is_hit"))
        },
        "sentiment": sentiment_data,
        "quotes": result,
        "alerts": recent_alerts[:40],
        "announcements": recent_announcements[:30],
        "news": filtered_news
    }
# ==========================================
@app.get("/api/quotes")
async def get_quotes(group: Optional[str] = None, market: Optional[str] = None,
                     asset_type: Optional[str] = None, search: Optional[str] = None):
    result = list(cached_quotes.values())
    if asset_type and asset_type != "ALL":
        result = [q for q in result if q.get("asset_type") == asset_type.lower()]
    if group:
        result = [q for q in result if q.get("group") == group]
    if market and market != "ALL":
        result = [q for q in result if q.get("market") == market.upper()]
    if search:
        kw = search.strip().lower()
        result = [q for q in result if kw in q["code"].lower() or kw in q["name"].lower() or kw in q.get("group", "").lower()]

    up_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) > 0)
    down_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) < 0)
    flat_count = sum(1 for q in cached_quotes.values() if q.get("pct_change", 0) == 0)

    idx_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "index")
    etf_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "etf")
    stock_count = sum(1 for q in cached_quotes.values() if q.get("asset_type") == "stock")

    now_dt = datetime.now()
    return {
        "status": "success",
        "date": now_dt.strftime("%Y-%m-%d"),
        "time": now_dt.strftime("%H:%M:%S"),
        "updated_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(cached_quotes),
        "index_count": idx_count,
        "etf_count": etf_count,
        "stock_count": stock_count,
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "data": result
    }


@app.get("/api/alerts")
async def get_alerts():
    return {"status": "success", "data": recent_alerts}


@app.get("/api/announcements")
async def get_announcements():
    return {"status": "success", "data": recent_announcements}


@app.get("/api/news")
async def get_news(only_hit: bool = False, search: Optional[str] = None):
    res = list(recent_news)
    hit_count = sum(1 for n in res if n.get("is_hit"))
    if only_hit:
        res = [n for n in res if n.get("is_hit")]
    if search:
        kw = search.strip().lower()
        res = [n for n in res if kw in n["content"].lower() or kw in (n.get("title") or "").lower()]
    return {
        "status": "success",
        "total": len(recent_news),
        "hit_count": hit_count,
        "returned": len(res),
        "data": res
    }


@app.post("/api/news/refresh")
async def refresh_news_endpoint():
    await asyncio.to_thread(fetch_flash_news_sync)
    hit_c = sum(1 for n in recent_news if n.get("is_hit"))
    return {
        "status": "success",
        "total": len(recent_news),
        "hit_count": hit_c,
        "data": recent_news
    }


# ==============================================================================
# AIHOT 行业信息与情报聚合接口 (融合 KKKKhazix/AIHOT 体系)
# ==============================================================================
@app.get("/api/industry/news")
async def get_industry_news(category: Optional[str] = None, min_score: float = 0.0, limit: int = 60):
    items = await asyncio.to_thread(aihot_engine.get_news, category, min_score)
    return {
        "status": "success",
        "total": len(items),
        "category": category or "ALL",
        "min_score": min_score,
        "data": items[:limit]
    }


@app.get("/api/industry/daily")
async def get_industry_daily():
    daily = await asyncio.to_thread(aihot_engine.get_daily)
    return {
        "status": "success",
        "data": daily
    }


@app.get("/api/industry/sources")
async def get_industry_sources():
    sources = aihot_engine.get_sources_meta()
    return {
        "status": "success",
        "total": len(sources),
        "data": sources
    }


@app.post("/api/industry/refresh")
async def refresh_industry_intel():
    try:
        result = await asyncio.to_thread(aihot_engine.refresh)
        return {
            "status": result.get("status", "success"),
            "message": result.get("message", "全域权威信源扫描完成"),
            "data": result
        }
    except Exception as e:
        logger.error(f"行业情报刷新异常: {e}", exc_info=True)
        return {
            "status": "error",
            "message": f"全域扫描执行失败: {str(e)}",
            "data": None
        }


# ==============================================================================
# 同花顺问财热点：hithink-industry-query skill 内化数据端口 (scripts/iwencai_provider.py)
# 最近3个交易日概念板块热度排行前15 —— 全部字段为问财开放平台真实返回, 禁止静态顶替
# ==============================================================================


# --- 交易日 10:00 定时自动刷新 (幂等：每交易日至多一次；服务重启后依据数据新鲜度补跑) ---
_themes_auto_refresh_date: Optional[str] = None


def _themes_last_update_date() -> Optional[str]:
    """读取问财热度排行缓存的计算日期 (YYYY-MM-DD)，失败返回 None"""
    try:
        from scripts.iwencai_provider import load_ranking_cache
        cache = load_ranking_cache()
        if cache and cache.get("generated_at"):
            return str(cache["generated_at"])[:10]
    except Exception:
        pass
    return None


def _should_run_theme_auto_refresh(now_dt: datetime) -> bool:
    """交易日 10:00(含)后触发一次题材时效指标刷新；当日已刷新则跳过"""
    global _themes_auto_refresh_date
    today = now_dt.strftime("%Y-%m-%d")
    if _themes_auto_refresh_date == today:
        return False
    if now_dt.strftime("%H:%M") < "10:00":
        return False
    if not is_trading_day(now_dt.date()):
        return False
    if _themes_last_update_date() == today:
        # 服务重启场景：当日数据已新鲜，标记后跳过，避免重复刷新
        _themes_auto_refresh_date = today
        return False
    _themes_auto_refresh_date = today
    return True


def _run_theme_auto_refresh_job():
    """定时刷新任务体：重算问财最近3个交易日热度排行前15 + 补拉批量行情"""
    logger.info("⏰ 交易日定时触发：问财热点 TOP15 热度排行自动刷新 (问财开放平台真实数据)...")
    try:
        from scripts.iwencai_provider import fetch_hot_ranking_top15
        res = fetch_hot_ranking_top15()
        top1 = res["items"][0]["name"] if res.get("items") else "--"
        logger.info(
            f"✅ 问财热点定时刷新完成: window={res['window']['label']} "
            f"universe={res.get('total_universe')} top1={top1}"
        )
    except Exception as e:
        # 真实性纪律：失败如实记录并留待显式提示，绝不以旧数据/静态内容顶替
        logger.error(f"问财热点定时刷新失败(不降级、不伪造): {e}", exc_info=True)
    try:
        fetch_batch_quotes()
    except Exception as e:
        logger.warning(f"定时刷新后批量行情补拉失败: {e}")


@app.get("/api/themes/summary")
async def get_themes_summary():
    """问财热点：最近3个交易日概念板块热度排行前15 (hithink-industry-query 内化端口缓存)"""
    try:
        from scripts.iwencai_provider import load_ranking_cache
        cache = load_ranking_cache()
    except Exception as e:
        return {
            "status": "error",
            "message": f"读取问财热度排行缓存失败: {e}",
            "data": None
        }
    if not cache or not cache.get("items"):
        # 无缓存 = 动态数据未就绪：显式告知，禁止用静态内容顶替
        return {
            "status": "error",
            "message": (
                "问财热度排行尚未计算：请点击「🔄 刷新指标」实时计算最近3个交易日排行前15，"
                "或等待交易日 10:00 自动计算。不提供静态替代数据。"
            ),
            "data": None
        }
    return {"status": "success", "total": len(cache["items"]), "data": cache}


@app.post("/api/themes/refresh")
async def refresh_themes_summary():
    """「刷新指标」：实时计算最近3个交易日概念板块热度排行前15 (问财开放平台真实数据)"""
    try:
        from scripts.iwencai_provider import fetch_hot_ranking_top15
        res = await asyncio.to_thread(fetch_hot_ranking_top15)
        # 刷新完成后触发一次批量行情拉取(失败不影响排行结果)
        try:
            await asyncio.to_thread(fetch_batch_quotes)
        except Exception as e:
            logger.warning(f"刷新后批量行情补拉失败: {e}")
        return {
            "status": "success",
            "message": (
                f"已计算 {res['window']['label']} 热度排行前15 "
                f"(问财原生 {res.get('heat_field', '板块热度')}, 全宇宙 {res.get('total_universe')} 只)"
            ),
            "data": res
        }
    except Exception as e:
        logger.error(f"问财热度排行计算失败: {e}", exc_info=True)
        return {
            "status": "error",
            "message": f"刷新失败(未出数，不提供静态替代): {str(e)}",
            "data": None
        }


@app.get("/api/themes/board_leaders")
async def get_theme_board_leaders(code: str, refresh: bool = False):
    """问财热点二级内容：板块头部代表公司(总市值前3) + 简单介绍(问财纳入概念原因) + 近7日走势线"""
    code = (code or "").strip().upper()
    if not re.fullmatch(r"\d{6}\.TI", code):
        return {
            "status": "error",
            "message": f"板块代码格式非法: {code!r} (期望同花顺概念指数代码如 886050.TI)",
            "data": None
        }
    try:
        from scripts.iwencai_provider import load_ranking_cache
        from scripts.theme_leaders_provider import fetch_board_leaders
        ranking = load_ranking_cache()
        board = next(
            (it for it in (ranking or {}).get("items", []) if str(it.get("code", "")).upper() == code),
            None
        )
        if not board:
            # 板块名只从服务端排行缓存解析, 禁止客户端注入任意问财查询
            return {
                "status": "error",
                "message": (
                    f"板块 {code} 不在当前问财热度排行缓存中: "
                    "请先点击「🔄 刷新指标」生成排行后再展开二级内容"
                ),
                "data": None
            }
        res = await asyncio.to_thread(fetch_board_leaders, code, board.get("name", ""), refresh)
        return {"status": "success", "data": res}
    except Exception as e:
        logger.error(f"问财热点板块 {code} 头部公司计算失败: {e}", exc_info=True)
        return {
            "status": "error",
            "message": f"头部代表公司数据获取失败(未出数，不提供静态替代): {str(e)}",
            "data": None
        }


@app.get("/api/macro/compass")
async def get_macro_compass():
    """获取宏观与风格罗盘数据 (南方基金「指数观澜」量化框架与本地模型对齐)"""
    return {"status": "success", "data": macro_compass.get_full_status()}


@app.get("/api/watchlist/groups")
async def get_groups():
    groups = set()
    for s in watchlist_manager.snapshot_items():
        groups.add(s.get("group", "自选"))
    return {"status": "success", "data": sorted(list(groups))}


@app.post("/api/watchlist/add", response_model=StandardApiResponse)
async def add_stock(req: WatchlistItemCreate):
    try:
        item = watchlist_manager.add(req.code, name=req.name, group=req.group or "自选",
                                     threshold=req.threshold or 3.0, asset_type=req.asset_type)
        await asyncio.to_thread(fetch_batch_quotes)
        return StandardApiResponse(status="success", data=item)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/watchlist/{code}", response_model=StandardApiResponse)
async def remove_stock(code: str):
    item = watchlist_manager.remove(code)
    if not item:
        raise HTTPException(status_code=404, detail="未找到该标的")
    if code in cached_quotes:
        cached_quotes.pop(code, None)
    return StandardApiResponse(status="success", data=item)


@app.patch("/api/watchlist/{code}", response_model=StandardApiResponse)
async def update_stock(code: str, req: WatchlistItemUpdate):
    item = watchlist_manager.update_item(
        code,
        enabled=req.enabled,
        threshold=req.threshold,
        group=req.group,
        cost_price=req.cost_price,
        shares=req.shares,
        note=req.note,
        toggle_watchlist=req.toggle_watchlist,
    )
    if not item:
        raise HTTPException(status_code=404, detail="未找到该标的")

    if code in cached_quotes:
        if req.enabled is not None:
            cached_quotes[code]["enabled"] = req.enabled
        if req.threshold is not None:
            cached_quotes[code]["threshold"] = req.threshold
        cached_quotes[code]["group"] = item.get("group", "自选")
        cached_quotes[code]["prev_group"] = item.get("prev_group")
        if req.cost_price is not None:
            cached_quotes[code]["cost_price"] = item.get("cost_price")
        if req.shares is not None:
            cached_quotes[code]["shares"] = item.get("shares")
        if req.note is not None:
            cached_quotes[code]["note"] = item.get("note", "")
        cp = cached_quotes[code].get("cost_price")
        sh = cached_quotes[code].get("shares")
        pr = cached_quotes[code].get("price", 0.0)
        cached_quotes[code]["pnl_pct"] = round((pr - cp) / cp * 100.0, 2) if (cp and cp > 0 and pr > 0) else None
        cached_quotes[code]["pnl_amount"] = round((pr - cp) * sh, 2) if (cp and cp > 0 and sh and sh > 0 and pr > 0) else None

    return StandardApiResponse(status="success", data=item)


# ==============================================================================
# 证券名称 / 代码 / 拼音首字母 模糊联想搜索 (含本地 7 天缓存)
# ==============================================================================
_symbol_dict_cache: List[Dict[str, str]] = []
_symbol_dict_loaded_at: float = 0.0
_symbol_dict_lock = threading.Lock()
_SYMBOL_DICT_FILE = JIANKONG_DIR / "scratch" / "symbol_dict.json"


def _cn_pinyin_initials(text: str) -> str:
    """零依赖提取中文拼音首字母（基于 GBK 编码区间）+ 保留 ASCII 字母数字。"""
    if not text:
        return ""
    res = []
    # GBK 一级汉字拼音首字母边界表
    boundaries = [
        (0xB0A1, "a"), (0xB0C5, "b"), (0xB2C1, "c"), (0xB4EE, "d"),
        (0xB6EA, "e"), (0xB7A2, "f"), (0xB8C1, "g"), (0xB9FE, "h"),
        (0xBBF7, "j"), (0xBFA6, "k"), (0xC0AC, "l"), (0xC2E8, "m"),
        (0xC4C3, "n"), (0xC5B6, "o"), (0xC5BE, "p"), (0xC6DA, "q"),
        (0xC8BB, "r"), (0xC8F6, "s"), (0xCBFA, "t"), (0xCDDA, "w"),
        (0xCEF4, "x"), (0xD1B9, "y"), (0xD4D1, "z"),
    ]
    for ch in text:
        if ch.isascii():
            if ch.isalnum():
                res.append(ch.lower())
            continue
        try:
            b = ch.encode("gbk")
            if len(b) == 2:
                val = (b[0] << 8) + b[1]
                if val < 0xB0A1 or val > 0xD7F9:
                    continue
                letter = "z"
                for i in range(len(boundaries) - 1, -1, -1):
                    if val >= boundaries[i][0]:
                        letter = boundaries[i][1]
                        break
                res.append(letter)
        except Exception:
            continue
    return "".join(res)


def _load_or_build_symbol_dict() -> List[Dict[str, str]]:
    global _symbol_dict_cache, _symbol_dict_loaded_at
    now = time.time()
    with _symbol_dict_lock:
        if _symbol_dict_cache and (now - _symbol_dict_loaded_at < 86400):
            return _symbol_dict_cache
        if _SYMBOL_DICT_FILE.exists():
            try:
                mtime = _SYMBOL_DICT_FILE.stat().st_mtime
                if now - mtime < 7 * 86400:
                    data = json.loads(_SYMBOL_DICT_FILE.read_text(encoding="utf-8"))
                    if isinstance(data, list) and len(data) > 100:
                        _symbol_dict_cache = data
                        _symbol_dict_loaded_at = now
                        return _symbol_dict_cache
            except Exception as e:
                logger.warning(f"读取本地证券字典缓存失败: {e}")

        merged: Dict[str, Dict[str, str]] = {}

        def _put(code: str, symbol: str, name: str, market: str, asset_type: str):
            if not code or not name:
                return
            if code not in merged:
                merged[code] = {
                    "code": code,
                    "symbol": symbol,
                    "name": name,
                    "market": market,
                    "asset_type": asset_type,
                    "pinyin": _cn_pinyin_initials(name),
                }

        # 1. 先纳入现有监控池标的
        for s in watchlist_manager.snapshot_items():
            _put(s.get("code", ""), s.get("symbol", ""), s.get("name", ""), s.get("market", "SH"), s.get("asset_type", "stock"))

        # 2. A股全市场代码名称 (ak.stock_info_a_code_name 轻量快速)
        try:
            import akshare as ak
            df_a = ak.stock_info_a_code_name()
            if df_a is not None and not df_a.empty:
                for _, row in df_a.iterrows():
                    sym = str(row.get("code", "")).strip().zfill(6)
                    nm = str(row.get("name", "")).strip()
                    if not sym or not nm:
                        continue
                    if sym.startswith(("6", "9")):
                        mkt = "SH"
                    elif sym.startswith(("4", "8")):
                        mkt = "BJ"
                    else:
                        mkt = "SZ"
                    _put(f"{sym}.{mkt}", sym, nm, mkt, "stock")
        except Exception as e:
            logger.warning(f"拉取 A股代码字典失败: {e}")

        # 3. 场内 ETF (新浪/东财轻量)
        try:
            import akshare as ak
            df_etf = ak.fund_etf_category_sina(symbol="ETF基金")
            if df_etf is not None and not df_etf.empty:
                for _, row in df_etf.iterrows():
                    raw_c = str(row.get("代码", "")).strip().lower()
                    nm = str(row.get("名称", "")).strip()
                    if not raw_c or not nm:
                        continue
                    if raw_c.startswith("sh"):
                        sym = raw_c[2:]
                        mkt = "SH"
                    elif raw_c.startswith("sz"):
                        sym = raw_c[2:]
                        mkt = "SZ"
                    else:
                        continue
                    _put(f"{sym}.{mkt}", sym, nm, mkt, "etf")
        except Exception as e:
            logger.warning(f"拉取 ETF代码字典失败: {e}")

        # 4. 港股通/港股常见标的兜底 (从东财港股实时或本地常见)
        try:
            import akshare as ak
            df_hk = ak.stock_hk_spot_em()
            if df_hk is not None and not df_hk.empty:
                for _, row in df_hk.iterrows():
                    sym = str(row.get("代码", "")).strip().zfill(5)
                    nm = str(row.get("名称", "")).strip()
                    if sym and nm:
                        _put(f"{sym}.HK", sym, nm, "HK", "stock")
        except Exception as e:
            logger.warning(f"拉取 港股代码字典失败: {e}")

        result = list(merged.values())
        if len(result) > 50:
            try:
                _SYMBOL_DICT_FILE.parent.mkdir(parents=True, exist_ok=True)
                _SYMBOL_DICT_FILE.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            except Exception as e:
                logger.warning(f"写入证券字典缓存失败: {e}")
        _symbol_dict_cache = result
        _symbol_dict_loaded_at = now
        return _symbol_dict_cache


@app.get("/api/stocks/search")
async def search_stocks(q: str = "", limit: int = 12):
    kw = (q or "").strip()
    if not kw:
        return {"status": "success", "data": []}
    kw_lower = kw.lower()
    kw_upper = kw.upper()
    items = await asyncio.to_thread(_load_or_build_symbol_dict)

    exact_or_prefix = []
    contains = []
    for it in items:
        code = it["code"]
        sym = it["symbol"]
        name = it["name"]
        py = it.get("pinyin", "")
        if sym == kw_upper or code == kw_upper or name == kw:
            exact_or_prefix.append((0, it))
        elif sym.startswith(kw_upper) or code.startswith(kw_upper) or py.startswith(kw_lower) or name.lower().startswith(kw_lower):
            exact_or_prefix.append((1, it))
        elif kw_lower in sym.lower() or kw_lower in name.lower() or kw_lower in py:
            contains.append((2, it))

    exact_or_prefix.sort(key=lambda x: (x[0], len(x[1]["code"])))
    combined = [x[1] for x in exact_or_prefix[:limit]]
    if len(combined) < limit:
        combined.extend([x[1] for x in contains[: limit - len(combined)]])
    return {"status": "success", "data": combined}


@app.get("/api/check-code/{code}")
async def check_code(code: str):
    norm = normalize_stock_code(code)
    if not norm:
        return {"valid": False, "message": "无法识别的代码格式"}
    name, price = await asyncio.to_thread(fetch_online_stock_name_and_price, norm["market"], norm["symbol"])
    return {
        "valid": True,
        "code": norm["code"],
        "symbol": norm["symbol"],
        "market": norm["market"],
        "asset_type": norm.get("asset_type", "stock"),
        "name": name or f"标的{norm['symbol']}",
        "price": price or 0.0
    }


@app.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await ws_manager.record_heartbeat(websocket)
            # 处理客户端纯文本 ping 或 JSON 格式心跳
            if data.strip() == "ping":
                await websocket.send_text("pong")
            else:
                try:
                    payload = json.loads(data)
                    if payload.get("type") == "ping":
                        await websocket.send_json({"type": "PONG", "timestamp": time.time()})
                except Exception:
                    pass
    except (WebSocketDisconnect, ConnectionResetError):
        await ws_manager.disconnect(websocket)
    except Exception as e:
        logger.warning(f"WebSocket 会话异常: {e}")
        await ws_manager.disconnect(websocket)


@app.post("/api/alerts/clear")
async def clear_alerts():
    global recent_alerts
    recent_alerts.clear()
    return {"status": "success", "message": "异动警报已清空"}


@app.get("/api/stock/{code}")
async def get_stock_detail(code: str):
    stock_cfg = watchlist_manager.find(code)
    quote = cached_quotes.get(code)
    if not stock_cfg and not quote:
        raise HTTPException(status_code=404, detail="标的不存在")
    
    sym = stock_cfg["symbol"] if stock_cfg else code.split(".")[0]
    name = stock_cfg["name"] if stock_cfg else (quote["name"] if quote else "")
    
    matched_anns = [a for a in recent_announcements if a.get("code") == code or a.get("sec_code") == sym or (name and name in a.get("title", ""))]
    matched_news = [
        n for n in recent_news
        if any(s.get("code") == code for s in n.get("matched_stocks", []))
        or (name and len(name) >= 2 and name in n.get("content", ""))
        or (sym and len(sym) >= 4 and sym in n.get("content", ""))
    ]
    matched_alerts = [a for a in recent_alerts if a.get("code") == code]
    
    return {
        "status": "success",
        "data": {
            "quote": quote or stock_cfg,
            "announcements": matched_anns[:15],
            "news": matched_news[:15],
            "alerts": matched_alerts[:15]
        }
    }


@app.get("/api/stock/{code}/minute")
async def get_stock_minute_endpoint(code: str):
    """获取标的当日分时走势 (价格、均价线与每分钟成交量)"""
    try:
        code_u = str(code).strip().upper()
        if code_u in SPECIAL_INDICES:
            t_sym = SPECIAL_INDICES[code_u]["tencent"]
        else:
            norm = normalize_stock_code(code_u)
            if not norm:
                raise ValueError(f"无法识别的代码: {code}")
            t_sym = norm.get("tencent_symbol") or f"{norm['market'].lower()}{norm['symbol']}"
        prev_close = cached_quotes[code_u].get("prev_close") if code_u in cached_quotes else None
        res = await asyncio.to_thread(fetch_minute_data, http_session, t_sym, prev_close)
        return {"status": "success", "code": code_u, **res}
    except Exception as e:
        logger.warning(f"获取标的 {code} 当日分时失败: {e}")
        return {"status": "error", "message": str(e), "points": []}


@app.get("/api/stock/{code}/history")
async def get_stock_history_endpoint(code: str):
    """
    获取标的自上市首日至最新交易日的全景走势线、PB、PE 与 ROE 走势及分位数指标
    """
    try:
        from scripts.stock_history_provider import get_stock_history_and_valuation
        from scripts.market_session import get_prev_trading_date
        # 传入实时 prev_close 与显式上一交易日，确保同日对齐除权除息漂移校验严格闭环
        latest_prev_close = None
        market = "HK" if str(code).upper().endswith(".HK") else "SH"
        if code in cached_quotes:
            q = cached_quotes[code]
            latest_prev_close = q.get("prev_close")
            market = q.get("market") or market
        prev_trade_date = get_prev_trading_date(market=market)
        res = await asyncio.to_thread(get_stock_history_and_valuation, code, latest_prev_close, prev_trade_date)
        return res
    except Exception as e:
        logger.error(f"获取标的 {code} 历史走势与估值失败: {e}", exc_info=True)
        return {
            "status": "error",
            "message": str(e),
            "summary": {},
            "monthly_history": [],
            "daily_history": [],
            "valuation_history": [],
            "roe_history": []
        }



@app.get("/style.css")
async def get_style_css():
    css_file = WEB_DIR / "style.css"
    if css_file.exists():
        return Response(content=css_file.read_text(encoding="utf-8"), media_type="text/css; charset=utf-8")
    raise HTTPException(status_code=404, detail="style.css not found")


@app.get("/app.js")
async def get_app_js():
    js_file = WEB_DIR / "app.js"
    if js_file.exists():
        return Response(content=js_file.read_text(encoding="utf-8"), media_type="application/javascript; charset=utf-8")
    raise HTTPException(status_code=404, detail="app.js not found")


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
    return resp


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


def ensure_port_available(port: int = 8765):
    """确保端口可用，若被旧进程占用则自动安全终止旧进程，避免 Errno 10048。严格校验进程命令行与名称，杜绝误杀外部进程。"""
    try:
        import psutil
        current_pid = os.getpid()
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr and conn.laddr.port == port and conn.status == "LISTEN":
                pid = conn.pid
                if pid and pid != current_pid:
                    try:
                        p = psutil.Process(pid)
                        p_name = p.name().lower()
                        cmdline_list = p.cmdline() if callable(getattr(p, "cmdline", None)) else []
                        cmdline_str = " ".join(cmdline_list).lower()
                        is_our_process = ("python" in p_name) and ("web_server.py" in cmdline_str or "jiankong" in cmdline_str)
                        if not is_our_process:
                            logger.warning(f"⚠️ 端口 {port} 被外部进程占用 (PID: {pid}, Name: {p.name()})，跳过自动终止以确保安全。")
                            continue

                        logger.info(f"🔄 检测到端口 {port} 已被旧监控进程 (PID: {pid}, {p.name()}) 占用，正在安全释放...")
                        p.terminate()
                        p.wait(timeout=2)
                    except Exception:
                        try:
                            p.kill()
                        except Exception:
                            pass
                    time.sleep(0.5)
    except Exception as e:
        logger.warning(f"检查端口占用时出现警告 (可忽略): {e}")


def run():
    ensure_port_available(8765)
    print("========================================================")
    print("🌐 QUANT RADAR (jiankong) 资产实时监控 Web 应用程序正在启动...")
    print("👉 本地访问地址: http://127.0.0.1:8765")
    print("========================================================")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    run()

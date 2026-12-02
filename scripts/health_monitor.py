# -*- coding: utf-8 -*-
"""
QUANT RADAR (Jiankong) - 轻量级系统健康与数据源可观测性中心 (Health Monitor)
=========================================================================
记录各外部数据源与核心任务的心跳、最近成功/失败时间、延迟与错误率，
为 GET /api/health 提供零依赖、线程安全的实时排障快照。
"""

import time
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


class HealthMonitor:
    """线程安全的轻量级数据源与运行态健康监控器"""

    def __init__(self):
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._started_at_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._sources: Dict[str, Dict[str, Any]] = {}

    def _ensure(self, name: str) -> Dict[str, Any]:
        if name not in self._sources:
            self._sources[name] = {
                "status": "idle",
                "success_count": 0,
                "error_count": 0,
                "consecutive_errors": 0,
                "last_success_at": None,
                "last_error_at": None,
                "last_error": None,
                "last_latency_ms": None,
                "meta": {},
            }
        return self._sources[name]

    def record_success(self, name: str, latency_ms: Optional[float] = None,
                       meta: Optional[Dict[str, Any]] = None) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            entry = self._ensure(name)
            entry["status"] = "ok"
            entry["success_count"] += 1
            entry["consecutive_errors"] = 0
            entry["last_success_at"] = now_str
            if latency_ms is not None:
                entry["last_latency_ms"] = round(float(latency_ms), 1)
            if meta:
                entry["meta"] = dict(meta)

    def record_error(self, name: str, error_msg: str, latency_ms: Optional[float] = None) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            entry = self._ensure(name)
            entry["error_count"] += 1
            entry["consecutive_errors"] += 1
            entry["status"] = "error" if entry["consecutive_errors"] >= 3 else "degraded"
            entry["last_error_at"] = now_str
            entry["last_error"] = str(error_msg)[:300]
            if latency_ms is not None:
                entry["last_latency_ms"] = round(float(latency_ms), 1)

    def get_snapshot(
        self,
        *,
        watchlist_total: int = 0,
        quotes_cached: int = 0,
        ws_connections: int = 0,
        alerts_count: int = 0,
        announcements_count: int = 0,
        news_count: int = 0,
        kline_db_path: Optional[Path] = None,
        market_session: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            sources_copy = {k: dict(v) for k, v in self._sources.items()}

        # 汇总整体健康态
        statuses = [s["status"] for s in sources_copy.values()]
        if "error" in statuses:
            overall = "degraded"
        elif "degraded" in statuses:
            overall = "degraded"
        else:
            overall = "healthy"

        missing_quotes = max(0, watchlist_total - quotes_cached)
        coverage_pct = round((quotes_cached / watchlist_total) * 100.0, 1) if watchlist_total > 0 else 100.0

        db_info: Dict[str, Any] = {"exists": False, "size_mb": 0.0}
        if kline_db_path and kline_db_path.exists():
            try:
                db_info = {
                    "exists": True,
                    "size_mb": round(kline_db_path.stat().st_size / (1024 * 1024), 2),
                }
            except Exception:
                pass

        return {
            "status": overall,
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "started_at": self._started_at_str,
            "uptime_seconds": round(time.time() - self._started_at, 1),
            "quotes": {
                "watchlist_total": watchlist_total,
                "cached_count": quotes_cached,
                "missing_count": missing_quotes,
                "coverage_pct": coverage_pct,
            },
            "runtime": {
                "ws_connections": ws_connections,
                "alerts_buffered": alerts_count,
                "announcements_buffered": announcements_count,
                "news_buffered": news_count,
                "kline_cache_db": db_info,
            },
            "market_session": market_session,
            "sources": sources_copy,
        }


health_monitor = HealthMonitor()

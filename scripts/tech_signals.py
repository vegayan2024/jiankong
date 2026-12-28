# -*- coding: utf-8 -*-
"""
本地日K技术面状态标签引擎 (Local Technical Signals Engine)
=========================================================
零网络成本，直接复用 scratch/history_cache/kline_cache.db 沉淀的日线缓存计算：
1. 20日均线乖离率 (ma20_bias_pct)
2. 近1年(250日)高点回撤 (drawdown_1y_pct)
3. 20日年化波动率 (volatility_20d_pct)
若某标的本地无足够日K缓存(<20日)或正在异步预热中，则如实返回 None，绝不阻塞实时行情采集。
"""

import math
import time
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

DB_PATH = Path(__file__).resolve().parent.parent / "scratch" / "history_cache" / "kline_cache.db"


class LocalTechSignalsEngine:
    def __init__(self, db_path: Path = DB_PATH, refresh_ttl: float = 300.0):
        self.db_path = Path(db_path)
        self.refresh_ttl = refresh_ttl
        self._lock = threading.Lock()
        self._is_loading = False
        self._last_loaded = 0.0
        self._base_cache: Dict[str, Dict[str, float]] = {}

    def _load_from_db(self) -> Dict[str, Dict[str, float]]:
        if not self.db_path.exists():
            return {}
        result: Dict[str, Dict[str, float]] = {}
        conn = None
        try:
            # 仅扫描近 420 个自然日 (覆盖 >=250 个交易日)，避免全表扫描十几年历史与全量排序
            cutoff_date = (datetime.now() - timedelta(days=420)).strftime("%Y-%m-%d")
            conn = sqlite3.connect(str(self.db_path), timeout=2.0)
            cur = conn.cursor()
            rows = cur.execute(
                """
                SELECT symbol, date, high, close
                FROM kline
                WHERE freq = 'day' AND date >= ? AND close IS NOT NULL AND close > 0
                """,
                (cutoff_date,),
            ).fetchall()

            grouped: Dict[str, list] = {}
            for sym, dt, high, close in rows:
                grouped.setdefault(sym, []).append((dt, float(high or close), float(close)))

            for sym, pts in grouped.items():
                if len(pts) < 20:
                    continue
                pts.sort(key=lambda x: x[0], reverse=True)
                pts = pts[:250]
                closes_20 = [p[2] for p in pts[:20]]
                ma20 = sum(closes_20) / len(closes_20)
                high_250 = max(p[1] for p in pts)

                vol_pts = [p[2] for p in pts[:21]][::-1]
                rets = []
                for idx in range(1, len(vol_pts)):
                    if vol_pts[idx - 1] > 0:
                        rets.append((vol_pts[idx] - vol_pts[idx - 1]) / vol_pts[idx - 1])
                vol_ann = None
                if len(rets) >= 10:
                    mean_r = sum(rets) / len(rets)
                    var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
                    vol_ann = round(math.sqrt(var_r) * math.sqrt(252.0) * 100.0, 1)

                result[sym] = {
                    "ma20": ma20,
                    "high_250": high_250,
                    "volatility_20d_pct": vol_ann,
                }
        except Exception:
            return {}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return result

    def warm_up(self) -> None:
        """同步加载一次 (供后台线程或单元测试调用，带 single-flight 防重)。"""
        with self._lock:
            if self._is_loading:
                return
            self._is_loading = True
        try:
            loaded = self._load_from_db()
            with self._lock:
                if loaded:
                    self._base_cache = loaded
                self._last_loaded = time.monotonic()
        finally:
            with self._lock:
                self._is_loading = False

    def _trigger_async_refresh_if_needed(self) -> None:
        now = time.monotonic()
        with self._lock:
            if self._is_loading:
                return
            if self._base_cache and (now - self._last_loaded) < self.refresh_ttl:
                return
            self._is_loading = True

        def _bg():
            try:
                loaded = self._load_from_db()
                with self._lock:
                    if loaded:
                        self._base_cache = loaded
                    self._last_loaded = time.monotonic()
            finally:
                with self._lock:
                    self._is_loading = False

        threading.Thread(target=_bg, daemon=True, name="tech_signals_loader").start()

    def compute_tech_metrics(self, code: str, current_price: Optional[float]) -> Dict[str, Optional[float]]:
        if current_price is None or current_price <= 0:
            return {"ma20_bias_pct": None, "drawdown_1y_pct": None, "volatility_20d_pct": None}
        self._trigger_async_refresh_if_needed()
        with self._lock:
            base = self._base_cache.get(code)
        if not base:
            return {"ma20_bias_pct": None, "drawdown_1y_pct": None, "volatility_20d_pct": None}

        ma20 = base["ma20"]
        high_250 = max(base["high_250"], float(current_price))
        ma20_bias = round((current_price - ma20) / ma20 * 100.0, 2) if ma20 > 0 else None
        drawdown_1y = round((current_price - high_250) / high_250 * 100.0, 2) if high_250 > 0 else None
        return {
            "ma20_bias_pct": ma20_bias,
            "drawdown_1y_pct": drawdown_1y,
            "volatility_20d_pct": base.get("volatility_20d_pct"),
        }


tech_signals = LocalTechSignalsEngine()

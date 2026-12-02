# -*- coding: utf-8 -*-
"""
QUANT RADAR (jiankong) V2.3 阶段一 (P0) & 阶段二 (P1) 治理回归测试套件
==================================================================
全部离线 Mock，无真实外网依赖，不污染真实 watchlist.json 或 scratch/。
"""

import asyncio
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.cyq_engine import compute_cyq
from scripts.market_session import BAOSTOCK_LOCK
from scripts.models import WatchlistItemUpdate
from scripts.push_notifier import PushNotifier
from scripts.sentiment_engine import SentimentEngine
from scripts.stock_history_provider import KlineCache
from scripts.watchlist_manager import WatchlistManager


def test_p0_sentiment_engine_no_fabricated_fallback_on_error():
    """P0: AkShare 异常时绝不返回硬编码假涨停/假连板股或写死炸板率"""
    eng = SentimentEngine()
    with patch("scripts.sentiment_engine._call_em_throttled", side_effect=RuntimeError("network down")):
        res = eng.get_sentiment_summary()
    assert res["status"] == "error"
    assert res["zt_count"] is None
    assert res["dt_count"] is None
    assert res["broken_board_rate"] is None
    assert res["sentiment_score"] is None
    assert res["echelons"] == []
    assert "海立股份" not in json.dumps(res, ensure_ascii=False)
    assert res["error"]


def test_p0_sentiment_engine_real_broken_board_rate_and_partial():
    """P0: 真实涨停/跌停/炸板池计算炸板率；子池失败显式置 None 并标 partial"""
    zt_df = pd.DataFrame([
        {"代码": "600001", "名称": "甲股", "连板数": 3, "所属行业": "化工"},
        {"代码": "600002", "名称": "乙股", "连板数": 1, "所属行业": "有色"},
        {"代码": "600003", "名称": "丙股", "连板数": 1, "所属行业": "有色"},
    ])
    zb_df = pd.DataFrame([{"代码": "600009", "名称": "炸股"}])  # 3涨停 + 1炸板 -> 25.0%

    def fake_em(fn, label, *args, **kwargs):
        if "stock_zt_pool_em" in label:
            return zt_df
        if "stock_zt_pool_zbgc_em" in label:
            return zb_df
        if "stock_zt_pool_dtgc_em" in label:
            raise RuntimeError("dt timeout")
        return None

    eng = SentimentEngine()
    with patch("scripts.sentiment_engine._call_em_throttled", side_effect=fake_em):
        res = eng.get_sentiment_summary()
    assert res["status"] == "partial"
    assert res["zt_count"] == 3
    assert res["dt_count"] is None
    assert res["broken_count"] == 1
    assert res["broken_board_rate"] == 25.0
    assert res["max_height"] == 3
    assert "跌停池不可用" in (res["error"] or "")


def test_p0_watchlist_patch_contract_and_persistence():
    """P0: PATCH /api/watchlist/{code} JSON Body 契约与原子持久化"""
    import scripts.web_server as ws

    with tempfile.TemporaryDirectory() as td:
        orig_mgr = ws.watchlist_manager
        try:
            tmp_mgr = WatchlistManager(filepath=Path(td) / "wl.json")
            tmp_mgr.add("600519.SH", name="贵州茅台", group="消费", threshold=3.0, asset_type="stock")
            ws.watchlist_manager = tmp_mgr

            res = asyncio.run(ws.update_stock("600519.SH", WatchlistItemUpdate(threshold=4.5, enabled=False)))
            assert res.status == "success"
            assert res.data["alert_threshold_pct"] == 4.5
            assert res.data["enabled"] is False

            reloaded = WatchlistManager(filepath=Path(td) / "wl.json").find("600519.SH")
            assert reloaded is not None
            assert reloaded["alert_threshold_pct"] == 4.5
            assert reloaded["enabled"] is False
        finally:
            ws.watchlist_manager = orig_mgr


def test_p1_baostock_shared_lock_and_sqlite_close():
    """P1: BaoStock 共享互斥锁存在，且 KlineCache 在 Windows 下可干净关闭并删除临时目录"""
    assert isinstance(BAOSTOCK_LOCK, type(threading.Lock()))
    with tempfile.TemporaryDirectory() as td:
        cache = KlineCache(Path(td) / "kline_close_test.db")
        cache.upsert("600519.SH", "day", [
            {"date": "2026-11-01", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000.0},
        ], "tushare", replace=True)
        rows = cache.read("600519.SH", "day")
        assert len(rows) == 1
        assert cache.max_date("600519.SH", "day") == "2026-11-01"
        assert cache.source("600519.SH", "day") == "tushare"
        cache.invalidate("600519.SH")
        assert cache.read("600519.SH", "day") == []


def test_p1_concurrent_watchlist_and_push_debounce_locks():
    """P1: WatchlistManager 与 PushNotifier 防抖缓存多线程并发读写安全"""
    with tempfile.TemporaryDirectory() as td:
        mgr = WatchlistManager(filepath=Path(td) / "wl_concurrent.json")
        mgr.add("600519.SH", name="贵州茅台", group="消费", threshold=3.0, asset_type="stock")

        cfg_path = Path(td) / "push_cfg.json"
        cfg_path.write_text(json.dumps({
            "enabled": True, "debounce_seconds": 60,
            "channels": {"console": False, "desktop_toast": False}
        }), encoding="utf-8")
        notifier = PushNotifier(config_path=cfg_path)

        errors = []
        sent_flags = []

        def worker(idx: int):
            try:
                mgr.update_item("600519.SH", threshold=3.0 + (idx % 5) * 0.5)
                snap = mgr.snapshot_items()
                assert len(snap) == 1
                ok = notifier.send("同键并发防抖", "内容", stock_code="600519.SH", event_type="PRICE_ALERT")
                sent_flags.append(ok)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"并发读写异常: {errors}"
        # 10 线程并发发送同一 dedup_key，严格只有 1 次穿透防抖
        assert sum(1 for x in sent_flags if x) == 1


def test_p1_cyq_percentile_boundary_and_label():
    """P1: CYQ 分位数在筹码集中于首箱时不发生边界误判，且标注 turnover_mode"""
    # 构造 10 根 K 线，筹码高度集中在低价区
    klines = [
        {"open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "volume": 10000}
        for _ in range(9)
    ] + [{"open": 10.1, "high": 15.0, "low": 10.0, "close": 10.2, "volume": 100}]
    res = compute_cyq(klines, latest_price=10.2)
    assert res["status"] == "success"
    assert res["turnover_mode"] == "volume_approximated"
    assert res["cost_range_90"][0] <= res["cost_range_90"][1]
    assert res["cost_range_70"][0] <= res["cost_range_70"][1]


def test_p1_history_endpoint_passes_non_null_prev_trade_date():
    """P1: /api/stock/{code}/history 必须显式传递非空 prev_trade_date"""
    import scripts.web_server as ws

    captured = {}

    def fake_history(code, latest_prev_close=None, prev_trade_date=None):
        captured["code"] = code
        captured["prev_trade_date"] = prev_trade_date
        return {"status": "success", "summary": {}, "monthly_history": [], "daily_history": [], "valuation_history": [], "roe_history": []}

    with patch("scripts.stock_history_provider.get_stock_history_and_valuation", side_effect=fake_history), \
         patch("scripts.market_session.get_prev_trading_date", return_value="2026-12-01"):
        res = asyncio.run(ws.get_stock_history_endpoint("600519.SH"))
    assert res["status"] == "success"
    assert captured["prev_trade_date"] == "2026-12-01"

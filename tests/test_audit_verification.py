# -*- coding: utf-8 -*-
"""
QUANT RADAR (jiankong) - 架构与金融逻辑审计全面自我验证套件 (v2.3)
覆盖：
1. 宏观基准标的规范化 (国证2000 399303.SZ / 中证红利 000922.SH / AH溢价 HSAHP.HK)
2. A/H 跨市场细分双状态机 (POS申报/POS阻断/CAS竞价) 与港股法定半日市 (Half-Day Trading)
3. 宏观罗盘大小盘风格轮动闭环 (国证2000 vs 沪深300)
4. 预警引擎 A/H 标的独立状态机隔离 (杜绝 A股收盘后借港股交易时间误报)
5. 除权首日 (T日) 与月K线跨周期联动失效 (kline_cache.invalidate(symbol, freq=None))
6. 估值百分位过滤负 PE (母集仅保留正数)
7. 东财 em_get 令牌桶预订模式与锁内超时快速失败保护 (不推进时间戳)
8. BoundedIdSet 严格 FIFO 淘汰机制 (杜绝退化为 LRU)
9. CHECK-03 严禁交叉合成估值
10. CHECK-08 SQLite WAL 模式与并发配置
11. CHECK-11 端口回收进程安全白名单
12. Phase 0 特性标志位体系验证
"""
import sys
import os
import time
import json
import sqlite3
from datetime import datetime, date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(BASE_DIR / "scripts"))


def test_01_macro_benchmarks():
    """1. 宏观核心基准标的测试 (A/H 核心宽基与风格基准)"""
    from scripts.watchlist_manager import WatchlistManager, normalize_stock_code
    wm = WatchlistManager(filepath=BASE_DIR / "watchlist.json")
    codes = [item["code"] for item in wm.items]
    for req_code in ("000001.SH", "399001.SZ", "000688.SH", "399303.SZ", "000922.SH", "HSI.HK", "HSTECH.HK"):
        assert req_code in codes, f"未找到核心基准指数 ({req_code})"
    norm_2000 = normalize_stock_code("399303.SZ")
    norm_div = normalize_stock_code("000922.SH")
    norm_hk_tech = normalize_stock_code("HSTECH.HK")
    assert norm_2000["code"] == "399303.SZ"
    assert norm_div["code"] == "000922.SH"
    assert norm_hk_tech["code"] == "HSTECH.HK"


def test_02_market_session_ah_dual():
    """2. A/H 双状态机与港股半日市测试"""
    from scripts.market_session import get_cn_session, get_hk_session
    
    # 港股 9:10 开市前竞价 POS
    dt_0910 = datetime.strptime("2026-11-06 09:10:00", "%Y-%m-%d %H:%M:%S")
    hk_0910 = get_hk_session(dt_0910)
    assert hk_0910["session"] == "pos_auction", f"09:10 应为 pos_auction，实际为 {hk_0910['session']}"
    assert hk_0910["is_trading"] is False

    # 港股 9:25 阻断期 POS Blocking
    dt_0925 = datetime.strptime("2026-11-06 09:25:00", "%Y-%m-%d %H:%M:%S")
    hk_0925 = get_hk_session(dt_0925)
    assert hk_0925["session"] == "pos_blocking", f"09:25 应为 pos_blocking，实际为 {hk_0925['session']}"
    assert hk_0925["is_trading"] is False

    # 上午 11:45 (A股午休，港股早市交易)
    dt_1145 = datetime.strptime("2026-11-06 11:45:00", "%Y-%m-%d %H:%M:%S")
    cn_1145 = get_cn_session(dt_1145)
    hk_1145 = get_hk_session(dt_1145)
    assert cn_1145["is_trading"] is False
    assert hk_1145["is_trading"] is True

    # 港股半日市测试 (2026-12-24 平安夜半日市)
    dt_half_morning = datetime.strptime("2026-12-24 10:30:00", "%Y-%m-%d %H:%M:%S")
    dt_half_cas = datetime.strptime("2026-12-24 12:05:00", "%Y-%m-%d %H:%M:%S")
    dt_half_afternoon = datetime.strptime("2026-12-24 14:30:00", "%Y-%m-%d %H:%M:%S")
    hk_half_m = get_hk_session(dt_half_morning)
    hk_half_c = get_hk_session(dt_half_cas)
    hk_half_a = get_hk_session(dt_half_afternoon)
    assert hk_half_m["is_trading"] is True, "半日市上午应正常交易"
    assert hk_half_c["session"] == "closing_auction" and hk_half_c["is_trading"] is False, "半日市12:00-12:10应为CAS"
    assert hk_half_a["session"] == "closed" and hk_half_a["is_trading"] is False, "半日市下午14:30必须闭市(杜绝误判交易中)"


def test_03_macro_compass_rotation():
    """3. 宏观罗盘国证2000闭环测试"""
    from scripts.macro_compass import MacroCompassEngine
    quotes_sample = {
        "399303.SZ": {"code": "399303.SZ", "name": "国证2000", "price": 8500.0, "pct_change": 2.50, "prev_close": 8292.68},
        "000300.SH": {"code": "000300.SH", "name": "沪深300", "price": 3900.0, "pct_change": 0.50, "prev_close": 3880.60},
        "000922.SH": {"code": "000922.SH", "name": "中证红利", "price": 5200.0, "pct_change": 0.10, "prev_close": 5194.80},
        "399006.SZ": {"code": "399006.SZ", "name": "创业板指", "price": 2200.0, "pct_change": 1.80, "prev_close": 2161.10},
        "HSAHP.HK":  {"code": "HSAHP.HK",  "name": "恒生AH溢价", "price": 142.5, "pct_change": 0.30, "prev_close": 142.07}
    }
    mc = MacroCompassEngine()
    mc.update_from_quotes(quotes_sample)
    compass = mc.get_full_status()
    assert compass["market_cap_style"]["bias"] == "小盘", "大小盘基准未对标国证2000识别为小盘占优"
    assert compass["southbound_ah"]["ah_premium_index"] == 142.5


def test_04_alert_engine_market_isolation():
    """4. 预警引擎 A/H 混排单票状态机隔离测试"""
    from scripts.alert_engine import AlertEngine
    ae = AlertEngine()
    # 模拟 15:30 (A股收盘 closed/is_trading=False，港股交易 afternoon/is_trading=True)
    dt_1530 = datetime.strptime("2026-11-06 15:30:00", "%Y-%m-%d %H:%M:%S")
    now_ts_1530 = dt_1530.timestamp()

    cfg_a_stock = {"code": "TEST_600519.SH", "market": "SH", "alert_threshold_pct": 3.0}
    cfg_hk_stock = {"code": "TEST_00700.HK", "market": "HK", "alert_threshold_pct": 3.0}
    ae._state.pop("TEST_600519.SH", None)
    ae._state.pop("TEST_00700.HK", None)
    metrics_alert = {"price": 105.0, "pct_change": 5.0, "volume": 1000, "amount": 100000, "high": 106.0, "low": 99.0, "prev_close": 100.0}

    # A股在 15:30 自动隔离拦截
    alert_a = ae.evaluate_and_gate(cfg_a_stock, metrics_alert, now_ts=now_ts_1530, is_trading=None)
    assert alert_a is None, "A股标的在 15:30 收盘后必须被状态机拦截，绝不能误报预警！"
    # 港股在 15:30 正常触发
    alert_hk = ae.evaluate_and_gate(cfg_hk_stock, metrics_alert, now_ts=now_ts_1530, is_trading=None)
    assert alert_hk is not None, "港股标的在 15:30 处于交易中，必须正常触发预警！"


def test_05_kline_cache_invalidation():
    """5. 除权首日与月K线跨周期联动失效测试"""
    from scripts.stock_history_provider import kline_cache, get_kline_cached
    test_sym = "TEST_DIV_LINK.SH"
    
    # 写入日K与月K缓存
    kline_cache.upsert(test_sym, "day", [{"date": "2026-11-02", "open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 1000}], "test", replace=True)
    kline_cache.upsert(test_sym, "month", [{"date": "2026-10-31", "open": 90.0, "high": 105.0, "low": 88.0, "close": 100.0, "volume": 10000}], "test", replace=True)
    
    assert len(kline_cache.read(test_sym, "day")) == 1
    assert len(kline_cache.read(test_sym, "month")) == 1

    # 模拟周三对齐交易日 2026-11-02 发生除权 (偏离 1.0% > 0.1%)
    info_test = {"full_code": test_sym, "symbol": "TEST_DIV_LINK", "market": "SH", "asset_type": "stock"}
    get_kline_cached(info_test, "day", latest_prev_close=99.0, prev_trade_date="2026-11-02")
    
    # 验证联动失效：日K与月K必须被全部删除清空！
    assert len(kline_cache.read(test_sym, "day")) == 0, "日K缓存应被清空"
    assert len(kline_cache.read(test_sym, "month")) == 0, "联动失效未生效：月K缓存必须被同步连带清空！"


def test_06_pe_percentile_negative_filter():
    """6. 负 PE 历史样本过滤测试"""
    from scripts.stock_history_provider import calculate_percentile
    hist_pe_mixed = [-10.0, -5.0, 10.0, 20.0, 30.0]
    p_pos = calculate_percentile(hist_pe_mixed, 20.0)
    # 正数样本仅有 [10.0, 20.0, 30.0]，严格小于 20.0 的仅有 10.0，分位数应为 1/3 = 33.3%
    assert abs(p_pos - 33.3) < 0.1, f"负PE过滤后分位数应为33.3%，实际计算为 {p_pos}%"


def test_07_eastmoney_rate_limit_protection():
    """7. 东财 em_get 锁内超时快速失败保护测试"""
    import scripts.stock_history_provider as shp
    with shp._em_lock:
        shp._next_allowed_time[0] = time.monotonic() + 30.0  # 人工制造 30 秒排队堆积
        t_before = shp._next_allowed_time[0]

    # 发起请求，应在锁内直接抛出 TimeoutError，且绝不推进时间戳
    try:
        shp.em_get("https://datacenter-web.eastmoney.com/test", timeout=1.0)
        assert False, "排队超限未抛出 TimeoutError"
    except TimeoutError:
        with shp._em_lock:
            t_after = shp._next_allowed_time[0]
            shp._next_allowed_time[0] = 0.0  # 恢复现场
        assert t_after == t_before, "快速失败但时间戳被错误推进了！"


def test_08_bounded_id_set_fifo():
    """8. BoundedIdSet 严格 FIFO 淘汰机制测试"""
    from scripts.web_server import BoundedIdSet
    bis = BoundedIdSet(maxlen=3)
    bis.add("A")
    bis.add("B")
    bis.add("C")
    # 再次 add("A") (若使用 move_to_end 则退化为 LRU，A 变最新，接下来推 D 时 B 被淘汰)
    bis.add("A")
    # 存入 D，严格 FIFO 模式下必须淘汰最老进入的 A！
    bis.add("D")
    assert "A" not in bis, "严格 FIFO 必须淘汰最先进入的 A！"
    assert "B" in bis and "C" in bis and "D" in bis, "集合中应保留 B, C, D"


def test_09_check_03_no_cross_synthesis():
    """9. 严禁交叉合成估值验证 (CHECK-03)"""
    shp_path = BASE_DIR / "scripts" / "stock_history_provider.py"
    with open(shp_path, "r", encoding="utf-8") as f:
        shp_content = f.read()
    assert "calc_pe = round(close / eps" not in shp_content, "违背 CHECK-03: 严禁用前复权收盘价除以 EPS 拼凑 PE"
    assert "calc_pb = round(close / bps" not in shp_content, "违背 CHECK-03: 严禁用前复权收盘价除以 BPS 拼凑 PB"


def test_10_check_08_sqlite_wal():
    """10. SQLite WAL 模式与并发配置验证 (CHECK-08)"""
    from scripts.stock_history_provider import kline_cache
    conn = kline_cache._conn()
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode;")
    j_mode = cur.fetchone()[0].lower()
    cur.execute("PRAGMA synchronous;")
    s_mode = cur.fetchone()[0]
    assert j_mode == "wal", f"SQLite journal_mode 应为 wal，实际为 {j_mode}"
    assert s_mode in [1, "1", "NORMAL", "normal"], f"SQLite synchronous 应为 NORMAL(1)，实际为 {s_mode}"


def test_11_check_11_process_whitelist():
    """11. 端口回收进程安全白名单验证 (CHECK-11)"""
    ws_path = BASE_DIR / "scripts" / "web_server.py"
    with open(ws_path, "r", encoding="utf-8") as f:
        ws_content = f.read()
    assert "is_our_process = (\"python\" in p_name)" in ws_content, "违背 CHECK-11: 缺少 python 进程名白名单判断"
    assert "web_server.py" in ws_content and "jiankong" in ws_content, "违背 CHECK-11: 缺少命令行白名单判定"


def test_12_phase0_feature_flags():
    """12. Phase 0 特性标志位体系验证 (Feature Flags)"""
    ff_path = BASE_DIR / "feature_flags.json"
    assert ff_path.exists(), "未找到 feature_flags.json"
    with open(ff_path, "r", encoding="utf-8") as f:
        ff_data = json.load(f)
    assert "USE_KLINECHARTS" in ff_data, "缺少 USE_KLINECHARTS 特性开关"
    assert "ENABLE_GRIDSTACK" in ff_data, "缺少 ENABLE_GRIDSTACK 特性开关"
    assert "ENABLE_SHADOW_CYQ" in ff_data, "缺少 ENABLE_SHADOW_CYQ 特性开关"
    assert "ENABLE_EVENT_BUS" in ff_data, "缺少 ENABLE_EVENT_BUS 特性开关"


def main():
    print("==================================================")
    print("  QUANT RADAR (jiankong) 审计与实战加固深度验证套件")
    print("==================================================")
    for i in range(1, 13):
        func_name = f"test_{i:02d}_"
        matching = [f for f in globals() if f.startswith(func_name)]
        if matching:
            globals()[matching[0]]()
            print(f"[OK] {matching[0]} 验证通过！")
    print("\n==================================================")
    print("  🎉 全部 12 项金融逻辑、跨市场时段、架构并发与 Phase 0 门禁验证 100% 通过！")
    print("==================================================")


if __name__ == "__main__":
    main()


def test_13_hk_2026_12_28_trading_and_truthfulness():
    """13. 2026-12-28 港股交易日校验、罗盘无编造、CYQ与来源保真测试"""
    from datetime import date
    from scripts.market_session import is_hk_trading_day, get_market_session
    from scripts.macro_compass import MacroCompassEngine
    from scripts.cyq_engine import compute_cyq
    from scripts.aihot_engine import aihot_engine

    assert is_hk_trading_day(date(2026, 12, 28)) is True, "2026-12-28 为港股正常交易日"
    sess = get_market_session(datetime(2026, 12, 28, 11, 10, 0))
    assert sess["hk"]["is_trading"] is True
    assert "港股港股" not in sess["session_label"]

    mc = MacroCompassEngine()
    default_status = mc.get_full_status()
    assert "sentiment" not in default_status
    mc.update_from_quotes({
        "HSI.HK": {"pct_change": -1.0},
        "HSTECH.HK": {"pct_change": -2.5},
    })
    assert mc.get_full_status()["hk_style"]["bias"] == "恒指偏强"

    cyq = compute_cyq([], latest_price=10.0)
    assert cyq["status"] == "insufficient_data"
    assert cyq["profit_ratio"] is None

    s_name, s_type = aihot_engine.detect_wechat_or_authority_source(
        "SMM 上海有色网消息", "新浪财经·7x24快讯", "market_quote"
    )
    assert s_name == "新浪财经·7x24快讯" and s_type == "market_quote"


def test_14_failover_breadth_attribution_and_pnl():
    """14. 多源熔断备援、新浪解析、预警归因与持仓盈亏单元测试"""
    from scripts.quote_provider import SourceCircuitBreaker, parse_sina_lines
    from scripts.alert_engine import _TYPE_LABELS
    from scripts.web_server import _build_alert_attribution

    cb = SourceCircuitBreaker(failure_threshold=2, recovery_timeout=10.0)
    assert cb.allow_primary(now=0.0) is True
    assert cb.record_failure(now=1.0) is False
    assert cb.record_failure(now=2.0) is True
    assert cb.allow_primary(now=5.0) is False
    assert cb.allow_primary(now=13.0) is True
    cb.record_success()
    assert cb.status(now=14.0)["state"] == "closed"

    sina_lines = [
        'var hq_str_sh600519="贵州茅台,1531.03,1531.49,1526.41,1548.58,1519.00,0,0,1888023,2894426320,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2026-12-28,11:30:00,00,";'
    ]
    smap = {"sh600519": {"code": "600519.SH", "name": "贵州茅台"}}
    parsed = parse_sina_lines(sina_lines, smap, "2026-12-28", "12:00:00", "2026-12-28 12:00:00")
    assert "600519.SH" in parsed
    assert parsed["600519.SH"]["quote_source"] == "sina_fallback"
    assert parsed["600519.SH"]["price"] == 1526.41

    assert "turnover_rate" in _TYPE_LABELS and "volume_ratio" in _TYPE_LABELS
    attr = _build_alert_attribution("600519.SH", "贵州茅台", {"volume_ratio": 1.36, "turnover_rate": 0.15, "amplitude": 1.93})
    assert "量比 1.36" in attr["summary"]


def test_15_orderbook_and_minute_parser():
    """15. 腾讯五档盘口解析与分时接口数据结构测试"""
    from scripts.quote_provider import parse_tencent_lines
    parts = [""] * 50
    parts[1] = "三维化学"
    parts[3] = "4.60"
    parts[4] = "4.61"
    parts[9], parts[10] = "4.59", "120"
    parts[11], parts[12] = "4.58", "300"
    parts[19], parts[20] = "4.60", "80"
    parts[21], parts[22] = "4.61", "210"
    parts[30] = "20261228113000"
    parts[32] = "-0.22"
    parts[33] = "4.68"
    parts[34] = "4.55"
    line = f'v_sz002469="{"~".join(parts)}";'
    smap = {"sz002469": {"code": "002469.SZ", "name": "三维化学"}}
    parsed = parse_tencent_lines([line], smap, "2026-12-28", "12:00:00", "2026-12-28 12:00:00")
    ob = parsed["002469.SZ"]["orderbook"]
    assert ob is not None
    assert ob["bids"][0] == [4.59, 120]
    assert ob["asks"][0] == [4.60, 80]


def test_16_tech_signals_and_macro_anchors():
    """16. 本地日K技术面标签与宏观定价锚解析测试"""
    from scripts.tech_signals import tech_signals
    from scripts.quote_provider import parse_macro_anchor_lines

    tech_signals.warm_up()
    m = tech_signals.compute_tech_metrics("002469.SZ", 4.60)
    assert m["ma20_bias_pct"] is not None
    assert m["drawdown_1y_pct"] is not None
    assert m["volatility_20d_pct"] is not None

    lines = [
        'var hq_str_fx_susdcnh="13:13:36,6.686900,6.687000,6.684500,115,6.684400,6.689500,6.678000,6.686900,离岸人民币（香港）,0.040000,0.002400,0.00172,,6.995700,6.642700,,2026-12-28";',
        'var hq_str_hf_GC="3623.904,,3625.900,3626.300,3659.900,3597.500,13:13:43,3646.700,3659.700,0,3,2,2026-12-28,纽约黄金,0";',
        'var hq_str_hf_CL="81.030,,81.000,81.010,81.380,79.890,13:13:46,80.930,80.930,0,1,5,2026-12-28,纽约原油,0";',
    ]
    anchors = parse_macro_anchor_lines(lines)
    assert len(anchors) == 3
    assert [a["code"] for a in anchors] == ["USDCNH", "COMEX_GOLD", "WTI_OIL"]

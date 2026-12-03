# -*- coding: utf-8 -*-
"""PushPlus 官方频率限制适配 (滑动窗口 / 合并积压 / 频率拒绝冷却重发 / 日额度封顶) 回归测试"""
import json
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.push_notifier import PushNotifier


def _make(tmp_path, **limits):
    cfg = tmp_path / "push_config.json"
    cfg.write_text(json.dumps({
        "debounce_seconds": 0,
        "pushplus_limits": limits,
        "channels": {"console": False, "desktop_toast": False, "pushplus_token": "tok"},
    }), encoding="utf-8")
    return PushNotifier(config_path=cfg)


def test_pushplus_sliding_window_and_merge(tmp_path):
    n = _make(tmp_path, window_seconds=2, max_per_window=2, cooldown_on_reject_seconds=1)
    calls = []
    n._send_pushplus = lambda token, title, content, url=None: (calls.append((time.time(), title, content)) or (True, "ok"))

    for i in range(8):
        n.send(f"异动{i}", f"内容{i}", stock_code=f"60000{i}.SH", event_type="PRICE_SURGE")
    assert n.flush(timeout=15)

    # 任意 2 秒窗口内请求数 <= 2
    ts = [c[0] for c in calls]
    for i, t in enumerate(ts):
        assert sum(1 for x in ts if t <= x < t + 2) <= 2
    # 8 条消息全部送达 (积压被合并而非丢弃)
    delivered = "".join(c[1] + c[2] for c in calls)
    assert all(f"内容{i}" in delivered for i in range(8))
    assert len(calls) < 8
    assert any("【合并" in c[1] for c in calls)


def test_pushplus_rate_reject_cooldown_then_retry(tmp_path):
    n = _make(tmp_path, window_seconds=1, max_per_window=5, cooldown_on_reject_seconds=1)
    calls = []

    def fake(token, title, content, url=None):
        calls.append(time.time())
        if len(calls) == 1:
            return False, "PushPlus 微信推送被拒: code=999, msg=服务端验证错误, data=推送频率过快,请降低推送频率"
        return True, "ok"

    n._send_pushplus = fake
    n.send("中国铀业异动", "内容", stock_code="001280.SZ", event_type="PRICE_SURGE")
    assert n.flush(timeout=10)
    assert len(calls) == 2
    assert calls[1] - calls[0] >= 0.9  # 冷却后才重发


def test_pushplus_daily_cap_stops_requests(tmp_path):
    n = _make(tmp_path, window_seconds=1, max_per_window=5, daily_max=2)
    calls = []
    n._send_pushplus = lambda token, title, content, url=None: (calls.append(title) or (True, "ok"))
    for i in range(3):
        n.send(f"T{i}", f"C{i}", stock_code=f"00000{i}.SZ", event_type="X")
        n.flush(timeout=5)
    assert len(calls) == 2
    quota = json.loads((tmp_path / "scratch" / "pushplus_quota.json").read_text(encoding="utf-8"))
    assert quota["count"] == 2


def test_pushplus_same_content_hourly_limit(tmp_path):
    n = _make(tmp_path, window_seconds=1, max_per_window=10, same_content_per_hour=3)
    calls = []
    n._send_pushplus = lambda token, title, content, url=None: (calls.append(title) or (True, "ok"))
    for i in range(5):
        n.send("同标题", "完全相同内容", stock_code="600519.SH", event_type=f"E{i}")
        n.flush(timeout=5)
    assert len(calls) == 3


def test_push_config_bool_false_overrides_default(tmp_path):
    n = _make(tmp_path, window_seconds=1)
    assert n.config["channels"]["console"] is False
    assert n.config["channels"]["desktop_toast"] is False


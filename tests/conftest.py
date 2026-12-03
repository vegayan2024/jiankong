# -*- coding: utf-8 -*-
"""测试全局隔离：禁止任何测试真实调用 PushPlus 外网接口（否则会消耗日 200 次额度并触发频率限制）。"""
import pytest


@pytest.fixture(autouse=True)
def _block_real_pushplus(monkeypatch):
    from scripts.push_notifier import PushNotifier
    import subprocess
    monkeypatch.setattr(PushNotifier, "_send_pushplus",
                        lambda self, token, title, content, url=None: (True, "pytest stub"))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: None)
    yield

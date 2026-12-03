# -*- coding: utf-8 -*-
"""
多通道统一消息推送适配器 (Push Notifier)
======================================
支持通道：
  1. 微信 PushPlus 直推 (第一顺位通道，公众号模板消息卡片)
  2. 控制台富文本与日志记录 (默认)
  3. Windows 原生桌面弹窗通知 (PowerShell Toast / 终端提示音)
  4. 飞书自定义机器人 Webhook (支持富文本交互卡片)
  5. 企业微信自定义机器人 Webhook (Markdown 格式)
  6. 钉钉自定义机器人 Webhook
  7. Bark (iOS 极简推送客户端)
  8. WxPusher (微信公众平台模板消息推送)

防骚扰与降级纪律：
  - 第一顺位 PushPlus 优先推送，若未成功触发明确告警拦截并中止静默降级，确保透明可控；
  - 内置智能防抖 (Debounce) 与时间戳滑动窗口，同一标的同一事件类型在设定窗口期内（默认10分钟）自动合并去重。

PushPlus 官方频率限制 (实名非会员，请求次数含失败请求) 与本模块对应策略：
  - 1 分钟内最多 5 次请求      -> 滑动窗口限流 (默认 60s/4 次，留 1 次余量)，排队期间积压消息合并为一条发送；
  - 相同内容 1 小时内最多 3 条 -> 同内容小时计数，超限不再请求；
  - 微信渠道每日 200 次请求  -> 日计数 (默认 190 次封顶，超 200 将导致当日、超 2000 导致 7 天封禁)，计数落盘跨重启保持；
  - 服务端返回"推送频率过快"   -> 冷却 (默认 65s) 后消息回队重发，不丢弃。
  以上参数可在 push_config.json 的 "pushplus_limits" 中覆盖 (会员可改为 window_seconds=10, daily_max=1900)。
"""

import os
import re
import sys
import time
import json
import logging
import hashlib
import threading
import urllib.request
import subprocess
from collections import deque
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional, List, Tuple

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

logger = logging.getLogger("PushNotifier")
CONFIG_FILE = Path(__file__).resolve().parent.parent / "push_config.json"

PUSHPLUS_DEFAULT_LIMITS = {
    "window_seconds": 60,             # 官方: 1 分钟内最多 5 次请求 (会员 10 秒 5 次)
    "max_per_window": 4,              # 留 1 次余量抗时钟偏差
    "daily_max": 190,                 # 官方: 实名用户微信渠道日 200 次 (会员 2000)
    "same_content_per_hour": 3,       # 官方: 相同内容 1 小时最多 3 条
    "cooldown_on_reject_seconds": 65, # 服务端报"频率过快"后冷却
    "max_merge": 10,                  # 单次合并推送最多消息数
    "max_retry": 3,                   # 被限流拒绝后最多重发轮次
}


class PushNotifier:
    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or CONFIG_FILE
        self.config = self._load_config()
        self._sent_cache: Dict[str, float] = {}  # 记录 key -> timestamp
        self._lock = threading.Lock()
        self.debounce_seconds = self.config.get("debounce_seconds", 600)  # 默认10分钟防抖

        # PushPlus 限流队列状态
        self.pp_limits = dict(PUSHPLUS_DEFAULT_LIMITS)
        self.pp_limits.update(self.config.get("pushplus_limits") or {})
        self._pp_cond = threading.Condition()
        self._pp_queue: deque = deque()
        self._pp_worker: Optional[threading.Thread] = None
        self._pp_inflight = False
        self._pp_req_times: deque = deque()        # 最近请求时间戳 (含失败请求)
        self._pp_cooldown_until = 0.0
        self._pp_content_hits: Dict[str, List[float]] = {}
        self._pp_daily_date = datetime.now().strftime("%Y-%m-%d")
        self._pp_daily_count = 0
        self._pp_quota_notified_date: Optional[str] = None
        self._pp_quota_file = self.config_path.parent / "scratch" / "pushplus_quota.json"
        self._load_pp_quota()

    def _load_config(self) -> Dict[str, Any]:
        """加载推送配置 (优先加载本地 .env 环境变量)"""
        env_file = Path(__file__).resolve().parent.parent / ".env"
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip("'\"")
                        if k and k not in os.environ:
                            os.environ[k] = v
            except Exception:
                pass

        default_config = {
            "enabled": True,
            "debounce_seconds": 600,
            "channels": {
                "console": True,
                "desktop_toast": True,
                "pushplus_token": os.environ.get("PUSHPLUS_TOKEN", "").strip(),
                "wxpusher_app_token": os.environ.get("WXPUSHER_APP_TOKEN", "").strip(),
                "wxpusher_uids": [x for x in os.environ.get("WXPUSHER_UIDS", "").split(",") if x.strip()],
                "feishu_webhook": os.environ.get("FEISHU_WEBHOOK", "").strip(),
                "wecom_webhook": os.environ.get("WECOM_WEBHOOK", "").strip(),
                "dingtalk_webhook": os.environ.get("DINGTALK_WEBHOOK", "").strip(),
                "bark_url": os.environ.get("BARK_URL", "").strip()
            }
        }
        if self.config_path.exists():
            try:
                user_cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
                # 先暂存 .env 派生的 channels，避免 update() 用 JSON 中的空值整体覆盖
                env_channels = dict(default_config["channels"])
                user_channels = user_cfg.pop("channels", None) or {}
                default_config.update(user_cfg)
                default_config["channels"] = env_channels
                # 嵌套 channels 增量合并：若 JSON 中为空但已从 .env 读取到有效值，则保留 .env 中的有效值
                for ck, cv in user_channels.items():
                    if isinstance(cv, bool) or cv or not env_channels.get(ck):
                        env_channels[ck] = cv
            except Exception as e:
                logger.warning(f"读取推送配置 {self.config_path} 异常: {e}")
        else:
            # 首次生成模板配置文件
            try:
                self.config_path.write_text(json.dumps(default_config, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        return default_config

    def _is_duplicate(self, dedup_key: str) -> bool:
        """检查是否在防抖窗口期内（线程安全，防止 push_executor 双线程并发竞态）"""
        now = time.time()
        with self._lock:
            last_time = self._sent_cache.get(dedup_key, 0)
            if now - last_time < self.debounce_seconds:
                return True
            self._sent_cache[dedup_key] = now
            if len(self._sent_cache) > 1000:
                cutoff = now - self.debounce_seconds
                self._sent_cache = {k: ts for k, ts in self._sent_cache.items() if ts >= cutoff}
            return False

    def send(self, title: str, content: str, level: str = "INFO",
             stock_code: Optional[str] = None, event_type: str = "GENERAL",
             url: Optional[str] = None) -> bool:
        """
        统一推送分发入口
        :param title: 标题
        :param content: 详细内容
        :param level: 级别 (INFO, WARNING, ALERT, URGENT)
        :param stock_code: 关联股票代码 (如 002408.SZ)
        :param event_type: 事件类型 (PRICE_SURGE, PRICE_DROP, ANNOUNCEMENT, NEWS)
        :param url: 相关链接 (公告或新闻链接)
        """
        # 1. 防抖检测
        dedup_key = f"{stock_code or 'GLOBAL'}:{event_type}:{title}"
        if self._is_duplicate(dedup_key):
            logger.debug(f"[PushNotifier] 命中防抖规则，静默忽略: {dedup_key}")
            return False

        channels = self.config.get("channels", {})
        now_str = datetime.now().strftime("%H:%M:%S")

        level_icons = {
            "INFO": "ℹ️",
            "WARNING": "⚠️",
            "ALERT": "🚨",
            "URGENT": "🔥"
        }
        icon = level_icons.get(level.upper(), "📢")
        formatted_title = f"{icon} 【{level}】{title}"

        # 2. 控制台输出
        if channels.get("console", True):
            print(f"\n========================================================")
            print(f"[{now_str}] {formatted_title}")
            if stock_code:
                print(f"标的代码: {stock_code}")
            print(f"内容详情:\n{content}")
            if url:
                print(f"原文链接: {url}")
            print(f"========================================================\n")

        # 3. 第一顺位推送：微信 PushPlus (经限流队列异步发送，失败由队列线程弹窗显式告警)
        pushplus_token = channels.get("pushplus_token")
        if pushplus_token:
            self._enqueue_pushplus(pushplus_token, title, content, url)

        # 4. Windows 原生桌面 Toast 弹窗
        if channels.get("desktop_toast", True) and sys.platform == "win32":
            self._send_windows_toast(title, content)

        # 5. 飞书 Webhook 机器人
        feishu_url = channels.get("feishu_webhook")
        if feishu_url:
            self._send_feishu(feishu_url, formatted_title, content, url)

        # 6. 企业微信 Webhook 机器人
        wecom_url = channels.get("wecom_webhook")
        if wecom_url:
            self._send_wecom(wecom_url, formatted_title, content, url)

        # 7. 钉钉 Webhook 机器人
        ding_url = channels.get("dingtalk_webhook")
        if ding_url:
            self._send_dingtalk(ding_url, formatted_title, content, url)

        # 8. Bark (iOS 手机端推送)
        bark_url = channels.get("bark_url")
        if bark_url:
            self._send_bark(bark_url, title, content, url)

        # 9. WxPusher (微信服务号消息)
        wx_token = channels.get("wxpusher_app_token")
        wx_uids = channels.get("wxpusher_uids", [])
        if wx_token and wx_uids:
            self._send_wxpusher(wx_token, wx_uids, formatted_title, content, url)

        return True

    def _send_windows_toast(self, title: str, content: str):
        """通过 Windows PowerShell 触发系统原生弹窗提醒"""
        try:
            # 净化字符防止脚本注入
            clean_title = re.sub(r'[\r\n\'"`$]', ' ', title)[:60]
            clean_msg = re.sub(r'[\r\n\'"`$]', ' ', content)[:180]
            
            ps_script = f"""
            [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
            $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
            $textNodes = $template.GetElementsByTagName("text")
            $textNodes.Item(0).AppendChild($template.CreateTextNode('{clean_title}')) > $null
            $textNodes.Item(1).AppendChild($template.CreateTextNode('{clean_msg}')) > $null
            $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
            [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('FinancialMonitor').Show($toast)
            """
            subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def _send_feishu(self, webhook_url: str, title: str, content: str, url: Optional[str] = None):
        """向飞书机器人发送富文本卡片"""
        try:
            card = {
                "msg_type": "interactive",
                "card": {
                    "header": {"title": {"tag": "plain_text", "content": title}},
                    "elements": [
                        {"tag": "div", "text": {"tag": "lark_md", "content": content}}
                    ]
                }
            }
            if url:
                card["card"]["elements"].append({
                    "tag": "action",
                    "actions": [{
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "查看公告/快讯原文"},
                        "type": "primary",
                        "url": url
                    }]
                })
            req = urllib.request.Request(webhook_url,
                                         data=json.dumps(card).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning(f"飞书推送失败: {e}")

    def _send_wecom(self, webhook_url: str, title: str, content: str, url: Optional[str] = None):
        """向企业微信机器人发送 Markdown 消息"""
        try:
            md_text = f"### {title}\n{content}"
            if url:
                md_text += f"\n\n[点击查看原文]({url})"
            payload = {
                "msgtype": "markdown",
                "markdown": {"content": md_text}
            }
            req = urllib.request.Request(webhook_url,
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning(f"企业微信推送失败: {e}")

    def _send_bark(self, base_url: str, title: str, content: str, url: Optional[str] = None):
        """向 Bark (iOS) 发送即时推送"""
        try:
            clean_base = base_url.rstrip("/")
            payload = {
                "title": title,
                "body": content,
                "group": "自选股即时推送",
                "icon": "https://img.icons8.com/fluency/96/bullish.png"
            }
            if url:
                payload["url"] = url
            req = urllib.request.Request(f"{clean_base}/push",
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning(f"Bark 推送失败: {e}")

    def _send_wxpusher(self, token: str, uids: List[str], title: str, content: str, url: Optional[str] = None):
        """向 WxPusher 微信服务号发送模板消息"""
        try:
            payload = {
                "appToken": token,
                "content": f"## {title}\n\n{content}" + (f"\n\n[查看原文]({url})" if url else ""),
                "summary": title[:20],
                "contentType": 3,
                "uids": uids
            }
            if url:
                payload["url"] = url
            req = urllib.request.Request("https://wxpusher.zjiecode.com/api/send/message",
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning(f"WxPusher 推送失败: {e}")


    # ------------------------------------------------------------------
    # PushPlus 限流队列
    # ------------------------------------------------------------------
    def _load_pp_quota(self):
        """恢复当日请求计数与最近请求时间戳，防止重启后瞬间连发触发限流"""
        try:
            if self._pp_quota_file.exists():
                data = json.loads(self._pp_quota_file.read_text(encoding="utf-8"))
                if data.get("date") == self._pp_daily_date:
                    self._pp_daily_count = int(data.get("count", 0))
                now = time.time()
                win = self.pp_limits["window_seconds"]
                self._pp_req_times.extend(t for t in data.get("recent", []) if now - t < win)
                self._pp_cooldown_until = float(data.get("cooldown_until", 0.0))
        except Exception as e:
            logger.debug(f"读取 PushPlus 配额记录失败: {e}")

    def _save_pp_quota(self):
        try:
            self._pp_quota_file.parent.mkdir(parents=True, exist_ok=True)
            self._pp_quota_file.write_text(json.dumps({
                "date": self._pp_daily_date,
                "count": self._pp_daily_count,
                "recent": list(self._pp_req_times),
                "cooldown_until": self._pp_cooldown_until,
            }), encoding="utf-8")
        except Exception as e:
            logger.debug(f"写入 PushPlus 配额记录失败: {e}")

    def _notify_pp_failure(self, title: str, reason: str):
        logger.error(f"[PushNotifier] ⚠️ 第一顺位 PushPlus 推送失败: {reason}")
        if self.config.get("channels", {}).get("desktop_toast", True) and sys.platform == "win32":
            self._send_windows_toast("【推送失败】PushPlus 第一推送未成功", f"{title}\n原因: {reason}")

    def _enqueue_pushplus(self, token: str, title: str, content: str, url: Optional[str]):
        with self._pp_cond:
            self._pp_queue.append({"token": token, "title": title, "content": content, "url": url, "retry": 0})
            if self._pp_worker is None or not self._pp_worker.is_alive():
                self._pp_worker = threading.Thread(target=self._pp_worker_loop, name="pushplus_rate_limiter", daemon=True)
                self._pp_worker.start()
            self._pp_cond.notify_all()

    def _pp_wait_seconds(self, now: float) -> float:
        """距离下一个可用请求槽位的等待秒数 (调用方持有 _pp_cond)"""
        win = self.pp_limits["window_seconds"]
        while self._pp_req_times and now - self._pp_req_times[0] >= win:
            self._pp_req_times.popleft()
        wait = max(0.0, self._pp_cooldown_until - now)
        if len(self._pp_req_times) >= self.pp_limits["max_per_window"]:
            wait = max(wait, self._pp_req_times[0] + win - now + 0.5)
        return wait

    def _pp_worker_loop(self):
        while True:
            with self._pp_cond:
                while not self._pp_queue:
                    if not self._pp_cond.wait(timeout=300):
                        if not self._pp_queue:
                            self._pp_worker = None
                            return
                wait = self._pp_wait_seconds(time.time())
                if wait > 0:
                    self._pp_cond.wait(timeout=wait)
                    continue

                today = datetime.now().strftime("%Y-%m-%d")
                if today != self._pp_daily_date:
                    self._pp_daily_date, self._pp_daily_count = today, 0
                batch = [self._pp_queue.popleft() for _ in range(min(len(self._pp_queue), self.pp_limits["max_merge"]))]

                if self._pp_daily_count >= self.pp_limits["daily_max"]:
                    over_quota = True
                else:
                    over_quota = False
                    self._pp_inflight = True
                    self._pp_req_times.append(time.time())
                    self._pp_daily_count += 1
                    self._save_pp_quota()

            try:
                if over_quota:
                    reason = f"今日 PushPlus 请求已达上限 {self.pp_limits['daily_max']} 次 (官方日限 200)，为防封禁已停止微信推送，本批 {len(batch)} 条仅本地提示"
                    logger.error(f"[PushNotifier] {reason}")
                    if self._pp_quota_notified_date != self._pp_daily_date:
                        self._pp_quota_notified_date = self._pp_daily_date
                        self._notify_pp_failure(batch[0]["title"], reason)
                    continue

                title, content, url = self._merge_pp_batch(batch)
                if not self._check_same_content(content):
                    # 未发请求，回退计数
                    with self._pp_cond:
                        if self._pp_req_times:
                            self._pp_req_times.pop()
                        self._pp_daily_count = max(0, self._pp_daily_count - 1)
                        self._save_pp_quota()
                    logger.warning(f"[PushNotifier] 相同内容 1 小时内已达 {self.pp_limits['same_content_per_hour']} 条上限，跳过: {title}")
                    continue

                ok, msg = self._send_pushplus(batch[0]["token"], title, content, url)
                if ok:
                    logger.info(f"[PushNotifier] ✅ 第一顺位 PushPlus 推送成功: {title}")
                    continue

                if "频率" in msg or "code=999" in msg:
                    retry_items = [dict(it, retry=it["retry"] + 1) for it in batch if it["retry"] < self.pp_limits["max_retry"]]
                    dropped = len(batch) - len(retry_items)
                    with self._pp_cond:
                        self._pp_cooldown_until = time.time() + self.pp_limits["cooldown_on_reject_seconds"]
                        self._pp_queue.extendleft(reversed(retry_items))
                        self._save_pp_quota()
                    logger.warning(f"[PushNotifier] PushPlus 限流拒绝，冷却 {self.pp_limits['cooldown_on_reject_seconds']}s 后重发 {len(retry_items)} 条: {msg}")
                    if dropped:
                        self._notify_pp_failure(title, f"{msg} (重试 {self.pp_limits['max_retry']} 次仍被拒，放弃 {dropped} 条)")
                else:
                    self._notify_pp_failure(title, msg)
            finally:
                with self._pp_cond:
                    self._pp_inflight = False
                    self._pp_cond.notify_all()

    def _check_same_content(self, content: str) -> bool:
        """相同内容 1 小时内最多 N 条"""
        now = time.time()
        key = hashlib.md5(content.encode("utf-8")).hexdigest()
        hits = [t for t in self._pp_content_hits.get(key, []) if now - t < 3600]
        if len(hits) >= self.pp_limits["same_content_per_hour"]:
            self._pp_content_hits[key] = hits
            return False
        hits.append(now)
        self._pp_content_hits[key] = hits
        if len(self._pp_content_hits) > 500:
            self._pp_content_hits = {k: v for k, v in self._pp_content_hits.items() if v and now - v[-1] < 3600}
        return True

    def flush(self, timeout: float = 30.0) -> bool:
        """等待 PushPlus 队列与在途请求全部发送完毕 (脚本单次运行/测试用)"""
        deadline = time.time() + timeout
        with self._pp_cond:
            while self._pp_queue or self._pp_inflight:
                remaining = deadline - time.time()
                if remaining <= 0:
                    return False
                self._pp_cond.wait(timeout=min(remaining, 0.5))
            return True

    @staticmethod
    def _merge_pp_batch(batch: List[Dict[str, Any]]) -> Tuple[str, str, Optional[str]]:
        """限流期间积压的多条消息合并为一条 (仅占 1 次请求配额)"""
        if len(batch) == 1:
            it = batch[0]
            return it["title"], it["content"], it["url"]
        title = f"【合并{len(batch)}条】{batch[0]['title']}"[:95]
        parts = []
        for i, it in enumerate(batch, 1):
            seg = f"### {i}. {it['title']}\n{it['content']}"
            if it.get("url"):
                seg += f"\n\n[查看原文]({it['url']})"
            parts.append(seg)
        return title, "\n\n---\n\n".join(parts), None

    def _send_pushplus(self, token: str, title: str, content: str, url: Optional[str] = None) -> Tuple[bool, str]:
        """向微信 PushPlus (第一顺位通道) 发送消息"""
        try:
            api_url = "https://www.pushplus.plus/send"
            full_content = content
            if url:
                full_content += f"\n\n[点击查看官方信披/快讯原文]({url})"
            payload = {
                "token": token,
                "title": title,
                "content": full_content,
                "template": "markdown"
            }
            req = urllib.request.Request(
                api_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("code") == 200:
                    msg = f"PushPlus 微信推送成功 (msgId: {data.get('data')})"
                    logger.info(msg)
                    return True, msg
                else:
                    err_msg = f"PushPlus 微信推送被拒: code={data.get('code')}, msg={data.get('msg')}, data={data.get('data')}"
                    logger.warning(err_msg)
                    return False, err_msg
        except Exception as e:
            err_msg = f"PushPlus 推送异常: {e}"
            logger.warning(err_msg)
            return False, err_msg

    def _send_dingtalk(self, webhook_url: str, title: str, content: str, url: Optional[str] = None):
        """向钉钉机器人发送 Markdown 消息"""
        try:
            md_text = f"### {title}\n{content}"
            if url:
                md_text += f"\n\n[点击查看原文]({url})"
            payload = {
                "msgtype": "markdown",
                "markdown": {
                    "title": title[:30],
                    "text": md_text
                }
            }
            req = urllib.request.Request(webhook_url,
                                         data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning(f"钉钉推送失败: {e}")


# 全局单例
push_notifier = PushNotifier()

if __name__ == "__main__":
    print("=== 测试统一消息推送适配器 (PushPlus 第一顺位) ===")
    ok = push_notifier.send(
        title="齐翔腾达 (002408.SZ) 盘中急拉异动测试",
        content="• 当前最新价: 5.25 元 (日涨跌幅: +4.12%)\n• 异动触发: 3分钟内急拉超过 2.3%，伴随成交量急剧放大。\n• 推送通道: 微信 PushPlus (第一顺位直推)",
        level="ALERT",
        stock_code="002408.SZ",
        event_type="TEST_PUSHPLUS"
    )
    push_notifier.flush(timeout=90)
    if ok:
        print("✅ 已提交 PushPlus 限流队列 (发送结果见上方日志)！")
    else:
        print("❌ 第一顺位 PushPlus 推送失败！")

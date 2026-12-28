"""
QUANT RADAR (Jiankong) - 盘中风格与结构透视引擎 (Macro & Style Compass)
仅基于实时行情计算客观的盘中风格强弱对比：
1. A股大小盘分化 (国证2000 / 中证1000 vs 沪深300)
2. A股价值成长分化 (中证红利 vs 创业板指 / 科创50)
3. 港股结构风向 (恒生科技指数 vs 恒生指数)
严禁编造历史分位 P 值、主观投资建议或未来时间戳。
"""

import os
import json
import time
import logging
from typing import Dict, Any

logger = logging.getLogger("macro_compass")
logger.setLevel(logging.INFO)

CACHE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scratch", "macro_compass_cache.json")


class MacroCompassEngine:
    """
    实时盘面风格与结构透视引擎（100% 基于实时行情客观计算）
    """
    def __init__(self):
        self._ensure_cache_dir()
        self.cached_state: Dict[str, Any] = self._default_state()

    def _ensure_cache_dir(self):
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)

    def _default_state(self) -> Dict[str, Any]:
        return {
            "update_time": None,
            "market_cap_style": {
                "bias": None,
                "bias_code": None,
                "bias_score": None,
                "benchmark": "国证2000/中证1000 vs 沪深300",
                "intraday_spread": None,
                "intraday_status": "等待实时行情计算",
            },
            "growth_value_style": {
                "bias": None,
                "bias_code": None,
                "bias_score": None,
                "benchmark": "中证红利 vs 创业板指/科创50",
                "intraday_spread": None,
                "intraday_status": "等待实时行情计算",
            },
            "hk_style": {
                "bias": None,
                "bias_code": None,
                "benchmark": "恒生科技 vs 恒生指数",
                "hsi_pct": None,
                "hstech_pct": None,
                "intraday_spread": None,
                "intraday_status": "等待实时行情计算",
            },
            "southbound_ah": {
                "ah_premium_index": None,
                "ah_premium_change": None,
                "ah_premium_desc": None,
            },
            "macro_anchors": [],
            "source": "本地实时行情指数比价计算",
            "last_sync_time": None,
        }

    def save_cache(self):
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(self.cached_state, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存风格透视缓存失败: {e}")

    def update_from_quotes(self, quotes: Dict[str, Any]):
        """
        基于盘中实时行情客观计算 A股大小盘、价值成长及港股恒科/恒指强弱分化。
        """
        # 1. A股大小盘相对强弱：国证2000 (399303.SZ) / 中证1000 (000852.SH) vs 沪深300 (000300.SH)
        csi300 = quotes.get("000300.SH") or quotes.get("000300")
        csi_small = (
            quotes.get("399303.SZ") or quotes.get("399303") or
            quotes.get("000852.SH") or quotes.get("000852")
        )
        if csi300 and csi_small:
            c300_pct = float(csi300.get("pct_change", csi300.get("change_pct", 0.0)))
            small_pct = float(csi_small.get("pct_change", csi_small.get("change_pct", 0.0)))
            small_name = csi_small.get("name", "小盘")
            diff_mc = round(small_pct - c300_pct, 2)
            self.cached_state["market_cap_style"]["intraday_spread"] = diff_mc
            self.cached_state["market_cap_style"]["bias_score"] = round(max(-1.0, min(1.0, diff_mc / 2.0)), 2)
            if diff_mc >= 0.3:
                self.cached_state["market_cap_style"]["bias"] = "小盘"
                self.cached_state["market_cap_style"]["bias_code"] = "small"
                self.cached_state["market_cap_style"]["intraday_status"] = f"{small_name}强于沪深300 {diff_mc:+.2f}%"
            elif diff_mc <= -0.3:
                self.cached_state["market_cap_style"]["bias"] = "大盘"
                self.cached_state["market_cap_style"]["bias_code"] = "large"
                self.cached_state["market_cap_style"]["intraday_status"] = f"沪深300强于{small_name} +{abs(diff_mc):.2f}%"
            else:
                self.cached_state["market_cap_style"]["bias"] = "均衡"
                self.cached_state["market_cap_style"]["bias_code"] = "equal"
                self.cached_state["market_cap_style"]["intraday_status"] = f"大小盘均衡 ({diff_mc:+.2f}%)"

        # 2. A股价值 vs 成长：中证红利 (000922.SH) vs 创业板指 (399006.SZ) / 科创50 (000688.SH)
        dividend = quotes.get("000922.SH")
        growth = quotes.get("399006.SZ") or quotes.get("000688.SH")
        if dividend and growth:
            div_pct = float(dividend.get("pct_change", dividend.get("change_pct", 0.0)))
            gro_pct = float(growth.get("pct_change", growth.get("change_pct", 0.0)))
            gro_name = growth.get("name", "成长")
            diff_style = round(gro_pct - div_pct, 2)
            self.cached_state["growth_value_style"]["intraday_spread"] = diff_style
            self.cached_state["growth_value_style"]["bias_score"] = round(max(-1.0, min(1.0, diff_style / 2.0)), 2)
            if diff_style >= 0.3:
                self.cached_state["growth_value_style"]["bias"] = "成长"
                self.cached_state["growth_value_style"]["bias_code"] = "growth"
                self.cached_state["growth_value_style"]["intraday_status"] = f"{gro_name}强于红利 {diff_style:+.2f}%"
            elif diff_style <= -0.3:
                self.cached_state["growth_value_style"]["bias"] = "价值"
                self.cached_state["growth_value_style"]["bias_code"] = "value"
                self.cached_state["growth_value_style"]["intraday_status"] = f"红利价值强于{gro_name} +{abs(diff_style):.2f}%"
            else:
                self.cached_state["growth_value_style"]["bias"] = "均衡"
                self.cached_state["growth_value_style"]["bias_code"] = "balanced"
                self.cached_state["growth_value_style"]["intraday_status"] = f"成长与价值均衡 ({diff_style:+.2f}%)"

        # 3. 港股结构风向：恒生科技指数 (HSTECH.HK) vs 恒生指数 (HSI.HK)
        hsi = quotes.get("HSI.HK")
        hstech = quotes.get("HSTECH.HK") or quotes.get("513180.SH")
        if hsi and hstech:
            hsi_pct = float(hsi.get("pct_change", hsi.get("change_pct", 0.0)))
            tech_pct = float(hstech.get("pct_change", hstech.get("change_pct", 0.0)))
            diff_hk = round(tech_pct - hsi_pct, 2)
            self.cached_state["hk_style"]["hsi_pct"] = round(hsi_pct, 2)
            self.cached_state["hk_style"]["hstech_pct"] = round(tech_pct, 2)
            self.cached_state["hk_style"]["intraday_spread"] = diff_hk
            if diff_hk >= 0.3:
                self.cached_state["hk_style"]["bias"] = "恒科领涨"
                self.cached_state["hk_style"]["bias_code"] = "tech"
                self.cached_state["hk_style"]["intraday_status"] = f"恒科 {tech_pct:+.2f}% 强于恒指 {hsi_pct:+.2f}%"
            elif diff_hk <= -0.3:
                self.cached_state["hk_style"]["bias"] = "恒指偏强"
                self.cached_state["hk_style"]["bias_code"] = "hsi"
                self.cached_state["hk_style"]["intraday_status"] = f"恒指 {hsi_pct:+.2f}% 强于恒科 {tech_pct:+.2f}%"
            else:
                self.cached_state["hk_style"]["bias"] = "港股同步"
                self.cached_state["hk_style"]["bias_code"] = "sync"
                self.cached_state["hk_style"]["intraday_status"] = f"恒指 {hsi_pct:+.2f}% / 恒科 {tech_pct:+.2f}%"

        # 4. 恒生AH溢价指数（仅当实际获取到有效价格时更新，不编造默认文案）
        ah_index = quotes.get("HSAHP.HK")
        if ah_index:
            ah_price = float(ah_index.get("price", 0.0))
            ah_pct = float(ah_index.get("pct_change", ah_index.get("change_pct", 0.0)))
            if ah_price > 0:
                self.cached_state["southbound_ah"]["ah_premium_index"] = ah_price
                self.cached_state["southbound_ah"]["ah_premium_change"] = ah_pct
                self.cached_state["southbound_ah"]["ah_premium_desc"] = (
                    f"AH股溢价指数 {ah_price:.2f} ({ah_pct:+.2f}%)"
                )

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        self.cached_state["update_time"] = now_str
        self.cached_state["last_sync_time"] = now_str

    def update_macro_anchors(self, anchors: list):
        if anchors:
            self.cached_state["macro_anchors"] = anchors

    def get_summary_pill_text(self) -> str:
        """生成顶部胶囊单行风格摘要（仅展示真实计算结果）。"""
        mc = self.cached_state.get("market_cap_style", {})
        gv = self.cached_state.get("growth_value_style", {})
        hk = self.cached_state.get("hk_style", {})

        mc_bias = mc.get("bias") or "--"
        gv_bias = gv.get("bias") or "--"
        spread = mc.get("intraday_spread")
        hk_bias = hk.get("bias")

        parts = [f"A股:{mc_bias}/{gv_bias}"]
        if spread is not None:
            parts.append(f"小-大:{spread:+.2f}%")
        if hk_bias:
            parts.append(f"港股:{hk_bias}")
        return " | ".join(parts)

    def get_full_status(self) -> Dict[str, Any]:
        return {
            "pill_text": self.get_summary_pill_text(),
            **self.cached_state,
        }


# 全局单例
macro_compass = MacroCompassEngine()

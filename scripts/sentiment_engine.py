# -*- coding: utf-8 -*-
"""
QUANT RADAR (Jiankong) - A股短线情绪周期与连板梯队量化引擎
======================================================
数据源：AkShare 东方财富涨停板池 (stock_zt_pool_em) / 跌停板池 (stock_zt_pool_dtgc_em) / 炸板池 (stock_zt_pool_zbgc_em)
连板梯队口径：当日涨停池 ∪ 上一交易日涨停池中 ≥2 连板但当日未封板者(按上一收盘高度挂入并标注 炸板/未封板)。
所有东财请求统一经过 stock_history_provider.reserve_eastmoney_slot() 令牌桶限流保护。

真实性铁律 (V2.3 治理)：
- 严禁任何硬编码假涨停股、假涨停家数、假跌停家数或写死炸板率 (如 18.5%)；
- 任一子接口不可用时，对应字段返回 None 并在 warnings/error 中显式透传真实原因；
- 全部拉取失败时返回 status="error" 且指标置空，绝不伪造看似正常的兜底数据。
"""

import time
import logging
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger("SentimentEngine")


def _call_em_throttled(fn, label: str, *args, **kwargs):
    """通过全局东财令牌桶限流器执行 AkShare 东财接口调用。"""
    try:
        from scripts.stock_history_provider import reserve_eastmoney_slot
    except ImportError:
        from stock_history_provider import reserve_eastmoney_slot
    reserve_eastmoney_slot(label)
    return fn(*args, **kwargs)


class SentimentEngine:
    def __init__(self):
        self._cache: Optional[Dict[str, Any]] = None
        self._last_fetch_time = 0.0
        self._cache_ttl = 30.0  # 30秒缓存，配合令牌桶防止东财封禁
        self._lock = threading.Lock()

    def _fetch_pool_with_fallback_date(self, ak_module) -> Tuple[Any, Optional[str], Optional[str]]:
        """
        尝试按今日、最近交易日回溯拉取真实涨停板池。
        返回: (zt_df, trade_date_str, error_msg)
        """
        candidates = [datetime.now().strftime("%Y%m%d")]
        try:
            from scripts.market_session import get_prev_trading_date
            prev_d = get_prev_trading_date(market="SH")
            if prev_d:
                prev_compact = prev_d.replace("-", "")
                if prev_compact not in candidates:
                    candidates.append(prev_compact)
        except Exception:
            yest = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
            if yest not in candidates:
                candidates.append(yest)

        last_err = None
        for d_str in candidates:
            try:
                df = _call_em_throttled(ak_module.stock_zt_pool_em, f"ak.stock_zt_pool_em({d_str})", date=d_str)
                if df is not None and not df.empty:
                    return df, f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}", None
            except Exception as e:
                last_err = f"{d_str}: {e}"
                logger.warning(f"拉取涨停池 ({d_str}) 失败: {e}")

        return None, None, last_err or "东财涨停板池返回空数据"

    def _fetch_market_breadth(self) -> Dict[str, Any]:
        """获取 A股两市实时涨跌分布与总成交额 (走东财令牌桶限流，失败如实返回 None)。"""
        now = time.monotonic()
        with self._lock:
            b_cache = getattr(self, "_breadth_cache", None)
            b_time = getattr(self, "_breadth_time", 0.0)
            if b_cache and (now - b_time) < 15.0:
                return b_cache

        import requests as _req
        url = "https://push2.eastmoney.com/api/qt/ulist.np/get"
        params = {
            "fltt": 2,
            "secids": "1.000001,0.399001",
            "fields": "f12,f14,f6,f104,f105,f106",
        }
        try:
            def _do_req():
                return _req.get(
                    url,
                    params=params,
                    headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
                    timeout=5.0,
                )

            resp = _call_em_throttled(_do_req, "eastmoney.market_breadth")
            if resp.status_code == 200:
                diff = ((resp.json() or {}).get("data") or {}).get("diff") or []
                up_total, down_total, flat_total, amt_total = 0, 0, 0, 0.0
                valid_cnt = 0
                for item in diff:
                    u = item.get("f104")
                    d = item.get("f105")
                    fl = item.get("f106")
                    amt = item.get("f6")
                    if u is not None and d is not None:
                        up_total += int(u)
                        down_total += int(d)
                        flat_total += int(fl or 0)
                        amt_total += float(amt or 0.0)
                        valid_cnt += 1
                if valid_cnt > 0:
                    # 顺带拉取全市场涨跌幅区间分布 (东财 getTopicZDFenBu)
                    dist_list = None
                    try:
                        zdf_url = "https://push2ex.eastmoney.com/getTopicZDFenBu?cb=&ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
                        zdf_resp = _call_em_throttled(
                            lambda: _req.get(zdf_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}, timeout=4.0),
                            "eastmoney.zdf_fenbu",
                        )
                        if zdf_resp.status_code == 200:
                            fenbu = ((zdf_resp.json() or {}).get("data") or {}).get("fenbu") or []
                            b_map = {}
                            for entry in fenbu:
                                if isinstance(entry, dict):
                                    for k, v in entry.items():
                                        try:
                                            b_map[int(k)] = int(v)
                                        except Exception:
                                            pass
                            if b_map:
                                labels = {
                                    -11: "跌停", -10: "-10%", -9: "-9%", -8: "-8%", -7: "-7%", -6: "-6%", -5: "-5%",
                                    -4: "-4%", -3: "-3%", -2: "-2%", -1: "-1%", 0: "平盘",
                                    1: "+1%", 2: "+2%", 3: "+3%", 4: "+4%", 5: "+5%", 6: "+6%", 7: "+7%", 8: "+8%", 9: "+9%", 10: "+10%", 11: "涨停",
                                }
                                dist_list = [
                                    {"bucket": bk, "label": labels.get(bk, str(bk)), "count": b_map.get(bk, 0)}
                                    for bk in sorted(b_map.keys())
                                ]
                    except Exception as de:
                        logger.debug(f"涨跌幅分布直方图跳过: {de}")

                    res = {
                        "status": "success",
                        "up_count": up_total,
                        "down_count": down_total,
                        "flat_count": flat_total,
                        "total_count": up_total + down_total + flat_total,
                        "total_amount_yi": round(amt_total / 1e8, 2),
                        "distribution": dist_list,
                        "source": "东方财富两市概况",
                    }
                    with self._lock:
                        self._breadth_cache = res
                        self._breadth_time = now
                    return res
        except Exception as e:
            logger.debug(f"全市场涨跌分布获取失败: {e}")

        return {
            "status": "unavailable",
            "up_count": None,
            "down_count": None,
            "flat_count": None,
            "total_count": None,
            "total_amount_yi": None,
            "source": None,
        }

    def get_sentiment_summary(self) -> Dict[str, Any]:
        """获取当前市场情绪周期聚合数据（100% 真实值或显式错误/缺失，绝不编造）"""
        now = time.time()
        with self._lock:
            if self._cache and (now - self._last_fetch_time < self._cache_ttl):
                return self._cache

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            import akshare as ak
            zt_df, trade_date, zt_err = self._fetch_pool_with_fallback_date(ak)
            if zt_df is None or zt_df.empty or not trade_date:
                return {
                    "status": "error",
                    "source": "AkShare/东方财富涨停板池",
                    "trade_date": None,
                    "updated_at": now_str,
                    "is_stale": False,
                    "error": zt_err or "涨停板池暂不可用",
                    "zt_count": None,
                    "dt_count": None,
                    "broken_count": None,
                    "broken_board_rate": None,
                    "max_height": None,
                    "sentiment_score": None,
                    "sentiment_phase": "数据不可用",
                    "sentiment_icon": "⚠️",
                    "sentiment_color": "#94a3b8",
                    "sentiment_desc": f"真实涨停数据暂不可用（{zt_err or '接口无返回'}），系统拒绝使用虚构数据顶替",
                    "echelons": [],
                }

            code_col = "代码" if "代码" in zt_df.columns else zt_df.columns[1]
            name_col = "名称" if "名称" in zt_df.columns else zt_df.columns[2]
            lbc_col = "连板数" if "连板数" in zt_df.columns else (zt_df.columns[14] if len(zt_df.columns) > 14 else None)
            industry_col = "所属行业" if "所属行业" in zt_df.columns else (zt_df.columns[15] if len(zt_df.columns) > 15 else None)

            # 东财涨停池偶发返回重复行 (实测 20261127)，按代码去重，避免涨停家数虚增
            zt_df = zt_df.drop_duplicates(subset=[code_col], keep="first")
            zt_count = len(zt_df)
            date_compact = trade_date.replace("-", "")
            partial_warnings: List[str] = []

            # 2. 尝试获取真实跌停板池（失败置 None，绝不估算）
            dt_count: Optional[int] = None
            try:
                dt_df = _call_em_throttled(
                    ak.stock_zt_pool_dtgc_em, f"ak.stock_zt_pool_dtgc_em({date_compact})", date=date_compact
                )
                dt_count = len(dt_df) if dt_df is not None else 0
            except Exception as e:
                partial_warnings.append(f"跌停池不可用: {e}")
                logger.debug(f"跌停池拉取失败 ({date_compact}): {e}")

            # 3. 尝试获取真实炸板池并计算真实炸板率（失败置 None，绝不写死 18.5%）
            broken_count: Optional[int] = None
            broken_board_rate: Optional[float] = None
            zb_codes: set = set()
            try:
                zb_df = _call_em_throttled(
                    ak.stock_zt_pool_zbgc_em, f"ak.stock_zt_pool_zbgc_em({date_compact})", date=date_compact
                )
                if zb_df is not None and not zb_df.empty:
                    zb_code_col = "代码" if "代码" in zb_df.columns else zb_df.columns[1]
                    zb_df = zb_df.drop_duplicates(subset=[zb_code_col], keep="first")
                    zb_codes = set(zb_df[zb_code_col].astype(str))
                broken_count = len(zb_df) if zb_df is not None else 0
                denom = zt_count + broken_count
                broken_board_rate = round((broken_count / denom) * 100.0, 1) if denom > 0 else 0.0
            except Exception as e:
                partial_warnings.append(f"炸板池不可用: {e}")
                logger.debug(f"炸板池拉取失败 ({date_compact}): {e}")

            # 3b. 拉取上一交易日涨停池，承接"截至上一收盘仍在连板、但本交易日尚未封板"的个股
            #     (否则盘中梯队只含当日已封板股，昨日高标未回封即从梯队消失，与收盘口径不一致)
            prev_trade_date: Optional[str] = None
            prev_df = None
            try:
                try:
                    from scripts.market_session import get_prev_trading_date
                except ImportError:
                    from market_session import get_prev_trading_date
                td_obj = datetime.strptime(trade_date, "%Y-%m-%d").date()
                prev_trade_date = get_prev_trading_date(as_of=td_obj, market="SH")
                prev_compact = prev_trade_date.replace("-", "")
                prev_df = _call_em_throttled(
                    ak.stock_zt_pool_em, f"ak.stock_zt_pool_em({prev_compact})", date=prev_compact
                )
            except Exception as e:
                partial_warnings.append(f"上一交易日涨停池不可用(梯队仅含当日封板股): {e}")
                logger.debug(f"上一交易日涨停池拉取失败: {e}")

            # 4. 连板梯队统计
            echelons_map: Dict[int, List[Dict[str, Any]]] = {}
            max_height = 0
            top_stocks: List[Dict[str, Any]] = []
            today_codes = set()

            for _, row in zt_df.iterrows():
                code = str(row[code_col])
                name = str(row[name_col])
                try:
                    lbc = int(row[lbc_col]) if lbc_col else 1
                except Exception:
                    lbc = 1
                industry = str(row[industry_col]) if industry_col else "其他"
                today_codes.add(code)

                if lbc > max_height:
                    max_height = lbc

                echelons_map.setdefault(lbc, []).append({
                    "code": code, "name": name, "lbc": lbc, "industry": industry,
                    "status": "首板" if lbc <= 1 else "晋级",
                })

            # 上一交易日 >=2 连板且本交易日未封板者：按其上一收盘连板高度挂入梯队，标注"炸板"/"未封板"
            # 注：已停牌个股不在近两日涨停池中，本口径无法覆盖
            prev_max_height = 0
            pending_count = 0
            if prev_df is not None and not prev_df.empty:
                p_code_col = "代码" if "代码" in prev_df.columns else prev_df.columns[1]
                p_name_col = "名称" if "名称" in prev_df.columns else prev_df.columns[2]
                p_lbc_col = "连板数" if "连板数" in prev_df.columns else (prev_df.columns[14] if len(prev_df.columns) > 14 else None)
                p_ind_col = "所属行业" if "所属行业" in prev_df.columns else (prev_df.columns[15] if len(prev_df.columns) > 15 else None)
                prev_df = prev_df.drop_duplicates(subset=[p_code_col], keep="first")
                for _, row in prev_df.iterrows():
                    try:
                        p_lbc = int(row[p_lbc_col]) if p_lbc_col else 1
                    except Exception:
                        p_lbc = 1
                    prev_max_height = max(prev_max_height, p_lbc)
                    code = str(row[p_code_col])
                    if p_lbc < 2 or code in today_codes:
                        continue
                    pending_count += 1
                    echelons_map.setdefault(p_lbc, []).append({
                        "code": code,
                        "name": str(row[p_name_col]),
                        "lbc": p_lbc,
                        "industry": str(row[p_ind_col]) if p_ind_col else "其他",
                        "status": "炸板" if code in zb_codes else "未封板",
                    })

            status_rank = {"晋级": 0, "首板": 0, "炸板": 1, "未封板": 2}
            for h in sorted(echelons_map.keys(), reverse=True):
                stocks = sorted(echelons_map[h], key=lambda s: status_rank.get(s.get("status"), 9))
                promoted = sum(1 for s in stocks if s.get("status") in ("晋级", "首板"))
                top_stocks.append({
                    "height": h,
                    "label": f"{h}连板" if h > 1 else "首板",
                    "count": len(stocks),
                    "promoted_count": promoted,
                    "stocks": stocks[:20]
                })

            # 5. 基于涨停家数、跌停家数与炸板率的综合情绪温度计 (0~100)
            # 基准分由涨停家数贡献，跌停家数与高炸板率进行客观扣减，避免单变量误导
            base_score = (zt_count / 80.0) * 100.0 if zt_count > 0 else 10.0
            dt_penalty = (dt_count * 0.8) if dt_count is not None else 0.0
            broken_penalty = max(0.0, (broken_board_rate - 20.0) * 0.4) if broken_board_rate is not None else 0.0
            sentiment_score = min(max(int(round(base_score - dt_penalty - broken_penalty)), 5), 98)

            if sentiment_score >= 75:
                phase, icon, color = "情绪高潮", "🔥", "#ef4444"
                desc = f"涨停{zt_count}家且亏钱效应低，短线交投活跃"
            elif sentiment_score >= 50:
                phase, icon, color = "温和偏暖", "🚀", "#f97316"
                desc = f"涨停{zt_count}家 / 跌停{dt_count if dt_count is not None else '--'}家，结构性机会为主"
            elif sentiment_score >= 30:
                phase, icon, color = "震荡分化", "🌱", "#eab308"
                desc = f"涨停{zt_count}家 / 跌停{dt_count if dt_count is not None else '--'}家，局部赚钱效应与分歧并存"
            else:
                phase, icon, color = "冰点承压", "❄️", "#06b6d4"
                desc = f"涨停{zt_count}家 / 跌停{dt_count if dt_count is not None else '--'}家，短线亏钱效应占优"

            is_stale = (trade_date != datetime.now().strftime("%Y-%m-%d"))
            breadth = self._fetch_market_breadth()
            summary = {
                "status": "partial" if partial_warnings else "success",
                "source": "AkShare/东方财富涨停·跌停·炸板池",
                "trade_date": trade_date,
                "updated_at": now_str,
                "is_stale": is_stale,
                "error": "；".join(partial_warnings) if partial_warnings else None,
                "zt_count": zt_count,
                "dt_count": dt_count,
                "broken_count": broken_count,
                "broken_board_rate": broken_board_rate,
                "max_height": max_height,
                "prev_trade_date": prev_trade_date,
                "prev_max_height": prev_max_height if prev_df is not None else None,
                "pending_count": pending_count,
                "sentiment_score": sentiment_score,
                "sentiment_phase": phase,
                "sentiment_icon": icon,
                "sentiment_color": color,
                "sentiment_desc": desc,
                "market_breadth": breadth,
                "echelons": top_stocks[:6],  # 承接昨日高标后档位增多，放宽至6档以保留首板档
            }

            with self._lock:
                self._cache = summary
                self._last_fetch_time = now
            return summary

        except Exception as e:
            logger.warning(f"获取短线情绪数据异常: {e}")
            return {
                "status": "error",
                "source": "AkShare/东方财富涨停板池",
                "trade_date": None,
                "updated_at": now_str,
                "is_stale": False,
                "error": str(e),
                "zt_count": None,
                "dt_count": None,
                "broken_count": None,
                "broken_board_rate": None,
                "max_height": None,
                "sentiment_score": None,
                "sentiment_phase": "获取失败",
                "sentiment_icon": "⚠️",
                "sentiment_color": "#94a3b8",
                "sentiment_desc": f"短线情绪数据获取异常（{e}），系统拒绝返回虚构兜底数据",
                "echelons": [],
            }


sentiment_engine = SentimentEngine()

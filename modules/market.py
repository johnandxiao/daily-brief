# -*- coding: utf-8 -*-
"""
模块 4：股市行情。

主源：新浪财经行情接口（一次请求拿多市场，稳定、国内直连）。
备源：东方财富单只行情接口（主源挂了逐个补）。
数据来自公开行情接口，不涉及任何账户信息。

配色遵循 A 股惯例：涨=红，跌=绿。
"""

from typing import Dict, List

import json

import config
from common import clean_text, http_get_json, http_get_text, logger

# 新浪行情接口
SINA_URL = "https://hq.sinajs.cn/list={codes}"

# 东方财富单只行情接口（备源）
EM_URL = "https://push2.eastmoney.com/api/qt/stock/get"

# 指数清单：(新浪代码, 东方财富 secid, 显示名)
INDICES = [
    ("s_sh000001", "1.000001", "上证指数"),
    ("s_sz399001", "0.399001", "深证成指"),
    ("s_sz399006", "0.399006", "创业板指"),
    ("s_sh000300", "1.000300", "沪深300"),
    ("rt_hkHSI", "100.HSI", "恒生指数"),
    ("gb_ixic", "100.NDX", "纳斯达克"),
    ("gb_dji", "100.DJIA", "道琼斯"),
    ("gb_inx", "100.SPX", "标普500"),
]

# 东方财富板块涨幅榜接口
EM_SECTOR_URL = "https://push2.eastmoney.com/api/qt/clist/get"

# 新浪行业板块接口（备源，比东财稳定）
SINA_SECTOR_URL = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"


def _parse_sina_line(code: str, line: str) -> Dict:
    """
    解析新浪返回的一行 var hq_str_xxx="a,b,c..."。

    不同市场字段位置不同，按前缀分派解析。
    """
    # 取出引号里的内容
    body = line.split('="', 1)[-1].rstrip('";')
    fields = [f.strip() for f in body.split(",")]

    # A 股指数：名称,现价,涨跌额,涨跌幅,成交量,成交额
    if code.startswith("s_"):
        return {
            "name": fields[0],
            "price": _to_float(fields[1]),
            "change": _to_float(fields[2]),
            "pct": _to_float(fields[3]),
        }
    # 港股：代码,名称,今开,昨收,最高,最低,现价,涨跌额,涨跌幅,...
    if code.startswith("rt_hk"):
        return {
            "name": fields[1],
            "price": _to_float(fields[6]),
            "change": _to_float(fields[7]),
            "pct": _to_float(fields[8]),
        }
    # 美股：名称,现价,涨跌幅,时间,涨跌额,...
    if code.startswith("gb_"):
        return {
            "name": fields[0],
            "price": _to_float(fields[1]),
            "change": _to_float(fields[4]),
            "pct": _to_float(fields[2]),
        }
    raise ValueError(f"未知新浪代码类型：{code}")


def _to_float(val: str) -> float:
    """字符串转浮点，空值或非法值返回 0.0。"""
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _fetch_sina() -> List[Dict]:
    """用新浪接口一次性抓全部指数。"""
    codes = ",".join(c for c, _, _ in INDICES)
    # 新浪接口要求带 Referer，否则返回 403
    text = http_get_text(
        SINA_URL.format(codes=codes),
        headers={"Referer": "https://finance.sina.com.cn"},
    )
    # 按行解析，建立 代码 -> 解析结果 的映射
    parsed: Dict[str, Dict] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "hq_str_" not in line:
            continue
        code = line.split("hq_str_", 1)[1].split("=", 1)[0]
        try:
            parsed[code] = _parse_sina_line(code, line)
        except Exception as exc:  # noqa: BLE001 单行失败不致命
            logger.warning("新浪行情解析失败 %s：%s", code, exc)

    # 按 INDICES 顺序输出，保持版面稳定
    out = []
    for sina_code, _, display in INDICES:
        item = parsed.get(sina_code)
        if item and item.get("price"):
            item["name"] = display          # 统一用我们自己的显示名
            out.append(item)
    return out


def _fetch_eastmoney_one(secid: str, display: str) -> Dict:
    """备源：东方财富单只指数行情。"""
    params = {"secid": secid, "fields": "f43,f57,f58,f169,f170"}
    data = http_get_json(
        EM_URL,
        params=params,
        headers={"Referer": "https://quote.eastmoney.com/"},
    )
    d = (data or {}).get("data") or {}
    if not d.get("f43"):
        raise RuntimeError(f"东方财富无数据：{secid}")
    # f43=现价×100，f169=涨跌额×100，f170=涨跌幅×100
    return {
        "name": display,
        "price": d["f43"] / 100.0,
        "change": (d.get("f169") or 0) / 100.0,
        "pct": (d.get("f170") or 0) / 100.0,
    }


def fetch_market() -> List[Dict]:
    """
    抓取全球主要指数行情。

    先走新浪（一次请求），失败或缺项再用东方财富逐个补。
    """
    try:
        items = _fetch_sina()
        logger.info("行情主源（新浪）成功，取得 %d 项", len(items))
    except Exception as exc:  # noqa: BLE001
        logger.warning("行情主源失败，切换备源：%s", exc)
        items = []

    # 找出还缺哪些指数
    got = {it["name"] for it in items}
    for _, secid, display in INDICES:
        if display in got:
            continue
        try:
            items.append(_fetch_eastmoney_one(secid, display))
        except Exception as exc:  # noqa: BLE001
            logger.warning("备源也失败 %s：%s", display, exc)

    if not items:
        raise RuntimeError("行情主备源均失败")
    return items


def _fetch_sectors_sina(top_n: int) -> Dict[str, List[Dict]]:
    """
    备源：用新浪行业接口取板块涨跌榜。

    返回格式为 JS 变量赋值：var S_Finance_bankuai_sinaindustry = {"new_blhy":"代码,名称,...,涨跌幅,...", ...}
    各字段位置：0=代码 1=名称 2=公司数 3=平均价 4=涨跌额 5=涨跌幅(%) 6=成交量 7=成交额
    """
    text = http_get_text(
        SINA_SECTOR_URL,
        headers={"Referer": "https://finance.sina.com.cn"},
    )
    # 取出最外层大括号里的 JSON 内容
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise RuntimeError("新浪板块接口返回格式异常")
    data = json.loads(text[start : end + 1])
    if not data:
        raise RuntimeError("新浪板块接口返回空")

    rows = []
    for val in data.values():
        fields = str(val).split(",")
        # 至少要够取到第 6 个字段（涨跌幅）
        if len(fields) < 6:
            continue
        rows.append({"name": clean_text(fields[1], 12), "pct": _to_float(fields[5])})

    if not rows:
        raise RuntimeError("新浪板块数据解析为空")

    # 按涨跌幅排序，拆出领涨/领跌
    rows.sort(key=lambda r: r["pct"], reverse=True)
    return {"up": rows[:top_n], "down": rows[-top_n:][::-1]}


def fetch_sectors(top_n: int = None) -> Dict[str, List[Dict]]:
    """
    抓取 A 股行业板块涨跌幅榜（领涨 top_n + 领跌 top_n）。

    返回 {"up": [...], "down": [...]}，抓不到时返回空字典。
    东财板块接口偶发断连，失败后先重试一次，仍失败则切到新浪备源。
    """
    top_n = top_n or config.SECTOR_TOP_N
    out: Dict[str, List[Dict]] = {}

    def _fetch(po: int) -> Dict:
        # po=1 降序（领涨），po=0 升序（领跌）
        return http_get_json(
            EM_SECTOR_URL,
            params={
                "pn": 1, "pz": top_n, "po": po, "fid": "f3",
                "fs": "m:90+t:2",              # 行业板块
                "fields": "f2,f3,f12,f14",
            },
            headers={"Referer": "https://quote.eastmoney.com/"},
        )

    try:
        for key, po in (("up", 1), ("down", 0)):
            # 东财该接口经代理时经常 RemoteDisconnected，urllib3 层已有重试，
            # 这里不再额外重试，避免每次白等 5 秒后才发现拿不到
            raw = _fetch(po)
            diff = ((raw or {}).get("data") or {}).get("diff") or {}
            # diff 可能是 dict 或 list，两种都兼容
            rows = diff.values() if isinstance(diff, dict) else diff
            out[key] = [
                {
                    "name": clean_text(r.get("f14"), 12),
                    # f3 是涨跌幅×100
                    "pct": (r.get("f3") or 0) / 100.0,
                }
                for r in rows
            ]
        if out.get("up") and out.get("down"):
            return out
        raise RuntimeError("东财板块榜返回不完整")
    except Exception as exc:  # noqa: BLE001 主源失败，切备源
        logger.warning("东财板块榜失败，切换新浪备源：%s", exc)

    try:
        return _fetch_sectors_sina(top_n)
    except Exception as exc:  # noqa: BLE001 板块榜是加分项，最终失败不致命
        logger.warning("板块榜备源也失败（不影响指数行情）：%s", exc)
        return {}


def _color(pct: float) -> str:
    """
    按 A 股惯例配色：涨=红（warning），跌=绿（info）。

    企业微信 markdown 支持 <font color="warning|info|comment">。
    """
    if pct > 0:
        return "warning"   # 红
    if pct < 0:
        return "info"      # 绿
    return "comment"       # 平盘灰


def _arrow(pct: float) -> str:
    """涨跌箭头符号。"""
    if pct > 0:
        return "▲"
    if pct < 0:
        return "▼"
    return "—"


def format_market(indices: List[Dict], sectors: Dict[str, List[Dict]]) -> str:
    """渲染行情文本块。"""
    parts = []

    # 指数表格：每行 2 个指数，紧凑好看
    parts.append("**📊 全球主要指数**")
    for i in range(0, len(indices), 2):
        row = []
        for it in indices[i : i + 2]:
            color = _color(it["pct"])
            sign = "+" if it["pct"] > 0 else ""
            row.append(
                f"{it['name']} <font color=\"{color}\">"
                f"{it['price']:,.2f} {_arrow(it['pct'])}{sign}{it['pct']:.2f}%</font>"
            )
        parts.append("　·　".join(row))

    # 板块榜
    if sectors.get("up") or sectors.get("down"):
        parts.append("")
        parts.append("**🏭 A股行业板块**")
        up = sectors.get("up") or []
        down = sectors.get("down") or []
        if up:
            text = "、".join(
                f"{s['name']} <font color=\"warning\">+{s['pct']:.2f}%</font>" for s in up
            )
            parts.append(f"领涨：{text}")
        if down:
            text = "、".join(
                f"{s['name']} <font color=\"info\">{s['pct']:.2f}%</font>" for s in down
            )
            parts.append(f"领跌：{text}")

    return "\n".join(parts)

# -*- coding: utf-8 -*-
"""
模块 2：世界大事。

多源 RSS 聚合，某个源挂了自动跳过，不影响其他源。
BBC/Reuters 在国内访问不稳定，所以默认用国内可达的源。
"""

import datetime
from typing import Dict, List

import feedparser

import config
from common import clean_text, http_get_text, logger

# RSS 源清单：(显示名, URL)
# 实测说明：BBC/Reuters/NYT 在国内被墙且重试会拖慢整体（单源可达 35s），
# 人民网 politics.xml 已停更（最新条目 2025-06），澎湃接口返回空，故均已剔除。
RSS_SOURCES = [
    ("中新网·国际", "https://www.chinanews.com.cn/rss/world.xml"),
    ("中新网·滚动", "https://www.chinanews.com.cn/rss/scroll-news.xml"),
    ("中新网·财经", "https://www.chinanews.com.cn/rss/finance.xml"),
    ("中新网·社会", "https://www.chinanews.com.cn/rss/society.xml"),
]


def _parse_feed(url: str) -> List[Dict]:
    """抓取并解析单个 RSS 源，返回统一结构的条目列表。"""
    # 先用带重试的会话拿文本，再交给 feedparser 解析（避免 feedparser 自己发请求不带 UA）
    text = http_get_text(url)
    feed = feedparser.parse(text)
    out = []
    for entry in feed.entries:
        title = clean_text(entry.get("title"), 70)
        link = entry.get("link") or ""
        # 没有标题或链接的条目直接丢弃
        if not title or not link:
            continue
        # 发布时间：尽量转成 datetime，解析失败就置空
        published = None
        if entry.get("published_parsed"):
            try:
                published = datetime.datetime(*entry.published_parsed[:6])
            except (TypeError, ValueError):
                published = None
        out.append({"title": title, "url": link, "published": published})
    return out


def fetch_world_news(top_n: int = None) -> List[Dict]:
    """
    聚合多个 RSS 源，按时间倒序取最新 top_n 条。

    每条包含 title / url / source（来源名）。
    """
    top_n = top_n or config.NEWS_TOP_N
    collected: List[Dict] = []
    ok_sources = 0

    for source_name, url in RSS_SOURCES:
        try:
            items = _parse_feed(url)
        except Exception as exc:  # noqa: BLE001 单源失败不影响整体
            logger.warning("RSS 源 %s 不可用：%s", source_name, exc)
            continue
        # 只要近 3 天内的内容，过滤掉源里残留的老新闻
        cutoff = datetime.datetime.now() - datetime.timedelta(days=3)
        for it in items:
            pub = it.get("published")
            if pub is not None and pub < cutoff:
                continue
            it["source"] = source_name
            collected.append(it)
        if items:
            ok_sources += 1

    # 一个源都没成功，视为模块失败，让上层显示"获取失败"
    if ok_sources == 0:
        raise RuntimeError("所有 RSS 源均不可用")

    # 去重：标题完全相同的多源重复新闻只保留一条
    seen = set()
    unique = []
    for it in collected:
        key = it["title"][:20]
        if key in seen:
            continue
        seen.add(key)
        unique.append(it)

    # 排序：有发布时间的按时间倒序，没有时间的排后面
    unique.sort(key=lambda x: x["published"] or datetime.datetime.min, reverse=True)

    # 各源均衡抽样：避免某一个源刷屏，先轮询各源各取一条
    balanced: List[Dict] = []
    buckets: Dict[str, List[Dict]] = {}
    for it in unique:
        buckets.setdefault(it["source"], []).append(it)
    while len(balanced) < top_n and any(buckets.values()):
        for src in list(buckets.keys()):
            bucket = buckets[src]
            if not bucket:
                continue
            balanced.append(bucket.pop(0))
            if len(balanced) >= top_n:
                break

    return balanced[:top_n]


def format_news(items: List[Dict]) -> str:
    """渲染成 markdown 列表。"""
    return "\n".join(
        f"- [{it['title']}]({it['url']}) <font color=\"comment\">{it['source']}</font>"
        for it in items
    )

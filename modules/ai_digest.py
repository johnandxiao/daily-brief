# -*- coding: utf-8 -*-
"""
模块 3：AI 发展动态。

单源覆盖不了"所有 AI 模型进展"，所以多源聚合：
  1. Hugging Face 近 7 天最受欢迎模型（走 hf-mirror.com 国内镜像）
  2. AI 官方博客 / 中文 AI 媒体 RSS
  3. arXiv 最新论文（cs.AI / cs.CL / cs.LG）
"""

from typing import Dict, List

import feedparser

import config
from common import clean_text, http_get_json, http_get_text, logger

# AI 资讯 RSS 源：(显示名, URL)
# Anthropic 的 news/rss.xml 实测 404，已剔除
AI_RSS_SOURCES = [
    ("OpenAI 博客", "https://openai.com/news/rss.xml"),
    ("机器之心", "https://www.jiqizhixin.com/rss"),
    ("量子位", "https://www.qbitai.com/feed"),
    ("Google AI 博客", "https://blog.google/technology/ai/rss/"),
    ("36氪", "https://36kr.com/feed"),
]

# Hugging Face 镜像地址，官方站国内常连不上
HF_API = "https://hf-mirror.com/api/models"

# arXiv 查询地址（https，避免 http 301 跳转）
ARXIV_API = "https://export.arxiv.org/api/query"


# 量化/微调变体后缀关键词，用于识别"同一模型的不同打包版本"
QUANT_SUFFIXES = (
    "gguf", "awq", "gptq", "exl2", "mlx", "onnx", "safetensors",
    "4bit", "8bit", "2bit", "3bit", "fp8", "fp16", "bf16", "int4", "int8",
)


def _base_model_key(model_id: str) -> str:
    """
    提取模型的基础名，用于去重。

    HF 榜单常被同一模型的量化版刷屏（如 Qwen4-35B-A3B 及其 GGUF/AWQ 变体）。
    取组织名之后的名称，剔除量化后缀与多余修饰，再取前两段，
    使 Qwen/Qwen4-35B-A3B 与 unsloth/Qwen4-35B-A3B-GGUF 归为同一个 key。
    """
    # 去掉组织前缀
    base = model_id.split("/")[-1].lower()
    # 按 - 拆词，逐段丢弃量化后缀
    parts = [p for p in base.split("-") if p not in QUANT_SUFFIXES]
    # 前两段足以区分不同模型：Qwen4-35B-A3B 与 Qwen4-35B-A3B-GSQ-RCO 同属一组
    return "-".join(parts[:2]) if parts else base


def fetch_hf_models(top_n: int = None) -> List[Dict]:
    """抓取 Hugging Face 近 7 天点赞涨幅最高的模型（按基础模型去重）。"""
    top_n = top_n or config.AI_MODEL_TOP_N
    # 多取一些（榜单头部常被同一模型的量化版占据），去重后仍能凑够 top_n
    params = {
        "sort": "likes7d",     # 按近 7 天新增点赞排序
        "direction": "-1",     # 降序
        "limit": max(top_n * 8, 30),
        "full": "false",       # 只要概要字段，响应更小
    }
    data = http_get_json(HF_API, params=params)
    if not isinstance(data, list) or not data:
        raise RuntimeError("HF API 返回空")

    results = []
    seen_keys = set()
    for m in data:
        mid = m.get("id") or m.get("modelId")
        if not mid:
            continue
        # 同一基础模型只保留排名最靠前（点赞涨幅最高）的那一个
        key = _base_model_key(mid)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        results.append(
            {
                "name": mid,
                "url": f"https://huggingface.co/{mid}",
                "likes": int(m.get("likes") or 0),
                "downloads": int(m.get("downloads") or 0),
                "pipeline": m.get("pipeline_tag") or "",
                "tags": [t for t in (m.get("tags") or []) if not t.startswith("region")][:3],
            }
        )
        if len(results) >= top_n:
            break
    if not results:
        raise RuntimeError("HF API 返回无有效模型")
    return results


def fetch_ai_rss(top_n: int = None) -> List[Dict]:
    """抓取 AI 官方博客与中文 AI 媒体最新文章。"""
    top_n = top_n or config.AI_BLOG_TOP_N
    collected: List[Dict] = []
    ok = 0

    for name, url in AI_RSS_SOURCES:
        try:
            text = http_get_text(url)
            feed = feedparser.parse(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("AI RSS 源 %s 不可用：%s", name, exc)
            continue
        entries = feed.entries or []
        if entries:
            ok += 1
        # 每个源最多贡献 2 条，避免单一来源刷屏
        for entry in entries[:2]:
            title = clean_text(entry.get("title"), 70)
            link = entry.get("link") or ""
            if not title or not link:
                continue
            collected.append({"title": title, "url": link, "source": name})

    if ok == 0:
        raise RuntimeError("所有 AI RSS 源均不可用")

    # 各源轮询取条，保证来源多样性
    balanced: List[Dict] = []
    buckets: Dict[str, List[Dict]] = {}
    for it in collected:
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


def fetch_arxiv(top_n: int = None) -> List[Dict]:
    """抓取 arXiv 上大模型方向的最新论文。"""
    top_n = top_n or config.AI_PAPER_TOP_N
    # 只按分类查询。实测要点：
    #   1) 布尔 OR 必须用空格分隔，写成 +OR+ 会被当成字面量导致结果为空；
    #   2) 附加 abs:"..." 字段条件同样会返回空，故不加关键词过滤。
    params = {
        "search_query": "cat:cs.AI OR cat:cs.CL",
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": top_n,
    }
    text = http_get_text(ARXIV_API, params=params)
    feed = feedparser.parse(text)
    entries = feed.entries or []
    if not entries:
        raise RuntimeError("arXiv 返回空")

    results = []
    for entry in entries[:top_n]:
        title = clean_text(entry.get("title"), 80)
        link = entry.get("link") or ""
        if not title or not link:
            continue
        results.append(
            {
                "title": title,
                "url": link,
                "published": (entry.get("published") or "")[:10],
            }
        )
    return results


def format_ai(models: List[Dict], blogs: List[Dict], papers: List[Dict]) -> str:
    """把三类 AI 资讯渲染成一个文本块。"""
    parts = []

    # 模型板块
    if models:
        parts.append("**🔥 热门模型（Hugging Face 近 7 天）**")
        for i, m in enumerate(models, 1):
            # 任务类型标签，没有就省略
            pipe = f" · {m['pipeline']}" if m["pipeline"] else ""
            parts.append(
                f"{i}. [{m['name']}]({m['url']}) <font color=\"comment\">"
                f"👍{m['likes']} · ⬇{m['downloads']:,}{pipe}</font>"
            )

    # 资讯板块
    if blogs:
        parts.append("")
        parts.append("**📰 行业动态**")
        for it in blogs:
            parts.append(
                f"- [{it['title']}]({it['url']}) <font color=\"comment\">{it['source']}</font>"
            )

    # 论文板块
    if papers:
        parts.append("")
        parts.append("**📄 新论文（arXiv）**")
        for it in papers:
            parts.append(
                f"- [{it['title']}]({it['url']}) <font color=\"comment\">{it['published']}</font>"
            )

    return "\n".join(parts)

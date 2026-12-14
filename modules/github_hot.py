# -*- coding: utf-8 -*-
"""
模块 1：GitHub 近期高星作品。

用 GitHub 官方 Search API 查「最近 N 天新建、star 数最高」的仓库。
接口合规稳定，不爬网页，不担心反爬。
"""

import datetime
from typing import Dict, List

import config
from common import clean_text, http_get_json, logger


def fetch_github_hot(top_n: int = None, days: int = None) -> List[Dict]:
    """
    抓取近期高星新仓库。

    返回列表，每项为 dict：name / url / stars / desc / lang / created
    """
    top_n = top_n or config.GITHUB_TOP_N
    days = days or config.GITHUB_WINDOW_DAYS

    # 起始日期 = 今天往前推 days 天，API 查询用 created:>YYYY-MM-DD
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()

    # 搜索条件：公开仓库、新建于 since 之后、按 star 降序
    query = f"created:>{since} is:public"
    url = "https://api.github.com/search/repositories"
    params = {
        "q": query,
        "sort": "stars",
        "order": "desc",
        "per_page": max(top_n, 10),  # 多取一点，过滤掉无描述的之后仍够用
    }

    # 带 token 时限流 5000 次/小时，不带只有 60 次/小时（每天一次够用，但带上更稳）
    headers = {"Accept": "application/vnd.github+json"}
    if config.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {config.GITHUB_TOKEN}"
    else:
        logger.warning("未配置 GITHUB_TOKEN，使用匿名额度（60 次/小时）")

    data = http_get_json(url, params=params, headers=headers)
    items = data.get("items") or []

    results: List[Dict] = []
    for repo in items:
        # 仓库全名（owner/name）
        name = repo.get("full_name") or ""
        # 仓库描述，清洗并限制长度
        desc = clean_text(repo.get("description"), 90)
        # 没描述的仓库对早报价值低，跳过
        if not name or not desc:
            continue
        results.append(
            {
                "name": name,
                "url": repo.get("html_url") or f"https://github.com/{name}",
                "stars": int(repo.get("stargazers_count") or 0),
                "desc": desc,
                "lang": repo.get("language") or "",
                "created": (repo.get("created_at") or "")[:10],
            }
        )
        # 凑够 top_n 就停
        if len(results) >= top_n:
            break

    if not results:
        raise RuntimeError("GitHub Search API 返回空结果")
    return results


def format_github(items: List[Dict]) -> str:
    """把抓到的仓库列表渲染成 markdown 文本块。"""
    lines = []
    for idx, it in enumerate(items, 1):
        # 语言标签，没有语言信息就不显示
        lang = f" · {it['lang']}" if it["lang"] else ""
        lines.append(
            f"{idx}. **⭐ {it['stars']}** [{it['name']}]({it['url']}){lang}\n"
            f"   {it['desc']}"
        )
    return "\n".join(lines)

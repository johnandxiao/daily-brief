# -*- coding: utf-8 -*-
"""
可选增强：LLM 智能摘要。

把抓到的原始标题交给 LLM 润色成"早报体"。
默认关闭（LLM_ENABLE=false）。开启后会把当天抓取的**公开新闻标题**
发送给你配置的 LLM 接口；如果你不想外发任何内容，保持关闭即可，
此时早报直接用原始标题渲染。
"""

from typing import Optional

import config
from common import SESSION, logger

# 摘要提示词：约束输出结构，避免模型自由发挥
PROMPT = """你是资深新闻编辑。下面是今天抓取到的原始资讯标题（来自公开数据源）。
请整理成一份简洁的中文每日早报，严格按以下要求：

1. 保留四个板块顺序：GitHub 热门项目、世界大事、AI 动态、市场行情。
2. 每条压缩成一句话，删除夸张表述和营销词汇，保留事实与数字。
3. 不要新增任何原文没有的信息，不要编造。
4. GitHub 项目保留「⭐星数 名称：一句作用」格式。
5. 市场行情部分只做一句话总体概括，不要改写具体数字。
6. 输出纯 markdown，不要代码块，不要开场白和结束语。
7. 全文控制在 900 字以内。

原始内容：
{raw}
"""


def summarize(raw_text: str) -> Optional[str]:
    """
    调用 OpenAI 兼容接口做摘要润色。

    返回润色后的文本；未启用、未配置或调用失败时返回 None，
    主流程会回退到原始渲染结果。
    """
    if not config.LLM_ENABLE:
        logger.info("LLM 摘要未启用，使用原始标题渲染")
        return None
    if not config.LLM_API_KEY:
        logger.warning("已启用 LLM 但未配置 LLM_API_KEY，跳过摘要")
        return None

    try:
        resp = SESSION.post(
            f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {config.LLM_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.LLM_MODEL,
                "messages": [{"role": "user", "content": PROMPT.format(raw=raw_text)}],
                "temperature": 0.3,          # 低随机性，保证输出稳定
                "max_tokens": config.LLM_MAX_TOKENS,
            },
            timeout=60,                      # LLM 响应慢，超时给足
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"].strip()
        if not text:
            raise RuntimeError("LLM 返回空内容")
        logger.info("✔ LLM 摘要完成（%d 字）", len(text))
        return text
    except Exception as exc:  # noqa: BLE001 摘要失败不能让早报发不出去
        logger.error("✘ LLM 摘要失败，回退原始内容：%s", exc)
        return None

# -*- coding: utf-8 -*-
"""
每日 7 点定时消息推送系统 —— 主流程。

流程：并行采集四个模块 → 渲染 markdown →（可选）LLM 润色 → 存本地 + 多通道推送

用法：
    python main.py              # 采集 + 推送
    python main.py --dry-run    # 只采集并生成本地预览，不推送
    python main.py --only github market   # 只跑指定模块
    python main.py --force      # 忽略"今日已推送"记录，强制重发

云端（GitHub Actions）运行时：
    - 密钥来自 Secrets，不读 .env，不走代理
    - 推送状态记录在 state/push_state.json，由 workflow 提交回仓库，
      实现「每天必发 + 不重复发」：workflow 可多次定时重试，已成功则跳过
"""

import argparse
import datetime
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List

import config
from common import OUTPUT_DIR, logger, safe_call

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent

# 四个内容模块
from modules import ai_digest, github_hot, market, world_news
# 推送与摘要
import llm
import pusher


# 星期中文名，用于标题
WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

# 板块图标与标题
SECTION_TITLES = {
    "github": "🚀 GitHub 近期高星",
    "news": "🌍 世界大事",
    "ai": "🤖 AI 发展动态",
    "market": "📈 市场行情",
}

# 板块短名，用于拼「XX今日消息推送」这类消息类型说明
MODULE_LABELS = {
    "github": "GitHub",
    "news": "世界大事",
    "ai": "AI 动态",
    "market": "市场行情",
}


def collect_all(only: List[str] = None) -> Dict[str, str]:
    """
    并行采集所有模块，返回 {模块名: 渲染后的 markdown 文本}。

    某个模块失败时，对应值为"获取失败"提示，不影响其他模块。
    """
    only = only or []
    # 待执行的采集任务：(模块名, 无参函数)
    tasks = {
        "github": lambda: github_hot.format_github(github_hot.fetch_github_hot()),
        "news": lambda: world_news.format_news(world_news.fetch_world_news()),
        "market": lambda: market.format_market(market.fetch_market(), market.fetch_sectors()),
    }

    # AI 模块内部含三个子任务，拆开并行
    def _ai_models():
        return ai_digest.fetch_hf_models()

    def _ai_blogs():
        return ai_digest.fetch_ai_rss()

    def _ai_papers():
        return ai_digest.fetch_arxiv()

    results: Dict[str, str] = {}
    failures: List[str] = []

    # 线程池并行采集，总耗时取决于最慢的源而不是各源之和
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {}
        if not only or "github" in only:
            futures[pool.submit(safe_call, "GitHub 高星", tasks["github"], None)] = "github"
        if not only or "news" in only:
            futures[pool.submit(safe_call, "世界大事", tasks["news"], None)] = "news"
        if not only or "market" in only:
            futures[pool.submit(safe_call, "市场行情", tasks["market"], None)] = "market"
        if not only or "ai" in only:
            futures[pool.submit(safe_call, "HF 模型", _ai_models, [])] = "ai_models"
            futures[pool.submit(safe_call, "AI 资讯", _ai_blogs, [])] = "ai_blogs"
            futures[pool.submit(safe_call, "arXiv 论文", _ai_papers, [])] = "ai_papers"

        # 收集结果
        ai_parts = {"ai_models": [], "ai_blogs": [], "ai_papers": []}
        for fut in as_completed(futures):
            tag = futures[fut]
            value = fut.result()
            if tag in ai_parts:
                # AI 子任务结果暂存，稍后合并
                if value:
                    ai_parts[tag] = value
                else:
                    failures.append(tag)
            else:
                if value:
                    results[tag] = value
                else:
                    failures.append(tag)
                    results[tag] = None

    # 合并 AI 板块：三个子任务至少有一个成功就算部分可用
    if not only or "ai" in only:
        models = ai_parts["ai_models"]
        blogs = ai_parts["ai_blogs"]
        papers = ai_parts["ai_papers"]
        if models or blogs or papers:
            results["ai"] = ai_digest.format_ai(models, blogs, papers)
            # 部分子任务失败时给出提示，但不标记整个板块失败
            if failures:
                missing = []
                if not models:
                    missing.append("热门模型")
                if not blogs:
                    missing.append("行业动态")
                if not papers:
                    missing.append("新论文")
                if missing:
                    results["ai"] += (
                        f"\n<font color=\"comment\">（{'、'.join(missing)} 今日获取失败）</font>"
                    )
        else:
            results["ai"] = None

    return results


def build_message_type(only: List[str] = None) -> str:
    """
    生成消息类型说明，例如「GitHub今日消息推送」「每日早报推送」。

    只跑部分模块时明确写出是哪些板块的消息，全部模块时用「每日早报」。
    """
    # 全部四个模块
    if not only or set(only) >= {"github", "news", "ai", "market"}:
        return "每日早报推送"
    # 部分模块：列出模块名
    names = [MODULE_LABELS[k] for k in ["github", "news", "ai", "market"] if k in only]
    return f"{'、'.join(names)}今日消息推送"


def build_title(now: datetime.datetime, only: List[str] = None) -> str:
    """
    生成推送标题：消息类型 + 日期 + 星期。

    例如「GitHub今日消息推送 · 12月12日 星期六」，
    这样在微信通知栏一眼就能看出这条消息是什么内容。
    """
    msg_type = build_message_type(only)
    return f"{msg_type} · {now.month}月{now.day}日 {WEEKDAYS[now.weekday()]}"


def build_markdown(title: str, sections: Dict[str, str], only: List[str] = None) -> str:
    """
    把各板块渲染结果拼成完整 markdown。

    sections 里值为 None 表示该模块采集失败，会显示失败提示。
    """
    order = ["github", "news", "ai", "market"]
    if only:
        order = [k for k in order if k in only]

    parts = []
    # 正文首行再次说明消息类型，标题在部分通道（如邮件主题）可能被截断
    parts.append(f"<font color=\"comment\">📌 消息类型：{build_message_type(only)}</font>")
    parts.append("")

    for key in order:
        if key not in sections:
            continue
        parts.append(f"### {SECTION_TITLES[key]}")
        body = sections.get(key)
        if body:
            parts.append(body)
        else:
            # 失败提示：告诉用户是哪个模块挂了，而不是静默消失
            parts.append("<font color=\"comment\">⚠️ 该模块今日获取失败</font>")
        parts.append("")

    # 页脚
    parts.append(
        f"<font color=\"comment\">生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M}</font>"
    )
    return "\n".join(parts).strip()


def save_local(title: str, markdown: str) -> None:
    """把早报存成本地 markdown 和 html，方便预览与归档。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.date.today().isoformat()
    md_path = OUTPUT_DIR / f"{date_str}.md"
    html_path = OUTPUT_DIR / f"{date_str}.html"

    # 保存 markdown 原文
    md_path.write_text(markdown, encoding="utf-8")

    # 生成一个简单 html 预览（基础 markdown 转换，够看就行）
    html = _markdown_to_html(title, markdown)
    html_path.write_text(html, encoding="utf-8")

    logger.info("✔ 本地存档：%s", md_path)
    logger.info("✔ 本地预览：%s", html_path)


def _markdown_to_html(title: str, md: str) -> str:
    """
    把早报 markdown 转成可在浏览器查看的 html。

    只处理本项目用到的语法：标题、加粗、链接、字体颜色、换行。
    """
    import html as html_lib
    import re

    def esc(s: str) -> str:
        return html_lib.escape(s, quote=False)

    lines_out = []
    for line in md.split("\n"):
        s = line.rstrip()
        # 三级标题
        if s.startswith("### "):
            lines_out.append(f"<h3>{esc(s[4:])}</h3>")
            continue
        # 允许 <font color="xxx"> 标签原样通过
        if "<font" in s:
            body = esc(s).replace('&lt;font', '<font').replace('&lt;/font&gt;', '</font>')
            body = re.sub(r'color="(\w+)"', r'color="\1"', body)
        else:
            body = esc(s)
        # **加粗**
        body = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", body)
        # [文字](链接)
        body = re.sub(
            r"\[(.+?)\]\((https?://[^\s)]+)\)",
            r'<a href="\2" target="_blank">\1</a>',
            body,
        )
        # 空行转成间隔
        if not s:
            lines_out.append('<div class="gap"></div>')
        else:
            lines_out.append(f"<p>{body}</p>")

    # 颜色映射：warning=红（涨）、info=绿（跌）、comment=灰
    css = """
    body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:#f5f6f8;
         margin:0;padding:24px;color:#222;}
    .card{max-width:720px;margin:0 auto;background:#fff;border-radius:12px;padding:28px 32px;
          box-shadow:0 2px 12px rgba(0,0,0,.08);}
    h1{font-size:22px;margin:0 0 20px;padding-bottom:14px;border-bottom:2px solid #eee;}
    h3{font-size:17px;margin:26px 0 10px;color:#1a1a1a;}
    p{margin:6px 0;line-height:1.7;font-size:14.5px;}
    a{color:#2f6fde;text-decoration:none;}
    a:hover{text-decoration:underline;}
    .gap{height:8px;}
    .warning{color:#d93025;}
    .info{color:#1e8e3e;}
    .comment{color:#8a8f99;font-size:13px;}
    """
    return (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{esc(title)}</title><style>{css}</style></head><body><div class=\"card\">"
        f"<h1>{esc(title)}</h1>{''.join(lines_out)}</div></body></html>"
    )


def load_push_state(state_file: Path) -> dict:
    """读取推送状态记录；文件不存在或损坏时返回空字典。"""
    try:
        if state_file.exists():
            return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 状态文件损坏不应阻塞推送
        logger.warning("推送状态文件读取失败，按未推送处理：%s", exc)
    return {}


def save_push_state(state_file: Path, record: dict) -> None:
    """写入推送状态记录（云端由 workflow 提交回仓库实现跨次运行持久化）。"""
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("推送状态写入失败（不影响本次推送）：%s", exc)


def main() -> int:
    """主入口。返回 0 表示成功，非 0 表示有异常。"""
    # 解析命令行参数
    parser = argparse.ArgumentParser(description="每日早报推送系统")
    parser.add_argument("--dry-run", action="store_true", help="只采集并生成本地预览，不推送")
    parser.add_argument(
        "--only", nargs="+", choices=["github", "news", "ai", "market"], help="只跑指定模块"
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="每个板块单独发一条消息，标题各自标明类型（如「GitHub今日消息推送」）",
    )
    parser.add_argument(
        "--state-file",
        default=str(BASE_DIR / "state" / "push_state.json"),
        help="推送状态记录文件，用于「每天必发 + 不重复发」",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略推送状态记录，强制推送（即使今天已成功推送过）",
    )
    args = parser.parse_args()

    now = datetime.datetime.now()
    today = now.strftime("%Y-%m-%d")
    state_file = Path(args.state_file)

    # 幂等检查：今天已成功推送过就跳过。
    # 配合 workflow 的多次定时重试，保证「每天必发」且「不会重复发」。
    state = load_push_state(state_file)
    if not args.force and not args.dry_run and state.get("date") == today and state.get("ok"):
        logger.info("✔ 今日（%s）已成功推送过，跳过本次运行", today)
        return 0

    title = build_title(now, args.only)
    logger.info("==== 开始生成 %s ====", title)

    # 1. 采集
    sections = collect_all(args.only)

    # 2. 渲染
    markdown = build_markdown(title, sections, args.only)
    logger.info("✔ 早报渲染完成，共 %d 字", len(markdown))

    # 3. 可选 LLM 润色
    polished = llm.summarize(markdown)
    final_content = polished or markdown

    # 4. 本地存档
    if config.SAVE_LOCAL:
        save_local(title, final_content)

    # 5. 推送
    if args.dry_run:
        logger.info("dry-run 模式：跳过推送")
        print("\n" + "=" * 60)
        print(final_content)
        print("=" * 60)
        return 0

    # 拆分模式：每个板块发一条独立消息，各自标题标明消息类型
    if args.split:
        results = []
        for key in ["github", "news", "ai", "market"]:
            if key not in sections:
                continue
            # 单板块标题，如「GitHub今日消息推送 · 12月12日 星期六」
            sub_title = build_title(now, [key])
            sub_body = build_markdown(sub_title, {key: sections[key]}, [key])
            results.extend(pusher.push_all(sub_title, sub_body))
    else:
        results = pusher.push_all(title, final_content)

    # 没有配置任何通道：本地跑无所谓，云端必须报错以便 workflow 失败告警
    if not results:
        logger.error("✘ 没有配置任何推送通道，无法推送")
        return 2 if config.IS_CLOUD else 0

    success = [n for n, ok in results if ok]
    logger.info("推送完成：成功 %s", "、".join(success) if success else "无")

    if success:
        # 记录成功状态，后续重试运行会据此跳过
        save_push_state(
            state_file,
            {
                "date": today,
                "ok": True,
                "pushed_at": now.strftime("%Y-%m-%d %H:%M:%S"),
                "channels": success,
            },
        )
        return 0

    # 推送全部失败：返回非 0，让 workflow 标记失败并触发重试/告警
    logger.error("✘ 所有推送通道均失败")
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        # 用户手动中断
        logger.warning("已中断")
        sys.exit(130)
    except Exception as exc:  # noqa: BLE001 顶层兜底，保证进程正常退出
        logger.exception("主流程异常：%s", exc)
        sys.exit(1)

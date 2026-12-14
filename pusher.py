# -*- coding: utf-8 -*-
"""
推送通道：支持多通道同时推送，配了哪个用哪个。

  企业微信群机器人 / Server酱 / PushPlus / Telegram / Bark / 邮件 SMTP

每个通道函数成功返回 True，失败返回 False 并打日志，绝不抛异常。
"""

import smtplib
from email.header import Header
from email.mime.text import MIMEText
from typing import List, Tuple

import config
from common import SESSION, logger


# 企业微信 markdown 单条上限约 4096 字节，留余量
WECOM_MAX_BYTES = 3800


def push_wecom(title: str, content: str) -> bool:
    """企业微信群机器人 Webhook 推送。"""
    if not config.WECOM_WEBHOOK:
        return False
    try:
        # 超长内容按段落切分成多条发送，避免被截断
        chunks = _split_wecom(f"## {title}\n\n{content}")
        for chunk in chunks:
            resp = SESSION.post(
                config.WECOM_WEBHOOK,
                json={"msgtype": "markdown", "markdown": {"content": chunk}},
                timeout=config.HTTP_TIMEOUT,
            )
            data = resp.json()
            # 企业微信用 errcode=0 表示成功
            if data.get("errcode") != 0:
                raise RuntimeError(f"企业微信返回错误：{data}")
        logger.info("✔ 企业微信推送成功（%d 段）", len(chunks))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ 企业微信推送失败：%s", exc)
        return False


def _split_wecom(text: str, limit: int = WECOM_MAX_BYTES) -> List[str]:
    """
    按字节长度切分企业微信消息。

    以空行为界优先整段切，保证不会把一行 markdown 截成两半。
    """
    if len(text.encode("utf-8")) <= limit:
        return [text]
    chunks, buf = [], ""
    for para in text.split("\n\n"):
        candidate = f"{buf}\n\n{para}" if buf else para
        if len(candidate.encode("utf-8")) > limit and buf:
            chunks.append(buf)
            buf = para
        else:
            buf = candidate
    if buf:
        chunks.append(buf)
    return chunks


def push_serverchan(title: str, content: str) -> bool:
    """Server酱（Turbo）推送，content 传 markdown。"""
    if not config.SERVERCHAN_KEY:
        return False
    try:
        resp = SESSION.post(
            f"https://sctapi.ftqq.com/{config.SERVERCHAN_KEY}.send",
            data={"title": title, "desp": content},
            timeout=config.HTTP_TIMEOUT,
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Server酱返回错误：{data}")
        logger.info("✔ Server酱推送成功")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ Server酱推送失败：%s", exc)
        return False


def push_pushplus(title: str, content: str) -> bool:
    """PushPlus 推送，template=markdown。"""
    if not config.PUSHPLUS_TOKEN:
        return False
    try:
        resp = SESSION.post(
            "https://www.pushplus.plus/send",
            json={
                "token": config.PUSHPLUS_TOKEN,
                "title": title,
                "content": content,
                "template": "markdown",
            },
            timeout=config.HTTP_TIMEOUT,
        )
        data = resp.json()
        if data.get("code") != 200:
            raise RuntimeError(f"PushPlus 返回错误：{data}")
        logger.info("✔ PushPlus 推送成功")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ PushPlus 推送失败：%s", exc)
        return False


def push_telegram(title: str, content: str) -> bool:
    """Telegram Bot 推送。需科学上网，可通过 TELEGRAM_PROXY 配置代理。"""
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return False
    try:
        # Telegram 用 HTML 模式更稳，这里把 markdown 简单转成 HTML
        html = _md_to_telegram_html(f"{title}\n\n{content}")
        proxies = {"http": config.TELEGRAM_PROXY, "https": config.TELEGRAM_PROXY} if config.TELEGRAM_PROXY else None
        resp = SESSION.post(
            f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": config.TELEGRAM_CHAT_ID,
                "text": html,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            proxies=proxies,
            timeout=config.HTTP_TIMEOUT,
        )
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram 返回错误：{data}")
        logger.info("✔ Telegram 推送成功")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ Telegram 推送失败：%s", exc)
        return False


def _md_to_telegram_html(text: str) -> str:
    """把早报用的简单 markdown 转成 Telegram HTML（只处理用到的语法）。"""
    import html as html_lib
    import re

    # 先转义 HTML 特殊字符，避免链接里的 & 破坏结构
    out = html_lib.escape(text)
    # 标题行 ## xxx → <b>xxx</b>
    out = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", out, flags=re.M)
    # **加粗** → <b>加粗</b>
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    # [文字](链接) → <a href="链接">文字</a>
    out = re.sub(r"\[(.+?)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', out)
    # 去掉 Telegram 不支持的 <font> 标签（保留内部文字）
    out = re.sub(r"</?font[^>]*>", "", out)
    return out


def push_bark(title: str, content: str) -> bool:
    """Bark（iOS 通知栏）推送。"""
    if not config.BARK_KEY:
        return False
    try:
        # Bark 正文有长度限制，截断到 1500 字符
        resp = SESSION.post(
            f"{config.BARK_SERVER.rstrip('/')}/{config.BARK_KEY}",
            json={"title": title, "body": content[:1500], "group": "每日早报"},
            timeout=config.HTTP_TIMEOUT,
        )
        data = resp.json()
        if data.get("code") != 200:
            raise RuntimeError(f"Bark 返回错误：{data}")
        logger.info("✔ Bark 推送成功")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ Bark 推送失败：%s", exc)
        return False


def push_email(title: str, content: str) -> bool:
    """邮件 SMTP 推送。端口 465 走 SSL，其他端口走 STARTTLS。"""
    if not (config.SMTP_HOST and config.SMTP_USER and config.SMTP_PASS and config.SMTP_TO):
        return False
    try:
        msg = MIMEText(content, "plain", "utf-8")
        msg["Subject"] = Header(title, "utf-8")
        msg["From"] = config.SMTP_USER
        msg["To"] = config.SMTP_TO
        # 多个收件人用逗号分隔
        recipients = [r.strip() for r in config.SMTP_TO.split(",") if r.strip()]

        if config.SMTP_PORT == 465:
            # 465 端口：全程 SSL
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
        else:
            # 其他端口（如 587）：明文连接后升级 STARTTLS
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
            server.starttls()
        try:
            server.login(config.SMTP_USER, config.SMTP_PASS)
            server.sendmail(config.SMTP_USER, recipients, msg.as_string())
        finally:
            server.quit()
        logger.info("✔ 邮件推送成功（%d 位收件人）", len(recipients))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("✘ 邮件推送失败：%s", exc)
        return False


def push_all(title: str, content: str) -> List[Tuple[str, bool]]:
    """
    依次调用所有已配置的通道。

    返回 [(通道名, 是否成功)]，方便主流程汇总报告。
    """
    channels = [
        ("企业微信", push_wecom),
        ("Server酱", push_serverchan),
        ("PushPlus", push_pushplus),
        ("Telegram", push_telegram),
        ("Bark", push_bark),
        ("邮件", push_email),
    ]
    results = []
    for name, func in channels:
        ok = func(title, content)
        if ok:
            results.append((name, True))
    return results

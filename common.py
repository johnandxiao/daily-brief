# -*- coding: utf-8 -*-
"""
公共工具：HTTP 会话、统一的异常包装、日志。

设计原则：任何一个数据源失败都不能让整份早报发不出去，
所以所有对外调用都通过 safe_call 包裹，失败时返回 fallback。
"""

import logging
import time
from typing import Any, Callable, Optional

import requests

import config

# 导出产出物目录，供主流程保存本地预览用
OUTPUT_DIR = config.OUTPUT_DIR

# 全局日志配置：时间 + 级别 + 信息，方便排查哪个源挂了
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("daily-brief")


def get_session() -> requests.Session:
    """
    构造带默认请求头与重试策略的 requests 会话。

    返回的 Session 复用连接，多个请求串行抓取时更快。
    """
    session = requests.Session()
    # 统一 UA 与 Accept 头
    session.headers.update(
        {
            "User-Agent": config.USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
    )
    # 挂载 urllib3 自带的重试适配器：网络抖动时自动重试 2 次
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    retry = Retry(
        total=2,                      # 最多重试 2 次
        backoff_factor=0.8,           # 每次重试前等待 0.8s、1.6s
        status_forcelist=[429, 500, 502, 503, 504],  # 只对这些状态码重试
        allowed_methods=["GET"],      # 只重试 GET，避免重复提交
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    # 云端（GitHub Actions）必须禁用代理：runner 在境外直连，
    # 若继承了本地代理环境变量会导致所有请求失败。
    # 本地则保留 trust_env，让 requests 自动读取系统代理设置。
    if config.IS_CLOUD:
        session.trust_env = False
        session.proxies = {}

    return session


# 整个项目共用一个会话
SESSION = get_session()


def safe_call(
    name: str,
    func: Callable[[], Any],
    fallback: Optional[Any] = None,
) -> Any:
    """
    安全调用包装器。

    参数:
        name:     模块名（用于日志）
        func:     无参可调用对象，内部是实际抓取逻辑
        fallback: 抓取失败时返回的替代值
    返回:
        func() 的结果；任何异常都被吞掉并返回 fallback。
    """
    start = time.time()
    try:
        result = func()
        logger.info("✔ %s 采集成功 (%d 条, %.1fs)", name, _count(result), time.time() - start)
        return result
    except Exception as exc:  # noqa: BLE001 —— 这里就是要兜住所有异常
        # 记录异常类型和内容，但不让程序中断
        logger.error("✘ %s 采集失败：%s: %s", name, type(exc).__name__, exc)
        return fallback


def _count(obj: Any) -> int:
    """尽量统计返回结果里的条目数，仅用于日志展示。"""
    if obj is None:
        return 0
    if isinstance(obj, str):
        # 渲染后的文本块按非空行数统计，更接近实际条目数
        return len([ln for ln in obj.splitlines() if ln.strip()])
    if isinstance(obj, (list, tuple, dict)):
        return len(obj)
    return 1


def http_get_json(url: str, **kwargs: Any) -> Any:
    """GET 并解析 JSON，统一超时与错误检查。"""
    kwargs.setdefault("timeout", config.HTTP_TIMEOUT)
    resp = SESSION.get(url, **kwargs)
    # 非 2xx 直接抛异常，交给 safe_call 兜底
    resp.raise_for_status()
    return resp.json()


def http_get_text(url: str, **kwargs: Any) -> str:
    """GET 并返回文本（用于 RSS/XML），统一超时与错误检查。"""
    kwargs.setdefault("timeout", config.HTTP_TIMEOUT)
    resp = SESSION.get(url, **kwargs)
    resp.raise_for_status()
    # 某些源不声明编码，让 requests 用 apparent_encoding 猜测，避免中文乱码
    if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def clean_text(text: Optional[str], limit: int = 0) -> str:
    """
    清理文本：压缩空白、去掉零宽字符，可选截断。

    limit>0 时超长会截断并补省略号。
    """
    if not text:
        return ""
    # 统一替换换行/制表/不间断空格为零宽安全的普通空格
    out = (
        str(text)
        .replace("\u3000", " ")
        .replace("&nbsp;", " ")
        .replace("\xa0", " ")
    )
    # 多个空白压成一个
    out = " ".join(out.split())
    # 截断处理
    if limit and len(out) > limit:
        out = out[: limit - 1].rstrip() + "…"
    return out

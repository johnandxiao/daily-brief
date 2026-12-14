# -*- coding: utf-8 -*-
"""
配置模块：集中管理所有可调参数与密钥。

密钥一律从环境变量读取，绝不硬编码在代码里。
本地运行时若存在 .env 文件，会被自动加载（见 load_dotenv），
这样你只需要改 .env，不用动代码。
"""

import os
import re
from pathlib import Path

# 项目根目录（config.py 所在目录）
BASE_DIR = Path(__file__).resolve().parent

# 产出物保存目录（本地预览用的 markdown / html）
OUTPUT_DIR = BASE_DIR / "output"

# 是否运行在 GitHub Actions 云端环境（runner 会注入 CI=true 和 GITHUB_ACTIONS=true）
# 云端运行时：密钥全部来自 Secrets，不读 .env；也不需要本地代理。
IS_CLOUD = os.getenv("GITHUB_ACTIONS", "").lower() == "true"


def load_dotenv(path: Path = BASE_DIR / ".env") -> None:
    """
    极简 .env 加载器（不依赖第三方库）。

    只处理 KEY=VALUE 形式，忽略空行与 # 开头的注释行。
    已存在的同名环境变量不会被覆盖，方便命令行临时覆盖。

    编码容错：用记事本等工具保存的 .env 可能是 UTF-16、带 BOM，或在注释里
    混入损坏字节。这里按 UTF-8 → UTF-8-SIG → UTF-16 → GBK 依次尝试，
    全部失败时用 errors="replace" 兜底，保证程序不会因配置文件编码而崩溃。

    云端（GitHub Actions）运行时跳过：.env 不会提交到仓库，
    密钥一律由 Secrets 注入为环境变量。
    """
    # 云端不读 .env，避免本地密钥文件干扰
    if IS_CLOUD:
        return
    # 文件不存在就直接返回，不报错
    if not path.exists():
        return
    raw = path.read_bytes()
    text = None
    # 依次尝试常见编码
    for enc in ("utf-8", "utf-8-sig", "utf-16", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    # 全都失败就容错解码，宁可注释乱码也不能让程序挂掉
    if text is None:
        text = raw.decode("utf-8", errors="replace")
        print(f"[config] 警告：{path.name} 编码异常，已容错解码，建议用 UTF-8 重新保存")

    # 逐行解析
    for raw_line in text.splitlines():
        line = raw_line.strip()
        # 跳过空行和注释
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        # 去掉 key/value 两侧空白和可能存在的引号
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # 只接受合法环境变量名（字母/数字/下划线，且不以数字开头）。
        # 这一步能挡掉"注释行损坏后吞掉下一行配置"的情况：
        # 例如 "# 需科学上网）TELEGRAM_BOT_TOKEN=" 这类混合行，键名不合法，直接丢弃。
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        # 不覆盖已有环境变量
        os.environ.setdefault(key, value)


# 模块加载时就执行一次，保证下面所有 os.getenv 都能读到 .env
load_dotenv()


def _env_bool(name: str, default: bool = False) -> bool:
    """把环境变量的字符串解析成布尔值，容忍 1/true/yes/on 等写法。"""
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """把环境变量解析成整数，解析失败时回退到默认值（不抛异常）。"""
    try:
        return int(os.getenv(name, str(default)).strip())
    except (TypeError, ValueError):
        return default


# ============================ 内容模块参数 ============================

# 每个板块取多少条
GITHUB_TOP_N = _env_int("GITHUB_TOP_N", 6)      # GitHub 近 7 天高星仓库数量
NEWS_TOP_N = _env_int("NEWS_TOP_N", 8)          # 世界大事条数
AI_MODEL_TOP_N = _env_int("AI_MODEL_TOP_N", 4)  # HF 热门模型条数
AI_BLOG_TOP_N = _env_int("AI_BLOG_TOP_N", 4)    # AI 官方博客/媒体条数
AI_PAPER_TOP_N = _env_int("AI_PAPER_TOP_N", 3)  # arXiv 论文条数
SECTOR_TOP_N = _env_int("SECTOR_TOP_N", 3)      # A股领涨/领跌板块数量

# GitHub 统计窗口（天）。7 表示"最近 7 天新建的仓库"
GITHUB_WINDOW_DAYS = _env_int("GITHUB_WINDOW_DAYS", 7)

# ============================ 密钥（可选） ============================

# GitHub Personal Access Token：不填也能跑（60 次/小时限流），填了更稳
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

# ============================ LLM 摘要（可选） ============================

# 是否启用 LLM 润色，默认关闭；开启后会把当天抓到的公开新闻标题发给你配置的 LLM
LLM_ENABLE = _env_bool("LLM_ENABLE", False)
# OpenAI 兼容接口地址（DeepSeek 默认；也可换成通义/GLM/Moonshot 等）
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").strip()
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat").strip()
# 单次摘要允许的最大输出 token
LLM_MAX_TOKENS = _env_int("LLM_MAX_TOKENS", 1200)

# ============================ 推送通道 ============================

# 企业微信群机器人 Webhook（完整 URL，含 key=）
WECOM_WEBHOOK = os.getenv("WECOM_WEBHOOK", "").strip()

# Server酱（Turbo 版），填 SendKey
SERVERCHAN_KEY = os.getenv("SERVERCHAN_KEY", "").strip()

# PushPlus，填 token
PUSHPLUS_TOKEN = os.getenv("PUSHPLUS_TOKEN", "").strip()

# Telegram Bot：填 bot token 和 chat id
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
# Telegram 在国内通常需要代理，格式如 http://127.0.0.1:7890
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()

# Bark（iOS）：填设备 key，可选填服务器地址
BARK_KEY = os.getenv("BARK_KEY", "").strip()
BARK_SERVER = os.getenv("BARK_SERVER", "https://api.day.app").strip()

# 邮件 SMTP
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = _env_int("SMTP_PORT", 465)           # 465=SSL，587=STARTTLS
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASS = os.getenv("SMTP_PASS", "").strip()
SMTP_TO = os.getenv("SMTP_TO", "").strip()       # 多个收件人用英文逗号分隔

# 是否把早报同时存成本地文件（markdown + html），默认开启
SAVE_LOCAL = _env_bool("SAVE_LOCAL", True)

# ============================ 通用网络参数 ============================

# 单个请求超时（秒）
HTTP_TIMEOUT = _env_int("HTTP_TIMEOUT", 15)
# 统一 User-Agent，避免被部分站点当成脚本拒绝
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 daily-brief/1.0"
)
